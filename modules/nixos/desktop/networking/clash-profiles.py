"""Seed subscriptions and the Clash Verge global script before GUI startup."""
import hashlib
import os
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

import yaml


# Clash Verge runs this on every profile reload, including subscription updates.
# Only use concrete nodes already eligible for WallessPKU's GFW selector.
AUTO_GROUPS = r"""function main(config, profileName) {
  const groups = config["proxy-groups"];
  if (!Array.isArray(groups) || !Array.isArray(config.proxies)) return config;
  const gfw = groups.find(g => g.name === "🧱 GFW" && g.type === "select");
  if (!gfw || !Array.isArray(gfw.proxies)) return config;

  const nodes = new Set(config.proxies.map(p => p.name));
  const eligible = gfw.proxies.filter(n => nodes.has(n));
  // Verge 2.5.2's Boa misses the flag in a case-insensitive regexp.
  const flag = "🇺🇸";
  const isUS = n => n.startsWith(flag) && /^\s*(?:\[v6\])?US-/i.test(n.slice(flag.length));
  const us = eligible.filter(isUS);
  if (!us.length) return config;
  function preferV4(names) {
    return names.filter(n => !n.includes("[v6]"))
      .concat(names.filter(n => n.includes("[v6]")));
  }
  const ordered = preferV4(us);
  const check = {url: "https://www.gstatic.com/generate_204", interval: 60,
                 timeout: 5000, "expected-status": 204, lazy: false};
  // Keep both pools measured even while the other one carries traffic.
  const autoUS = {...check, name: "🇺🇸 自动美国", type: "url-test", tolerance: 80, proxies: us};
  const autoGlobal = {...check, name: "🌐 全球自动", type: "url-test", tolerance: 80,
                      proxies: eligible};
  const added = [
    {...check, name: "🛟 美国优先", type: "fallback", proxies: [autoUS.name, autoGlobal.name]},
    autoUS,
    {...check, name: "🇺🇸 美国故障转移", type: "fallback", lazy: true, proxies: ordered},
    autoGlobal
  ];
  const names = added.map(g => g.name);
  if (names.some(n => nodes.has(n) || groups.some(g => g.name === n))) return config;
  groups.push(...added);
  gfw.proxies.unshift(...names);
  return config;
}
"""

STOCK_SCRIPT = """// Define main function (script entry)

function main(config, profileName) {
  return config;
}"""


def managed_script(body):
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"// nixos-config: clash-profiles.py {digest}\n{body}"


def install_script(directory, items):
    # Never replace a user's custom global script or follow a redirected path.
    entry = next((item for item in items if item.get("uid") == "Script"), None)
    if entry and (entry.get("type") != "script" or entry.get("file") != "Script.js"):
        return
    path = directory / "Script.js"
    if directory.is_symlink() or path.is_symlink():
        return
    directory.mkdir(mode=0o700, exist_ok=True)
    original = path.read_text() if path.exists() else ""
    if original.strip() not in ("", STOCK_SCRIPT) and original != managed_script(
        original.partition("\n")[2]
    ):
        print("Clash Verge: keeping custom Script.js, automatic groups skipped", file=sys.stderr)
        return
    content = managed_script(AUTO_GROUPS)
    if original != content:
        atomic_write(path, content)
    if not entry:
        items.append({"uid": "Script", "type": "script", "file": "Script.js"})


def merge(config, seed):
    defaults = {item["uid"]: item for item in seed["items"]}
    profiles = [defaults["Rwallesspku1"], defaults["Rwallesspku2"]]
    urls = {item["url"] for item in profiles}
    if len(urls) != 2 or not all(
        url.startswith("https://") and not any(c.isspace() for c in url) for url in urls
    ):
        raise ValueError("invalid subscription pair")

    if config.get("items") is None:
        config["items"] = []
    items = config["items"]
    if not isinstance(items, list):
        raise ValueError("invalid profile index")
    by_uid = {item.get("uid"): item for item in items}
    if "Merge" not in by_uid:
        # Without this index Clash Verge overwrites Merge.yaml on first launch.
        items.append(defaults["Merge"])

    # Reuse GUI imports by URL. Only the two reserved UIDs follow token rotation.
    for profile in profiles:
        url = profile["url"]
        existing = next(
            (i for i in items if i.get("type") == "remote" and i.get("url") == url), None
        )
        if existing is None:
            # Prefer the original slot unless it now holds the other address.
            slot = next(p for p in [profile, *profiles]
                        if by_uid.get(p["uid"], {}).get("url") not in urls)
            existing = by_uid.get(slot["uid"])
            if existing is None:
                existing = dict(slot, url=url)
                items.append(existing)
                by_uid[existing["uid"]] = existing
            elif existing.get("type") == "remote":
                existing.update(url=url, updated=0)
            else:
                raise ValueError("reserved UID collision")
        if not config.get("current"):
            config["current"] = existing["uid"]


def update(path, seed):
    if path.is_symlink():
        raise ValueError("refusing to replace symlink")
    original = yaml.safe_load(path.read_text()) if path.exists() else None
    config = {} if original is None else deepcopy(original)
    merge(config, seed)
    try:
        install_script(path.parent / "profiles", config["items"])
    except (OSError, UnicodeError):
        print("Clash Verge: could not install automatic groups", file=sys.stderr)
    if original == config:
        path.chmod(0o600)
        return
    atomic_write(path, yaml.safe_dump(config, allow_unicode=True, sort_keys=False))


def atomic_write(path, content):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(content)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        update(Path(sys.argv[1]), yaml.safe_load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        # YAML parser diagnostics may contain plaintext URLs.
        sys.exit("Clash Verge: could not merge subscriptions, leaving the profile index intact")
