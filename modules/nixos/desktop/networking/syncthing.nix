{
  config,
  lib,
  myvars,
  ...
}:
let
  cfg = config.modules.desktop.syncthing;
  username = myvars.username;
  homeDir = "/home/${username}";
in
{
  options.modules.desktop.syncthing = {
    enable = lib.mkEnableOption "Syncthing continuous file synchronisation";

    syncDir = lib.mkOption {
      type = lib.types.path;
      default = "${homeDir}/Syncthing";
      description = "Root directory for this host's shared folders.";
    };
  };

  config = lib.mkIf cfg.enable {
    services.syncthing = {
      enable = true;
      user = username;
      group = "users";
      dataDir = homeDir;
      configDir = "${homeDir}/.config/syncthing";
      guiAddress = "127.0.0.1:8384";

      # TCP/UDP 22000 for transfers and UDP 21027 for LAN discovery.
      openDefaultPorts = true;
    };

    systemd.tmpfiles.rules = [
      "d ${cfg.syncDir} 0700 ${username} users -"
    ];
  };
}
