# Emacs is my main driver. I'm the author of Doom Emacs
# https://github.com/doomemacs. This module sets it up to meet my particular
# Doomy needs.

{
  lib,
  config,
  pkgs,
  emacs-overlay,
  myvars,
  ...
}:

with lib;
let
  cfg = config.modules.editors.emacs;
  emacs =
    with pkgs;
    (emacsPackagesFor emacs31-pgtk).emacsWithPackages (
      epkgs: with epkgs; [
        vterm
      ]
    );

  # Same GitHub host key as Coral. A new home has no known_hosts yet.
  githubHosts = pkgs.writeText "doom-github-known-hosts" ''
    github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl
  '';
  doomCheckout =
    directory: remote:
    let
      checkout = pkgs.writeShellApplication {
        name = "bootstrap-doom-${directory}";
        runtimeInputs = with pkgs; [
          coreutils
          git
          openssh
        ];
        text = ''
          dest="$HOME/.config/${directory}"
          [[ ! -L "$dest" && ! -e "$dest/.git" && ! -L "$dest/.git" ]] || exit 0
          mkdir -p "$HOME/.config"
          work=$(mktemp -d "$HOME/.config/.${directory}.XXXXXXXX")
          trap 'rm -rf -- "$work"' EXIT
          export GIT_TERMINAL_PROMPT=0
          export GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=${githubHosts} -S none"
          git clone --quiet --recurse-submodules ${lib.escapeShellArg remote} "$work/repo"

          # Publish a complete checkout, or fill gaps in an existing snapshot.
          mv -Tn "$work/repo" "$dest"
          [[ -d "$work/repo" && ! -L "$dest" && ! -e "$dest/.git" && ! -L "$dest/.git" ]] || exit 0
          mv "$work/repo/.git" "$work/git"
          cp -R --update=none "$work/repo/." "$dest/"
          mv -Tn "$work/git" "$dest/.git"
        '';
      };
    in
    {
      Unit = {
        Description = "Clone the initial ${directory} checkout for Doom Emacs";
        ConditionPathExists = "!%h/.config/${directory}/.git";
      };
      Service = {
        # Let default.target proceed while Git waits for the network.
        Type = "exec";
        ExecStart = lib.getExe checkout;
        RuntimeMaxSec = "10min";
        Restart = "on-failure";
        RestartSec = "15min";
      };
      Install.WantedBy = [ "default.target" ];
    };
in
{
  options.modules.editors.emacs = {
    enable = mkEnableOption "emacs";
    doom.autoClone = mkEnableOption "initial checkout of Doom Emacs and the personal configuration";
    latex.enable = mkEnableOption "TeX Live for Doom Emacs and Org previews" // {
      default = true;
    };
  };

  config = mkIf cfg.enable {
    nixpkgs.overlays = [
      emacs-overlay.overlays.default
    ];

    users.users."${myvars.username}".packages = with pkgs; [
      # (mkLauncherEntry "Emacs (Debug Mode)" {
      #   description = "Start Emacs in debug mode";
      #   icon = "emacs";
      #   exec = "${emacs}/bin/emacs --debug-init";
      # })

      ## Emacs itself
      binutils # native-comp needs 'as', provided by this
      emacs # HEAD + native-comp

      ## Doom dependencies
      git
      ripgrep
      gnutls # for TLS connectivity

      ## Optional dependencies
      fd # faster projectile indexing
      imagemagick # for image-dired
      (mkIf (config.programs.gnupg.agent.enable) pinentry-emacs) # in-emacs gnupg prompts
      zstd # for undo-fu-session/undo-tree compression

      ## Module dependencies
      # :checkers spell
      (aspellWithDicts (
        ds: with ds; [
          en
          # en-computers
          # en-science
        ]
      ))
      # :emacs dired +dirvish
      ffmpegthumbnailer
      mediainfo
      vips
      # :tools editorconfig
      editorconfig-core-c # per-project style config
      # :tools lookup & :lang org +roam
      sqlite
      # :tools pdf (for building pdf-tools)
      automake
      autoconf
      pkg-config
      libpng
      zlib
      poppler
      # :lang cc
      clang-tools
      # :lang latex & :lang org (latex previews)
      # texliveMedium (scheme-medium) doesn't include collection-pictures,
      # so add tikz-cd explicitly for the LaTeX_HEADER in my org setupfile.
      # (texliveMedium.withPackages (ps: [
      #   ps.mylatexformat
      #   ps."tikz-cd"
      # ]))
      (mkIf cfg.latex.enable texliveFull)
      # :lang nix
      age
      # :lang python
      ty
    ];

    # Match doomCheckout even before Home Manager sets XDG_CONFIG_HOME.
    environment.variables.PATH = [ "$HOME/.config/emacs/bin" ];

    home-manager.users.${myvars.username}.systemd.user.services = mkIf cfg.doom.autoClone {
      bootstrap-doom-core = doomCheckout "emacs" "https://github.com/doomemacs/doomemacs.git";
      bootstrap-doom-config = doomCheckout "doom" "git@github.com:TopazYC/EmacsConfig.git";
    };

    #modules.shell.zsh.rcFiles = [ "${hey.configDir}/emacs/aliases.zsh" ];

    fonts.packages = [ pkgs.nerd-fonts.symbols-only ];
  };
}
