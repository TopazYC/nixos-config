"""Run both shell implementations with a private PATH. No disks, keys or sudo."""
import inspect
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def fake_command():
    """Dispatch the fake executables symlinked to this file in the fixture."""
    cmd, *args = [Path(sys.argv[0]).name, *sys.argv[1:]]
    scenario = os.environ["SCENARIO"]
    work = Path(os.environ["CORAL_WORK"])
    mounted = Path("mounted")
    with open("calls", "a") as log:
        print(json.dumps([cmd, *args]), file=log)
    if scenario.startswith("deploy-"):
        if cmd == "nix":
            assert args == ["eval", "--json", ".#nixosConfigurations.Coral.config.coral.hasRepositorySecrets"]
            if scenario == "deploy-fetch-error":
                sys.exit(1)
            print(json.dumps(scenario == "deploy-enrolled"))
        elif cmd == "sudo":
            assert args[-2:] == ["decrypt", "/var/lib/sops/coral.yaml"]
            print("fixture-plaintext")
            if scenario == "deploy-bad-copy":
                sys.exit(1)
        return
    if cmd == "sudo":
        cmd, *args = args
    if cmd == "readlink":
        print({"NixOS-EFI": "/dev/mock1", "NixOS": "/dev/mock2",
               "system": os.environ["staticSystem"]}[Path(args[-1]).name])
    elif cmd == "lsblk" and "--json" in args:
        devices = []
        for index, label in enumerate(["NixOS-EFI", "NixOS"], 1):
            devices.append(dict(path=str(Path.cwd() / f"mock{index}"), type="part", pkname="mock",
                                partlabel=label, partuuid=f"uuid{index}", size=index * 2**30,
                                parttype="c12a7328-f81f-11d2-ba4b-00a0c93ec93b", mountpoints=[None]))
        if scenario == "duplicate":
            devices.append(devices[1])
        if scenario == "wrong-link":
            devices[1]["path"] = devices[0]["path"]
        if scenario == "missing-uuid":
            devices[0]["partuuid"] = None
        if scenario == "busy":
            devices[1]["mountpoints"] = [None, "/home"]
        if scenario == "different":
            devices[1]["pkname"] = "other"
        if scenario == "bad-esp":
            devices[0]["parttype"] = "deadbeef"
        if scenario == "changed" and (work / "installer.key").exists():
            devices[1]["partuuid"] = "different"
        print(json.dumps({"blockdevices": devices}))
    elif cmd == "lsblk":
        field = args[1]
        if field == "PATH,PARTLABEL":
            print("/dev/mock1 NixOS-EFI\n/dev/mock2 NixOS")
            if scenario == "duplicate":
                print("/dev/other NixOS")
        elif field == "TYPE":
            print("part")
        elif field == "MOUNTPOINTS":
            print("/home" if scenario == "busy" else "")
        elif field == "PKNAME":
            print("other" if scenario == "different" and args[-1] == "/disk/NixOS" else "mock")
        elif field == "PARTTYPE":
            print("deadbeef" if scenario == "bad-esp" else "c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
        elif field == "PATH,SIZE,PARTLABEL,PARTUUID":
            print("changed" if scenario == "changed" and (work / "installer.key").exists()
                  else "mock1 1G NixOS-EFI aa\nmock2 42G NixOS bb")
        else:
            sys.exit(3)
    elif cmd == "wipefs" and "--json" in args:
        if scenario == "probe-failed":
            sys.exit(1)
        print(json.dumps({"signatures": [{"type": "btrfs"}] if scenario == "signature" else []}))
    elif cmd == "wipefs" and scenario == "signature":
        print("btrfs")
    elif cmd == "mountpoint":
        sys.exit(0 if mounted.exists() else 32)
    elif cmd == "mktemp":
        print(work)
    elif cmd == "rsync":
        (work / "source/hosts/coral").mkdir(parents=True)
    elif cmd == "nixos-generate-config":
        print("mock hardware")
    elif cmd == "nix":
        assert (work / "source/hosts/coral/hardware-configuration.nix").read_text().strip() == "mock hardware"
        if scenario == "build-failed":
            sys.exit(4)
        (work / "system").symlink_to(os.environ["staticSystem"])
    elif cmd == "coral-provision":
        if args[0] == "unlock":
            if scenario == "bad-password":
                sys.exit(5)
            (work / "installer.key").touch()
        elif scenario == "bad-key":
            sys.exit(6)
    elif cmd == "disko-format-mount" and scenario != "no-mount":
        mounted.touch()
    elif cmd == "rm":
        if args[-1] == str(work / "installer.key"):
            (work / "installer.key").unlink()
    elif cmd == "installer":
        assert not (work / "installer.key").exists()
    elif cmd == "findmnt" and "--json" in args:
        print(json.dumps({"filesystems": [{"uuid": "uuid" if scenario != "no-uuid" else None,
                                           "source": "mock", "fs-options": "rw"}]}))
    elif cmd == "findmnt":
        print("uuid" if scenario != "no-uuid" else "")
    elif cmd == "mount":
        if scenario == "mount-failed":
            sys.exit(7)
        mounted.touch()
    elif cmd == "umount":
        if scenario == "umount-failed":
            sys.exit(8)
        mounted.unlink()
        if scenario == "rmdir-failed":
            (Path(args[-1]) / "keep").touch()
    elif cmd == "rmdir":
        assert not mounted.exists()
        if scenario == "rmdir-failed":
            sys.exit(11)
    elif cmd.endswith("/compsize") and scenario == "stats-failed":
        sys.exit(12)
    elif cmd == "test" and scenario == "missing" and args[-1].endswith("/@snapshots"):
        sys.exit(9)
    elif cmd == "just":
        if args[-1].endswith("/@tmp"):
            assert os.environ["TMPDIR"] == os.environ["XDG_RUNTIME_DIR"]
        else:
            assert os.environ.get("TMPDIR") == str(work)
        if scenario in ("write-failed", "store-failed"):
            sys.exit(10)


def run_in_terminal(command, base, env, answer):
    # Nu's input reads a terminal. Only answer the actual confirmation prompt.
    pid, fd = pty.fork()
    if not pid:
        signal.alarm(15)
        os.chdir(base)
        os.execve(command[0], command, env)
    output = b""
    try:
        while select.select([fd], [], [], 20)[0]:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            output += data
            if answer and b"Type Coral to proceed:" in output:
                os.write(fd, answer.encode() + b"\r")
                answer = None
    finally:
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), output.decode(errors="replace")


