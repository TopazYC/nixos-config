"""Exercise the autostart merger with dummy data and an optional isolated Mihomo."""
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import yaml

MERGER = Path(__file__).resolve().parents[1] / "modules/nixos/desktop/networking/clash-profiles.py"
URLS = ["https://example.invalid/a?key=x&y=z", "https://example.invalid/b"]
SCRIPT = {"uid": "Script", "type": "script", "file": "Script.js"}
SEED = {
    "current": "Rwallesspku1",
    "items": [{"uid": "Merge", "type": "merge", "file": "Merge.yaml"}] + [
        {"uid": f"Rwallesspku{i}", "type": "remote", "url": url, "updated": 0,
         "option": {"allow_auto_update": True, "update_interval": 720}}
        for i, url in enumerate(URLS, 1)
    ],
}


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "profiles.yaml"
        self.script = self.path.parent / "profiles/Script.js"

    def run_merge(self, ok=True):
        result = subprocess.run(
            [sys.executable, MERGER, self.path], input=json.dumps(SEED),
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode == 0, ok)
        self.assertNotIn("example.invalid", result.stderr + result.stdout)
        if ok:
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            return yaml.safe_load(self.path.read_text())

    def test_empty_and_repeat(self):
        for value in (None, "", "items: null"):
            self.path.unlink(missing_ok=True)
            if value is not None:
                self.path.write_text(value)
            expected = dict(SEED, items=[*SEED["items"], SCRIPT])
            self.assertEqual(self.run_merge(), expected)
            before = self.path.stat()
            script_before = self.script.stat()
            self.assertEqual(self.run_merge(), expected)
            self.assertEqual(before.st_ino, self.path.stat().st_ino)
            self.assertEqual(script_before.st_ino, self.script.stat().st_ino)

    def test_keep_gui_profiles_and_selection(self):
        items = [{"uid": "Local", "type": "local", "name": "工作"},
                 {"uid": "GUI", "type": "remote", "url": URLS[0], "updated": 123}]
        self.path.write_text(json.dumps({"current": "Local", "items": items}))
        result = self.run_merge()
        self.assertEqual(result["current"], "Local")
        self.assertEqual(result["items"][:2], items)
        self.assertEqual(result["items"][2:], [SEED["items"][0], SEED["items"][2], SCRIPT])

    def test_stock_script_and_custom_edits(self):
        self.script.parent.mkdir()
        self.script.write_text("// Define main function (script entry)\n\n"
                               "function main(config, profileName) {\n  return config;\n}\n")
        self.path.write_text(json.dumps({"items": [SCRIPT]}))
        self.assertEqual(self.run_merge()["items"].count(SCRIPT), 1)
        self.assertIn("美国优先", self.script.read_text())
        edited = self.script.read_text() + "// user edit\n"
        self.script.write_text(edited)
        self.run_merge()
        self.assertEqual(self.script.read_text(), edited)
        self.script.write_text("function main(c) { return c; }")
        self.run_merge()
        self.assertEqual(self.script.read_text(), "function main(c) { return c; }")

    def test_script_symlink(self):
        self.script.parent.mkdir()
        other = self.path.parent / "user.js"
        other.touch()
        self.script.symlink_to(other)
        self.assertNotIn(SCRIPT, self.run_merge()["items"])
        self.assertTrue(self.script.is_symlink())
        self.assertEqual(other.read_text(), "")

    def transform(self, config):
        js = self.script.read_text() + """
          const config = JSON.parse(require("fs").readFileSync(0, "utf8"));
          console.log(JSON.stringify(main(config, "imported")));
        """
        return json.loads(subprocess.check_output(
            ["node", "-e", js], input=json.dumps(config), text=True))

    @unittest.skipUnless(shutil.which("node"), "node is needed to exercise Script.js")
    def test_automatic_groups(self):
        self.run_merge()
        v6, jp, us = "🇺🇸 [v6]US-A", "🇯🇵 JP-B", "🇺🇸 US-B (0.6x)"
        nodes = [v6, jp, us]
        config = {
            "proxies": [{"name": n, "type": "http", "server": "127.0.0.1", "port": 8080}
                        for n in nodes + ["🇺🇸 US-outside"]],
            "proxy-groups": [{"name": "🧱 GFW", "type": "select", "proxies": nodes + ["DIRECT"]}],
            "rules": ["MATCH,🧱 GFW"],
        }
        result = self.transform(config)
        selector, first, fastest, failover, global_auto = result["proxy-groups"]
        self.assertEqual(selector["proxies"][0], "🛟 美国优先")
        self.assertEqual(selector["proxies"][4:], nodes + ["DIRECT"])
        self.assertEqual(first["proxies"], [fastest["name"], global_auto["name"]])
        self.assertEqual(first["proxies"], ["🇺🇸 自动美国", "🌐 全球自动"])
        for group in (first, fastest, global_auto):
            self.assertIs(group["lazy"], False)
            self.assertEqual((group["interval"], group["timeout"]), (60, 5000))
        for group in (fastest, global_auto):
            self.assertEqual(group["tolerance"], 80)
        self.assertEqual(failover["proxies"], [us, v6])
        self.assertEqual(fastest["proxies"], [v6, us])
        self.assertEqual(global_auto["proxies"], nodes)
        self.assertEqual(first["type"], failover["type"], "both should fail over")
        self.assertEqual(first["type"], "fallback")
        self.assertEqual(fastest["type"], "url-test")
        self.assertEqual(global_auto["type"], "url-test")
        self.assertEqual(result["rules"], config["rules"])
        self.assertEqual(self.transform(result), result)
        if shutil.which("verge-mihomo"):
            check = subprocess.run(
                ["verge-mihomo", "-t", "-d", str(self.path.parent), "-f", "/dev/stdin"],
                input=json.dumps(result, ensure_ascii=False), text=True, capture_output=True)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        config["proxies"].pop(2)
        refreshed = self.transform(config)["proxy-groups"]
        self.assertEqual(refreshed[1], first)
        self.assertEqual(refreshed[2]["proxies"], [v6])
        self.assertEqual(refreshed[4]["proxies"], [v6, jp])
        config["proxy-groups"][0]["name"] = "Other"
        self.assertEqual(self.transform(config), config)

    @unittest.skipUnless(shutil.which("node") and shutil.which("verge-mihomo"),
                         "requires Node.js and verge-mihomo")
    def test_nested_failover(self):
        # Each loopback proxy answers probes itself. No traffic leaves this host.
        class Proxy(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                self.send_response_only(200)
                self.end_headers()

            def do_HEAD(self):
                time.sleep(self.server.delay)
                self.send_response_only(204 if self.server.online else 503)
                self.send_header("X-Node", self.server.label)
                self.send_header("Connection", "close")
                self.end_headers()

            do_GET = do_HEAD

        try:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
        except PermissionError:
            self.skipTest("loopback sockets unavailable")
        servers = {}
        proxies = []
        for label, name, delay in [("A", "🇺🇸 US-A", .28), ("B", "🇺🇸 US-B", .12),
                                   ("C", "🇯🇵 JP-C", .01)]:
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
            server.label, server.delay, server.online = label, delay, True
            servers[label] = server
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            proxies.append({"name": name, "type": "http", "server": "127.0.0.1",
                            "port": server.server_port})
        self.run_merge()
        config = self.transform({
            "port": port, "allow-lan": False, "proxies": proxies,
            "proxy-groups": [{"name": "🧱 GFW", "type": "select",
                              "proxies": [p["name"] for p in proxies]}],
            "rules": ["MATCH,🧱 GFW"],
        })
        for group in config["proxy-groups"][1:]:
            group.update(url="http://127.0.0.1:8888/generate_204", interval=1)
        temp = self.path.parent
        (temp / "config.yaml").write_text(json.dumps(config, ensure_ascii=False))
        core = subprocess.Popen(["verge-mihomo", "-d", str(temp)], stdout=subprocess.DEVNULL)
        self.addCleanup(core.wait, timeout=5)
        self.addCleanup(core.terminate)

        def expect(label):
            # A failed inner pool may need another outer probe before failover.
            deadline = time.monotonic() + 30
            last = None
            while time.monotonic() < deadline:
                self.assertIsNone(core.poll(), "Mihomo exited during test")
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    client.request("GET", "http://127.0.0.1:8888/test")
                    response = client.getresponse()
                    last = (response.status, response.getheader("X-Node"))
                    if last == (204, label):
                        return
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    client.close()
                time.sleep(.2)
            self.fail(f"expected {label}, last reply {last}")

        expect("B")  # Faster US node, even though C is faster globally.
        servers["B"].online = False
        expect("A")
        servers["A"].online = False
        expect("C")
        servers["B"].online = True
        expect("B")

    def biri_commands(self):
        units = Path(os.environ["CORAL_SYSTEM"]) / "etc/systemd/system"
        desktop = (units / "coral-desktop.service").read_text()
        startup = Path(re.search(r"^ExecStart=(\S+)", desktop, re.M)[1]).read_text()
        biri = re.search(r"-- (\S+/bin/niri) -c ", startup)[1]
        unit = (units / "coral-clash.service").read_text()
        command = shlex.split(re.search(r"^ExecStart=(.+)", unit, re.M)[1])
        path = re.search(r'^Environment="PATH=([^"]+)"', unit, re.M)[1]
        return biri, command, path

    @unittest.skipUnless(os.getenv("CORAL_SYSTEM") and shutil.which("bwrap"),
                         "set CORAL_SYSTEM to the built system and provide bubblewrap")
    def test_biri_verge_startup(self):
        # Run the actual service command on a disposable Wayland display. Never
        # expose the host's network, service socket or subscription template.
        biri, command, path = self.biri_commands()
        root = self.path.parent
        app = root / ".local/share/io.github.clash-verge-rev.clash-verge-rev"
        app.mkdir(parents=True)
        self.path = app / "profiles.yaml"
        self.path.write_text(json.dumps({"current": "Local", "items": [
            {"uid": "Local", "type": "local", "name": "Dummy", "file": "local.yaml"}]}))
        index = self.run_merge()
        index["items"] = [i for i in index["items"] if i["type"] != "remote"]
        self.path.write_text(json.dumps(index))
        (app / "verge.yaml").write_text("enable_silent_start: true\n")
        (app / "profiles/Merge.yaml").write_text("profile: {store-selected: true}\n")
        nodes = ["🇺🇸 US-A", "🇺🇸 [v6]US-B", "🇯🇵 JP-C"]
        (app / "profiles/local.yaml").write_text(json.dumps({
            "proxies": [{"name": n, "type": "http", "server": "127.0.0.1", "port": 8080}
                        for n in nodes],
            "proxy-groups": [{"name": "🧱 GFW", "type": "select", "proxies": nodes}],
            "rules": ["MATCH,🧱 GFW"],
        }, ensure_ascii=False))
        (root / "config.kdl").touch()
        (root / "run").mkdir(mode=0o700)
        runner = """
            set -eu
            export NIRI_BACKEND=headless GDK_BACKEND=wayland
            export WAYLAND_DISPLAY="$XDG_RUNTIME_DIR/vnc-wayland"
            "$1" -c config.kdl &
            shift
            for i in {1..80}; do
                test -S "$XDG_RUNTIME_DIR/wayland-1" && break
                sleep .1
            done
            ln -s wayland-1 "$WAYLAND_DISPLAY"
            "$@" &
            gui=$!
            for i in {1..100}; do
                kill -0 "$gui"
                test -s .local/share/io.github.clash-verge-rev.clash-verge-rev/clash-verge.yaml && exit 0
                sleep .1
            done
            exit 1
        """
        result = subprocess.run([
            "bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
            "--ro-bind", "/nix/store", "/nix/store", "--ro-bind", "/etc", "/etc",
            "--ro-bind", "/bin/sh", "/bin/sh", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--bind", str(root), "/home/test", "--chdir", "/home/test",
            "--setenv", "HOME", "/home/test", "--setenv", "XDG_RUNTIME_DIR", "/home/test/run",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PATH", path,
            os.path.realpath(shutil.which("bash")), "-c", runner, "test", biri, *command,
        ], capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        groups = yaml.safe_load((app / "clash-verge.yaml").read_text())["proxy-groups"]
        selectors = {g["name"]: g["proxies"] for g in groups}
        self.assertEqual(selectors["🧱 GFW"][0], "🛟 美国优先")
        self.assertEqual(selectors["🇺🇸 自动美国"], nodes[:2])

    @unittest.skipUnless(os.getenv("CORAL_PROXY") and shutil.which("verge-mihomo"),
                         "set CORAL_PROXY to the built coral-proxy executable")
    def test_coral_controls(self):
        # Exercise the packaged shell script with deterministic dialog choices.
        # Redirect only its socket, never contact the real GUI or enable TUN.
        temp = self.path.parent
        ipc = temp / "test.sock"
        script = Path(os.environ["CORAL_PROXY"]).read_text()
        live = "/run/coral-desktop/clash-verge-rev/verge-mihomo.sock"
        self.assertIn(live, script)
        script = script.replace(live, str(ipc))
        program = temp / "controls"
        program.write_text(script.replace("api() {", """
zenity() {
    case "$*" in
        *--error*) return 1 ;;
        *"Clash Verge"*) echo "$CONTROL" ;;
        *) echo "$CHOICE" ;;
    esac
}
api() {"""))
        config = {"external-controller-unix": str(ipc), "mode": "rule",
                  "proxy-groups": [{"name": "🧱 GFW", "type": "select",
                                    "proxies": ["DIRECT", "REJECT"]}]}
        (temp / "config.yaml").write_text(json.dumps(config, ensure_ascii=False))
        core = subprocess.Popen(["verge-mihomo", "-d", str(temp)], stdout=subprocess.DEVNULL)
        self.addCleanup(core.wait, timeout=5)
        self.addCleanup(core.terminate)
        for _ in range(50):
            if ipc.is_socket():
                break
            time.sleep(.1)
        self.assertTrue(ipc.is_socket())

        def run(control, choice, *args):
            return subprocess.check_output(
                ["bash", program, *args], text=True,
                env=dict(os.environ, XDG_RUNTIME_DIR=str(temp), CONTROL=control, CHOICE=choice))

        run("🧱 GFW", "REJECT")
        run("模式", "global")
        run("TUN", "关闭")
        status = run("", "", "--status")
        self.assertIn('"current": "REJECT"', status)
        self.assertIn('"mode": "global"', status)
        self.assertIn('"tun": false', status)

    @unittest.skipUnless(shutil.which("nu") and shutil.which("verge-mihomo"),
                         "requires Nushell and verge-mihomo")
    def test_nu_controls(self):
        temp = self.path.parent
        ipc = temp / "test.sock"
        nodes = ["🛟 美国优先", "🇺🇸 US-B2", "🇺🇸 [v6]US-B2", "🇯🇵 JP-G1 (0.6x)"]
        config = {
            "external-controller-unix": str(ipc), "mode": "rule",
            "proxies": [{"type": "direct", "name": n} for n in nodes],
            "proxy-groups": [{"name": "🧱 GFW", "type": "select", "proxies": nodes}],
        }
        (temp / "config.yaml").write_text(json.dumps(config, ensure_ascii=False))
        core = subprocess.Popen(["verge-mihomo", "-d", str(temp)], stdout=subprocess.DEVNULL)
        self.addCleanup(core.wait, timeout=5)
        self.addCleanup(core.terminate)
        for _ in range(50):
            if ipc.is_socket():
                break
            time.sleep(.1)
        self.assertTrue(ipc.is_socket())

        def run(command, ok=True):
            result = subprocess.run(
                ["nu", "-n", "-c", f"use home/base/tui/shell/modules.nu *; {command} | to json -r"],
                cwd=Path(__file__).resolve().parents[1],
                env=dict(os.environ, CLASH_VERGE_SOCKET=str(ipc), DBUS_SESSION_BUS_ADDRESS=f"unix:path={temp}/no-bus"),
                stdin=subprocess.DEVNULL, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, ok, result.stderr)
            if ok:
                return json.loads(result.stdout)

        rows = run("clash list us-b")
        self.assertEqual([(r["index"], r["key"]) for r in rows], [(2, "US-B2"), (3, "US-B2-v6")])
        self.assertCountEqual(run('"clash use US-" | commandline complete'), ["US-B2", "US-B2-v6"])
        self.assertCountEqual(run('"clash mode " | commandline complete'), ["rule", "global", "direct"])
        for switch in ["tun", "proxy"]:
            self.assertCountEqual(run(f'"clash {switch} " | commandline complete'), ["on", "off", "toggle"])
        self.assertIsNone(run("clash")["proxy"])
        self.assertFalse(run("clash tun"))
        run("clash tun invalid", ok=False)
        run("clash proxy", ok=False)
        self.assertEqual(run("clash use us-b2")["node"], nodes[1])
        self.assertEqual(run("clash use 3")["node"], nodes[2])
        for invalid in ["clash use US", "clash use zz", "clash use 0", "clash mode auto"]:
            run(invalid, ok=False)
        self.assertEqual(run("clash")["node"], nodes[2])
        self.assertEqual(run("clash use JP-G1")["node"], nodes[3])
        self.assertEqual(run("clash mode global"), "global")
        self.assertEqual(run("clash use US-B2-v6")["group"], "GLOBAL")
        self.assertEqual(run("clash")["node"], nodes[2])
        self.assertEqual(run("clash mode direct"), "direct")
        self.assertEqual(run("clash use 美国优先")["mode"], "direct")
        self.assertEqual(run("clash mode rule"), "rule")
        self.assertEqual(run("clash")["node"], nodes[0])

    def isolated_switch(self, tools, script, *args, tun=False):
        # No host bus, display, routes, home, or Verge service socket.
        root = self.path.parent
        (root / "run").mkdir(mode=0o700)
        shutil.copy(Path(__file__).resolve().parents[1] / "home/base/tui/shell/modules/verge.nu", root)
        bins = []
        for name in ["bwrap", "bash", "nu", "sleep", *tools]:
            if not shutil.which(name):
                self.skipTest(f"missing {name}")
            bins.append(str(Path(shutil.which(name)).resolve().parent))
        extra = ["--dev-bind", "/dev/net/tun", "/dev/net/tun"] if tun else []
        # These commands run only inside the new isolated namespaces.
        launch = ["unshare", "--user", "--map-root-user", "--net"] if tun else ["dbus-run-session", "--"]
        result = subprocess.run([
            "bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
            "--ro-bind", "/nix/store", "/nix/store", "--ro-bind", "/etc", "/etc",
            "--ro-bind", "/bin/sh", "/bin/sh", "--dev", "/dev", *extra, "--proc", "/proc",
            "--tmpfs", "/tmp", "--bind", str(root), "/home/test", "--chdir", "/home/test",
            "--setenv", "HOME", "/home/test", "--setenv", "XDG_RUNTIME_DIR", "/home/test/run",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PATH", ":".join(bins),
            *launch, "bash", "-ec", script, "test", *args,
        ], capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr[-1600:])
        self.assertEqual(result.stdout.splitlines(), ["true", "true", "false", "true", "false", "false"])

    @unittest.skipUnless(Path("/dev/net/tun").exists(), "requires /dev/net/tun")
    def test_nu_tun(self):
        (self.path.parent / "config.yaml").write_text(json.dumps({
            "external-controller-unix": "/home/test/test.sock",
            "tun": {"enable": False, "device": "testtun", "stack": "gvisor", "auto-route": False},
        }))
        self.isolated_switch(["unshare", "verge-mihomo", "ip", "curl"], """
            ip link set lo up
            export CLASH_VERGE_SOCKET="$HOME/test.sock"
            verge-mihomo -d "$HOME" >core.log 2>&1 &
            for i in {1..50}; do test -S test.sock && break; sleep .1; done
            for op in on on toggle toggle off off; do
                state=$(nu -n -c "use verge.nu *; clash tun $op")
                echo "$state"
                if ip link show testtun >/dev/null 2>&1; then
                    test "$state" = true
                else
                    test "$state" = false
                fi
            done
        """, tun=True)

    @unittest.skipUnless(os.getenv("CORAL_SYSTEM"), "set CORAL_SYSTEM to the built system")
    def test_nu_system_proxy(self):
        biri, command, _ = self.biri_commands()
        app = self.path.parent / ".local/share/io.github.clash-verge-rev.clash-verge-rev"
        app.mkdir(parents=True)
        (app / "verge.yaml").write_text("enable_silent_start: true\nlanguage: en\n")
        (self.path.parent / "config.kdl").touch()
        # Run the packaged application on the same disposable D-Bus as Nu, like Fisher.
        self.isolated_switch(["dbus-run-session", "dbus-daemon", "busctl", "dconf"], """
            export NIRI_BACKEND=headless GDK_BACKEND=wayland WAYLAND_DISPLAY=wayland-1 XDG_CURRENT_DESKTOP=niri
            "$1" -c config.kdl >niri.log 2>&1 &
            for i in {1..50}; do test -S run/wayland-1 && break; sleep .1; done
            "$2" >verge.log 2>&1 &
            for i in {1..50}; do
                nu -n -c 'use verge.nu *; clash proxy' >/dev/null 2>&1 && break
                sleep .1
            done
            for op in on on toggle toggle off off; do
                state=$(nu -n -c "use verge.nu *; clash proxy $op")
                echo "$state"
                mode=$(dconf read /system/proxy/mode)
                if test "$state" = true; then test "$mode" = "'manual'"; else test "$mode" = "'none'"; fi
            done
        """, biri, command[-1])

    def test_rotated_token(self):
        old = dict(SEED["items"][1], url="https://example.invalid/old", updated=50, name="mine")
        self.path.write_text(json.dumps({"items": [old]}))
        result = self.run_merge()
        self.assertEqual(result["items"][0], dict(SEED["items"][1], name="mine"))

    def test_address_moved_to_other_slot(self):
        old = dict(SEED["items"][1], url=URLS[1], name="keep")
        self.path.write_text(json.dumps({"current": old["uid"], "items": [old]}))
        result = self.run_merge()
        self.assertEqual(result["items"][0], old)
        self.assertEqual(result["current"], old["uid"])
        self.assertCountEqual([i["url"] for i in result["items"] if "url" in i], URLS)

    def test_invalid_or_symlink(self):
        original = "items: [https://example.invalid/secret"
        self.path.write_text(original)
        self.run_merge(ok=False)
        self.assertEqual(self.path.read_text(), original)
        dest = self.path.with_suffix(".other")
        self.path.rename(dest)
        os.symlink(dest, self.path)
        self.run_merge(ok=False)
        self.assertTrue(self.path.is_symlink())


if __name__ == "__main__":
    unittest.main()
