{ nixpkgs, system }:
let
  ventoyVersion = "1.1.19";
  pkgs = import nixpkgs {
    inherit system;
    config = {
      # Review Ventoy's bundled binaries again before accepting a new version.
      allowUnfreePredicate = pkg: (pkg.pname or "") == "ventoy-gtk3";
      permittedInsecurePackages = [ "ventoy-gtk3-${ventoyVersion}" ];
    };
  };
  # Ventoy 1.1.19 fixes booting NixOS 26.05 and later.
  ventoy = (pkgs.ventoy.override { defaultGuiType = "gtk3"; }).overrideAttrs (old: {
    version = ventoyVersion;
    src = pkgs.fetchurl {
      url = "https://github.com/ventoy/Ventoy/releases/download/v${ventoyVersion}/ventoy-${ventoyVersion}-linux.tar.gz";
      hash = "sha256-fqp3X8Xsrvde6BtfDpjJdlYNuOHUAyGQ6o1wFE2h5Kk=";
    };
    postFixup = (old.postFixup or "") + ''
      # nix develop sets SHELL to its own Bash, which pkexec may reject.
      # Ventoy 1.1.19 forces GTK to use X11 if it sees XDG_SESSION_TYPE=wayland.
      wrapProgram "$out/bin/ventoy-gui" --unset SHELL \
        --run 'if [[ -n "''${WAYLAND_DISPLAY:-}" ]]; then
          unset XDG_SESSION_TYPE
          export GDK_BACKEND=wayland
        fi'
    '';
  });
in
pkgs.mkShellNoCC {
  name = "disk-tools";
  packages = [
    ventoy
    pkgs.gparted
    pkgs.parted
    pkgs.dosfstools
    pkgs.exfatprogs
    pkgs.ntfs3g
  ];
}
