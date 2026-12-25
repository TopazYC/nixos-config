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
      coral = inputs.self.nixosConfigurations.CoralInstall.config;
      disks = coral.disko.devices.disk;
      installerEnv = {
        runtimeInputs = with pkgs; [
          coral.system.build.formatMount
          inputs.self.packages.${system}.coral-provision
          coreutils
          util-linux
          gawk
          systemd
          rsync
          git
        ];
        runtimeEnv = {
          esp = disks.esp.device;
          root = disks.nixos.device;
          configSource = mylib.configSource;
          staticSystem = coral.system.build.toplevel;
          installer = lib.getExe pkgs.nixos-install;
        };
      };
      installCoral = pkgs.writeShellApplication (
        installerEnv
        // {
          name = "install-coral";
          text = builtins.readFile ../../../hosts/fisher/install-coral.sh;
        }
      );
      installCoralNu = pkgs.writeShellApplication (
        installerEnv
        // {
          name = "install-coral-nu";
          # Keep an EXIT trap outside Nu, including when Nu receives SIGTERM.
          text = ''
            (( EUID == 0 )) || { echo "Coral: run with sudo" >&2; exit 1; }
            work=$(mktemp -d /run/install-coral.XXXXXXXX)
            trap 'rm -rf -- "$work"' EXIT
            trap 'exit 130' INT
            trap 'exit 143' TERM
            CORAL_WORK="$work" ${lib.getExe pkgs.nushell} --no-config-file ${../../../hosts/fisher/install-coral.nu} "$@"
          '';
        }
      );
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

      # Keep Coral's runtime closure via installCoral, plus common evaluation
      # inputs for the hardware-specific build. Never archive mysecrets.
      isoImage.storeContents = map (input: input.outPath) (
        with inputs;
        [
          nixpkgs
          home-manager
          sops-nix
          haumea
          disko
          llm-agents
          codex-desktop-linux
          emacs-overlay
          pyclipsync
          wallpapers
        ]
      );

      environment.systemPackages = [
        installCoral
        installCoralNu
        pkgs.gparted
      ];
      system.build.nixos-install = lib.mkForce (
        pkgs.writeShellScriptBin "nixos-install" ''
          if [[ $# == 3 && $1 == --system && $2 == coral && ( $3 == --no-channel || $3 == --no-channel-copy ) ]]; then
            exec ${lib.getExe installCoral} --static
          fi
          exec ${lib.getExe pkgs.nixos-install} "$@"
        ''
      );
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
