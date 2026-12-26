{ lib, pkgs, ... }:
let
  codexMarkless = pkgs.writeShellApplication {
    name = "codex-markless";
    runtimeInputs = [
      pkgs.fzf
      pkgs.markless
      pkgs.tuios
    ];
    text = ''
      export CODEX_MARKLESS_BIN="$0"
      exec ${lib.getExe pkgs.python3} ${./codex-markless.py} "$@"
    '';
  };
in
{
  home.packages = [
    codexMarkless
    (pkgs.writeShellScriptBin "cm" ''
      exec ${lib.getExe codexMarkless} --split "$@"
    '')
  ];

  xdg.configFile."tuios/config.d/20-codex-markless.toml".text = ''
    [[keybindings.command]]
    key = "alt+c"
    type = "shell"
    command = """${lib.getExe pkgs.tuios} send-text -s "$TUIOS_SESSION" -w "$TUIOS_ACTIVE_PANE_ID" '!codex-markless --split'"""
    description = "Insert Codex Markless preview command"

    [[keybindings.command]]
    key = "alt+m"
    type = "shell"
    command = "${lib.getExe codexMarkless} --active-pane"
    description = "Preview main Codex chat in Markless"

    [[keybindings.command]]
    key = "alt+shift+m"
    type = "shell"
    command = "${lib.getExe codexMarkless} --active-pane --side-chats"
    description = "Choose a Codex side chat in Markless"

    [[keybindings.command]]
    key = "ctrl+alt+m"
    type = "shell"
    command = "${lib.getExe codexMarkless} --active-pane --history"
    description = "Browse Codex history in Markless"
  '';
}
