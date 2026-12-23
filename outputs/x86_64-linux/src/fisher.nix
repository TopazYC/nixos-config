{
  # NOTE: the args not used in this file CAN NOT be removed!
  # because haumea pass argument lazily,
  # and these arguments are used in the functions like `mylib.nixosSystem`, `mylib.colmenaSystem`, etc.
  inputs,
  lib,
  myvars,
  mylib,
  system,
  genSpecialArgs,
  niri,
  ...
}@args:
let
  name = "fisher";
  hostname = "Fisher";
  liveIso =
    { pkgs, ... }:
    let
      repo = ../../..;
      homeFiles = lib.fileset.toSource {
        root = repo;
        fileset = lib.fileset.unions (
          map mylib.relativeToRoot [
            "home/base/tui/shell/modules"
            "home/base/tui/shell/modules.nu"
            "home/linux/gui/base/noctalia/config.toml"
            "home/linux/gui/niri/conf"
            "home/linux/gui/niri/reorder-workspaces.sh"
            "hosts/fisher/niri-hardware.kdl"
          ]
        );
      };
    in
    {
      # A live boot has neither Fisher's installed partitions nor its SSH host key.
      disabledModules = map mylib.relativeToRoot [
        "secrets/default.nix"
        "hosts/fisher/clash-subscriptions.nix"
      ];
      disko.enableConfig = false;
      swapDevices = lib.mkForce [ ];
      boot.loader.systemd-boot.enable = lib.mkForce false;
      boot.loader.efi.canTouchEfiVariables = lib.mkForce false;

      isoImage.edition = "fisher";
      isoImage.makeEfiBootable = true;
      isoImage.makeUsbBootable = true;
      isoImage.squashfsCompression = "zstd -Xcompression-level 6";

      # Keep the live-editable config links working in the fresh home directory.
      home-manager.users.${myvars.username} =
        { lib, ... }:
        {
          home.activation.seedFisherConfig =
            lib.hm.dag.entryBetween [ "installTuiosCodexIntegration" ] [ "writeBoundary" ]
              ''
                run ${pkgs.coreutils}/bin/mkdir -m 0700 -p "$HOME/.codex"
                run ${pkgs.rsync}/bin/rsync --recursive --perms --chmod=u+rwX --ignore-existing \
                  ${homeFiles}/ "$HOME/nixos-config/"
              '';
        };
    };
  base-modules = {
    nixos-modules =
      (map mylib.relativeToRoot [
        # common
        "secrets/default.nix"
        "modules/nixos/desktop.nix"

        # host specific
        "hosts/${name}"
        # nixos hardening
        # "hardening/profiles/default.nix"
        "hardening/nixpaks"
        "hardening/bwraps"
      ])
      ++ [
        {
          image.modules.iso = liveIso;
          modules.desktop.fonts.enable = true;
          modules.desktop.wayland.enable = true;
          #  modules.secrets.desktop.enable = true;
          #  modules.secrets.preservation.enable = true;
          modules.desktop.gaming.enable = true;
          modules.editors.emacs.enable = true;
        }
      ];
    home-modules =
      (map mylib.relativeToRoot [
        "home/hosts/${name}.nix"
      ])
      ++ [
        {
          modules.static.enable = false;
        }
      ];
  };

  modules-niri = {
    nixos-modules = [
      { programs.niri.enable = true; }
    ]
    ++ base-modules.nixos-modules;
    home-modules = base-modules.home-modules;
  };
in
{
  nixosConfigurations = {
    "${hostname}" = mylib.nixosSystem (modules-niri // args);
  };

  # generate iso image for hosts with desktop environment
  packages = {
    "${hostname}" = inputs.self.nixosConfigurations."${hostname}".config.system.build.images.iso;
  };
}
