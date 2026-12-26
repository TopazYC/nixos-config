{
  pkgs,
  config,
  lib,
  pyclipsync,
  ...
}@args:
let
  cfg = config.modules.desktop.niri;
  confPath = "${config.home.homeDirectory}/nixos-config/home/linux/gui/niri/conf";
in
{
  options.modules.desktop.niri = {
    enable = lib.mkEnableOption "niri compositor";
  };

  config = lib.mkIf cfg.enable (
    lib.mkMerge [
      {
        home.packages = with pkgs; [
          # Niri v25.08 will create X11 sockets on disk, export $DISPLAY, and spawn `xwayland-satellite` on-demand when an X11 client connects
          xwayland-satellite
          (writeShellScriptBin "desk" ''
            exec ${lib.getExe config.programs.nushell.package} --no-config-file ${lib.escapeShellArg "${confPath}/command.nu"} "$@"
          '')
        ];

        xdg.configFile =
          let
            mkSymlink = config.lib.file.mkOutOfStoreSymlink;
          in
          {
            # Window rules and Mod+number need named workspaces even on a
            # machine without a known monitor. Installed Fisher overrides this.
            "niri/niri-hardware.kdl".source = lib.mkDefault (
              pkgs.writeText "niri-workspaces.kdl" ''
                workspace "1terminal"
                workspace "2browser"
                workspace "3chat"
                workspace "4entertainment"
                workspace "5utility"
                workspace "0other"
              ''
            );
            "niri/config.kdl".source = mkSymlink "${confPath}/config.kdl";
            "niri/keybindings.kdl".source = mkSymlink "${confPath}/keybindings.kdl";
            "niri/noctalia-shell.kdl".source = mkSymlink "${confPath}/noctalia-shell.kdl";
            "niri/spawn-at-startup.kdl".source = mkSymlink "${confPath}/spawn-at-startup.kdl";
            "niri/windowrules.kdl".source = mkSymlink "${confPath}/windowrules.kdl";
            "niri/libinput.kdl".source = mkSymlink "${confPath}/libinput.kdl";
            "niri/toggle-touchpad.nu".source = mkSymlink "${confPath}/toggle-touchpad.nu";
            "niri/command-menu.sh".source = mkSymlink "${confPath}/command-menu.sh";
            "niri/command.nu".source = mkSymlink "${confPath}/command.nu";
          };

        programs.nushell.extraConfig = ''
          use ../niri/command.nu *
        '';

        systemd.user.services.niri-flake-polkit = {
          Unit = {
            Description = "PolicyKit Authentication Agent provided by niri-flake";
            After = [
              "graphical-session.target"
            ];
            Wants = [ "graphical-session-pre.target" ];
          };
          Install.WantedBy = [ "niri.service" ];
          Service = {
            Type = "simple";
            ExecStart = "${pkgs.kdePackages.polkit-kde-agent-1}/libexec/polkit-kde-authentication-agent-1";
            Restart = "on-failure";
            RestartSec = 1;
            TimeoutStopSec = 10;
          };
        };

        # xwayland-satellite has no compositor-level clipboard bridging, so X11
        # clients (WeChat/QQ, run via xwayland-satellite) and Wayland clients
        # cannot see each other's clipboard. This daemon mirrors the X11
        # CLIPBOARD and the Wayland data device both directions (see the
        # pyclipsync repo for details).
        #
        # Inlined from pyclipsync.homeModules.default (which still uses the
        # deprecated pkgs.system alias) and updated to stdenv.hostPlatform.system.
        systemd.user.services.pyclipsync = {
          Unit = {
            Description = "Wayland <-> X11 clipboard sync (pyclipsync)";
            After = [ "graphical-session.target" ];
            PartOf = [ "graphical-session.target" ];
          };
          Install.WantedBy = [ "graphical-session.target" ];
          Service = {
            ExecStart = "${pyclipsync.packages.${pkgs.stdenv.hostPlatform.system}.pyclipsync}/bin/pyclipsync";
            Restart = "on-failure";
            RestartSec = 1;
            TimeoutStopSec = 5;
          };
        };

        # NOTE: this executable is used by greetd to start a wayland session when system boot up
        # with such a vendor-no-locking script, we can switch to another wayland compositor without modifying greetd's config in NixOS module
        # session id: eef8183b-9ff5-466e-959b-a73ec3a278c5

        #home.file.".wayland-session" = {
        #source = pkgs.writeScript "init-session" ''
        ## trying to stop a previous niri session
        #systemctl --user is-active niri.service && systemctl --user stop niri.service
        ## and then we start a new one
        #/run/current-system/sw/bin/niri-session
        #'';
        #executable = true;
        #};
      }
    ]
  );

}
