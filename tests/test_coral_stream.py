"""Offline checks for coral-stream. No running desktop or network required."""
import contextlib
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


source = Path(__file__).resolve().parents[1] / "modules/nixos/desktop/networking/coral-stream.py"
stream = runpy.run_path(str(source))
parse = stream["parse_options"]


def client(*args):
    return parse("client", ["headless", *args])[1]


class Modes(unittest.TestCase):
    def test_defaults_and_presets(self):
        self.assertEqual(client(), stream["Video"]())
        for mode, mbps in [("1600x1000@30", 5), ("1920x1200@60", 12),
                           ("2240x1400@60", 20), ("2560x1600@60", 30)]:
            self.assertEqual(client(mode).bitrate, mbps)
        video = client("2560x1440@120", "--bitrate", "42", "--scale", "1.5")
        self.assertEqual((video.mode, video.bitrate, video.scale), ("2560x1440@120", 42, 1.5))
        self.assertEqual(parse("client", ["main"]), ("main", stream["Video"](), False))

    def test_active_mode_rotation_and_overrides(self):
        monitor = {"name": "DP-2", "current_mode": 1, "modes": [
            {}, {"width": 2560, "height": 1440, "refresh_rate": 119880}],
            "logical": {"transform": "Flipped90", "scale": 1.25}}
        ipc = Mock(return_value=monitor)
        with patch.dict(parse.__globals__, niri=ipc):
            video = client("auto")
            ipc.assert_called_once_with("focused-output")
            self.assertEqual((video.mode, video.scale, video.output), ("1440x2560@120", 1.25, "DP-2"))
            self.assertEqual(client("auto", "--scale", "1").scale, 1)
            ipc.return_value = None
            with self.assertRaises(RuntimeError):
                client("auto")

    def test_invalid_options(self):
        for role, args in [("host", ["headless", "auto"]), ("client", ["main", "auto"]),
                           ("client", ["headless", "--scale", "nan"]),
                           ("client", ["headless", "--bitrate", "0"]),
                           ("client", ["headless", "1920x1080@60;exit"]),
                           ("client", ["headless", "1921x1080@60"])]:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(role, args)

    def test_only_move_our_window(self):
        title = "Coral-headless - Moonlight"
        ipc = Mock(side_effect=[[{"pid": 10, "title": title, "id": 70, "workspace_id": 3},
                                 {"pid": 20, "title": title, "id": 80, "workspace_id": 4}],
                                [{"id": 4, "output": "eDP-1"}], None])
        with patch.dict(parse.__globals__, niri=ipc):
            self.assertTrue(stream["place_window"](20, "DP-2"))
        ipc.assert_called_with("action", "move-window-to-monitor", "--id", "80", "DP-2")

    def test_restore_on_failure(self):
        root = Mock()
        sock = Mock()
        root.glob.return_value = [sock]
        initial = {"width": 1920, "height": 1200, "refresh_rate": 59940}
        actual = {"width": 2560, "height": 1440, "refresh_rate": 120000}
        state = {"modes": [initial], "current_mode": 0, "logical": {"scale": 1.25}}

        def ipc(*args, ipc):
            self.assertIs(ipc, sock)
            if args == ("outputs",):
                return {"HEADLESS-1": state}
            self.assertEqual(args[:2], ("output", "HEADLESS-1"))
            if args[2] == "mode":
                state["modes"][0] = {"2560x1440@120": actual, "1920x1200@59.94": initial}[args[3]]
            else:
                state["logical"]["scale"] = float(args[3])

        with patch.dict(parse.__globals__, niri=ipc):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                with stream["temporary_output"](root, "wayland-1", client("2560x1440@120")):
                    self.assertEqual(state["modes"][0], actual)
                    self.assertEqual(state["logical"]["scale"], 1)
                    raise RuntimeError("failed")
        self.assertEqual(state["modes"][0], initial)
        self.assertEqual(state["logical"]["scale"], 1.25)


if __name__ == "__main__":
    unittest.main()
