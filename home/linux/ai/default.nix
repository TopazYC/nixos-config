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
    nodejs_latest
    pnpm

    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.codex
    llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.dsh
  ];
}
