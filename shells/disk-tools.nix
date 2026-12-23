{ nixpkgs, system }:
let
  pkgs = import nixpkgs {
    inherit system;
    config = {
      # Review Ventoy's bundled binaries again before accepting a new version.
      allowUnfreePredicate = pkg: (pkg.pname or "") == "ventoy-gtk3";
      permittedInsecurePackages = [ "ventoy-gtk3-1.1.18" ];
    };
  };
in
pkgs.mkShellNoCC {
  name = "disk-tools";
  packages = with pkgs; [
    (ventoy.override { defaultGuiType = "gtk3"; })
    gparted
    parted
    dosfstools
    exfatprogs
    ntfs3g
  ];
}
