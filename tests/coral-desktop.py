"""Smoke-test a built Coral closure in a private home on loopback, without systemd."""
import asyncio
import json
import os
import re
import runpy
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch


def read(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError("VNC server closed the connection")
        data.extend(chunk)
    return bytes(data)


def connect(address, state):
    # RFB 3.8, VeNCrypt 0.2, X509Plain. Trust only the temporary server cert.
    sock = socket.create_connection(address, timeout=10)
    version = read(sock, 12)
    assert version == b"RFB 003.008\n", version
    sock.sendall(version)
    security = read(sock, read(sock, 1)[0])
    assert 19 in security and 1 not in security and 2 not in security, security
    sock.sendall(bytes([19]))
    assert read(sock, 2) == bytes([0, 2])
    sock.sendall(bytes([0, 2]))
    assert read(sock, 1) == bytes([0])
    count = read(sock, 1)[0]
    modes = struct.unpack(f">{count}I", read(sock, 4 * count))
    assert 262 in modes, modes
    sock.sendall(struct.pack(">I", 262))
    assert read(sock, 1) == bytes([1])
    tls = ssl.create_default_context(cafile=str(state / "cert.pem"))
    sock = tls.wrap_socket(sock, server_hostname="coral")
    password = (state / "password").read_bytes().strip()
    assert password and (state / "password").stat().st_mode & 0o077 == 0
    sock.sendall(struct.pack(">II", 5, len(password)) + b"Topaz" + password)
    assert read(sock, 4) == bytes(4)
    sock.sendall(bytes([1]))
    width, height = struct.unpack(">HH", read(sock, 4))
    assert (width, height) == (1920, 1080), (width, height)
    pixel_bytes = read(sock, 16)[0] // 8
    assert read(sock, int.from_bytes(read(sock, 4), "big")) == b"Coral Desktop"
    # Ask for a raw rectangle to verify that the compositor actually renders.
    sock.sendall(struct.pack(">BBHi", 2, 0, 1, 0))
    # The initial framebuffer can be blank before the first screen capture.
    for _ in range(12):
        sock.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
        kind, _, count = struct.unpack(">BBH", read(sock, 4))
        assert kind == 0 and count, (kind, count)
        colors = set()
        for _ in range(count):
            _, _, w, h, encoding = struct.unpack(">HHHHi", read(sock, 12))
            assert encoding == 0 and w and h
            pixels = read(sock, w * h * pixel_bytes)
            colors.update(pixels[::pixel_bytes])
        if len(colors) > 2:
            return sock
        time.sleep(0.2)
    raise AssertionError(f"blank framebuffer, channel values: {colors}")


@contextmanager
def running(script, env, directory):
    proc = subprocess.Popen([script], cwd=directory, env=env, start_new_session=True,
                            stdin=subprocess.DEVNULL, umask=0o077)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=8)


def wait_for(proc, check):
    for _ in range(150):
        if proc.poll() is not None:
            raise RuntimeError(f"{proc.args} exited with {proc.returncode}")
        if result := check():
            return result
        time.sleep(0.1)
    raise TimeoutError(str(proc.args))


