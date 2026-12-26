"""Exercise the autostart merger with dummy data, without running Clash."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

MERGER = Path(__file__).resolve().parents[1] / "modules/nixos/desktop/networking/clash-profiles.py"
URLS = ["https://example.invalid/a?key=x&y=z", "https://example.invalid/b"]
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
            self.assertEqual(self.run_merge(), SEED)
            before = self.path.stat()
            self.assertEqual(self.run_merge(), SEED)
            self.assertEqual(before.st_ino, self.path.stat().st_ino)

    def test_keep_gui_profiles_and_selection(self):
        items = [{"uid": "Local", "type": "local", "name": "工作"},
                 {"uid": "GUI", "type": "remote", "url": URLS[0], "updated": 123}]
        self.path.write_text(json.dumps({"current": "Local", "items": items}))
        result = self.run_merge()
        self.assertEqual(result["current"], "Local")
        self.assertEqual(result["items"][:2], items)
        self.assertEqual(result["items"][2:], [SEED["items"][0], SEED["items"][2]])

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
