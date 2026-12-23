"""Run with python3 -B -m unittest discover -s hosts/coral. No live network."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

import pku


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
        self.portal = self.enterContext(patch.object(pku, "Portal")).return_value
        self.portal.select.return_value = {f"192.0.2.{i}" for i in range(1, 5)}
        self.enterContext(patch.object(pku, "local_ip", return_value="192.0.2.5"))

    def test_wired_only(self):
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "eth0")
        self.wifi.assert_not_called()
        self.gateway.assert_not_called()

    def test_unplug(self):
        self.links.side_effect = [(None, None), (None, "wlan0")]
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "wlan0")
        self.wifi.assert_called_once()

    def test_bad_wired_then_recover(self):
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.assertIsNone(self.manager.tick())
        self.wifi.assert_not_called()
        self.links.side_effect = [("eth0", None), ("eth0", "wlan0"), ("eth0", "wlan0")]
        self.assertEqual(self.manager.tick(), "wlan0")
        self.online.side_effect = None
        self.online.return_value = True
        self.assertEqual(self.manager.tick(), "eth0")
        self.gateway.assert_called_with("wlan0", self.account, "disconnect")
        self.nm.assert_called_once_with("device", "disconnect", "wlan0")

    def test_quota_with_working_wifi(self):
        self.links.return_value = "eth0", "wlan0"
        self.online.side_effect = lambda dev: dev == "wlan0"
        self.gateway.return_value = "full"
        self.assertEqual(self.manager.tick(), "wlan0")
        self.portal.select.assert_not_called()
        self.nm.assert_not_called()

    def test_invalid_credentials_stop(self):
        self.gateway.return_value = "credentials"
        self.manager.tick()
        self.manager.tick()
        self.gateway.assert_called_once()
        self.portal.post.assert_not_called()
        self.wifi.assert_not_called()

    def test_confirmed_quota_retry_and_cooldown(self):
        self.gateway.side_effect = ["full", "full", "ok"]
        self.online.side_effect = [False, False, False, True]
        self.portal.post.return_value = '{"succ":""}'
        self.assertEqual(self.manager.tick(), "eth0")
        self.assertEqual(self.gateway.call_count, 3)
        self.portal.post.assert_called_once_with("disconnectall")
        self.assertEqual(pku.recover_slot("eth0", self.account), "full")
        self.portal.post.assert_called_once()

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
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"{}")) as run:
            pku.gateway("enp1s0", dict(username="user", password="secret&+"))
            args = run.call_args.args[0]
            self.assertIn("if!enp1s0", args)
            self.assertNotIn("secret", str(args))
            self.assertIn(b"password=secret%26%2B", run.call_args.kwargs["input"])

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
