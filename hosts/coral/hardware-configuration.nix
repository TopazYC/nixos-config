{ modulesPath, ... }:
{
  imports = [
    (modulesPath + "/installer/scan/not-detected.nix")
  ];

  # Cover common x86_64 storage controllers before the first hardware scan.
  boot.initrd.availableKernelModules = [
    "nvme"
    "vmd"
    "ahci"
    "xhci_pci"
    "usb_storage"
    "uas"
    "sd_mod"
    "virtio_pci"
    "virtio_blk"
    "virtio_scsi"
  ];
}
