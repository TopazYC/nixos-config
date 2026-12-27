"""Coral's system-wide PKU gateway client. Never log HTTP bodies or passwords."""
from contextlib import contextmanager, nullcontext
import getpass
import html
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import signal
import string
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode

STATE = Path("/var/lib/coral-pku")
RUNTIME = Path("/run/coral-pku")
# NetworkManager 1.58 compares the load path with its compiled directory.
# The /run spelling refers to the same files but the keyfile plugin rejects it.
PROFILES = Path("/var/run/NetworkManager/system-connections")
SECURE = "b11cce20-6e5b-4e5b-ac2c-351af89c271f"
OPEN = "e6ca6954-56c8-46d0-96b5-8a1f60c36c87"
STOP = threading.Event()
WIRED_FAILURES = 3
WIRED_STABLE = 30
SWITCH_RETRY = 300


def save(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        f.write(content)
    os.replace(f.name, path)


def credential_key():
    result = subprocess.run(["systemd-analyze", "has-tpm2"], stdout=subprocess.PIPE)
    status = result.stdout.splitlines()[:1]
    if result.returncode == 0 and status == [b"yes"]:
        return "host+tpm2"
    if result.returncode > 0 and status in ([b"no"], [b"partial"]):
        return "host"
    sys.exit("Cannot determine TPM2 support. Credentials unchanged.")


def store_credentials(user, password):
    if (not isinstance(user, str) or not user.isascii() or not user.isdecimal()
            or not isinstance(password, str) or not password
            or any(c in password for c in "\r\n\0")):
        sys.exit("Invalid credentials.")
    key = credential_key()
    print(f"Encrypting PKU credentials with {key}.")
    data = json.dumps(dict(username=user, password=password)).encode()
    # Bind the credential to its systemd ID, not the filename credentials.cred.
    command = ["systemd-creds", "--name=account", "--no-ask-password"]
    encrypted = subprocess.run(
        [*command, "encrypt", f"--with-key={key}", "-", "-"],
        input=data, stdout=subprocess.PIPE, check=True,
    ).stdout
    verified = subprocess.run(
        [*command, "decrypt", "--newline=no", "-", "-"],
        input=encrypted, stdout=subprocess.PIPE, check=True,
    ).stdout
    if not encrypted or verified != data:
        sys.exit("Credential verification failed. Credentials unchanged.")
    STATE.mkdir(mode=0o700, exist_ok=True)
    save(STATE / "credentials.cred", encrypted.decode("ascii"))
    (STATE / "credentials.json").unlink(missing_ok=True)


def migrate():
    if (STATE / "credentials.cred").exists():
        sys.exit("Both credential files exist. Run sudo coral-pku-setup to replace them.")
    account = json.loads((STATE / "credentials.json").read_bytes())
    store_credentials(account["username"], account["password"])


def setup():
    if os.geteuid() or not sys.stdin.isatty():
        sys.exit("Run sudo coral-pku-setup in a terminal.")
    user = input("PKU student/staff ID: ").strip()
    store_credentials(user, getpass.getpass("PKU password: "))
    subprocess.run(["systemctl", "restart", "coral-pku.service"], check=True)


def nm(*args, timeout=10):
    proc = subprocess.run(["nmcli", *args], capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError("NetworkManager request failed")
    return proc.stdout.decode().strip()


def profile(uuid, user):
    secure = uuid == SECURE
    return f"""[connection]
type=wifi
id=coral-pku-{'secure' if secure else 'open'}
uuid={uuid}
autoconnect=false

[wifi]
mode=infrastructure
ssid={'PKU Secure' if secure else 'PKU'}

[ipv4]
method=auto
route-metric=50
dns-priority=40

[ipv6]
method=auto
route-metric=50
dns-priority=40
""" + (f"""
[wifi-security]
key-mgmt=wpa-eap

[802-1x]
eap=peap;
phase2-auth=mschapv2
ca-cert=/etc/ssl/certs/ca-certificates.crt
domain-match=secure.pku.edu.cn
identity={user}
password-flags=2
""" if secure else "")


@contextmanager
def wifi_secret(password):
    """Supply the system connection's secret without a logged-in secret agent."""
    import dbus

    name = "org.freedesktop.NetworkManager"
    try:
        bus = dbus.SystemBus()
        settings = dbus.Interface(bus.get_object(name, "/org/freedesktop/NetworkManager/Settings"),
                                  name + ".Settings")
        path = settings.GetConnectionByUuid(SECURE)
        connection = dbus.Interface(bus.get_object(name, path), name + ".Settings.Connection")
        profile_data = connection.GetSettings()
        auth = profile_data["802-1x"]
        # System-owned only for activation. Never save the modified profile.
        auth["password-flags"] = dbus.UInt32(0)
        auth["password"] = password
        try:
            connection.UpdateUnsaved(profile_data)
            yield
        finally:
            del auth["password"]
            auth["password-flags"] = dbus.UInt32(2)
            connection.UpdateUnsaved(profile_data)
    except (dbus.DBusException, KeyError):
        raise RuntimeError("NetworkManager secret handoff failed") from None


def connect_wifi(account):
    for uuid in (SECURE, OPEN):
        if STOP.is_set():
            return
        path = PROFILES / f"coral-{uuid}.nmconnection"
        save(path, profile(uuid, account["username"]))
        stage = "profile load"
        try:
            nm("connection", "load", str(path))
            stage = "secret handoff"
            with wifi_secret(account["password"]) if uuid == SECURE else nullcontext():
                stage = "activation"
                nm("-w", "16", "connection", "up", "uuid", uuid, timeout=20)
                stage = "secret cleanup"
            return
        except (RuntimeError, subprocess.TimeoutExpired):
            print("Wi-Fi", stage, "failed:", "PKU Secure" if uuid == SECURE else "PKU")


def links():
    rows = nm("-t", "-f", "TYPE,DEVICE,UUID", "connection", "show", "--active")
    wired = wifi = None
    for row in rows.splitlines():
        kind, device, uuid = row.split(":", 2)
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", device):
            continue
        if kind in ("802-3-ethernet", "ethernet") and not wired:
            wired = device
        elif uuid in (SECURE, OPEN):
            wifi = device
    return wired, wifi


SITE = "https://its.pku.edu.cn"
IPV4 = "https://its4.pku.edu.cn"


def link_dns(device):
    """Use only the physical link's IPv4 resolvers, even before gateway login."""
    source = local_ip(device)
    if not source:
        return None
    servers = []
    raw = nm("-g", "IP4.DNS", "device", "show", device, timeout=3)
    for value in raw.replace("|", " ").split():
        try:
            servers.append(str(ipaddress.IPv4Address(value)))
        except ValueError:
            continue
    if servers:
        return ["--dns-interface", device, "--dns-ipv4-addr", source,
                "--dns-servers", ",".join(servers)]
    return None


def request(device, url, *, data=None, jar=None, probe=False):
    dns = link_dns(device)
    if not dns:
        return None
    args = ["curl", "-q", "-4", "--silent", "--fail", "--noproxy", "*",
            "--interface", "if!" + device, *dns, "--max-time", "5", "--max-filesize", "262144"]
    if jar:
        args += ["--cookie", jar, "--cookie-jar", jar,
                 "--referer", SITE + "/", "-H", "X-Requested-With: XMLHttpRequest"]
    if data:
        args += ["--data-binary", "@-"]
    if probe:
        args += ["--head", "--output", "/dev/null", "-w", "%{http_code}"]
    try:
        proc = subprocess.run([*args, url], capture_output=True, timeout=7,
                              input=urlencode(data).encode() if data else None)
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode:
        return None
    return proc.stdout.decode(errors="replace").strip()


def online(device):
    # Test IPv4 on the selected interface. IPv6 can work before IPv4 gateway login.
    return any(request(device, url, probe=True) in ("200", "204")
               for url in ("https://www.baidu.com/", "https://www.qq.com/"))


def gateway(device, account, command="open"):
    body = request(device, IPV4 + "/cas/ITSClient",
                   data=dict(account, cmd=command, iprange="free"))
    try:
        reply = json.loads(body)
    except (ValueError, TypeError):
        return "failed"
    if not isinstance(reply, dict):
        return "failed"
    error = str(reply.get("error", ""))
    if not error and "succ" in reply:
        return "ok"
    if re.search(r"密码|用户名|账号错误|password|invalid user", error, re.I):
        return "credentials"
    if re.search(r"连接数(?:量)?(?:已)?(?:达到|超过|超出|超限|已满)|"
                 r"(?:达到|超过|超出)(?:了)?(?:最大|允许的)?连接数|"
                 r"too many connections|connection limit (?:reached|exceeded)", error, re.I):
        return "full"
    return "failed"


def local_ip(device):
    result = subprocess.run(["ip", "-j", "-4", "address", "show", "dev", device],
                            capture_output=True, timeout=3)
    if result.returncode:
        return None
    return next((a["local"] for link in json.loads(result.stdout)
                 for a in link["addr_info"] if a["scope"] == "global"), None)


def connection_rows(page):
    """Only trust individual disconnect controls in the official session table."""
    table = re.search(r"""<table\b[^>]*\bid\s*=\s*['"]?ipTable\b[^>]*>(.*?)</table>""",
                      page or "", re.I | re.S)
    if not table:
        return set()
    records = set()
    for row in re.findall(r"<tr\b.*?</tr>", table[1], re.I | re.S):
        match = re.search(r"""disconnectIP\(\s*['"]([0-9.]+)['"]\s*,""", html.unescape(row))
        if match:
            try:
                records.add(str(ipaddress.IPv4Address(match[1])))
            except (ValueError, TypeError):
                return set()
    return records


class Portal:
    def __init__(self, device, jar):
        self.device = device
        self.jar = jar
        self.rid = str(int(time.time() * 1000)) + "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(60)
        )

    def post(self, cmd, **fields):
        return request(self.device, SITE + "/cas/ITSweb", jar=self.jar,
                       data=dict(cmd=cmd, rid=self.rid, **fields))

    def select(self, account):
        if not request(self.device, SITE + "/", jar=self.jar):
            return set()
        if request(self.device, IPV4 + "/setrid.jsp?rid=" + self.rid + "&callback=cb",
                   jar=self.jar) is None:
            return set()
        if self.post("select", **account) != "":
            return set()
        return connection_rows(request(self.device, SITE + "/myConn.jsp", jar=self.jar))


def recover_slot(device, account):
    """Only called on explicit quota errors when Coral has no working link."""
    cooldown = STATE / "last-recovery"
    if cooldown.exists() and time.time() - cooldown.stat().st_mtime < 1800:
        return "full"
    ip = local_ip(device)
    if not ip:
        return "full"

    def safe_to_release():
        current = links()
        return (not STOP.is_set() and device in current
                and not any(online(d) for d in current if d)
                and not STOP.is_set() and links() == current and local_ip(device) == ip)

    with tempfile.TemporaryDirectory(dir=RUNTIME) as directory:
        portal = Portal(device, directory + "/cookies")
        sessions = portal.select(account)
        if len(sessions) != 4 or ip in sessions:
            print("Cannot verify four other gateway sessions, leaving them untouched")
            return "full"

        if not safe_to_release():
            return "full"
        result = gateway(device, account)
        if result != "full":
            return result

        # Try our previous address first, then at most one different session.
        # The portal exposes addresses, not the age or importance of devices.
        previous = STATE / "last-ip"
        old = None
        if previous.exists() and time.time() - previous.stat().st_mtime < 86400:
            old = previous.read_text().strip()
        for own in (True, False):
            if own and old not in sessions:
                continue
            if not safe_to_release():
                return "full"
            target = old if own else min(sessions - {old}, key=ipaddress.IPv4Address)
            save(cooldown, "attempted\n")
            print("Releasing previous Coral gateway session" if own else
                  "Quota confirmed, releasing one other gateway session")
            portal.post("disconnect", ip=target)
            # Give the gateway time to update its quota before escalating.
            if STOP.wait(2):
                return "full"
            result = gateway(device, account)
            if result != "full":
                return result
            sessions = portal.select(account)
            if len(sessions) != 4 or ip in sessions:
                return "full"

        if not safe_to_release():
            return "full"
        save(cooldown, "attempted\n")
        print("Individual releases insufficient, clearing gateway sessions and retrying Coral")
        reply = portal.post("disconnectall")
        if not reply or "succ" not in reply:
            print("Gateway did not confirm disconnect-all")
        return gateway(device, account)


class Manager:
    def __init__(self, account):
        self.account = account
        self.failed = 0
        self.last_wifi_attempt = -60
        self.retry_at = {}
        self.blocked = False
        self.active = None
        self.last_good = None
        self.wired_candidate = None
        self.wired_since = 0
        self.switch_after = 0
        # Addresses observed on Coral, for cleanup across a short handover.
        self.sessions = {}

    def checked(self, device, result):
        if result == "credentials":
            self.blocked = True
            print("Credentials rejected, run coral-pku-setup again")
        if result == "ok":
            ip = local_ip(device)
            if ip:
                self.sessions[device] = (ip, time.monotonic())
                save(STATE / "last-ip", ip)
            if online(device):
                return "online"
        print("No verified Internet access on", device, result)
        self.retry_at[device] = time.monotonic() + 60
        return result

    def ensure(self, device, *, already_offline=False):
        if not already_offline and online(device):
            return "online"
        if self.blocked or STOP.is_set() or time.monotonic() < self.retry_at.get(device, 0):
            return "wait"
        # NetworkManager can list the connection as active before DHCP finishes.
        if not link_dns(device):
            return "wait"
        print("Requesting PKU login on", device)
        return self.checked(device, gateway(device, self.account))

    def release_previous(self, device, current_ip):
        """Handle a pulled cable or a failed interface-bound logout."""
        for old, (ip, seen) in list(self.sessions.items()):
            if old == device:
                continue
            if ip == current_ip or time.monotonic() - seen > 120:
                del self.sessions[old]
                continue
            if not current_ip or STOP.is_set():
                return
            with tempfile.TemporaryDirectory(dir=RUNTIME) as directory:
                portal = Portal(device, directory + "/cookies")
                records = portal.select(self.account)
                if current_ip not in records:
                    continue
                if ip not in records:
                    del self.sessions[old]
                elif (not STOP.is_set() and device in links() and local_ip(device) == current_ip
                      and time.monotonic() - seen <= 120):
                    print("Releasing Coral's previous link after handover")
                    portal.post("disconnect", ip=ip)
                    del self.sessions[old]

    def use(self, device, wired, wifi):
        """Only retire another link after this one has passed its IPv4 probe."""
        self.retry_at.pop(device, None)
        current_ip = local_ip(device)
        if current_ip:
            self.sessions[device] = (current_ip, time.monotonic())
        self.last_good = device
        if device == wired:
            self.failed = 0
            self.wired_candidate = None
            self.switch_after = 0
            if wifi:
                if gateway(wifi, self.account, "disconnect") == "ok":
                    self.sessions.pop(wifi, None)
                nm("device", "disconnect", wifi)
        elif (wired in self.sessions and self.sessions[wired][0] != current_ip
              and local_ip(wired) == self.sessions[wired][0]):
            if gateway(wired, self.account, "disconnect") == "ok":
                self.sessions.pop(wired)
        self.release_previous(device, current_ip)
        return device

    def prefer_wired(self, wired, wifi):
        """Wi-Fi works. Wait for stable DHCP before attempting a handover."""
        ip = local_ip(wired)
        now = time.monotonic()
        if self.wired_candidate != (wired, ip):
            self.wired_candidate = (wired, ip)
            self.wired_since = now
        if ip and now - self.wired_since >= WIRED_STABLE:
            ready = online(wired)
            if not ready and not self.blocked and not STOP.is_set() and now >= self.switch_after:
                # Never clear sessions to improve a working connection.
                ready = self.checked(wired, gateway(wired, self.account)) == "online"
                if not ready:
                    self.switch_after = time.monotonic() + SWITCH_RETRY
            if ready and links() == (wired, wifi) and local_ip(wired) == ip:
                return self.use(wired, wired, wifi)
        return self.use(wifi, wired, wifi)

    def tick(self):
        wired, wifi = links()
        checked_wifi = bool(wired and wifi)
        if checked_wifi and online(wifi):
            return self.prefer_wired(wired, wifi)

        # No working standby. Do not let the five-minute handover backoff
        # prevent an emergency wired login when Wi-Fi disappears.
        self.wired_candidate = None
        if self.switch_after:
            self.switch_after = 0
            if wired:
                self.retry_at.pop(wired, None)
        result = self.ensure(wired) if wired else None
        if result == "online":
            return self.use(wired, wired, wifi)
        self.failed = self.failed + 1 if wired else 0
        if not wifi:
            if wired and result != "full" and self.failed < WIRED_FAILURES:
                return None
            if not self.blocked and time.monotonic() - self.last_wifi_attempt >= 60:
                self.last_wifi_attempt = time.monotonic()
                connect_wifi(self.account)
                _, wifi = links()
                if wifi:
                    self.last_wifi_attempt = -60

        standby = self.ensure(wifi, already_offline=checked_wifi) if wifi else None
        if standby == "online":
            return self.use(wifi, wired, wifi)
        # A quota error gets an immediate standby attempt before any eviction.
        # Prefer the wired gateway if both interfaces explicitly report full.
        target = None
        if result == "full":
            target = wired
        elif standby == "full":
            target = wifi
        if target and not self.blocked and not STOP.is_set():
            if self.checked(target, recover_slot(target, self.account)) == "online":
                return self.use(target, wired, wifi)
        return None

    def run(self):
        # Give NetworkManager time to finish wired DHCP at boot.
        for _ in range(8):
            if STOP.wait(2) or links()[0]:
                break
        while not STOP.is_set():
            try:
                current = self.tick()
                if current != self.active:
                    print("Internet access via", current or "neither link")
                    self.active = current
            except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
                print("Network check failed:", type(exc).__name__)
            STOP.wait(10)
        if self.last_good and self.last_good in links():
            gateway(self.last_good, self.account, "disconnect")


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        setup()
    elif sys.argv[1:] == ["migrate"]:
        migrate()
    elif sys.argv[1:] == ["run"]:
        signal.signal(signal.SIGTERM, lambda *_: STOP.set())
        credential = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "account"
        Manager(json.loads(credential.read_text())).run()
    else:
        sys.exit("Expected setup, migrate or run")
