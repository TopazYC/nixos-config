"""Offline integration test with throwaway SSH identities. No root or disks."""

import contextlib
import io
import json
import os
from pathlib import Path
import pty
import select
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hosts/coral"))
import provision as p


def with_tty(action, *args, password=b"fixture-only"):
    # age reads /dev/tty while the actual key goes through pipes.
    pid, fd = pty.fork()
    if not pid:
        signal.alarm(30)
        try:
            action(*args)
        except SystemExit:
            os._exit(1)
        except BaseException:
            os._exit(2)
        os._exit(0)
    buf = b""
    try:
        while select.select([fd], [], [], 35)[0]:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if b"passphrase" in buf and buf.endswith(b": "):
                os.write(fd, password + b"\n")
                buf = b""
    finally:
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


class Provision(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o077))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / p.CIPHER
        self.bundle = self.base / "usb"
        self.work = self.base / "work"
        self.root = self.base / "mnt"
        self.work.mkdir()
        self.root.mkdir()
        self.enterContext(patch.object(p, "HOST", self.base / "fisher"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        p.keypair(p.HOST)
        with patch("getpass.getpass", return_value="fixture"):
            p.init(self.source)
        self.values = p.decrypt(self.source.read_bytes(), host=p.HOST)

    def test_vnc_enrollment(self):
        server = self.base / "server"
        key = p.keypair(server)
        p.enroll(self.source, self.base / "server.pub", p.fingerprint(key))
        real_run = p.run

        def fake_ssh(*args, **kwargs):
            if args[0] != "ssh":
                return real_run(*args, **kwargs)
            self.assertIn("-oStrictHostKeyChecking=yes", args)
            self.assertIn(key.encode(), kwargs["data"])
            return real_run("bash", "-s", data=kwargs["data"])

        with patch.object(p, "run", fake_ssh):
            p.vnc(self.source)
            with self.assertRaises(SystemExit):
                p.vnc(self.source)
        shared = (self.base / "coral-vnc.yaml").read_bytes()
        private = (self.base / "coral-vnc-server.yaml").read_bytes()
        values = p.read_sops(shared, host=server)
        self.assertEqual(values, p.read_sops(shared, host=p.HOST))
        self.assertRegex(values["password"], r"^[a-f0-9]{32}$")
        self.assertNotIn(values["password"].encode(), shared)
        with self.assertRaises(SystemExit):
            p.read_sops(private, host=p.HOST)
        secret = p.read_sops(private, host=server)["private_key"].encode()
        self.assertEqual(p.run("openssl", "pkey", "-pubout", data=secret),
                         p.run("openssl", "x509", "-pubkey", "-noout",
                               data=values["certificate"].encode()))

    def test_transfer_and_enroll(self):
        original = self.source.read_bytes()
        signing = self.base / p.SIGNING
        before = p.read_sops(signing.read_bytes(), host=p.HOST)
        self.assertNotIn(before["github_sign"], self.values.values())
        self.assertNotIn(before["github_sign_pub"], self.values.values())
        self.assertNotIn(b"PRIVATE KEY", signing.read_bytes())
        self.assertEqual(with_tty(p.prepare, self.source, self.bundle), 0)
        self.assertEqual(original, self.source.read_bytes())
        self.assertEqual({f.name for f in self.bundle.iterdir()}, {p.CIPHER, "installer.key.age"})
        with self.assertRaises(SystemExit):
            p.prepare(self.source, self.bundle)
        self.assertEqual(with_tty(p.unlock, self.bundle, self.work), 0)
        p.install(self.work, self.root)
        host = self.root / p.HOST_PATH
        pub = Path(f"{host}.pub")
        target = self.root / "var/lib/sops" / p.CIPHER
        for file in (host, target, self.work / p.IDENTITY):
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(SystemExit):
            p.install(self.work, self.root)
        with self.assertRaises(SystemExit):
            p.enroll(self.source, pub, "SHA256:wrong")
        trust = self.base / p.CORAL_HOST
        self.assertFalse(trust.exists())
        self.assertEqual(original, self.source.read_bytes())
        with self.assertRaises(SystemExit):
            p.read_sops(signing.read_bytes(), host=host)
        p.enroll(self.source, pub, p.fingerprint(p.public(pub.read_bytes())))
        for identity in (p.HOST, host):
            self.assertEqual(p.read_sops(signing.read_bytes(), host=identity), before)
        with self.assertRaises(SystemExit):
            p.read_sops(signing.read_bytes(), installer=self.work / p.IDENTITY)
        self.assertEqual(json.loads(trust.read_text()),
                         {"address": "coral", "hostKey": p.public(pub.read_bytes())})
        for identity in ({"host": host}, {"installer": self.work / p.IDENTITY}):
            with self.assertRaises(SystemExit):
                p.read_sops((self.base / p.FISHER_LOGIN).read_bytes(), **identity)
        self.assertNotEqual(self.source.read_bytes(), target.read_bytes())
        installer = self.work / p.IDENTITY
        for file in (self.source, target):
            cipher = file.read_bytes()
            for key in (p.HOST, host):
                self.assertEqual(p.decrypt(cipher, host=key), self.values)
            with self.assertRaises(SystemExit):
                p.decrypt(cipher, installer=installer)
        # Old media remain decryptable. A fresh bundle must use another identity.
        old = (self.bundle / p.CIPHER).read_bytes()
        self.assertEqual(p.decrypt(old, installer=installer), self.values)
        self.assertEqual(p.decrypt(old, host=p.HOST), self.values)
        other = self.base / "another"
        self.assertEqual(with_tty(p.prepare, self.source, other), 0)
        with self.assertRaises(SystemExit):
            p.decrypt((other / p.CIPHER).read_bytes(), installer=installer)

    def test_add_signing_to_enrolled_host(self):
        host = self.base / "server"
        key = p.keypair(host)
        signing = self.base / p.SIGNING
        signing.unlink()
        (self.base / p.CORAL_HOST).write_text(json.dumps({"hostKey": key}))
        with self.assertRaises(SystemExit):
            p.signing_key(self.source, p.fingerprint(key))
        original = p.encrypt(self.values, p.host_public(), key)
        self.source.write_bytes(original)
        with self.assertRaises(SystemExit):
            p.signing_key(self.source, "SHA256:wrong")
        self.assertFalse(signing.exists())
        p.signing_key(self.source, p.fingerprint(key))
        current = p.read_sops(signing.read_bytes(), host=host)
        self.assertEqual(current, p.read_sops(signing.read_bytes(), host=p.HOST))
        self.assertEqual(set(current), {"github_sign", "github_sign_pub"})
        p.check_pair(current, "github_sign")
        with self.assertRaises(FileExistsError):
            p.signing_key(self.source, p.fingerprint(key))
        self.assertEqual(original, self.source.read_bytes())
        new_host = self.base / "replacement"
        new_key = p.keypair(new_host)
        p.enroll(self.source, self.base / "replacement.pub", p.fingerprint(new_key))
        self.assertEqual(p.read_sops(signing.read_bytes(), host=new_host), current)
        with self.assertRaises(SystemExit):
            p.read_sops(signing.read_bytes(), host=host)

    def test_reject_reused_signing_key(self):
        key = p.keypair(self.base / "server")
        reused = {"github_sign": self.values["github_id"], "github_sign_pub": self.values["github_id_pub"]}
        (self.base / p.SIGNING).write_bytes(p.encrypt(reused, p.host_public()))
        original = self.source.read_bytes()
        with self.assertRaisesRegex(SystemExit, "independent"):
            p.enroll(self.source, self.base / "server.pub", p.fingerprint(key))
        self.assertEqual(original, self.source.read_bytes())

    def test_invalid_media(self):
        self.assertEqual(with_tty(p.prepare, self.source, self.bundle), 0)
        self.assertEqual(with_tty(p.unlock, self.bundle, self.work, password=b"wrong"), 1)
        self.assertFalse((self.work / p.IDENTITY).exists())
        (self.work / p.CIPHER).unlink()
        (self.bundle / p.CIPHER).write_bytes(self.source.read_bytes())
        self.assertEqual(with_tty(p.unlock, self.bundle, self.work), 1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_schema(self):
        for change in ({"host_root_password_hash": ""}, {"extra": "x"},
                       {"github_id_pub": p.host_public()}, {"ssh_id_pub": self.values["github_id_pub"]},
                       {"fisher_ssh_pub": self.values["ssh_id_pub"]},
                       {"fisher_ssh_pub": self.values["fisher_ssh_pub"] + self.values["github_id_pub"]}):
            with self.assertRaises(SystemExit):
                p.validate(self.values | change)

    def test_login_separation(self):
        login = self.base / p.FISHER_LOGIN
        original = login.read_bytes()
        public_key = p.fisher_key(login)
        self.assertEqual(original, login.read_bytes())
        self.assertEqual(self.values["fisher_ssh_pub"], public_key)
        self.assertEqual(len({public_key.strip(), self.values["ssh_id_pub"].strip(),
                              self.values["github_id_pub"].strip(), p.host_public()}), 4)
        fisher = p.read_sops(original, host=p.HOST)
        self.assertNotIn(fisher["ssh_id"], self.values.values())
        self.assertNotIn(b"PRIVATE KEY", original)
        login.unlink()
        with self.assertRaises(SystemExit):
            p.prepare(self.source, self.bundle)
        self.assertFalse(login.exists())
        self.assertFalse(self.bundle.exists())

    def test_enrollment_guards(self):
        pub = self.base / "host.pub"
        pub.write_text(self.values["ssh_id_pub"])
        original = self.source.read_bytes()
        with self.assertRaises(SystemExit):
            p.enroll(self.source, pub, p.fingerprint(p.public(pub.read_bytes())))
        key = p.keypair(self.base / "server")
        pub = self.base / "server.pub"
        for address in ("", "-oProxyCommand=x", "host\nHost *", "coral;other", "coral %h"):
            with self.assertRaises(SystemExit):
                p.enroll(self.source, pub, p.fingerprint(key), address)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse((self.base / p.CORAL_HOST).exists())
        p.enroll(self.source, pub, p.fingerprint(key), "192.0.2.1")
        trust = self.base / p.CORAL_HOST
        self.assertEqual(json.loads(trust.read_text()), {"address": "192.0.2.1", "hostKey": key})
        with self.assertRaises(SystemExit):
            p.enroll(self.source, pub, "SHA256:wrong")
        self.assertEqual(json.loads(trust.read_text())["address"], "192.0.2.1")

    def test_enroll_legacy(self):
        legacy = {k: self.values[k] for k in (*p.PASSWORDS, "github_id", "github_id_pub")}
        self.source.write_bytes(p.encrypt(legacy, p.host_public()))
        (self.base / p.FISHER_LOGIN).unlink()
        (self.base / p.SIGNING).unlink()
        host = self.base / "server"
        key = p.keypair(host)
        p.enroll(self.source, self.base / "server.pub", p.fingerprint(key), "coral.example.org")
        current = p.decrypt(self.source.read_bytes(), host=host)
        p.check_pair(p.read_sops((self.base / p.SIGNING).read_bytes(), host=host), "github_sign")
        self.assertTrue(all(current[k] == value for k, value in legacy.items()))
        self.assertEqual(current["fisher_ssh_pub"], p.fisher_key(self.base / p.FISHER_LOGIN))


if __name__ == "__main__":
    unittest.main()
