"""Start one private Sunshine session per Remmina connection."""
import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import secrets
import select
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time

PORTS = {"headless": 48089, "main": 48189}
LOOPBACK = "127.0.0.1"
HEADLESS = "HEADLESS-1"


def niri(*args, ipc=None):
    env = dict(os.environ, NIRI_SOCKET=str(ipc)) if ipc else None
    try:
        result = sp.check_output(["niri", "msg", "--json", *args], text=True,
                                 timeout=3, env=env, stderr=sp.PIPE)
        return json.loads(result) if result.strip() else None
    except (OSError, sp.SubprocessError, ValueError) as error:
        raise RuntimeError(f"Niri 操作失败 ({args[0]})，请检查当前桌面和 NIRI_SOCKET。") from error


@dataclass(frozen=True)
class Video:
    width: int = 1920
    height: int = 1080
    fps: int = 60
    scale: float = 1
    bitrate: int = 12
    output: str | None = None

    @property
    def resolution(self):
        return f"{self.width}x{self.height}"

    @property
    def mode(self):
        return f"{self.resolution}@{self.fps}"


def focused_display():
    output = niri("focused-output")
    if not output or output["current_mode"] is None or not output["logical"]:
        raise RuntimeError("找不到 Fisher 当前焦点屏，请指定分辨率和帧率。")
    mode = output["modes"][output["current_mode"]]
    logical = output["logical"]
    width, height = mode["width"], mode["height"]
    if logical["transform"].endswith(("90", "270")):
        width, height = height, width
    # Niri reports millihertz. Moonlight takes whole frames per second.
    return width, height, round(mode["refresh_rate"] / 1000), logical["scale"], output["name"]


def parse_options(role, argv):
    parser = argparse.ArgumentParser(prog="coral-stream", allow_abbrev=False,
                                     description="连接 Coral 的无头桌面或主屏镜像")
    modes = parser.add_subparsers(dest="desktop", required=True)
    modes.add_parser("main", help="镜像已登录的主屏")
    sub = modes.add_parser("headless", allow_abbrev=False, help="连接独立 Biri 桌面")
    sub.add_argument("mode", nargs="?", metavar="WIDTHxHEIGHT@FPS" + ("|auto" if role == "client" else ""),
                     help="默认 1920x1080@60，auto 跟随启动时的焦点屏")
    sub.add_argument("--scale", type=float, help="远程桌面缩放，如 1.5")
    if role == "client":
        sub.add_argument("--bitrate", type=int, help="视频码率，单位 Mbps")
        sub.add_argument("--dry-run", action="store_true", help="只显示参数，不连接")
    args = parser.parse_args(argv)
    if args.desktop == "main":
        return "main", Video(), False
    output, scale = None, 1
    if args.mode == "auto" and role == "client":
        width, height, fps, scale, output = focused_display()
    else:
        match = re.fullmatch(r"([0-9]{3,4})x([0-9]{3,4})@([0-9]{1,3})", args.mode or Video().mode)
        if not match:
            sub.error("请使用 2240x1400@60 这样的格式。")
        width, height, fps = map(int, match.groups())
    if args.scale is not None:
        scale = args.scale
    if not all(320 <= n <= 8192 and n % 2 == 0 for n in (width, height)):
        sub.error("宽高须为 320 到 8192 之间的偶数。")
    if not 1 <= fps <= 360 or not 0.5 <= scale <= 4:
        sub.error("帧率范围为 1–360，缩放范围为 0.5–4。")
    # Mbps for the suggested modes; scale other rates with pixels per second.
    presets = {(1600, 1000, 30): 5, (1920, 1200, 60): 12,
               (2240, 1400, 60): 20, (2560, 1600, 60): 30}
    bitrate = getattr(args, "bitrate", None)
    if bitrate is None:
        estimate = round(12 * width * height * fps / (1920 * 1080 * 60))
        bitrate = presets.get((width, height, fps), min(150, max(5, estimate)))
    if not 1 <= bitrate <= 500:
        sub.error("码率范围为 1–500 Mbps。")
    return args.desktop, Video(width, height, fps, scale, bitrate, output), getattr(args, "dry_run", False)


@contextmanager
def temporary_output(root, display, video):
    # Only address the IPC socket belonging to the Wayland display we capture.
    sockets = [p for p in root.glob(f"niri.{display}.*.sock") if p.is_socket()]
    if len(sockets) != 1:
        raise RuntimeError("未找到唯一的 Biri 控制套接字。")
    ipc = sockets[0]

    def current():
        output = niri("outputs", ipc=ipc).get(HEADLESS)
        if not output or output["current_mode"] is None or not output["logical"]:
            raise RuntimeError("Biri 的 HEADLESS-1 不可用。")
        mode = output["modes"][output["current_mode"]]
        return (mode["width"], mode["height"], mode["refresh_rate"], output["logical"]["scale"])

    def apply(target):
        w, h, mhz, scale = target
        now = current()
        if now[:3] != target[:3]:
            niri("output", HEADLESS, "mode", f"{w}x{h}@{mhz / 1000:g}", ipc=ipc)
        if now[3] != scale:
            niri("output", HEADLESS, "scale", str(scale), ipc=ipc)
        for _ in range(20):
            actual = current()
            if actual[:3] == target[:3] and abs(actual[3] - scale) <= 0.005:
                return
            time.sleep(0.05)
        raise RuntimeError(f"Biri 未能切换到 {w}x{h}@{mhz / 1000:g}，缩放 {scale:g}。")

    previous = current()
    target = (video.width, video.height, video.fps * 1000, video.scale)
    try:
        if target != previous:
            apply(target)
        yield
    finally:
        if target != previous:
            apply(previous)


