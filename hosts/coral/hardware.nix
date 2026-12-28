{
  config,
  lib,
  pkgs,
  ...
}:
{
  # The installer replaces only the machine-generated scan.
  imports = [ ./hardware-configuration.nix ];

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  # Keep USB and VM storage available in the offline installer after a hardware rescan.
  boot.initrd.availableKernelModules = lib.mkIf config.coral.install [
    "usb_storage"
    "uas"
    "sd_mod"
    "virtio_pci"
    "virtio_blk"
    "virtio_scsi"
  ];

  boot.kernelPackages = pkgs.linuxPackages_latest;
  # Blank the text console (including tuigreet) after 30 seconds of inactivity.
  boot.kernelParams = [ "consoleblank=30" ];

  # Both Iris Xe and Arc use iHD for VA-API. Keep this outside the hardware scan.
  hardware.graphics.extraPackages = [ pkgs.intel-media-driver ];

  # Follow the GPUs by PCI location even if the renderD numbers swap at boot.
  modules.desktop.remote-desktop.streamDevices = {
    headless = "/dev/dri/by-path/pci-0000:03:00.0-render"; # Arc A370M
    main = "/dev/dri/by-path/pci-0000:00:02.0-render"; # Iris Xe
  };
}
