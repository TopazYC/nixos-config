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
  # Traverse the locked graph, including non-flakes and follows. Only archive
  # reviewed public origins: even github: can refer to an authenticated repo.
  lock = builtins.fromJSON (builtins.readFile ../../../flake.lock);
  publicRepos = [
    "nixos/nixpkgs"
    "nix-community/home-manager"
    "mic92/sops-nix"
    "nix-community/haumea"
    "nix-community/disko"
    "numtide/llm-agents.nix"
    "ilysenko/codex-desktop-linux"
    "nix-community/emacs-overlay"
    "ryan4yin/pyclipsync"
    "catppuccin/nix"
    "catppuccin/fcitx5"
    "witt-bit/fcitx5-theme-mint"
    "fufexan/nix-gaming"
    "mic92/bun2nix"
    "hercules-ci/flake-parts"
    "nix-community/nixpkgs.lib"
    "numtide/flake-utils"
    "nix-systems/default"
    "nixos/flake-compat"
    "cachix/git-hooks.nix"
  ];
  resolve =
    ref:
    if builtins.isList ref then
      lib.foldl' (key: child: resolve lock.nodes.${key}.inputs.${child}) lock.root ref
    else
      ref;
  children =
    key:
    let
      edges = lock.nodes.${key}.inputs or { };
      selected =
        if key == lock.root then
          removeAttrs edges [
            "mysecrets"
            "home-manager-wsl"
            "nixos-wsl"
            "pre-commit-hooks"
          ]
        else
          edges;
    in
    lib.concatMap (
      ref:
      let
        key = resolve ref;
        src = lock.nodes.${key}.locked or { };
      in
      lib.optional (
        key != lock.nodes.${lock.root}.inputs.mysecrets or null
        && src.type or null == "github"
        && src.host or "github.com" == "github.com"
        && builtins.elem (lib.toLower "${src.owner}/${src.repo}") publicRepos
      ) { inherit key; }
    ) (builtins.attrValues selected);
  sources = builtins.genericClosure {
    startSet = children lock.root;
    operator = node: children node.key;
  };
  coral = inputs.self.nixosConfigurations.CoralInstall.config;
  theme = coral.home-manager.users.${myvars.username}.catppuccin.sources;
  coralSources = [
    # Existing Home Manager asset, the only SSH source shipped on Live.
    inputs.wallpapers.outPath
    # Home Manager imports these generated TOML/JSON files during evaluation.
    theme.starship
    theme.palette
  ]
  ++ map (node: (builtins.fetchTree lock.nodes.${node.key}.locked).outPath) sources;
  liveIso =
    { pkgs, ... }:
    let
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
      modules.desktop.clashVerge.liveSubscriptions = ../../../hosts/fisher/wallesspku.asc;
      disko.enableConfig = false;
      swapDevices = lib.mkForce [ ];
      boot.loader.systemd-boot.enable = lib.mkForce false;
      boot.loader.efi.canTouchEfiVariables = lib.mkForce false;

      isoImage.edition = "fisher";
      isoImage.makeEfiBootable = true;
      isoImage.makeUsbBootable = true;
      isoImage.squashfsCompression = "zstd -Xcompression-level 6";

      # Keep the runtime closure via installCoral. Require a successful offline
      # evaluation before shipping a new source snapshot.
      isoImage.storeContents = coralSources ++ [ inputs.self.packages.${system}.coral-offline-eval ];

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
    coral-offline-eval =
      let
        pkgs = inputs.nixpkgs.legacyPackages.${system};
        registration = pkgs.closureInfo { rootPaths = coralSources; };
      in
      # Run directly under Bash: the nested Nix must instantiate stdenv's
      # builder scripts without colliding with read-only outer stdenv inputs.
      builtins.derivation {
        name = "coral-offline-eval";
        inherit system;
        builder = lib.getExe pkgs.bash;
        PATH = lib.makeBinPath [
          pkgs.nix
          pkgs.coreutils
        ];
        args = [
          "-ec"
          ''
            export HOME="$TMPDIR/home" NIX_STATE_DIR="$TMPDIR/state" NIX_REMOTE=local
            mkdir -p "$HOME"
            nix-store --load-db < ${registration}/registration
            cp -r ${mylib.configSource} source
            chmod -R u+w source
            echo '{ boot.initrd.availableKernelModules = [ "virtio_blk" ]; }' > source/hosts/coral/hardware-configuration.nix
            nix --extra-experimental-features 'nix-command flakes' eval --offline --no-update-lock-file \
              --raw "path:$PWD/source#nixosConfigurations.CoralInstall.config.system.build.toplevel.drvPath" > "$out"
          ''
        ];
      };
  };
}
