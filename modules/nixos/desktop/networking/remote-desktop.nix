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
  # Use the same includes as local Niri, but resolve device-specific files
  # inside an immutable configuration directory belonging to this Biri build.
  niriHome = config.home-manager.users.${user};
  shared = ../../../../home/linux/gui/niri/conf;
  # Keep Mod = Super. Only mirror selected one-line bindings behind Alt:
  # tuios needs Alt+H/J/K/L, F, R, Q, T and S inside the terminal.
  altBindings = lib.concatMapStringsSep "\n" (line: lib.replaceStrings [ "Mod+" ] [ "Alt+" ] line) (
    lib.filter (
      line:
      builtins.match "[[:space:]]*Mod\\+(Return|Space|Left|Down|Up|Right|[0-5]|O|Shift\\+F) .*" line
      != null
    ) (lib.splitString "\n" (builtins.readFile (shared + "/keybindings.kdl")))
  );
  # Keep Foot's configured family, colours and shell. Only terminal launches
  # inside this desktop get the denser grid, including the shared Mod+Space.
  remoteFoot = pkgs.writeShellScriptBin "foot" ''
    exec ${pkgs.foot}/bin/foot --font=${
      lib.escapeShellArg (
        builtins.head (lib.splitString ":size=" niriHome.programs.foot.settings.main.font) + ":size=9.5"
      )
    } "$@"
  '';
  desktopConfig = pkgs.linkFarm "coral-desktop-config" {
    "config.kdl" = shared + "/config.kdl";
    "keybindings.kdl" = shared + "/keybindings.kdl";
    "windowrules.kdl" = shared + "/windowrules.kdl";
    "noctalia-shell.kdl" = shared + "/noctalia-shell.kdl";
    "niri-hardware.kdl" = niriHome.xdg.configFile."niri/niri-hardware.kdl".source;
    "libinput.kdl" = pkgs.writeText "coral-virtual-input.kdl" ''
      input { mod-key "Super"; }
      output "HEADLESS-1" { scale 1; }
    '';
    "spawn-at-startup.kdl" = pkgs.writeText "coral-virtual-session.kdl" ''
      xwayland-satellite { off; }
      // Avoid transmitting a screenful of intermediate frames over VNC.
      animations { off; }
      spawn-at-startup "noctalia"
      spawn-at-startup "foot"
      binds {
          ${altBindings}
          F12 { spawn "foot"; }
          Alt+F11 { maximize-column; }
          Alt+Tab { toggle-overview; }
          Ctrl+Shift+F11 { spawn "niri" "msg" "output" "HEADLESS-1" "mode" "1920x1080"; }
          Ctrl+Shift+F12 { spawn "niri" "msg" "output" "HEADLESS-1" "mode" "2560x1440"; }
      }
    '';
  };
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

    users.groups.coral-wayvnc = lib.mkIf cfg.headless.enable { };
    users.users.coral-wayvnc = lib.mkIf cfg.headless.enable {
      isSystemUser = true;
      group = "coral-wayvnc";
    };

    systemd.services = lib.mkIf cfg.headless.enable {
      # A system service with an unprivileged UID survives logout without
      # starting every user unit at boot. Never import this session globally.
      coral-desktop = {
        description = "Independent headless Biri desktop";
        wantedBy = [ "multi-user.target" ];
        environment = {
          NIRI_BACKEND = "headless";
          NOCTALIA_STATE_HOME = "${runtime}/noctalia-state";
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
              remoteFoot
              niriHome.programs.noctalia.package
            ]
          }:/etc/profiles/per-user/${user}/bin:/run/current-system/sw/bin:$PATH"
          exec ${pkgs.dbus}/bin/dbus-run-session -- ${compositor}/bin/niri -c ${desktopConfig}/config.kdl
        '';
        # Grant directory traversal and write access to the Wayland socket.
        postStart = ''
          for attempt in $(seq 1 100); do
            for socket in "$XDG_RUNTIME_DIR"/wayland-*; do
              [[ "$socket" =~ /wayland-[0-9]+$ && -S "$socket" ]] || continue
              ${pkgs.acl}/bin/setfacl -m u:coral-wayvnc:rw "$socket"
              ln -sfn "$socket" "$XDG_RUNTIME_DIR/vnc-wayland"
              ${pkgs.acl}/bin/setfacl -m u:coral-wayvnc:x "$XDG_RUNTIME_DIR"
              exit 0
            done
            sleep 0.2
          done
          exit 1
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
        environment = {
          XDG_RUNTIME_DIR = "/run/coral-wayvnc";
          WAYLAND_DISPLAY = "${runtime}/vnc-wayland";
        };
        path = [
          pkgs.iproute2
          pkgs.gawk
        ];
        serviceConfig = {
          User = "coral-wayvnc";
          RuntimeDirectory = "coral-wayvnc";
          RuntimeDirectoryMode = "0700";
          LoadCredential = map (key: "${key}:/run/secrets/coral-vnc/${key}") [
            "password"
            "private_key"
            "certificate"
          ];
          NoNewPrivileges = true;
          ProtectHome = true;
          LimitCORE = 0;
          UMask = "0077";
          Restart = "always";
          RestartSec = 5;
        };
        script = ''
          cd "$XDG_RUNTIME_DIR"
          password=$(cat "$CREDENTIALS_DIRECTORY/password")
          [[ "$password" =~ ^[0-9a-f]{32}$ ]] || exit 1
          {
            echo enable_auth=true
            echo username=${user}
            echo "password=$password"
            echo "private_key_file=$CREDENTIALS_DIRECTORY/private_key"
            echo "certificate_file=$CREDENTIALS_DIRECTORY/certificate"
          } > wayvnc.conf
          unset password
          while true; do
            ip4=$(ip -4 -o addr show dev ${interface} scope global 2>/dev/null |
              awk 'NR == 1 { split($4, a, "/"); print a[1] }') || ip4=
            if [[ -S "$WAYLAND_DISPLAY" && -n "$ip4" ]]; then
              exec ${pkgs.wayvnc}/bin/wayvnc -C "$XDG_RUNTIME_DIR/wayvnc.conf" \
                --output HEADLESS-1 --name "Coral Desktop" "$ip4:5900"
            fi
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
