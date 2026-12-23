{ config, lib, ... }:
{
  options.modules.desktop.math.enable =
    lib.mkEnableOption "Zotero Translation Server, Inkscape and Lean";

  config = lib.mkIf config.modules.desktop.math.enable {
    # Local backend for Doom Emacs' zotra.
    modules.desktop.zotero-translation-server.enable = true;
  };
}
