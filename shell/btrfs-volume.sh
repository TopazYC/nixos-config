#!/usr/bin/env bash
set -eu

case "${1:-}" in
  stats)
    mount_options=ro,subvolid=5
    compsize=$(command -v compsize)
    ;;
  store|all)
    mount_options=rw,subvolid=5
    ;;
  *)
    echo "Usage: $0 stats|store|all [skip-tmp|include-tmp]" >&2
    exit 2
    ;;
esac

tmp_mode=${2:-skip-tmp}
case "$tmp_mode" in
  skip-tmp|include-tmp) ;;
  *)
    echo "Expected skip-tmp or include-tmp, got: $tmp_mode" >&2
    exit 2
    ;;
esac

volume_uuid=$(findmnt --noheadings --types btrfs --output UUID --mountpoint /nix)
test -n "$volume_uuid"
volume_mount=$(mktemp -d -t btrfs-volume.XXXXXXXX)

cleanup() {
  local status=$?
  if mountpoint -q -- "$volume_mount"; then
    if ! sudo umount -- "$volume_mount"; then
      echo "Could not unmount $volume_mount. Unmount it before removing the directory." >&2
      exit 1
    fi
  fi
  rmdir -- "$volume_mount" || exit 1
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

sudo mount -t btrfs -o "$mount_options" "UUID=$volume_uuid" "$volume_mount"

case "$1" in
  stats)
    findmnt --noheadings --output SOURCE,FS-OPTIONS --mountpoint /nix
    sudo "$compsize" -b "$volume_mount"
    ;;
  store)
    just btrfs-recompress "$volume_mount/@nix/store"
    ;;
  all)
    targets=(@home @persistent @root @nix/var)
    if [[ "$tmp_mode" == include-tmp ]]; then
      : "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR is required for reports outside /tmp}"
      targets+=(@tmp)
    fi
    targets+=(@snapshots @nix/store)

    for target in "${targets[@]}"; do
      if ! sudo test -d "$volume_mount/$target"; then
        echo "Btrfs target is missing: $target" >&2
        exit 1
      fi
    done

    for target in "${targets[@]}"; do
      if [[ "$target" == @tmp ]]; then
        TMPDIR="$XDG_RUNTIME_DIR" just btrfs-recompress "$volume_mount/$target"
      else
        just btrfs-recompress "$volume_mount/$target"
      fi
    done
    ;;
esac
