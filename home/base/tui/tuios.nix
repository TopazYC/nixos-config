{
  config,
  lib,
  pkgs,
  ...
}:
{
  home.packages = [ pkgs.tuios ];

  xdg.configFile."tuios/config.d/10-layout.toml".text = ''
    [startup]
    tiled = true
    layout = "scrolling"

    [appearance]
    scroll_column_presets = [33, 50, 67]
    zoom_size = 100

    [keybindings.global]
    layout_scrolling = ["alt+shift+s"]
    layout_bsp = ["alt+shift+b"]
    prefix_session_switcher = ["alt+s"]
    terminal_focus_left = ["alt+h"]
    focus_down = ["alt+j"]
    focus_up = ["alt+k"]
    terminal_focus_right = ["alt+l"]
    scroll_cycle_width = ["alt+r"]
    prefix_fullscreen = ["alt+f"]
    close_window = ["alt+q"]
    new_window = ["alt+t"]

    [keybindings.lists]
    list_down = ["down", "ctrl+n", "j", "ctrl+j"]
    list_up = ["up", "ctrl+p", "k", "ctrl+k"]

    [keybindings.prefix_mode]
    prefix_scrollback = ["Y"]
    "open_menu:current-session" = ["s"]

    [menus.current-session]
    title = "Session"
    items = [{ action = "rename_session", key = "r", label = "Rename current session" }]

    [keybindings.layout]
    preselect_left = []
    preselect_down = []
    preselect_up = []
    preselect_right = []
  '';

  programs.nushell.extraConfig = ''
    if $nu.is-interactive and (is-terminal --stdin) and (is-terminal --stdout) and ($env.TUIOS_ENV? != "1") and ("INSIDE_EMACS" not-in $env) {
      # Use Nu in new panes without changing the login shell.
      with-env { SHELL: "${lib.getExe config.programs.nushell.package}" } {
        ^tuios
      }
    }
  '';
}
