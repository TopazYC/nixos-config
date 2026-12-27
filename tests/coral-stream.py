"""Opt-in live check from Fisher. Requires both provisioned hosts and a Biri executable."""
import argparse
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import select
import shutil
import subprocess as sp
import tempfile
import time


def until(check, message):
    for _ in range(100):
        result = check()
        if result:
            return result
        time.sleep(0.2)
    raise RuntimeError(message)


@contextmanager
def viewer(biri, mode, *, auto=False):
    # Never attach to the user's local compositor or existing Remmina D-Bus process.
    with tempfile.TemporaryDirectory(prefix="coral-viewer-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        env = dict(os.environ, HOME=tmp, XDG_RUNTIME_DIR=tmp, XDG_SEAT="seat-test",
                   XDG_CONFIG_HOME=tmp + "/config", XDG_DATA_HOME=tmp + "/data",
                   XDG_CACHE_HOME=tmp + "/cache", XDG_SESSION_TYPE="wayland",
                   SDL_AUDIODRIVER="dummy", SDL_VIDEODRIVER="wayland", GDK_BACKEND="wayland",
                   GSETTINGS_BACKEND="memory", GIO_USE_VFS="local",
                   DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/no-bus")
        for key in ("NIRI_SOCKET", "DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
            env.pop(key, None)
        kdl = root / "config.kdl"
        kdl.write_text('output "HEADLESS-1" { scale 1; }\nanimations { off; }\nxwayland-satellite { off; }\n')

        def start(*cmd, stdout=sp.DEVNULL, stderr=sp.DEVNULL, **extra):
            proc = stack.enter_context(sp.Popen(cmd, env={**env, **extra}, stdout=stdout, stderr=stderr))
            stack.callback(proc.terminate)
            return proc

        start(biri, "-c", kdl, NIRI_BACKEND="headless")
        sock = until(lambda: next(root.glob("niri.wayland-*.sock"), None), "Biri failed to start")
        env.update(NIRI_SOCKET=str(sock), WAYLAND_DISPLAY=sock.name.split(".")[1])

        def msg(*args):
            return sp.check_output([biri, "msg", "--json", *args], env=env, timeout=4)

        if auto:
            launcher = Path.home() / ".local/share/coral-stream/bin/coral-stream"
            msg("create-virtual-output", "--name", "EXT-2", "--width", "2240", "--height", "1400",
                "--refresh-rate", "120")
            msg("output", "EXT-2", "scale", "1.5")
            msg("action", "focus-monitor", "EXT-2")
            proc = start(launcher, "headless", "auto", stdout=sp.PIPE, stderr=None)
            if not select.select([proc.stdout], [], [], 5)[0]:
                raise RuntimeError("No auto parameter summary")
            summary = proc.stdout.readline().decode().strip()
            print(summary, flush=True)
            if "EXT-2" not in summary or "2240x1400@120" not in summary:
                raise RuntimeError("Wrong initial display")
            # Switch focus while pairing. Moonlight must still open on EXT-2.
            msg("action", "focus-monitor", "HEADLESS-1")
        else:
            profile = f"coral-{mode}.remmina"
            source = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "remmina" / profile
            shutil.copyfile(source, root / profile)
            start("remmina", "--no-tray-icon", "-c", root / profile)

        def window():
            windows = json.loads(msg("windows"))
            return next((w for w in windows if w["title"] == f"Coral-{mode} - Moonlight"), None)

        opened = until(window, f"{mode}: Moonlight did not open")
        try:
            if auto:
                def on_target():
                    current = window()
                    return current and any(ws["output"] == "EXT-2" and ws["id"] == current["workspace_id"]
                                           for ws in json.loads(msg("workspaces")))
                until(on_target, "Moonlight did not follow the original monitor")
            yield window
            if auto and not on_target():
                raise RuntimeError("Moonlight left the original monitor")
        finally:
            if window():
                sp.run([biri, "msg", "action", "close-window", "--id", str(opened["id"])],
                       env=env, check=True)
                until(lambda: not window(), f"{mode}: failed to close")
            if auto and proc.wait(timeout=15):
                raise RuntimeError("CLI did not shut down cleanly")


def active_ports():
    out = sp.check_output(["ssh", "-oBatchMode=yes", "-oConnectTimeout=5", "coral",
                           'ip=$(tailscale ip -4) && ss -Huln "src $ip"'], text=True, timeout=10)
    return {int(line.split()[3].rsplit(":", 1)[1]) for line in out.splitlines()}


def remote_mode():
    out = sp.check_output(["ssh", "-oBatchMode=yes", "-oConnectTimeout=5", "coral",
                           'export NIRI_SOCKET=$(echo /run/coral-desktop/niri.*.sock); '
                           'niri msg --json outputs'], timeout=10)
    display = json.loads(out)["HEADLESS-1"]
    mode = display["modes"][display["current_mode"]]
    return mode["width"], mode["height"], mode["refresh_rate"], display["logical"]["scale"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("biri", type=Path)
    parser.add_argument("--live", required=True, action="store_true", help="connect to Coral")
    parser.add_argument("--auto", action="store_true", help="test headless auto on two isolated outputs only")
    args = parser.parse_args()
    ports = {48098, 48099, 48100, 48198, 48199, 48200}
    if ports & active_ports():
        raise SystemExit("Close existing Moonlight streams before this test.")
    if args.auto:
        before = remote_mode()
        with viewer(args.biri, "headless", auto=True) as headless:
            if remote_mode() != (2240, 1400, 120000, 1.5):
                raise RuntimeError("Wrong remote resolution, refresh or scale")
            time.sleep(11)
            if not headless() or not {48098, 48099, 48100} <= active_ports():
                raise RuntimeError("Headless stream missing")
        until(lambda: not ports & active_ports() and remote_mode() == before, "Output not restored")
        print("OK: auto, changed focus during pairing, Moonlight placement, remote mode and restore")
        raise SystemExit(0)
    with viewer(args.biri, "headless") as headless:
        with viewer(args.biri, "main") as main:
            until(lambda: ports <= active_ports(), "UDP listeners missing")
            time.sleep(11)  # Cover an SSH keepalive interval.
            if not headless() or not main():
                raise RuntimeError("A stream ended early")
        until(lambda: ports & active_ports() == {48098, 48099, 48100}, "main teardown failed")
        if not headless():
            raise RuntimeError("Closing main interrupted headless")
    until(lambda: not ports & active_ports(), "UDP listeners still open")
    print("OK: both Remmina launchers, concurrent Tailscale UDP, independent teardown")
