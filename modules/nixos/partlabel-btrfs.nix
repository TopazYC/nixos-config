{ disko, ... }:
{
  imports = [ disko.nixosModules.default ];

  # Only reference the two existing GPT partitions. Leave the partition table alone.
  disko.devices.disk = {
    esp = {
      type = "disk";
      device = "/dev/disk/by-partlabel/NixOS-EFI";
      destroy = false;
      content = {
        type = "filesystem";
        format = "vfat";
        extraArgs = [
          "-F"
          "32"
        ];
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
