"""Smoke-test a built Coral closure in a private home on loopback, without systemd."""
import asyncio
import json
import os
import re
import runpy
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


def main(system, root):
    def unit(name):
        text = (system / f"etc/systemd/system/coral-{name}.service").read_text()
        env = dict(re.findall(r'^Environment="([^=]+)=(.*)"$', text, re.M))
        env.update(HOME=str(root), XDG_RUNTIME_DIR=str(root), USER="Topaz",
                   SHELL="/bin/sh", LIBGL_ALWAYS_SOFTWARE="1")
        return Path(re.search(r"^ExecStart=(\S+)", text, re.M)[1]), env

    desktop, env = unit("desktop")
    vnc, server_env = unit("wayvnc")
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

        def windows():
            return json.loads(subprocess.check_output([binary, "msg", "-j", "windows"], env=env))

        wait_for(compositor, windows)
        (root / "vnc-wayland").symlink_to(next(p for p in root.glob("wayland-*")
                                              if re.fullmatch(r"wayland-\d+", p.name) and p.is_socket()))
        viewer = stack.enter_context(running(server, server_env, root))

        def ready():
            try:
                return connect(address, state)
            except ConnectionRefusedError:
                return None

        with wait_for(viewer, ready) as sock:
            first = windows()[0]["id"]
            for pressed in (1, 0):  # F12 opens another terminal.
                sock.sendall(struct.pack(">BBHI", 4, pressed, 0, 0xFFC9))
            wait_for(compositor, lambda: len(windows()) == 2)
            # Let the column animation finish, then click in the first terminal.
            time.sleep(0.6)
            def focused():
                return next(w["id"] for w in windows() if w["is_focused"])

            assert focused() != first
            for buttons in (0, 1, 0):
                sock.sendall(struct.pack(">BBHH", 5, buttons, 400, 500))
            wait_for(compositor, lambda: focused() == first)
            ids = {w["id"] for w in windows()}
        with connect(address, state):
            assert ids == {w["id"] for w in windows()}
        print("OK: TLS, authenticated 1920x1080 frames, F12, mouse focus, reconnect")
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
import socket, sys
sock = socket.socket(socket.AF_UNIX)
sock.connect(sys.argv[-1])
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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="coral-desktop-") as tmp:
        main(Path(sys.argv[1]).resolve(), Path(tmp))
