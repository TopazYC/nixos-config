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


def validate(values):
    require(isinstance(values, dict) and set(values) == {*PASSWORDS, "github_id", "github_id_pub"}
            and all(isinstance(v, str) for v in values.values()), "Invalid Coral secret fields")
    for name in PASSWORDS:
        require(re.fullmatch(r"\$y\$[./0-9A-Za-z]+\$[./0-9A-Za-z]+\$[./0-9A-Za-z]{43}", values[name]),
                f"Expected a yescrypt hash for {name}")
    derived = run("ssh-keygen", "-y", "-P", "", "-f", "/dev/stdin", data=values["github_id"].encode())
    require(public(derived) == public(values["github_id_pub"].encode()), "GitHub key pair mismatch")
    return values


def encrypt(values, *recipients):
    # A new SOPS encryption generates a fresh data key and keeps no old recipients.
    return run("sops", "encrypt", "--filename-override", "coral.json", "--output-type", "yaml",
               "--age", ",".join(recipients), data=json.dumps(values).encode())


def decrypt(cipher, *, host=None, installer=None):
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
    return validate(json.loads(plain))


def create(path, data):
    with path.open("xb") as file:
        file.write(data)


def keypair(path):
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "Coral", "-f", path)
    return public(Path(f"{path}.pub").read_bytes())


def init(source):
    require(not source.exists(), "Refusing to replace existing Coral secrets")
    values = {}
    for name, account in PASSWORDS.items():
        password = getpass.getpass(f"New {account} password: ")
        require(password and password == getpass.getpass("Confirm: "), "Empty or mismatched password")
        values[name] = run("mkpasswd", "--method=yescrypt", "--stdin",
                           data=password.encode() + b"\n").decode().strip()
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        key = Path(tmp) / "github_id"
        values["github_id_pub"] = keypair(key) + "\n"
        values["github_id"] = key.read_text()
    create(source, encrypt(validate(values), host_public()))
    print("Coral GitHub public key:", values["github_id_pub"])


def prepare(source, bundle):
    require(not bundle.exists(), "Use a new bundle directory for each installation")
    values = decrypt(source.read_bytes(), host=HOST)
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


def enroll(source, pubkey, expected):
    coral = public(snapshot(pubkey))
    fisher = host_public()
    require(coral != fisher and fingerprint(coral) == expected, "Check the Coral fingerprint")
    values = decrypt(source.read_bytes(), host=HOST)
    cipher = encrypt(values, fisher, coral)
    require(decrypt(cipher, host=HOST) == values, "Fisher verification failed")
    with tempfile.NamedTemporaryFile(dir=source.parent, delete_on_close=False) as tmp:
        tmp.write(cipher)
        tmp.flush()
        os.replace(tmp.name, source)
    print("Use this rule before broader creation_rules in .sops.yaml:")
    print(r"  - path_regex: ^secrets/coral\.yaml$")
    print(f'    age: "{fisher},{coral}"')


def main():
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for function, paths in [(init, ["source"]), (prepare, ["source", "bundle"]),
                            (enroll, ["source", "pubkey"]), (unlock, ["bundle", "work"]),
                            (install, ["work", "root"])]:
        sub = commands.add_parser(function.__name__)
        sub.set_defaults(function=function)
        for path in paths:
            sub.add_argument(path, type=lambda s: Path(s).absolute())
        if function == enroll:
            sub.add_argument("expected", metavar="SHA256:FINGERPRINT")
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