class Comparison(unittest.TestCase):
    def run_script(self, stem, language, scenario, *args, answer="Coral", success=False):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            work = base / "临时 目录"
            work.mkdir()
            fake = base / "driver"
            fake.write_text(f"#!{sys.executable} -S\nimport os, sys, json\nfrom pathlib import Path\n"
                            + inspect.getsource(fake_command) + "\nfake_command()\n")
            fake.chmod(0o700)
            commands = ("udevadm lsblk wipefs mountpoint nixos-generate-config nix coral-provision "
                        "disko-format-mount installer sudo findmnt compsize just").split()
            if language == "sh":
                commands.extend(["readlink", "mktemp", "rsync", "rm", "rmdir"])
                (base / "awk").symlink_to(shutil.which("awk"))
            for name in commands:
                (base / name).symlink_to(fake)
            switch = base / "bin/switch-to-configuration"
            switch.parent.mkdir()
            switch.touch(mode=0o700)
            source = base / "config/hosts/coral"
            source.mkdir(parents=True)
            (source / "hardware-configuration.nix").write_text("original")
            env = dict(PATH=directory, HOME=directory, SCENARIO=scenario, CORAL_WORK=str(work), TMPDIR=str(work),
                       esp="/disk/NixOS-EFI", root="/disk/NixOS", staticSystem=directory,
                       configSource=str(base / "config"), installer=str(base / "installer"),
                       XDG_RUNTIME_DIR=str(base / "runtime"))
            if language == "nu":
                for index, key in enumerate(["esp", "root"], 1):
                    target = base / f"mock{index}"
                    target.touch()
                    link = base / Path(env[key]).name
                    link.symlink_to(target)
                    env[key] = str(link)
            # Bypass only the host-specific EUID and firmware checks in a disposable copy.
            code = (ROOT / f"{stem}.{language}").read_text()
            code = code.replace("/sys/firmware/efi/efivars", directory)
            code = code.replace("EUID == 0", "1 == 1").replace("not (is-admin)", "false")
            script = base / f"main.{language}"
            script.write_text(code)
            runner = ([shutil.which("nu"), "--no-config-file"] if language == "nu"
                      else [shutil.which("bash"), "-euo", "pipefail"])
            status, output = run_in_terminal([*runner, script, *args], base, env, answer)
            self.assertGreaterEqual(status, 0, output)
            self.assertEqual(status == 0, success, (language, scenario, output))
            self.assertEqual((source / "hardware-configuration.nix").read_text(), "original")
            calls = base / "calls"
            records = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
            for call in records:
                if call[:2] == ["sudo", "mount"] and language == "nu":
                    mount = Path(call[-1])
                    self.assertEqual(mount.parent, work)
                    self.assertEqual(mount.exists(), scenario in ("rmdir-failed", "umount-failed"))
            return [[arg.replace(directory, "BASE") for arg in call] for call in records]

    def test_install(self):
        for scenario in ["static", "auto", "build-failed", "bad-password", "cancelled", "changed",
                         "duplicate", "busy", "signature", "bad-esp", "different", "no-mount", "bad-key"]:
            automatic = scenario in ("auto", "build-failed")
            args = ["--auto-hardware", "--provision", "/USB disk/coral"] if automatic else ["--static"]
            success = scenario in ("static", "auto")
            for lang in ["sh", "nu"]:
                with self.subTest(scenario=scenario, lang=lang):
                    calls = self.run_script("hosts/fisher/install-coral", lang, scenario, *args,
                                            success=success, answer="no" if scenario == "cancelled" else "Coral")
                    events = [c[0] for c in calls]
                    self.assertEqual("disko-format-mount" in events, success or scenario in ("no-mount", "bad-key"))
                    self.assertEqual("installer" in events, success)
                    if scenario in ("changed", "cancelled", "bad-password"):
                        self.assertIn("coral-provision", events)
                        self.assertEqual(events.count("udevadm"), 2 if scenario == "changed" else 1)
                    if scenario == "build-failed":
                        self.assertIn("nix", events)
                    if scenario in ("build-failed", "duplicate", "busy", "signature", "bad-esp", "different"):
                        self.assertNotIn("coral-provision", events)
                    if scenario == "no-mount":
                        self.assertEqual(events.count("coral-provision"), 1)
                    if success:
                        self.assertEqual("nix" in events, automatic)
                        self.assertEqual(events.count("udevadm"), 2)
                        self.assertLess(events.index("coral-provision"), events.index("disko-format-mount"))
                        self.assertIn(["coral-provision", "unlock", args[-1] if automatic else
                                       "/run/ventoy/provision/coral", "BASE/临时 目录"], calls)
                        self.assertIn(["coral-provision", "install", "BASE/临时 目录", "/mnt"], calls)
                        self.assertIn(["installer", "--system", "BASE", "--substituters", "",
                                       "--no-channel-copy", "--no-root-passwd"], calls)

    def test_nu_partition_records(self):
        for scenario in ("wrong-link", "missing-uuid", "probe-failed"):
            with self.subTest(scenario=scenario):
                calls = self.run_script("hosts/fisher/install-coral", "nu", scenario, "--static")
                events = [call[0] for call in calls]
                self.assertEqual(events.count("lsblk"), 1)
                self.assertNotIn("coral-provision", events)
                self.assertNotIn("disko-format-mount", events)

    def test_volume(self):
        for scenario in ["stats", "store", "all", "include-tmp", "bad-option", "no-uuid",
                         "mount-failed", "missing", "write-failed", "umount-failed", "rmdir-failed",
                         "store-failed", "stats-failed"]:
            mode = scenario.split("-")[0] if scenario.startswith(("stats", "store")) else "all"
            option = scenario if scenario in ("include-tmp", "bad-option") else "skip-tmp"
            success = scenario in ("stats", "store", "all", "include-tmp")
            for lang in ["sh", "nu"]:
                with self.subTest(scenario=scenario, lang=lang):
                    calls = self.run_script("shell/btrfs-volume", lang, scenario, mode, option, success=success)
                    commands = [c[1] if c[0] == "sudo" else c[0] for c in calls]
                    writes = ["@" + c[-1].split("/@")[-1] for c in calls if c[0] == "just"]
                    if scenario in ("no-uuid", "bad-option"):
                        self.assertNotIn("mount", commands)
                        continue
                    self.assertIn("ro,subvolid=5" if mode == "stats" else "rw,subvolid=5",
                                  calls[commands.index("mount")])
                    self.assertEqual("umount" in commands, scenario != "mount-failed")
                    if lang == "sh":
                        self.assertEqual("rmdir" in commands, scenario != "umount-failed")
                    if mode == "stats":
                        self.assertIn("BASE/compsize", commands)
                    expected = ["@home", "@persistent", "@root", "@nix/var", "@snapshots", "@nix/store"]
                    if scenario == "include-tmp":
                        expected.insert(4, "@tmp")
                    if mode == "stats" or scenario in ("missing", "mount-failed"):
                        expected = []
                    if mode == "store":
                        expected = ["@nix/store"]
                    if scenario == "write-failed":
                        expected = ["@home"]
                    self.assertEqual(writes, expected)
                    if writes:
                        self.assertLess(max(i for i, c in enumerate(commands) if c == "just"),
                                        commands.index("umount"))


