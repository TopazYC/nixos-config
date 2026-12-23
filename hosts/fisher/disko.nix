{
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
        subvolumes = {
          "@root".mountpoint = "/";
          "@nix".mountpoint = "/nix";
          "@tmp".mountpoint = "/tmp";
          "@swap".mountpoint = "/swap";
          "@persistent".mountpoint = "/persistent";
          "@snapshots".mountpoint = "/snapshots";
          "@home".mountpoint = "/home";
        };
      };
    };
  };
}
