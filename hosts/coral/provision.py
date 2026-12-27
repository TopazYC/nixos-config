"""Create an offline Coral bundle on Fisher and transfer it to a fresh host."""

import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import tempfile
import warnings

HOST_PATH = Path("etc/ssh/ssh_host_ed25519_key")
HOST = Path("/") / HOST_PATH
PASSWORDS = {"host_user_password_hash": "Topaz", "host_root_password_hash": "root"}
CIPHER = "coral.yaml"
SIGNING = "coral-sign.yaml"
FISHER_LOGIN = "fisher-ssh.yaml"
CORAL_HOST = "coral-host.json"
IDENTITY = "installer.key"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def run(*args, data=None, env=None, interactive=False):
    # Ignore ambient SOPS identities, KMS settings and repository creation rules.
    # Suppress parser diagnostics which may quote part of the plaintext.
    result = subprocess.run(
        args, cwd="/", env={"PATH": os.environ["PATH"], "HOME": "/var/empty", **(env or {})},
        input=data, stdout=subprocess.PIPE, stderr=None if interactive else subprocess.PIPE,
    )
    require(result.returncode == 0, f"{Path(args[0]).name} failed ({result.returncode})")
    return result.stdout


def public(data):
    parts = data.decode("ascii").strip().split()
    require(len(parts) >= 2 and parts[0] == "ssh-ed25519"
            and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", parts[1]), "Expected an Ed25519 public key")
    key = " ".join(parts[:2])
    run("ssh-keygen", "-lf", "-", data=key.encode())
    return key


def host_public():
    return public(HOST.with_suffix(".pub").read_bytes())


def check_pair(values, name):
    derived = run("ssh-keygen", "-y", "-P", "", "-f", "/dev/stdin", data=values[name].encode())
    key = public(derived)
    require(key + "\n" == values[name + "_pub"], f"{name} key pair mismatch")
    return key


def validate(values):
    fields = {*PASSWORDS, "github_id", "github_id_pub", "ssh_id", "ssh_id_pub", "fisher_ssh_pub"}
    require(isinstance(values, dict) and set(values) == fields
            and all(isinstance(v, str) for v in values.values()), "Invalid Coral secret fields")
    for name in PASSWORDS:
        require(re.fullmatch(r"\$y\$[./0-9A-Za-z]+\$[./0-9A-Za-z]+\$[./0-9A-Za-z]{43}", values[name]),
                f"Expected a yescrypt hash for {name}")
    # This value becomes an AuthorizedKeysFile. Reject options, extra lines and comments.
    fisher = public(values["fisher_ssh_pub"].encode())
    require(values["fisher_ssh_pub"] == fisher + "\n", "Expected one Fisher login public key")
    require(len({fisher, check_pair(values, "github_id"), check_pair(values, "ssh_id")}) == 3,
            "Use independent keys for Fisher, Coral and GitHub")
    return values


def encrypt(values, *recipients):
    # A new SOPS encryption generates a fresh data key and keeps no old recipients.
    return run("sops", "encrypt", "--filename-override", "coral.json", "--output-type", "yaml",
               "--age", ",".join(recipients), data=json.dumps(values).encode())


def read_sops(cipher, *, host=None, installer=None):
    command = ["sops"]
    if installer:
        env = {"SOPS_AGE_KEY_FILE": str(installer)}
    else:
        env = {"SOPS_AGE_SSH_PRIVATE_KEY_FILE": str(host)}
        if host == HOST and not os.access(host, os.R_OK):
            # Only Fisher's local decryption needs elevated privileges.
            command = ["sudo", shutil.which("env"), "-i", "HOME=/var/empty",
                       f"SOPS_AGE_SSH_PRIVATE_KEY_FILE={host}", shutil.which("sops")]
    plain = run(*command, "decrypt", "--filename-override", CIPHER, "--output-type", "json",
                data=cipher, env=env)
    return json.loads(plain)


def decrypt(cipher, **identity):
    return validate(read_sops(cipher, **identity))


def create(path, data):
    with path.open("xb") as file:
        file.write(data)


def keypair(path, comment="Coral"):
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", path)
    return public(Path(f"{path}.pub").read_bytes())


def login_pair(name, comment):
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        key = Path(tmp) / name
        pub = keypair(key, comment)
        return {name: key.read_text(), name + "_pub": pub + "\n"}


def fisher_key(path, *, legacy=False):
    require(path.name == FISHER_LOGIN and not path.is_symlink(), f"Expected a local {FISHER_LOGIN}")
    if path.exists():
        values = read_sops(snapshot(path), host=HOST)
    else:
        require(legacy or not path.with_name(CIPHER).exists(), "Restore the original Fisher SSH identity first")
        values = login_pair("ssh_id", "Topaz@Fisher")
        create(path, encrypt(values, host_public()))
    require(isinstance(values, dict) and set(values) == {"ssh_id", "ssh_id_pub"}
            and all(isinstance(v, str) for v in values.values()), "Invalid Fisher SSH identity")
    key = check_pair(values, "ssh_id")
    require(key != host_public(), "Fisher login and host identities must differ")
    print("Fisher login fingerprint:", fingerprint(key))
    return key + "\n"


def with_login(values, source, *, legacy=False):
    return values | login_pair("ssh_id", "Topaz@Coral") | {
        "fisher_ssh_pub": fisher_key(source.with_name(FISHER_LOGIN), legacy=legacy)
    }


def signing_pair():
    values = login_pair("github_sign", "Coral Git signing")
    check_pair(values, "github_sign")
    return values


def enrolled_hosts(source, expected=None):
    registration = json.loads(snapshot(source.with_name(CORAL_HOST)))
    require(isinstance(registration, dict) and isinstance(registration.get("hostKey"), str),
            "Invalid Coral host registration")
    coral = public(registration["hostKey"].encode())
    fisher = host_public()
    require(coral != fisher and (expected is None or fingerprint(coral) == expected),
            "Check the Coral fingerprint")
    recipients = re.findall(r"^ +(?:- )?recipient: (.+)$", snapshot(source).decode(), re.M)
    require(sorted(recipients) == sorted([fisher, coral]), "Check the enrolled Coral recipients")
    return fisher, coral


def signing_key(source, expected):
    """Add a signing key to an enrolled Coral without opening the login secrets."""
    fisher, coral = enrolled_hosts(source, expected)
    signing = signing_pair()
    create(source.with_name(SIGNING), encrypt(signing, fisher, coral))
    print("Coral Git signing public key:", signing["github_sign_pub"])


def vnc_script(fisher, coral):
    # Both recipients have already passed public(). No plaintext crosses SSH.
    return (f"fisher='{fisher}'\ncoral='{coral}'\n" + r"""
set -euo pipefail
ulimit -c 0
cd /
export HOME=/var/empty
key=$(openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256)
cert=$(printf '%s\n' "$key" | openssl req -new -x509 -key /dev/stdin \
  -days 3650 -subj /CN=coral -addext subjectAltName=DNS:coral)
shared=$(
  { openssl rand -hex 16; printf '%s\n' "$cert"; } |
  jq -Rs 'capture("^(?<password>[0-9a-f]{32})\\n(?<certificate>.+)$"; "m")' |
  sops encrypt --input-type json --output-type yaml --age "$fisher,$coral" /dev/stdin
)
server=$(
  printf '%s\n' "$key" | jq -Rs '{private_key: .}' |
  sops encrypt --input-type json --output-type yaml --age "$coral" /dev/stdin
)
printf '%s\n\0%s\n' "$shared" "$server"
""").encode()


def vnc(source):
    """Create a fresh pair without reading or changing the running VNC service."""
    fisher, coral = enrolled_hosts(source)
    shared = source.with_name("coral-vnc.yaml")
    server = source.with_name("coral-vnc-server.yaml")
    require(not any(os.path.lexists(p) for p in (shared, server)),
            "VNC files already exist. Back up and move both before rotating.")
    with tempfile.TemporaryDirectory() as tmp:
        known = Path(tmp) / "known_hosts"
        create(known, f"coral,[coral]:35555 {coral}\n".encode())
        payload = run("ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                      "-oHostKeyAlias=coral", "-oControlPath=none", "-oGlobalKnownHostsFile=none",
                      f"-oUserKnownHostsFile={known}", "coral", "bash -s",
                      data=vnc_script(fisher, coral))
    parts = payload.split(b"\0")
    require(len(parts) == 2, "Invalid VNC enrollment response")
    for data, keys, hosts in zip(parts, [("password", "certificate"), ("private_key",)],
                                 [[fisher, coral], [coral]]):
        header, sep, meta = data.decode().partition("\nsops:\n")
        fields = header.splitlines()
        require(sep and len(fields) == len(keys) and
                all(line.startswith(key + ": ENC[") and line.endswith("]")
                    for line, key in zip(fields, keys)), "Expected encrypted VNC fields")
        recipients = re.findall(r"^ +(?:- )?recipient: (.+)$", meta, re.M)
        require(sorted(recipients) == sorted(hosts), "Unexpected VNC recipients")
    create(server, parts[1])
    create(shared, parts[0])
    print("Created coral-vnc.yaml (Fisher + Coral) and coral-vnc-server.yaml (Coral only).")


def init(source):
    require(not source.exists(), "Refusing to replace existing Coral secrets")
    require(not source.with_name(SIGNING).exists(), "Refusing to replace an existing Coral signing key")
    values = {}
    for name, account in PASSWORDS.items():
        password = getpass.getpass(f"New {account} password: ")
        require(password and password == getpass.getpass("Confirm: "), "Empty or mismatched password")
        values[name] = run("mkpasswd", "--method=yescrypt", "--stdin",
                           data=password.encode() + b"\n").decode().strip()
    values.update(login_pair("github_id", "Coral GitHub"))
    values = with_login(values, source)
    signing = signing_pair()
    # Keep signing material out of the seven-field USB bundle and recovery copy.
    create(source.with_name(SIGNING), encrypt(signing, host_public()))
    create(source, encrypt(validate(values), host_public()))
    print("Coral GitHub public key:", values["github_id_pub"])
    print("Coral Git signing public key:", signing["github_sign_pub"])
    print("Coral login public key:", values["ssh_id_pub"])


def prepare(source, bundle):
    require(not bundle.exists(), "Use a new bundle directory for each installation")
    values = decrypt(source.read_bytes(), host=HOST)
    require(values["fisher_ssh_pub"] == fisher_key(source.with_name(FISHER_LOGIN)),
            "Coral does not authorize the current Fisher login key")
    identity = run("age-keygen")
    recipient = run("age-keygen", "-y", data=identity).decode().strip()
    fisher = host_public()
    cipher = encrypt(values, fisher, recipient)
    # Authenticate the exact USB snapshot and the recovery recipient with age -p.
    header = f"# {hashlib.sha256(cipher).hexdigest()} {fisher}\n".encode()
    locked = run("age", "-p", data=header + identity, interactive=True)
    bundle.mkdir(parents=True)
    create(bundle / CIPHER, cipher)
    create(bundle / "installer.key.age", locked)


def snapshot(path):
    require(path.is_file() and not path.is_symlink(), f"Missing or unsafe file: {path}")
    with path.open("rb") as file:
        data = file.read(1024 * 1024)
    require(0 < len(data) < 1024 * 1024, f"Unexpected size: {path}")
    return data


def read_bundle(work):
    key = work / IDENTITY
    cipher = (work / CIPHER).read_bytes()
    header = key.read_bytes().splitlines()[0]
    prefix = f"# {hashlib.sha256(cipher).hexdigest()} ".encode()
    require(header.startswith(prefix), "Installer key and Coral ciphertext do not match")
    return decrypt(cipher, installer=key), public(header[len(prefix):])


def unlock(bundle, work):
    create(work / CIPHER, snapshot(bundle / CIPHER))
    identity = run("age", "-d", data=snapshot(bundle / "installer.key.age"), interactive=True)
    create(work / IDENTITY, identity)
    read_bundle(work)


def install(work, root):
    values, fisher = read_bundle(work)
    host = root / HOST_PATH
    target = root / "var/lib/sops" / CIPHER
    require(not target.exists() and not host.exists() and not Path(f"{host}.pub").exists(),
            "Refusing to replace existing host keys or secrets")
    # Fresh targets may not have /etc or /var yet. Do not create them as 0700.
    for directory in ("etc", "etc/ssh", "var", "var/lib"):
        path = root / directory
        if not path.exists():
            path.mkdir()
            path.chmod(0o755)
    coral = keypair(host)
    Path(f"{host}.pub").chmod(0o644)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    create(target, encrypt(values, fisher, coral))
    require(decrypt(target.read_bytes(), host=host) == values, "Coral verification failed")
    print("Coral SSH fingerprint:", fingerprint(coral))
    print("Return only this public key to Fisher:", coral)


def fingerprint(key):
    return run("ssh-keygen", "-lf", "-", data=key.encode()).decode().split()[1]


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.replace(tmp.name, path)


def enroll(source, pubkey, expected, address="coral"):
    require(re.fullmatch(r"[a-zA-Z0-9:][a-zA-Z0-9_.:-]{0,252}", address), "Invalid SSH address")
    trust = source.with_name(CORAL_HOST)
    require(not trust.is_symlink() and (not trust.exists() or trust.is_file()), "Unsafe SSH metadata path")
    coral = public(snapshot(pubkey))
    fisher = host_public()
    require(coral != fisher and fingerprint(coral) == expected, "Check the Coral fingerprint")
    values = read_sops(source.read_bytes(), host=HOST)
    legacy = isinstance(values, dict) and set(values) == {*PASSWORDS, "github_id", "github_id_pub"}
    if legacy:
        # Upgrade an already installed four-field Coral without changing passwords or GitHub.
        values = with_login(values, source, legacy=True)
    validate(values)
    if not legacy:
        require(values["fisher_ssh_pub"] == fisher_key(source.with_name(FISHER_LOGIN)),
                "Fisher login key mismatch")
    require(coral + "\n" not in (values["ssh_id_pub"], values["github_id_pub"], values["fisher_ssh_pub"]),
            "Expected the Coral host key, not a user key")
    path = source.with_name(SIGNING)
    # Older installations did not have a signing identity. Preserve it on re-enrollment.
    signing = read_sops(snapshot(path), host=HOST) if path.exists() or path.is_symlink() else signing_pair()
    require(isinstance(signing, dict) and set(signing) == {"github_sign", "github_sign_pub"}
            and all(isinstance(v, str) for v in signing.values()), "Invalid Coral signing fields")
    key = check_pair(signing, "github_sign")
    require(key not in (fisher, coral) and key + "\n" not in values.values(),
            "Use an independent Coral signing key")
    signing_cipher = encrypt(signing, fisher, coral)
    require(read_sops(signing_cipher, host=HOST) == signing, "Signing key verification failed")
    cipher = encrypt(values, fisher, coral)
    require(decrypt(cipher, host=HOST) == values, "Fisher verification failed")
    replace(path, signing_cipher)
    replace(source, cipher)
    replace(trust, (json.dumps({"address": address, "hostKey": coral}, indent=2) + "\n").encode())
    print("Coral Git signing public key:", signing["github_sign_pub"])
    print("Use this rule before broader creation_rules in .sops.yaml:")
    print(r"  - path_regex: ^secrets/coral(-sign|-vnc)?\.yaml$")
    print(f'    age: "{fisher},{coral}"')
    print(r"  - path_regex: ^secrets/coral-vnc-server\.yaml$")
    print(f'    age: "{coral}"')


def main():
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for function, paths in [(fisher_key, ["path"]), (init, ["source"]), (prepare, ["source", "bundle"]),
                            (signing_key, ["source"]), (enroll, ["source", "pubkey"]), (unlock, ["bundle", "work"]),
                            (install, ["work", "root"]), (vnc, ["source"])]:
        sub = commands.add_parser(function.__name__.replace("_", "-"))
        sub.set_defaults(function=function)
        for path in paths:
            sub.add_argument(path, type=lambda s: Path(s).absolute())
        if function in (enroll, signing_key):
            sub.add_argument("expected", metavar="SHA256:FINGERPRINT")
        if function == enroll:
            sub.add_argument("--address", default="coral", help="MagicDNS name, IP address or DNS name")
    args = vars(parser.parse_args())
    function = args.pop("function")
    if "source" in args:
        require(args["source"].name == CIPHER and not args["source"].is_symlink(),
                "Expected a local coral.yaml file")
    function(**args)


if __name__ == "__main__":
    try:
        main()
    except getpass.GetPassWarning:
        raise SystemExit("An interactive terminal is required") from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"Provisioning failed: {error}") from None
