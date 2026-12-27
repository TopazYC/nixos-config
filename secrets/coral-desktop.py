"""Authenticate the remote RFB session, then attach an unprivileged Remmina window."""
import asyncio
import ctypes
import os
import re
import resource
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


VERSION = b"RFB 003.008\n"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def credentials(cat):
    # Never run the viewer as root. Only cat sees the root-only /run paths.
    result = subprocess.run([
        "/run/wrappers/bin/sudo", "-k", "--", cat,
        "/run/secrets/coral-vnc/password", "/run/secrets/coral-vnc/certificate",
    ], stdout=subprocess.PIPE)
    require(result.returncode == 0, "sudo authorization or VNC credential read failed")
    password, certificate = result.stdout[:32], result.stdout[32:].strip()
    require(re.fullmatch(rb"[0-9a-f]{32}", password), "invalid VNC credential")
    return certificate.decode("ascii"), password


async def login(reader, writer, certificate, password):
    # RFB 3.8 -> VeNCrypt 0.2 -> X509Plain only. No fallback or trust dialog.
    read = reader.readexactly

    async def expect(data):
        require(await read(len(data)) == data, "unexpected VNC handshake")

    await expect(VERSION)
    writer.write(VERSION)
    require(19 in await read((await read(1))[0]), "VeNCrypt unavailable")
    writer.write(b"\x13")
    await expect(b"\x00\x02")
    writer.write(b"\x00\x02")
    await expect(b"\x00")
    count = (await read(1))[0]
    modes = struct.unpack(f">{count}I", await read(4 * count))
    require(262 in modes, "X509Plain unavailable")
    writer.write(struct.pack(">I", 262))
    await expect(b"\x01")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=certificate)
    await writer.start_tls(context, server_hostname="coral")
    require(writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
            == ssl.PEM_cert_to_DER_cert(certificate), "unexpected Coral certificate")
    writer.write(struct.pack(">II", 5, len(password)) + b"Topaz" + password)
    require(await read(4) == bytes(4), "Coral rejected VNC login")


async def attach(viewer, listener):
    # No TCP listener. Only the exact child PID may consume this session.
    loop = asyncio.get_running_loop()
    client, _ = await loop.sock_accept(listener)
    with client:
        peer, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        require((peer, uid) == (viewer.pid, os.getuid()), "unexpected local viewer")
        reader, writer = await asyncio.open_unix_connection(sock=client.dup())
    writer.write(VERSION)
    require(await reader.readexactly(12) == VERSION, "unexpected viewer version")
    writer.write(b"\x01\x01")
    require(await reader.readexactly(1) == b"\x01", "viewer handshake failed")
    writer.write(bytes(4))
    return reader, writer


async def forward(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


def viewer_environment(tmp):
    # Keep Remmina from handing the profile to an existing D-Bus instance.
    # Preserve the compositor socket before isolating its runtime directory.
    env = os.environ.copy()
    display = env.get("WAYLAND_DISPLAY") or "wayland-0"
    env.update(WAYLAND_DISPLAY=os.path.join(env.get("XDG_RUNTIME_DIR", ""), display),
               GDK_BACKEND="wayland", HOME=tmp, XDG_RUNTIME_DIR=tmp,
               XDG_CONFIG_HOME=tmp + "/config", XDG_CACHE_HOME=tmp + "/cache",
               XDG_DATA_HOME=tmp + "/data", XDG_STATE_HOME=tmp + "/state",
               GSETTINGS_BACKEND="memory", GIO_USE_VFS="local")
    for key in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_SOCKET"):
        env.pop(key, None)
    return env


async def display(binary, remote, upstream):
    with tempfile.TemporaryDirectory(prefix="coral-", dir="/tmp") as tmp:
        path = str(Path(tmp) / "display.sock")
        profile = Path(tmp) / "coral.remmina"
        # Remmina's default quality (9) omits Tight and ZRLE. With wayvnc
        # 0.10.2 this negotiated Raw, even on a slow link.
        profile.write_text(
            f"[remmina]\nname=Coral\nprotocol=VNC\nserver=unix://{path}\n"
            "quality=2\nencodings=tight zrle raw\n"
            "keyboard_grab=1\nscale=1\nviewmode=4\n")
        with socket.socket(socket.AF_UNIX) as listener:
            listener.setblocking(False)
            listener.bind(path)
            listener.listen(1)
            viewer = await asyncio.create_subprocess_exec(
                binary, "--no-tray-icon", "-c", str(profile), env=viewer_environment(tmp))
            try:
                async with asyncio.timeout(15):
                    local, downstream = await attach(viewer, listener)
                listener.close()
                os.unlink(path)
                tasks = [asyncio.create_task(coro) for coro in
                         (forward(local, upstream), forward(remote, downstream), viewer.wait())]
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in tasks:
                        task.cancel()
                    downstream.close()
                    await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                if viewer.returncode is None:
                    viewer.terminate()
                    await viewer.wait()


async def main(binary, cat):
    require(os.getuid() != 0, "run coral-desktop without sudo")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # PR_SET_DUMPABLE also restricts other same-UID processes reading /proc/PID/fd.
    require(ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) == 0, "cannot protect credential pipe")
    os.umask(0o077)
    certificate, password = credentials(cat)
    async with asyncio.timeout(20):
        reader, writer = await asyncio.open_connection("coral", 5900, family=socket.AF_INET)
        await login(reader, writer, certificate, password)
    del password
    try:
        await display(binary, reader, writer)
    finally:
        writer.close()


if __name__ == "__main__":
    try:
        asyncio.run(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, asyncio.IncompleteReadError) as exc:
        sys.exit(f"coral-desktop: {exc or type(exc).__name__}")
