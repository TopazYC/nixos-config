"""Run with python3 -B -m unittest discover -s hosts/coral. No live network."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

import pku


class Credentials(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enterContext(patch.object(pku, "STATE", root))
        self.legacy = root / "credentials.json"
        self.encrypted = root / "credentials.cred"
        self.account = dict(username="123456", password="test & + /")
        self.data = json.dumps(self.account).encode()
        self.run = self.enterContext(patch("pku.subprocess.run"))

    def response(self, data, status=0):
        return subprocess.CompletedProcess([], status, data)

    def test_setup_with_tpm(self):
        self.run.side_effect = [self.response(b"yes\n+firmware\n"),
                                self.response(b"ciphertext\n"), self.response(self.data), None]
        with (patch("pku.os.geteuid", return_value=0), patch("pku.sys.stdin.isatty", return_value=True),
              patch("builtins.input", return_value=self.account["username"]),
              patch("getpass.getpass", return_value=self.account["password"])):
            pku.setup()
        probe, encrypt, decrypt, restart = self.run.call_args_list
        self.assertEqual(probe.args[0], ["systemd-analyze", "has-tpm2"])
        self.assertIn("--with-key=host+tpm2", encrypt.args[0])
        for command in (encrypt, decrypt):
            self.assertIn("--name=account", command.args[0])
            self.assertNotIn(self.account["password"], str(command.args))
            self.assertTrue(command.kwargs["check"])
        self.assertEqual(encrypt.kwargs["input"], self.data)
        self.assertEqual(decrypt.kwargs["input"], b"ciphertext\n")
        self.assertEqual(self.encrypted.read_bytes(), b"ciphertext\n")
        self.assertEqual(self.encrypted.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.legacy.exists())
        self.assertEqual(restart.args[0], ["systemctl", "restart", "coral-pku.service"])

    def test_migrate_without_full_tpm(self):
        for status, code in ((b"no\n", 7), (b"partial\n-firmware\n", 11)):
            with self.subTest(status=status):
                self.legacy.write_bytes(self.data)
                self.run.side_effect = [self.response(status, code), self.response(b"encrypted"),
                                        self.response(self.data)]
                pku.migrate()
                self.assertIn("--with-key=host", self.run.call_args_list[-2].args[0])
                self.assertEqual(self.encrypted.read_bytes(), b"encrypted")
                self.assertFalse(self.legacy.exists())
                self.encrypted.unlink()

    def test_probe_error_keeps_legacy(self):
        self.legacy.write_bytes(self.data)
        self.run.return_value = self.response(b"", 1)
        with self.assertRaises(SystemExit):
            pku.migrate()
        self.run.assert_called_once()
        self.assertEqual(self.legacy.read_bytes(), self.data)
        self.assertFalse(self.encrypted.exists())

    def test_tpm_failure_does_not_downgrade(self):
        self.encrypted.write_bytes(b"previous")
        self.run.side_effect = [self.response(b"yes\n"), subprocess.CalledProcessError(1, "encrypt")]
        with self.assertRaises(subprocess.CalledProcessError):
            pku.store_credentials(self.account["username"], self.account["password"])
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.encrypted.read_bytes(), b"previous")

    def test_failed_verification_preserves_legacy(self):
        self.legacy.write_bytes(self.data)
        self.run.side_effect = [self.response(b"yes\n"), self.response(b"cipher"),
                                self.response(b"mismatch")]
        with self.assertRaises(SystemExit):
            pku.migrate()
        self.assertEqual(self.legacy.read_bytes(), self.data)
        self.assertFalse(self.encrypted.exists())

    def test_migration_never_replaces_existing_ciphertext(self):
        self.legacy.write_bytes(self.data)
        self.encrypted.write_bytes(b"previous")
        with self.assertRaises(SystemExit):
            pku.migrate()
        self.run.assert_not_called()
        self.assertEqual(self.encrypted.read_bytes(), b"previous")
        self.assertEqual(self.legacy.read_bytes(), self.data)


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.multiple(pku, RUNTIME=self.root, STATE=self.root))
        self.account = dict(username="123456", password="test & + /")
        self.manager = pku.Manager(self.account)
        self.links = self.enterContext(patch.object(pku, "links", return_value=("eth0", None)))
        self.online = self.enterContext(patch.object(pku, "online", return_value=False))
        self.gateway = self.enterContext(patch.object(pku, "gateway", return_value="failed"))
        self.wifi = self.enterContext(patch.object(pku, "connect_wifi"))
        self.nm = self.enterContext(patch.object(pku, "nm"))
        self.dns = self.enterContext(patch.object(pku, "link_dns", return_value=["--dns-interface", "eth0"]))
        self.portal = self.enterContext(patch.object(pku, "Portal")).return_value
        self.portal.select.return_value = {f"192.0.2.{i}" for i in range(1, 5)}
        self.ip = self.enterContext(patch.object(pku, "local_ip"))
        self.ip.side_effect = lambda dev: "192.0.2.5" if dev == "eth0" else "192.0.2.6"
        self.clock = self.enterContext(patch.object(pku.time, "monotonic", return_value=1000))
        self.wait = self.enterContext(patch.object(pku.STOP, "wait", return_value=False))

    def test_wired_only(self):
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "eth0")
        self.wifi.assert_not_called()
        self.gateway.assert_not_called()

    def test_dhcp_pending_does_not_start_gateway_backoff(self):
        self.dns.side_effect = [None, ["--dns-interface", "eth0"]]
        self.assertIsNone(self.manager.tick())
        self.gateway.assert_not_called()
        self.assertFalse(self.manager.retry_at)
        self.manager.tick()
        self.gateway.assert_called_once_with("eth0", self.account)

    def test_unplug(self):
        self.links.side_effect = [(None, None), (None, "wlan0")]
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "wlan0")
        self.wifi.assert_called_once()

    def test_bad_wired_then_recover(self):
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.assertIsNone(self.manager.tick())
        self.wifi.assert_not_called()
        self.assertIsNone(self.manager.tick())
        self.wifi.assert_not_called()
        self.wifi.side_effect = lambda _: setattr(self.links, "return_value", ("eth0", "wlan0"))
        self.assertEqual(self.manager.tick(), "wlan0")
        self.wifi.assert_called_once()
        self.online.side_effect = None
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 29
        self.assertEqual(self.manager.tick(), "wlan0")
        self.nm.assert_not_called()
        self.clock.return_value += 1
        self.assertEqual(self.manager.tick(), "eth0")
        self.gateway.assert_called_with("wlan0", self.account, "disconnect")
        self.nm.assert_called_once_with("device", "disconnect", "wlan0")

    def test_flapping_dhcp_restarts_wait(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.ip.side_effect = lambda dev: "192.0.2.7" if dev == "eth0" else "192.0.2.6"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.links.return_value = None, "wlan0"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.links.return_value = "eth0", "wlan0"
        self.clock.return_value += 30
        self.assertEqual(self.manager.tick(), "wlan0")
        self.nm.assert_not_called()

    def test_quota_with_working_wifi(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.gateway.return_value = "full"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 299
        self.assertEqual(self.manager.tick(), "wlan0")
        self.gateway.assert_called_once_with("eth0", self.account)
        self.clock.return_value += 1
        self.assertEqual(self.manager.tick(), "wlan0")
        self.assertEqual(self.gateway.call_count, 2)
        self.portal.select.assert_not_called()
        self.nm.assert_not_called()

    def test_wifi_loss_bypasses_switch_backoff(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.assertEqual(self.manager.tick(), "wlan0")
        self.links.return_value = "eth0", None
        self.online.side_effect = [False, True]
        self.gateway.return_value = "ok"
        self.assertEqual(self.manager.tick(), "eth0")
        self.assertEqual(self.gateway.call_count, 2)

    def test_wired_login_must_pass_probe(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.gateway.return_value = "ok"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.assertEqual(self.manager.tick(), "wlan0")
        self.assertEqual(self.gateway.call_args_list, [
            call("eth0", self.account), call("eth0", self.account, "disconnect")])
        self.nm.assert_not_called()

    def test_logout_only_after_wired_probe(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.side_effect = [True, True, False, True]
        self.gateway.return_value = "ok"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.assertEqual(self.manager.tick(), "eth0")
        self.assertEqual(self.gateway.call_args_list, [
            call("eth0", self.account), call("wlan0", self.account, "disconnect")])
        self.nm.assert_called_once_with("device", "disconnect", "wlan0")

    def test_unplug_releases_recent_address_only(self):
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "eth0")
        self.links.return_value = None, "wlan0"
        self.portal.select.return_value = {"192.0.2.5", "192.0.2.6", "192.0.2.1"}
        self.assertEqual(self.manager.tick(), "wlan0")
        self.portal.post.assert_called_once_with("disconnect", ip="192.0.2.5")
        self.assertEqual(self.manager.tick(), "wlan0")
        self.portal.post.assert_called_once()

    def test_unplug_does_not_release_uncertain_address(self):
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "eth0")
        self.links.return_value = None, "wlan0"
        self.portal.select.return_value = {"192.0.2.5"}
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 121
        self.portal.select.return_value.add("192.0.2.6")
        self.assertEqual(self.manager.tick(), "wlan0")
        self.portal.post.assert_not_called()

    def test_full_tries_wifi_before_releasing_anything(self):
        self.gateway.return_value = "full"
        self.links.side_effect = [("eth0", None), ("eth0", "wlan0")]
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.wifi.assert_called_once()
        self.portal.select.assert_not_called()
        self.gateway.assert_called_once_with("eth0", self.account)

    def test_both_full_recover_wired_first(self):
        self.links.return_value = "eth0", "wlan0"
        self.gateway.side_effect = ["full", "full", "ok"]
        self.online.side_effect = [False, False, True]
        with patch.object(pku, "recover_slot", return_value="ok") as recover:
            self.assertEqual(self.manager.tick(), "eth0")
        recover.assert_called_once_with("eth0", self.account)
        self.nm.assert_called_once_with("device", "disconnect", "wlan0")

    def test_wired_disappears_during_handover(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "wlan0")
        self.clock.return_value += 30
        self.links.side_effect = [("eth0", "wlan0"), (None, "wlan0")]
        self.assertEqual(self.manager.tick(), "wlan0")
        self.gateway.assert_not_called()
        self.nm.assert_not_called()

    def test_stop_during_release_never_escalates(self):
        self.gateway.return_value = "full"
        self.wait.return_value = True
        self.manager.tick()
        self.portal.post.assert_called_once_with("disconnect", ip="192.0.2.1")
        self.assertEqual(self.gateway.call_count, 2)

    def test_login_timeout_counts_as_failure(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("curl", 7)):
            self.assertIsNone(pku.request("eth0", pku.IPV4))

    def test_invalid_credentials_stop(self):
        self.gateway.return_value = "credentials"
        self.manager.tick()
        self.manager.tick()
        self.gateway.assert_called_once()
        self.portal.post.assert_not_called()
        self.wifi.assert_not_called()

    def test_confirmed_quota_retry_and_cooldown(self):
        self.gateway.side_effect = ["full", "full", "full", "ok"]
        self.online.side_effect = [False, False, False, False, True]
        self.portal.post.return_value = '{"succ":""}'
        self.assertEqual(self.manager.tick(), "eth0")
        self.wifi.assert_called_once()
        self.assertEqual(self.portal.post.call_args_list, [
            call("disconnect", ip="192.0.2.1"), call("disconnectall")])
        self.assertEqual(pku.recover_slot("eth0", self.account), "full")
        self.assertEqual(self.portal.post.call_count, 2)

    def test_release_one_other_before_all(self):
        (self.root / "last-ip").write_text("192.0.2.1")
        self.gateway.side_effect = ["full", "full", "full", "ok"]
        self.manager.tick()
        self.assertEqual(self.portal.post.call_args_list, [
            call("disconnect", ip="192.0.2.1"), call("disconnect", ip="192.0.2.2")])

    def test_shrinking_list_stops_escalation(self):
        self.gateway.return_value = "full"
        self.portal.select.side_effect = [self.portal.select.return_value, {"192.0.2.2"}]
        self.manager.tick()
        self.portal.post.assert_called_once_with("disconnect", ip="192.0.2.1")

    def test_recovered_link_stops_escalation(self):
        self.gateway.return_value = "full"
        self.online.side_effect = [False, False, False, True]
        self.manager.tick()
        self.portal.post.assert_called_once_with("disconnect", ip="192.0.2.1")

    def test_only_old_session_when_sufficient(self):
        (self.root / "last-ip").write_text("192.0.2.1")
        self.gateway.side_effect = ["full", "full", "ok"]
        self.manager.tick()
        self.assertEqual(self.portal.post.call_args_list, [call("disconnect", ip="192.0.2.1")])

    def test_uncertain_or_online_never_clears(self):
        self.gateway.return_value = "full"
        for records in (set(), {"192.0.2.1"}, {"a", "b", "c", "192.0.2.5"}):
            self.portal.select.return_value = records
            pku.recover_slot("eth0", self.account)
        self.portal.select.return_value = {"a", "b", "c", "d"}
        self.online.return_value = True
        pku.recover_slot("eth0", self.account)
        self.online.return_value = False
        self.gateway.return_value = "failed"
        pku.recover_slot("eth0", self.account)
        self.portal.post.assert_not_called()


class Formats(unittest.TestCase):
    def test_quota_verdict(self):
        for body, expected in (
            (None, "failed"), ("<html>", "failed"), ("[]", "failed"),
            ('{"succ":"","CONNECTIONS":"4"}', "ok"),
            (json.dumps({"error": "连接数已达到上限"}), "full"),
            (json.dumps({"error": "密码错误"}), "credentials"),
            (json.dumps({"error": "参数错误"}), "failed"),
        ):
            with patch.object(pku, "request", return_value=body):
                self.assertEqual(pku.gateway("eth0", {}), expected)

    def test_portal_session(self):
        button = """<tr><td onclick="disconnectIP('192.0.2.2','row')"></td></tr>"""
        page = '<table id="ipTable">' + button + '</table>'
        portal = pku.Portal("eth0", "/dummy/cookies")
        with patch("pku.request", side_effect=["form", "cb()", "", page]) as request:
            self.assertEqual(portal.select({"username": "1234"}), {"192.0.2.2"})
            calls = request.call_args_list
            self.assertTrue(all(c.kwargs["jar"] == portal.jar for c in calls))
            self.assertEqual(calls[2].kwargs["data"]["cmd"], "select")
            self.assertIn(calls[2].kwargs["data"]["rid"], calls[1].args[1])
        with patch("pku.request", side_effect=["form", "cb()", None]):
            self.assertFalse(portal.select({}))

    def test_ignore_unmanaged_devices(self):
        rows = ("ethernet:enp0:other\nwifi:wlan1:other\ntun:tailscale0:other\n"
                f"802-11-wireless:wlan0:{pku.SECURE}")
        with patch("pku.nm", return_value=rows):
            self.assertEqual(pku.links(), ("enp0", "wlan0"))

    def test_table(self):
        self.assertFalse(pku.connection_rows("<table id='ipTable'></table>"))
        button = """<tr><td onclick="disconnectIP('192.0.2.1','row')"></td></tr>"""
        self.assertEqual(pku.connection_rows('<table id="ipTable">'+button+'</table>'),
                         {"192.0.2.1"})

    def test_bind_and_secrets(self):
        with (patch.object(pku, "local_ip", return_value="192.0.2.10"),
              patch.object(pku, "nm", return_value="192.0.2.53 | 192.0.2.54") as nm,
              patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"{}")) as run):
            pku.gateway("enp1s0", dict(username="user", password="secret&+"))
            args = run.call_args.args[0]
            self.assertIn("if!enp1s0", args)
            nm.assert_called_once_with("-g", "IP4.DNS", "device", "show", "enp1s0", timeout=3)
            self.assertEqual(args[args.index("--dns-interface")+1], "enp1s0")
            self.assertEqual(args[args.index("--dns-ipv4-addr")+1], "192.0.2.10")
            self.assertEqual(args[args.index("--dns-servers")+1], "192.0.2.53,192.0.2.54")
            self.assertNotIn("secret", str(args))
            self.assertIn(b"password=secret%26%2B", run.call_args.kwargs["input"])

    def test_no_fallback_to_system_dns(self):
        for source, servers in [(None, "192.0.2.53"), ("192.0.2.10", "-- | ::1")]:
            with (patch.object(pku, "local_ip", return_value=source),
                  patch.object(pku, "nm", return_value=servers), patch("subprocess.run") as curl):
                self.assertIsNone(pku.request("wlan0", pku.SITE))
                curl.assert_not_called()

    def test_load_runtime_wifi_before_activation(self):
        with (patch.object(pku, "wifi_secret") as secret,
              patch.object(pku, "save"), patch.object(pku, "nm") as nm):
            nm.side_effect = [None, RuntimeError(), None, None]
            pku.connect_wifi(dict(username="user", password="dummy"))
            secret.assert_called_once_with("dummy")
            secret.return_value.__exit__.assert_called_once()
            self.assertNotIn("dummy", str(nm.call_args_list))
            for idx, uuid in ((0, pku.SECURE), (2, pku.OPEN)):
                self.assertEqual(nm.call_args_list[idx], call("connection", "load",
                    f"/var/run/NetworkManager/system-connections/coral-{uuid}.nmconnection"))
                self.assertIn(uuid, nm.call_args_list[idx+1].args)

    def test_secure_handoff_restores_flags_even_if_activation_fails(self):
        dbus = MagicMock()
        dbus.UInt32 = int
        dbus.DBusException = type("DBusException", (Exception,), {})
        connection = dbus.Interface.return_value
        connection.GetSettings.return_value = {"802-1x": {"password-flags": 2}}
        updates = []
        connection.UpdateUnsaved.side_effect = lambda profile: updates.append(deepcopy(profile))
        with patch.dict("sys.modules", dbus=dbus), self.assertRaises(subprocess.TimeoutExpired):
            with pku.wifi_secret("temporary"):
                self.assertEqual(updates, [{"802-1x": {"password-flags": 0, "password": "temporary"}}])
                raise subprocess.TimeoutExpired("nmcli", 20)
        connection.GetConnectionByUuid.assert_called_once_with(pku.SECURE)
        self.assertEqual(updates[-1], {"802-1x": {"password-flags": 2}})
        connection.Save.assert_not_called()

    def test_wifi_profile(self):
        for uuid in (pku.SECURE, pku.OPEN):
            result = subprocess.run(["nmcli", "--offline", "connection", "modify",
                                     "connection.autoconnect", "no"],
                                    input=pku.profile(uuid, "1234"), text=True,
                                    capture_output=True, check=True)
            self.assertIn("autoconnect=false", result.stdout)
            if uuid == pku.SECURE:
                self.assertIn("domain-match=secure.pku.edu.cn", result.stdout)
                self.assertIn("password-flags=2", result.stdout)
