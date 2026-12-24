# Fisher Live supplies the paths and strict shell options via writeShellApplication.
die() {
  echo "Coral: $*" >&2
  exit 1
}

[[ ( $# == 1 || ( $# == 3 && $2 == --provision ) ) && ( $1 == --static || $1 == --auto-hardware ) ]] ||
  die "usage: install-coral (--static | --auto-hardware) [--provision DIR]"
bundle=${3:-/run/ventoy/provision/coral}
(( EUID == 0 )) || die "run with sudo"
[[ -d /sys/firmware/efi/efivars ]] || die "boot Fisher Live in UEFI mode"

# Fisher uses the same PARTLABELs. A udev symlink alone cannot detect duplicates.
check_partition() {
  local link=$1 name=${1##*/} dev matches signatures mounts
  dev=$(readlink -e "$link") || die "missing $link"
  matches=$(lsblk -nrpo PATH,PARTLABEL | awk -v label="$name" '$2 == label {print $1}')
  [[ $matches == "$dev" ]] || die "expected exactly one partition named $name"
  [[ $(lsblk -dnro TYPE "$dev") == part ]] || die "$dev is not a partition"
  mounts=$(lsblk -nro MOUNTPOINTS "$dev")
  [[ -z $mounts ]] || die "$dev is in use"
  signatures=$(wipefs --no-act --noheadings --output TYPE "$dev")
  [[ -z $signatures ]] || die "$dev already has a signature ($signatures). Use unformatted partitions."
}

check_targets() {
  udevadm settle
  check_partition "$esp"
  check_partition "$root"
  [[ $(lsblk -dnro PKNAME "$esp") == "$(lsblk -dnro PKNAME "$root")" ]] ||
    die "partitions must be on the same drive"
  [[ $(lsblk -dnro PARTTYPE "$esp") == c12a7328-f81f-11d2-ba4b-00a0c93ec93b ]] ||
    die "set NixOS-EFI to the EFI System Partition type"
  if mountpoint -q /mnt || [[ -L /mnt ]]; then
    die "/mnt is already in use"
  fi
}

check_targets
targets=$(lsblk -dpno PATH,SIZE,PARTLABEL,PARTUUID "$esp" "$root")
systemPath=$staticSystem
work=$(mktemp -d /run/install-coral.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
if [[ $1 == --auto-hardware ]]; then
  # Build from a private copy of the packaged source, never the Live user's
  # editable tree. The same snapshot will seed the installed home directory.
  rsync -r --perms --chmod=u+rwX "$configSource/" "$work/source/"
  nixos-generate-config --show-hardware-config --no-filesystems \
    > "$work/source/hosts/coral/hardware-configuration.nix"
  echo "Building Coral for this machine before formatting any partitions."
  nix build --no-update-lock-file --out-link "$work/system" \
    "path:$work/source#nixosConfigurations.CoralInstall.config.system.build.toplevel"
  systemPath=$(readlink -e "$work/system")
fi
[[ -x "$systemPath/bin/switch-to-configuration" ]] || die "missing Coral system"
# Unlock and verify before the first destructive operation. Only use this
# private snapshot after confirmation, even if the USB stick changes.
coral-provision unlock "$bundle" "$work"
echo "Installing $systemPath"
echo "$targets"
echo "Format NixOS-EFI as FAT32 and NixOS as Btrfs, then install Coral on these partitions."
read -r -p "Type Coral to proceed: " answer
[[ $answer == Coral ]] || die "cancelled"
check_targets
[[ $targets == "$(lsblk -dpno PATH,SIZE,PARTLABEL,PARTUUID "$esp" "$root")" ]] ||
  die "targets changed"
disko-format-mount
mountpoint -q /mnt || die "missing target mount"
coral-provision install "$work" /mnt
rm -f -- "$work/installer.key"
# nixos-install adds the Live store as a local substituter itself.
"$installer" --system "$systemPath" --substituters "" --no-channel-copy --no-root-passwd