class Recovery(unittest.TestCase):
    @unittest.skipUnless(shutil.which("just"), "requires just")
    def test_remote_deployment(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            shutil.copyfile(ROOT / "justfile", base / "justfile")
            (base / "nu").symlink_to(shutil.which("nu"))
            rebuild = base / "nixos-rebuild"
            rebuild.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > args\nexit "$STATUS"\n')
            rebuild.chmod(0o700)
            args = base / "args"
            for params, mode, status in [
                (["Coral"], "switch", 0),
                (["Coral", "boot"], "boot", 0),
                (["Coral", "switch"], "switch", 1),
                (["Coral", "bad"], None, 0),
                (["Coral; bad"], None, 0),
            ]:
                with self.subTest(params=params):
                    args.unlink(missing_ok=True)
                    env = dict(PATH=directory, HOME=directory, STATUS=str(status))
                    proc = subprocess.run([shutil.which("just"), "remote", *params], cwd=base,
                                          env=env, capture_output=True, text=True)
                    self.assertEqual(proc.returncode == 0, bool(mode) and status == 0, proc.stderr)
                    if mode:
                        self.assertEqual(args.read_text().splitlines(), [
                            mode, "--flake", ".#Coral", "--build-host", "coral",
                            "--target-host", "coral", "--ask-sudo-password",
                        ])
                    else:
                        self.assertFalse(args.exists())

    def test_deployment(self):
        for scenario, answer, expected in [
            ("fisher", None, "Fisher"),
            ("enrolled", None, "Coral"),
            ("fetch-error", "Coral", None),
            ("missing", "n", None),
            ("missing", "Coral", "CoralInstall"),
            ("bad-copy", "Coral", None),
            ("noninteractive", None, None),
        ]:
            with self.subTest(scenario=scenario, answer=answer), tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                fake = base / "driver"
                fake.write_text(f"#!{sys.executable} -S\nimport os, sys, json\nfrom pathlib import Path\n"
                                + inspect.getsource(fake_command) + "\nfake_command()\n")
                fake.chmod(0o700)
                for name in ("nix", "sudo", "nh"):
                    (base / name).symlink_to(fake)
                shutil.copyfile(ROOT / "utils.nu", base / "utils.nu")
                host = "Fisher" if scenario == "fisher" else "Coral"
                env = dict(PATH=directory, HOME=directory, CORAL_WORK=directory, SCENARIO="deploy-" + scenario)
                cmd = [shutil.which("nu"), "-n", "-c", f"use utils.nu *; nixos-switch {host} boot normal"]
                if scenario == "noninteractive":
                    proc = subprocess.run(cmd, cwd=base, env=env, input="Coral\n", capture_output=True, text=True)
                    status, output = proc.returncode, proc.stdout + proc.stderr
                else:
                    status, output = run_in_terminal(cmd, base, env, answer)
                self.assertEqual(status == 0, expected is not None, output)
                self.assertNotIn("fixture-plaintext", output)
                calls = [json.loads(line) for line in (base / "calls").read_text().splitlines()]
                self.assertEqual([c[0] for c in calls],
                                 (["nix"] if host == "Coral" else [])
                                 + (["sudo"] if expected == "CoralInstall" or scenario == "bad-copy" else [])
                                 + (["nh"] if expected else []), output)
                if expected:
                    self.assertEqual(calls[-1][1:6], ["os", "boot", ".", "--hostname", expected])
                if scenario in ("missing", "bad-copy", "noninteractive"):
                    self.assertIn("/var/lib/sops/coral.yaml", output)


class Examples(unittest.TestCase):
    """Parse the documentation without ever running its installation commands."""

    def test_coral_check_scripts(self):
        directory = ROOT / "installer/coral-test"
        subprocess.run([sys.executable, "-B", "sync.py"], cwd=directory, check=True)
        commands = (["bash", "check.sh"], ["nu", "-n", "check.nu"])
        menus = []
        for command in commands:
            menus.append(subprocess.check_output(command, cwd=directory, text=True))
            invalid = subprocess.run([*command, "unknown"], cwd=directory, capture_output=True)
            self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(*menus)
        self.assertIn("quick", menus[0])

    def test_shell_syntax(self):
        for name in ("2026-12-23-coral-fisher-walkthrough", "live-iso", "fisher-disko"):
            text = (ROOT / "docs" / f"{name}.org").read_text()
            blocks = re.finditer(r"^#\+caption: ([^\n]*)\n#\+begin_src (nu|bash|sh)\n(.*?)^#\+end_src",
                                 text, re.MULTILINE | re.DOTALL)
            count = 0
            for block in blocks:
                count += 1
                caption, lang, body = block.groups()
                with self.subTest(name=name, line=text.count("\n", 0, block.start()) + 1):
                    if "Bash" in caption:
                        subprocess.run(["bash", "-n"], input=body, text=True, check=True)
                    if lang == "nu":
                        # A later block may use a variable from an earlier interactive step.
                        context = "".join(f'let {v} = "fixture"\n' for v in ("usb", "sourceFile", "file")
                                          if f"${v}" in body and f"let {v} =" not in body)
                        result = subprocess.run(["nu", "-n", "--stdin", "-c", "$in | collect | nu-check --debug"],
                                                input=context + body, capture_output=True, text=True)
                        self.assertEqual(result.stdout.strip(), "true", result.stderr)
                    else:
                        self.assertEqual(caption, "Bash")
            self.assertGreater(count, 0)
            self.assertEqual(count, len(re.findall(r"^#\+begin_src (?:nu|bash|sh)$", text, re.M)))


if __name__ == "__main__":
    unittest.main()
