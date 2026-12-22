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
    # Reduce sidebar, tab layout and streaming Markdown animation overhead.
    linuxFeatures = [ "linux-performance-workarounds" ];
  };

  home.activation.installTuiosCodexIntegration = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    run ${lib.getExe pkgs.tuios} integration install codex --mcp
  '';

  home.packages = with pkgs; [
    (writeShellApplication {
      name = "codex-markless";
      runtimeInputs = [
        markless
        tuios
      ];
      text = ''
        export CODEX_MARKLESS_BIN="$0"
        exec ${lib.getExe python3} ${./codex-markless.py} "$@"
      '';
    })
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
