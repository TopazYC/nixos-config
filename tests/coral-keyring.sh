#!/usr/bin/env bash
# Run the built desktop in a disposable, offline home. Requires NixOS and bwrap.
set -euo pipefail
system=$(realpath "${1:?pass the built Coral system path}")
unit=$system/etc/systemd/system/coral-desktop.service
startup=$(sed -n 's/^ExecStart=\([^ ]*\).*/\1/p' "$unit")
niri=$(sed -n 's/.* -- \([^ ]*\/bin\/niri\) -c .*/\1/p' "$startup")
environment=()
while IFS='=' read -r name value; do
  environment+=(--setenv "$name" "$value")
done < <(sed -n 's/^Environment="\(.*\)"$/\1/p' "$unit")

timeout 30 bwrap --unshare-all --die-with-parent --clearenv "${environment[@]}" \
  --ro-bind /nix/store /nix/store --ro-bind "$system" /run/current-system \
  --ro-bind "$system/etc/dbus-1" /etc/dbus-1 --ro-bind "$system/etc/fonts" /etc/fonts \
  --ro-bind "$system/etc/profiles" /etc/profiles --ro-bind /run/opengl-driver /run/opengl-driver \
  --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/machine-id /etc/machine-id \
  --ro-bind "$system/sw/bin/gnome-keyring-daemon" /run/wrappers/bin/gnome-keyring-daemon \
  --ro-bind /bin/sh /bin/sh --dev /dev --proc /proc --tmpfs /tmp \
  --dir /home/test --chdir /home/test --setenv HOME /home/test --setenv LANG C.UTF-8 \
  --setenv LIBGL_ALWAYS_SOFTWARE 1 --setenv SHELL /bin/sh \
  "$system/sw/bin/bash" -seu -- "$startup" "$niri" <<'PROBE'
export PATH=/run/current-system/sw/bin:$PATH
mkdir -m 700 "$XDG_RUNTIME_DIR" /tmp/seed
# Create an encrypted login collection on a different bus before starting Biri.
head -c 24 /dev/urandom | base64 | XDG_RUNTIME_DIR=/tmp/seed dbus-run-session -- gnome-keyring-daemon --unlock
for _ in {1..50}; do
  test -s .local/share/keyrings/login.keyring && break
  sleep .1
done
test -s .local/share/keyrings/login.keyring
printf login > .local/share/keyrings/default
"$1" > /tmp/desktop.log 2>&1 &
for _ in {1..150}; do
  for socket in "$XDG_RUNTIME_DIR"/niri*.sock; do
    test -S "$socket" || continue
    windows=$(NIRI_SOCKET="$socket" "$2" msg -j windows)
    if jq -e 'any(.[]; .app_id == "gcr-prompter" and .title == "Unlock Login Keyring")' <<< "$windows" >/dev/null; then
      echo "OK: Biri shows Unlock Login Keyring"
      exit 0
    fi
  done
  if grep -q 'cannot open display' /tmp/desktop.log; then break; fi
  sleep .1
done
grep -Ei 'prompt|secret|keyring|display' /tmp/desktop.log >&2 || true
echo "Missing Biri keyring prompt" >&2
exit 1
PROBE
