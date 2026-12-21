{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.home.modules.lean;
in
{
  options.home.modules.lean = {
    enable = lib.mkEnableOption "Lean and project development shells with Nix";
  };

  # remember to enable :lang lean in Doom Emacs
  config = lib.mkIf cfg.enable {
    home.packages = [ pkgs.lean4 ];
    xdg.configFile."nushell/lean".source = ../lean;
    programs.nushell.extraConfig = ''
      use ./lean/commands.nu *
    '';
  };
}
