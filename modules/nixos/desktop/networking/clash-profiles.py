"""Merge the two private subscriptions before starting Clash Verge."""
import os
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

import yaml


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
    if original == config:
        path.chmod(0o600)
        return
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        try:
            yaml.safe_dump(config, tmp, allow_unicode=True, sort_keys=False)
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
