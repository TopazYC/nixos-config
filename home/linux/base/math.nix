{
  lib,
  osConfig ? { },
  pkgs-stable,
  ...
}:
lib.mkIf (osConfig.modules.desktop.math.enable or false) {
  home.modules.lean.enable = true;
  home.packages = [ pkgs-stable.inkscape ];
}
