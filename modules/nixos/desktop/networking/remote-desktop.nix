{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.modules.desktop.remote-desktop;
in
{
  options.modules.desktop.remote-desktop = {
    enable = lib.mkEnableOption "Moonlight and Sunshine for remote desktop streaming";
    sunshine.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Run the Sunshine server when remote desktop streaming is enabled.";
    };
  };

  config = {
    environment.systemPackages = lib.optional cfg.enable pkgs.moonlight-qt;

    # ===============================================================================
    #
    # Sunshine: A self-hosted game stream server for Moonlight(Client).
    # It's designed for game streaming, but it can be used for remote desktop as well.
    #
    # How to use:
    #  1. setup user via Web Console: <https://localhost:47990/>):
    #  2. on another machine, connect to sunshine on via moonlight-qt client
    #
    # Docs:
    #  https://docs.lizardbyte.dev/projects/sunshine/latest/index.html
    #
    # Check Service Status
    #   systemctl --user status sunshine
    # Check logs
    #   journalctl --user -u sunshine --since "2 minutes ago"
    #
    # References:
    #   https://github.com/NixOS/nixpkgs/blob/nixos-26.05/nixos/modules/services/networking/sunshine.nix
    #
    # ===============================================================================
    services.sunshine = {
      enable = lib.mkDefault (cfg.enable && cfg.sunshine.enable);
      autoStart = true;
      capSysAdmin = false;
      openFirewall = true;
      settings = {
        capture = "wlr";
        # pc  - Only localhost may access the web ui
        # lan - Only LAN devices may access the web ui
        origin_web_ui_allowed = "pc";
        # 2   -	encryption is mandatory and unencrypted connections are rejected
        lan_encryption_mode = 2;
        wan_encryption_mode = 2;
      };
    };
  };
}