def place_window(pid, output):
    # Pairing may take a few seconds. Never move the newly focused unrelated app.
    windows = niri("windows")
    window = next((w for w in windows if w["pid"] == pid and
                   w["title"] == "Coral-headless - Moonlight"), None)
    if not window:
        return False
    current = next((ws["output"] for ws in niri("workspaces")
                    if ws["id"] == window["workspace_id"]), None)
    if current != output:
        niri("action", "move-window-to-monitor", "--id", str(window["id"]), output)
    return True


@contextmanager
def child(args, **kwargs):
    proc = sp.Popen(args, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()


def wait_until(proc, ready, message):
    deadline = time.monotonic() + 15
    while proc.poll() is None and time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.1)
    raise RuntimeError(message)


def listening(address, port):
    try:
        with socket.create_connection((address, port), timeout=0.3):
            return True
    except OSError:
        return False


def desktop(mode):
    if mode == "headless":
        root = Path("/run/coral-desktop")
        display = root / "vnc-wayland"
        error = "Coral 无头桌面尚未就绪，请检查 coral-desktop 服务。"
    else:
        root = Path("/run/user") / str(os.getuid())
        displays = [p for p in root.glob("wayland-*")
                    if re.fullmatch(r"wayland-\d+", p.name) and p.is_socket()
                    and any(s.is_socket() for s in root.glob(f"niri.{p.name}.*.sock"))]
        error = "未找到唯一的主 Niri 会话，请先在 Coral 本地登录。"
        if len(displays) != 1:
            raise RuntimeError(error)
        display = displays[0]
    display = display.resolve()
    if not display.is_socket() or display.parent != root:
        raise RuntimeError(error)
    gpu = Path(os.environ[f"CORAL_{mode.upper()}_GPU"]).resolve(strict=True)
    return root, display.name, gpu


def host(mode, port, work, video):
    root, display, gpu = desktop(mode)
    address = sp.check_output(["tailscale", "ip", "-4"], text=True, timeout=5).strip()
    if ipaddress.ip_address(address) not in ipaddress.ip_network("100.64.0.0/10"):
        raise RuntimeError("Coral 的 Tailscale IPv4 地址不可用。")
    for key in ("DISPLAY", "WAYLAND_SOCKET", "DBUS_SESSION_BUS_ADDRESS"):
        os.environ.pop(key, None)
    os.environ.update(HOME=str(work), XDG_CONFIG_HOME=str(work / "config"),
                      XDG_DATA_HOME=str(work / "data"), XDG_CACHE_HOME=str(work / "cache"),
                      XDG_RUNTIME_DIR=str(root), XDG_SESSION_TYPE="wayland", WAYLAND_DISPLAY=display)
    with temporary_output(root, display, video) if mode == "headless" else nullcontext():
        serve(mode, port, work, address, gpu)


