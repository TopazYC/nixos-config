{
  config,
  lib,
  pkgs,
  ...
}:
{
  home.packages = [ pkgs.tuios ];

  programs.nushell.extraConfig = ''
    if $nu.is-interactive and (is-terminal --stdin) and (is-terminal --stdout) and ($env.TUIOS_ENV? != "1") and ("INSIDE_EMACS" not-in $env) {
      # Use Nu in new panes without changing the login shell.
      with-env { SHELL: "${lib.getExe config.programs.nushell.package}" } {
        ^tuios
      }
    }
  '';
}