def main(system, root, measure=None):
    def unit(name):
        text = (system / f"etc/systemd/system/coral-{name}.service").read_text()
        env = dict(re.findall(r'^Environment="([^=]+)=(.*)"$', text, re.M))
        env.update(HOME=str(root), XDG_RUNTIME_DIR=str(root), USER="Topaz",
                   SHELL="/bin/sh", LIBGL_ALWAYS_SOFTWARE="1")
        return Path(re.search(r"^ExecStart=(\S+)", text, re.M)[1]), env

    desktop, env = unit("desktop")
    vnc, server_env = unit("wayvnc")
    # Keep Noctalia's background plugin catalog fetch out of the temporary home.
    env.update(NOCTALIA_STATE_HOME=str(root / "noctalia-state"), GIO_USE_VFS="local",
               GIT_ALLOW_PROTOCOL="")
    shell = root / ".config/noctalia"
    shell.mkdir(parents=True)
    baseline = Path(__file__).resolve().parents[1] / "home/linux/gui/base/noctalia/config.toml"
    (shell / "config.toml").write_text(baseline.read_text().replace(
        "[weather]\nenabled = true", "[weather]\nenabled = false").replace("/home/Topaz/", f"{root}/"))
    # Measure the PTY after Foot receives the compositor's initial bounds.
    (root / ".config/foot").mkdir()
    sample = ""
    if measure is not None:
        (root / "sample").write_text("".join(
            f"{n} | sample terminal text 1234567890 | window resize tests and some numbers {n*139}.\n"
            for n in range(300)))
        sample = "cat sample; "
    (root / ".config/foot/foot.ini").write_text(
        "[main]\ndpi-aware=no\nresize-keep-grid=no\n"
        f"shell=/bin/sh -c 'sleep 0.5; stty size >> grid; {sample}stty raw -echo; cat > keys'\n"
        "[csd]\npreferred=none\n")
    state = root / "state"
    state.mkdir(mode=0o700)
    # Simulate LoadCredential with throwaway data. Never touch /run/secrets.
    subprocess.run(["openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-nodes", "-days", "1", "-subj", "/CN=coral",
                    "-addext", "subjectAltName=DNS:coral", "-keyout", "private_key",
                    "-out", "certificate"], cwd=state, check=True)
    (state / "cert.pem").symlink_to("certificate")
    (state / "password").write_text(os.urandom(16).hex())
    (state / "password").chmod(0o600)
    server_env.update(CREDENTIALS_DIRECTORY=str(state), PATH=f"{root}:" + server_env["PATH"],
                      WAYLAND_DISPLAY=str(root / "vnc-wayland"))
    # Never read the host's network configuration or listen on an external interface.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        address = probe.getsockname()
    ip = root / "ip"
    ip.write_text("#!/bin/sh\necho '1: tailscale0 inet 127.0.0.1/32 scope global'\n")
    ip.chmod(0o700)
    server = root / "test-wayvnc"
    text = vnc.read_text()
    assert 'ip -4 -o addr show dev tailscale0' in text and '"$ip4:5900"' in text
    server.write_text(text.replace('exec /nix/store/', '[[ "$ip4" == 127.0.0.1 ]] || exit 1\nexec /nix/store/')
                      .replace('"$ip4:5900"', f'"$ip4:{address[1]}"'))
    server.chmod(0o700)
    binary, config = re.search(r"-- (\S+/bin/niri) -c (\S+)", desktop.read_text()).groups()
    subprocess.run([binary, "validate", "-c", config], env=env, check=True)
    with ExitStack() as stack:
        compositor = stack.enter_context(running(desktop, env, root))
        env["NIRI_SOCKET"] = str(wait_for(compositor, lambda: next(root.glob("niri*.sock"), None)))

        def query(request):
            return json.loads(subprocess.check_output([binary, "msg", "-j", request], env=env))

        def windows():
            return query("windows")

        def screen():
            return query("outputs")["HEADLESS-1"]["logical"]

        def workspace():
            return next(w["name"] for w in query("workspaces") if w["is_focused"])

        wait_for(compositor, windows)
        wait_for(compositor, lambda: any(layer["namespace"] == "noctalia-bar-main"
                                         for layer in query("layers")))
        assert screen()["width"] == 1920 and screen()["height"] == 1080
        assert windows()[0]["layout"]["window_size"][0] > 1850
        assert workspace() == "1terminal"
        grid = root / "grid"
        wait_for(compositor, lambda: grid.exists() and grid.stat().st_size)
        rows, columns = map(int, grid.read_text().splitlines()[0].split())
        assert rows >= 50 and columns >= 175, (rows, columns)
        print(f"OK: Foot grid {columns} columns × {rows} rows")
        (root / "vnc-wayland").symlink_to(next(p for p in root.glob("wayland-*")
                                              if re.fullmatch(r"wayland-\d+", p.name) and p.is_socket()))
        viewer = stack.enter_context(running(server, server_env, root))

        def ready():
            try:
                return connect(address, state)
            except ConnectionRefusedError:
                return None

        if measure is not None:
            with wait_for(viewer, ready):
                pass
            measure(address, state, binary, env)
            return

        with wait_for(viewer, ready) as sock:
            def chord(*keysyms):
                for down, keys in [(1, keysyms), (0, reversed(keysyms))]:
                    for key in keys:
                        sock.sendall(struct.pack(">BBHI", 4, down, 0, key))

            alt, super_key = 0xffe9, 0xffeb
            keys = root / "keys"
            wait_for(compositor, keys.exists)
            shortcuts = b"1234567890hjklfrqtso"
            for key in shortcuts:
                chord(alt, key)
            expected = b"".join(b"\x1b" + bytes([key]) for key in shortcuts)
            wait_for(compositor, lambda: keys.stat().st_size >= len(expected))
            assert keys.read_bytes() == expected
            assert workspace() == "1terminal"
            print("OK: Alt+digits and tuios shortcuts reach Foot without switching Biri workspaces")
            chord(super_key, ord("2"))
            wait_for(compositor, lambda: workspace() == "2browser")
            chord(super_key, ord("1"))
            wait_for(compositor, lambda: workspace() == "1terminal")
            def panel():
                return any(layer["namespace"] == "noctalia-panel" for layer in query("layers"))

            chord(super_key, 0xff0d)  # Enter
            wait_for(compositor, panel)
            chord(0xff1b)  # Escape
            wait_for(compositor, lambda: not panel())
            # Advertise DesktopSize before changing the server's output mode.
            sock.sendall(struct.pack(">BBHii", 2, 0, 2, 0, -223))
            for width, height in [(2560, 1440), (1920, 1080)]:
                subprocess.run([binary, "msg", "output", "HEADLESS-1", "mode",
                                f"{width}x{height}"], env=env, check=True)
                wait_for(compositor, lambda: screen()["width"] == width)
            print("OK: Noctalia bar, maximized Foot, Super workspace keys, 1080p/1440p")
            first = windows()[0]["id"]
            # Unmaximize both windows, then scroll back to the first column.
            chord(super_key, ord("f"))
            wait_for(compositor, lambda: windows()[0]["layout"]["window_size"][0] < 1500)
            chord(super_key, ord(" "))
            wait_for(compositor, lambda: len(windows()) == 2)
            chord(super_key, ord("f"))
            wait_for(compositor, lambda: all(w["layout"]["window_size"][0] < 1500 for w in windows()))
            def focused():
                return next(w["id"] for w in windows() if w["is_focused"])

            assert focused() != first
            chord(super_key, 0xff51)  # Left
            wait_for(compositor, lambda: focused() == first)
            time.sleep(0.6)
            for buttons in (0, 1, 0):
                sock.sendall(struct.pack(">BBHH", 5, buttons, 1400, 500))
            wait_for(compositor, lambda: focused() != first)
            ids = {w["id"] for w in windows()}
        with connect(address, state):
            assert ids == {w["id"] for w in windows()}
        print("OK: TLS, authenticated 1920x1080 frames, Super+Space, mouse focus, reconnect")
        asyncio.run(test_launcher(address, state))


