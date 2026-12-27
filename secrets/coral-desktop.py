"""Authenticate the remote RFB session, then attach an unprivileged Remmina window."""
import asyncio
import ctypes
import fcntl
import os
import re
import resource
import select
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


VERSION = b"RFB 003.008\n"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def credentials(cat, askpass=None):
    # Never run the viewer as root. Only cat sees the root-only /run paths.
    prompt = ["-A"] if askpass else []
    result = subprocess.run([
        "/run/wrappers/bin/sudo", "-k", *prompt, "--", cat,
        "/run/secrets/coral-vnc/password", "/run/secrets/coral-vnc/certificate",
    ], stdout=subprocess.PIPE, env=dict(os.environ, SUDO_ASKPASS=askpass) if askpass else None)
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


async def attach(pid, listener, pidfd=None):
    # No TCP listener. Only the viewer that started this login may consume it.
    loop = asyncio.get_running_loop()
    client, _ = await loop.sock_accept(listener)
    with client:
        peer, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        require((peer, uid) == (pid, os.getuid()), "unexpected local viewer")
        if pidfd is not None:
            require(not select.select([pidfd], [], [], 0)[0], "original Remmina exited")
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


async def relay(remote, upstream, local, downstream, viewer=None):
    tasks = [asyncio.create_task(forward(local, upstream)),
             asyncio.create_task(forward(remote, downstream))]
    if viewer:
        tasks.append(asyncio.create_task(viewer.wait()))
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        downstream.close()
        await asyncio.gather(*tasks, return_exceptions=True)


def profile_text(path, precommand=None):
    # The default quality (9) omits Tight and ZRLE, negotiating Raw with wayvnc.
    return (f"[remmina]\nname=Coral\nprotocol=VNC\nserver=unix://{path}\n"
            "quality=2\nencodings=tight zrle raw\n"
            "keyboard_grab=1\nscale=1\nviewmode=4\n"
            + (f"precommand={precommand}\n" if precommand else ""))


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
        profile.write_text(profile_text(path))
        with socket.socket(socket.AF_UNIX) as listener:
            listener.setblocking(False)
            listener.bind(path)
            listener.listen(1)
            viewer = await asyncio.create_subprocess_exec(
                binary, "--no-tray-icon", "-c", str(profile), env=viewer_environment(tmp))
            try:
                async with asyncio.timeout(15):
                    local, downstream = await attach(viewer.pid, listener)
                listener.close()
                os.unlink(path)
                await relay(remote, upstream, local, downstream, viewer)
            finally:
                if viewer.returncode is None:
                    viewer.terminate()
                    await viewer.wait()


def protect():
    require(os.getuid() != 0, "run coral-desktop without sudo")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # PR_SET_DUMPABLE also restricts other same-UID processes reading /proc/PID/fd.
    require(ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) == 0, "cannot protect credential pipe")
    os.umask(0o077)


async def connect(cat, askpass=None):
    certificate, password = credentials(cat, askpass)
    async with asyncio.timeout(20):
        reader, writer = await asyncio.open_connection("coral", 5900, family=socket.AF_INET)
        try:
            await login(reader, writer, certificate, password)
        except BaseException:
            writer.close()
            raise
    return reader, writer


async def main(binary, cat):
    reader, writer = await connect(cat)
    try:
        await display(binary, reader, writer)
    finally:
        writer.close()


@contextmanager
def profile_lock(path):
    # Remmina stores a fixed socket path. Serialize setup, not active sessions.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "unsafe Coral socket directory")
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_socket():
            path.unlink()
        yield
    finally:
        os.close(directory)


async def serve_profile(pid, pidfd, ready, path, cat, askpass):
    writer = None
    try:
        with profile_lock(path):
            reader, writer = await connect(cat, askpass)
            with socket.socket(socket.AF_UNIX) as listener:
                listener.setblocking(False)
                listener.bind(str(path))
                try:
                    listener.listen(1)
                    os.write(ready, b"1")
                    os.close(ready)
                    async with asyncio.timeout(15):
                        local, downstream = await attach(pid, listener, pidfd)
                finally:
                    path.unlink(missing_ok=True)
        await relay(reader, writer, local, downstream)
    finally:
        if writer is not None:
            writer.close()


def preconnect(executable, path, cat, askpass):
    # Remmina waits for its precommand to exit. Keep that command alive until
    # the separate relay has authenticated and is listening for this viewer.
    pid = os.getppid()
    pidfd = os.pidfd_open(pid)
    require(os.path.samefile(f"/proc/{pid}/exe", executable) and os.getppid() == pid,
            "open the Coral profile from Remmina")
    read_fd, ready = os.pipe()
    if os.fork():
        os.close(ready)
        sys.exit(0 if os.read(read_fd, 1) == b"1" else 1)
    os.close(read_fd)
    os.setsid()
    asyncio.run(serve_profile(pid, pidfd, ready, Path(path), cat, askpass))


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--profile":
            print(profile_text(*sys.argv[2:]), end="")
        else:
            protect()
            if sys.argv[1] == "--preconnect":
                preconnect(*sys.argv[2:])
            else:
                asyncio.run(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, asyncio.IncompleteReadError) as exc:
        sys.exit(f"coral-desktop: {exc or type(exc).__name__}")
