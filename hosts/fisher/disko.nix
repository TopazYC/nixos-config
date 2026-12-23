{
  config,
  lib,
  pkgs,
  ...
}:

{
  # dbus-broker requires tmp.mount. Even a new alias for the same device
  # makes switch-to-configuration restart the mount and disconnect logind.
  system.preSwitchChecks.fisherTmpMount = lib.mkIf config.disko.enableConfig ''
    case "$2" in
      switch|test) ;;
      *) exit 0 ;;
    esac

    tmp_source() {
      ${lib.getExe pkgs.gawk} '$1 !~ /^#/ && $2 == "/tmp" { print $1, $3 }' "$1"
    }
    current=$(tmp_source /etc/fstab)
    incoming=$(tmp_source "$1/etc/fstab")
    if [[ "$current" != "$incoming" ]]; then
      echo "Changing /tmp ($current -> $incoming) can disconnect the system D-Bus."
      echo "Run 'just local boot' in nixos-config and reboot before switching."
      exit 1
    fi
  '';

  # Windows shares the drive. Only reference existing Linux partitions, never the GPT.
  disko.devices.disk = {
    esp = {
      type = "disk";
      device = "/dev/disk/by-partlabel/NixOS-EFI";
      destroy = false;
      content = {
        type = "filesystem";
        format = "vfat";
        mountpoint = "/boot";
        mountOptions = [ "umask=0077" ];
      };
    };

    nixos = {
      type = "disk";
      device = "/dev/disk/by-partlabel/NixOS";
      destroy = false;
      content = {
        type = "btrfs";
        subvolumes =
          builtins.mapAttrs
            (_: mountpoint: {
              inherit mountpoint;
              mountOptions = [ "compress=zstd:3" ];
            })
            {
              "@root" = "/";
              "@nix" = "/nix";
              "@tmp" = "/tmp";
              "@swap" = "/swap";
              "@persistent" = "/persistent";
              "@snapshots" = "/snapshots";
              "@home" = "/home";
            };
      };
    };
  };
}