async def test_launcher(address, state):
    """Exercise the actual launcher against the test server, with a fake local viewer."""
    client = runpy.run_path(str(Path(__file__).resolve().parents[1] / "secrets/coral-desktop.py"))
    password = (state / "password").read_bytes()
    certificate = (state / "certificate").read_text()
    async with asyncio.timeout(12):
        reader, writer = await asyncio.open_connection(*address)
        await client["login"](reader, writer, certificate, password)
        probe = state / "viewer"
        probe.write_text(f"""#!{sys.executable}
import configparser, os, socket, sys
config = configparser.ConfigParser()
config.read(sys.argv[-1])
profile = config["remmina"]
assert profile["protocol"] == "VNC" and profile["keyboard_grab"] == "1"
assert profile["quality"] == "2" and profile["encodings"].split() == ["tight", "zrle", "raw"]
assert profile["scale"] == "1" and profile["viewmode"] == "4"
assert profile["server"].startswith("unix:///") and "password" not in profile
assert os.environ["GDK_BACKEND"] == "wayland" and "DBUS_SESSION_BUS_ADDRESS" not in os.environ
assert os.environ["XDG_RUNTIME_DIR"] == os.path.dirname(sys.argv[-1])
sock = socket.socket(socket.AF_UNIX)
sock.connect(profile["server"].removeprefix("unix://"))
read = sock.makefile('rb').read
sock.sendall(read(12))
assert read(2) == bytes([1,1])
sock.sendall(bytes([1,1]))
assert read(4) == bytes(4)
assert read(4) == bytes.fromhex('07800438')
open(__file__ + '.ok','x').close()
""")
        probe.chmod(0o700)
        await client["display"](probe, reader, writer)
        writer.close()
        assert (state / "viewer.ok").exists()
        wrong = subprocess.check_output(["openssl", "req", "-new", "-x509", "-key",
                                         str(state / "private_key"), "-subj", "/CN=other"], text=True)
        reader, writer = await asyncio.open_connection(*address)
        try:
            await client["login"](reader, writer, wrong, password)
        except ssl.SSLCertVerificationError:
            pass
        else:
            raise AssertionError("untrusted certificate accepted")
        finally:
            writer.close()
    print("OK: launcher, private viewer socket, untrusted certificate rejected")
    await test_profile(client, address, state)


