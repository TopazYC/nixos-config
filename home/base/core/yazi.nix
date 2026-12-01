{ pkgs, ... }:
{
  # terminal file manager
  programs.yazi = {
    enable = true;
    package = pkgs.yazi;
    # Changing working directory when exiting Yazi
    enableBashIntegration = true;
    enableNushellIntegration = true;
    shellWrapperName = "yy";
    settings = {
      mgr = {
        show_hidden = true;
        sort_dir_first = true;
      };
    };
    keymap.mgr.prepend_keymap = [
      {
        on = [ "<C-y>" ];
        # yazi 26.x escapes %h itself, so paths with spaces are safe.
        # Do not use $0 here: that is the old, deprecated placeholder syntax.
        run = "shell 'imgclip %h'";
        desc = "Copy hovered image to clipboard (for WeChat)";
      }
    ];
  };
}
