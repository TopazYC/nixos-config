{
  config,
  lib,
  pkgs,
  llm-agents,
  codex-desktop-linux,
  ...
}:

{
  imports = [ codex-desktop-linux.homeManagerModules.default ];

  programs.codexDesktopLinux = {
    enable = true;
    # Linux-only community features, all disabled by default.
    # linuxFeatures = [ "read-aloud" "ui-tweaks" ];
  };

  home.packages = with pkgs; [
    bubblewrap
    nodejs_latest
    pnpm

    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.codex
    # ACP adapter so Emacs agent-shell can talk to Codex (ChatGPT login).
    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.codex-acp
    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.ccusage
    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.dsh
    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.tokscale
  ];
}
