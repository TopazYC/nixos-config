{
  biri,
  config,
  lib,
  myvars,
  pkgs,
  ...
}:
let
  cfg = config.modules.desktop.remote-desktop;
  compositor = biri.packages.${pkgs.stdenv.hostPlatform.system}.default;
  user = myvars.username;
  runtime = "/run/coral-desktop";
  interface = config.services.tailscale.interfaceName;
  # Deliberately omit local startup programs, hardware bindings and power keys.
  desktopConfig = pkgs.writeText "coral-desktop.kdl" ''
    hotkey-overlay { skip-at-startup; }
    xwayland-satellite { off; }
    workspace "1terminal"
    workspace "2browser"
    workspace "3chat"
    workspace "4entertainment"
    workspace "5utility"
    workspace "0other"
    spawn-at-startup "foot"
    binds {
        F12 { spawn "foot"; }
        Mod+Space { spawn "foot"; }
        Mod+Return { spawn "fuzzel"; }
        Mod+Q { close-window; }
        Mod+H { focus-column-left; }
        Mod+L { focus-column-right; }
        Mod+1 { focus-workspace "1terminal"; }
        Mod+2 { focus-workspace "2browser"; }
        Mod+3 { focus-workspace "3chat"; }
        Mod+4 { focus-workspace "4entertainment"; }
        Mod+5 { focus-workspace "5utility"; }
        Mod+0 { focus-workspace "0other"; }
        Mod+Tab { toggle-overview; }
    }
  '';
in
{
  options.modules.desktop.remote-desktop = {
    headless.enable = lib.mkEnableOption "independent Biri desktop over Tailscale using wayvnc";
    enable = lib.mkEnableOption "Moonlight and Sunshine for remote desktop streaming";
    sunshine.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Run the Sunshine server when remote desktop streaming is enabled.";
    };
  };

  config = {
    environment.systemPackages = lib.optional cfg.enable pkgs.moonlight-qt;

    networking.firewall.interfaces = lib.mkIf cfg.headless.enable {
      ${interface}.allowedTCPPorts = [ 5900 ];
    };

    systemd.services = lib.mkIf cfg.headless.enable {
      # A system service with an unprivileged UID survives logout without
      # starting every user unit at boot. Never import this session globally.
      coral-desktop = {
        description = "Independent headless Biri desktop";
        wantedBy = [ "multi-user.target" ];
        environment = {
          NIRI_BACKEND = "headless";
          XDG_RUNTIME_DIR = runtime;
          XDG_SESSION_TYPE = "wayland";
          XDG_CURRENT_DESKTOP = "niri";
          XDG_SEAT = "seat-remote";
          XDG_DATA_DIRS = "/etc/profiles/per-user/${user}/share:/run/current-system/sw/share";
          NIXOS_OZONE_WL = "1";
        };
        serviceConfig = {
          User = user;
          WorkingDirectory = "~";
          RuntimeDirectory = "coral-desktop";
          RuntimeDirectoryMode = "0700";
          InaccessiblePaths = [ "-/dev/input" ];
          Restart = "always";
          RestartSec = 5;
        };
        script = ''
          export PATH="${
            lib.makeBinPath [
              compositor
              pkgs.foot
              pkgs.fuzzel
            ]
          }:/etc/profiles/per-user/${user}/bin:/run/current-system/sw/bin:$PATH"
          exec ${pkgs.dbus}/bin/dbus-run-session -- ${compositor}/bin/niri -c ${desktopConfig}
        '';
      };

      # Restarting VNC or losing the network must not destroy the desktop.
      coral-wayvnc = {
        description = "Authenticated VNC for the headless desktop";
        wantedBy = [ "multi-user.target" ];
        after = [
          "coral-desktop.service"
          "tailscaled.service"
        ];
        partOf = [ "coral-desktop.service" ];
        environment.XDG_RUNTIME_DIR = runtime;
        path = [
          pkgs.iproute2
          pkgs.gawk
          pkgs.openssl
        ];
        serviceConfig = {
          User = user;
          StateDirectory = "coral-wayvnc";
          StateDirectoryMode = "0700";
          UMask = "0077";
          Restart = "always";
          RestartSec = 5;
        };
        script = ''
          cd "$STATE_DIRECTORY"
          # Keep the private key and the independent password off the Nix store.
          if ! test -s password; then
            openssl rand -hex 16 > password.new
            mv password.new password
          fi
          if ! test -s key.pem || ! test -s cert.pem; then
            openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
              -keyout key.pem -out cert.pem -days 3650 -subj /CN=coral -addext subjectAltName=DNS:coral
          fi
          {
            echo enable_auth=true
            echo username=${user}
            echo "password=$(cat password)"
            echo "private_key_file=$PWD/key.pem"
            echo "certificate_file=$PWD/cert.pem"
          } > "$XDG_RUNTIME_DIR/wayvnc.conf"

          # Only inspect Biri's private runtime directory. Never fall back
          # to a local login's socket or a wildcard network address.
          while true; do
            for socket in "$XDG_RUNTIME_DIR"/wayland-*; do
              test -S "$socket" || continue
              ip4=$(ip -4 -o addr show dev ${interface} scope global 2>/dev/null |
                awk 'NR == 1 { split($4, a, "/"); print a[1] }')
              test -n "$ip4" || continue
              export WAYLAND_DISPLAY="$socket"
              exec ${pkgs.wayvnc}/bin/wayvnc -C "$XDG_RUNTIME_DIR/wayvnc.conf" \
                --output HEADLESS-1 --name "Coral Desktop" "$ip4:5900"
            done
            sleep 3
          done
        '';
      };
    };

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