def serve(mode, port, work, address, gpu):
    apps = work / "apps.json"
    apps.write_text(json.dumps({"env": {}, "apps": [{"name": "Desktop"}]}))
    conf = work / "sunshine.conf"
    conf.write_text(f"""sunshine_name = Coral-{mode}
file_apps = {apps}
port = {port}
origin_web_ui_allowed = pc
upnp = disabled
system_tray = disabled
capture = wlr
encoder = vaapi
adapter_name = {gpu}
hevc_mode = 1
av1_mode = 1
controller = disabled
stream_audio = disabled
lan_encryption_mode = 2
wan_encryption_mode = 2
""")
    quiet = dict(stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    # Disable first-run web registration. No stored administrator or permanent PIN.
    sp.run(["sunshine", "--creds", "session", secrets.token_hex(32)],
           **quiet, check=True, timeout=8)
    for pairing in (True, False):
        bind = LOOPBACK if pairing else address
        args = ["sunshine", str(conf), f"bind_address={bind}"]
        if pairing:
            args.append("-0")
        with child(args, stdin=sp.PIPE, **quiet) as server:
            wait_until(server, lambda: listening(bind, port) and listening(bind, port - 5),
                       "Sunshine 启动失败，请检查显卡驱动和端口占用。")
            if pairing:
                pin = sys.stdin.readline().strip()
                if not re.fullmatch("[0-9]{4}", pin):
                    return
                server.stdin.write((pin + "\n").encode())
                server.stdin.flush()
                print("PAIR", flush=True)
                if not select.select([sys.stdin], [], [], 30)[0] or sys.stdin.readline() != "STREAM\n":
                    return
            else:
                print(address, flush=True)
                # End the session on SSH EOF or a lost client, even on a network partition.
                while server.poll() is None:
                    if not select.select([sys.stdin], [], [], 35)[0] or sys.stdin.readline() != "PING\n":
                        return
                raise RuntimeError("Sunshine 已退出。")


def reply(ssh):
    if select.select([ssh.stdout], [], [], 25)[0]:
        line = ssh.stdout.readline().strip()
        if line:
            return line
    raise RuntimeError("无法启动串流，请检查 Coral 的 SSH 连接和启动器。")


def client(mode, port, work, video):
    # Use a separate Moonlight identity for every launch; never modify the user's settings.
    settings = work / "Moonlight Game Streaming Project" / "Moonlight.conf"
    settings.parent.mkdir()
    settings.write_text("[General]\nmdns=false\nconfwarnings=false\n")
    env = dict(os.environ, XDG_CONFIG_HOME=str(work), XDG_CACHE_HOME=str(work / "cache"),
               XDG_DATA_HOME=str(work / "data"))
    args = ["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=7", "-oExitOnForwardFailure=yes",
            "-oServerAliveInterval=10", "-oServerAliveCountMax=2"]
    for p in (port, port - 5):
        args.extend(["-L", f"{LOOPBACK}:{p}:{LOOPBACK}:{p}"])
    args.extend(["coral", "exec ~/.local/share/coral-stream/bin/coral-stream", mode])
    if mode == "headless" and (video.mode != Video().mode or video.scale != 1):
        # Only normalized numbers go into the SSH command, never the monitor name.
        args.extend([video.mode, "--scale", str(video.scale)])
    print("正在连接 Coral，请稍候…", flush=True)
    with child(args, stdin=sp.PIPE, stdout=sp.PIPE, text=True) as ssh:
        pin = f"{secrets.randbelow(10000):04}"
        ssh.stdin.write(pin + "\n")
        ssh.stdin.flush()
        if reply(ssh) != "PAIR":
            raise RuntimeError("Coral 未进入配对状态。")
        # Keep the PIN exchange on loopback via the host-key-pinned SSH alias.
        with child(["moonlight", "pair", f"{LOOPBACK}:{port}", "--pin", pin],
                   env=dict(env, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL) as pair:
            def paired():
                # Qt creates the key with an empty value before the handshake finishes.
                return any(b"\\srvcert=" in line and b"BEGIN CERTIFICATE" in line
                           for line in settings.read_bytes().splitlines())

            wait_until(pair, paired, "Moonlight 配对失败，请重试。")
        ssh.stdin.write("STREAM\n")
        ssh.stdin.flush()
        address = str(ipaddress.IPv4Address(reply(ssh)))
        # Moonlight recorded the SSH loopback address during pairing. Keep
        # its certificate and UUID but point this one-use profile at the peer.
        settings.write_bytes(settings.read_bytes().replace(
            b"address=127.0.0.1", b"address=" + address.encode()))
        if not listening(address, port):
            raise RuntimeError("Fisher 无法直连 Coral，请检查 Tailscale。")
        print("配对成功。按 Ctrl+Alt+Shift+Q 退出 Moonlight。", flush=True)
        with child(["moonlight", "stream", f"{address}:{port}", "Desktop",
                    "--resolution", video.resolution, "--fps", str(video.fps),
                    "--bitrate", str(video.bitrate * 1000), "--video-codec", "H.264",
                    "--display-mode", "fullscreen", "--absolute-mouse", "--no-vsync",
                    "--capture-system-keys", "fullscreen", "--quit-after"],
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL, env=env) as stream:
            next_ping = time.monotonic() + 10
            target = video.output
            while stream.poll() is None:
                if target and place_window(stream.pid, target):
                    target = None
                if time.monotonic() >= next_ping:
                    ssh.stdin.write("PING\n")
                    ssh.stdin.flush()
                    next_ping = time.monotonic() + 10
                if ssh.poll() is not None:
                    raise RuntimeError("Coral 的控制连接已断开。")
                time.sleep(0.3)
            if stream.returncode:
                raise RuntimeError("Moonlight 未正常退出。")
        ssh.stdin.close()
        if ssh.wait(10):
            raise RuntimeError("Coral 端退出异常，请检查桌面是否恢复。")


def main(role, argv):
    mode, video, preview = parse_options(role, argv)
    if role == "client" and mode == "headless":
        label = f"焦点屏 {video.output} · " if video.output else ""
        print(f"{label}{video.mode} · {video.bitrate} Mbps · 缩放 {video.scale:g}", flush=True)
        if preview:
            return
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: sys.exit(0))
    runtime = Path("/run/user") / str(os.getuid())
    if role == "host" and mode == "headless":
        runtime = Path("/run/coral-desktop")
    with tempfile.TemporaryDirectory(prefix="coral-stream-") as directory:
        with (runtime / f"coral-{mode}.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("这个桌面已经在串流。") from None
            (client if role == "client" else host)(mode, PORTS[mode], Path(directory), video)


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2:])
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
    except sp.SubprocessError:
        sys.exit("无法启动串流组件或连接超时。")