async def test_profile(client, address, state):
    """Exercise the GUI relay with test credentials and no real sudo or desktop."""
    path = state / "profile" / "display.sock"
    profile = client["profile_text"](path, "/test/launcher --preconnect")
    assert "precommand=/test/launcher --preconnect\n" in profile and "password" not in profile
    original = asyncio.open_connection

    async def loopback(host, port, **kwargs):
        assert (host, port) == ("coral", 5900)
        return await original(*address)

    def sudo(args, *, stdout, env):
        assert args[:4] == ["/run/wrappers/bin/sudo", "-k", "-A", "--"]
        assert env["SUDO_ASKPASS"] == "/test/askpass" and stdout == subprocess.PIPE
        data = (state / "password").read_bytes() + (state / "certificate").read_bytes()
        return subprocess.CompletedProcess(args, 1 if cancel else 0, data)

    with patch("subprocess.run", sudo), patch("asyncio.open_connection", loopback):
        for cancel, wrong_peer in [(True, False), (False, True), (False, False)]:
            r, w = os.pipe()
            pidfd = os.pidfd_open(os.getpid())
            try:
                async with asyncio.timeout(8):
                    task = asyncio.create_task(client["serve_profile"](
                        os.getppid() if wrong_peer else os.getpid(), pidfd, w,
                        path, "cat", "/test/askpass"))
                    if not cancel:
                        while not path.is_socket() and not task.done():
                            await asyncio.sleep(.01)
                        if task.done():
                            await task
                        assert os.read(r, 1) == b"1"
                        reader, writer = await asyncio.open_unix_connection(str(path))
                        if not wrong_peer:
                            writer.write(await reader.readexactly(12))
                            assert await reader.readexactly(2) == bytes([1, 1])
                            writer.write(bytes([1, 1]))
                            assert await reader.readexactly(8) == bytes.fromhex("0000000007800438")
                        writer.close()
                    try:
                        await task
                    except ValueError as exc:
                        assert (cancel and "sudo" in str(exc)) or (wrong_peer and "viewer" in str(exc))
                    else:
                        assert not cancel and not wrong_peer
                    assert not path.exists()
            finally:
                if cancel:
                    os.close(w)
                os.close(r)
                os.close(pidfd)
    print("OK: Remmina profile, cancelled prompt, peer rejection, one-shot relay")


async def measure_switches(address, state, binary, env):
    """Count decrypted server bytes only, excluding initial login and first paint."""
    client = runpy.run_path(str(Path(__file__).resolve().parents[1] / "secrets/coral-desktop.py"))
    reader, writer = await asyncio.open_connection(*address)
    await client["login"](reader, writer, (state / "certificate").read_text(),
                          (state / "password").read_bytes())

    class Meter:
        total = 0

        async def read(self, size):
            data = await reader.read(size)
            self.total += len(data)
            return data

    meter = Meter()
    task = asyncio.create_task(client["display"](shutil.which("remmina"), meter, writer))
    try:
        await asyncio.sleep(3)
        assert meter.total > 0 and not task.done()
        totals = []
        for workspace in ["2browser", "1terminal"] * 2:
            before = meter.total
            subprocess.run([binary, "msg", "action", "focus-workspace", workspace],
                           env=env, check=True)
            await asyncio.sleep(1.15)
            assert not task.done() and meter.total > before
            totals.append(meter.total - before)
        print(f"Four switches: {totals}, total {sum(totals)} RFB bytes")
    finally:
        writer.close()
        await asyncio.wait_for(task, 6)


def measure_in_private_viewer(system, outer):
    # Use a second headless desktop so Remmina never grabs the user's keyboard.
    def start_viewer(*_):
        with tempfile.TemporaryDirectory() as inner, patch.dict(
            os.environ, XDG_RUNTIME_DIR=str(outer), WAYLAND_DISPLAY="vnc-wayland",
            LIBGL_ALWAYS_SOFTWARE="1",
        ):
            main(system, Path(inner), lambda *args: asyncio.run(measure_switches(*args)))
    main(system, outer, start_viewer)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="coral-desktop-") as tmp:
        run = measure_in_private_viewer if sys.argv[2:] == ["--measure"] else main
        run(Path(sys.argv[1]).resolve(), Path(tmp))
