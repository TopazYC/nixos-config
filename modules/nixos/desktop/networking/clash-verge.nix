{
  config,
  lib,
  options,
  myvars,
  pkgs,
  pkgs-master,
  ...
}:
# NOTE: There is a known pitfall with mihomo's fake-IP for IPv6
# (fake-ip-range6: fdfe:dcba:9876::/64): TCP connections to IPv6 fake-IPs are
# not proxied correctly and simply hang until connect() times out.
# Clients without a fast IPv4 fallback stall for ~2 minutes per attempt:
# every git remote operation (fetch/pull/push alike, they all go through ssh)
# hangs on "Connecting to ssh.github.com [fdfe:dcba:9876::x] port 443"
# before falling back to IPv4.
# Browsers recover silently thanks to Happy Eyeballs (RFC 8305: when a name
# resolves to both IPv4 and IPv6, the client tries one stack first, then races
# the other after a ~50ms delay and keeps whichever connects first).
# Fix: disable IPv6 in Clash Verge's DNS/TUN settings (confirmed working);
# or work around per-client, e.g. `AddressFamily inet` in ssh_config
# (see home/base/tui/ssh.nix).
let
  dataDir = ".local/share/io.github.clash-verge-rev.clash-verge-rev";
  dir = "%h/${dataDir}";
  runtime = "/run/coral-desktop";
  socket = "${runtime}/clash-verge-rev/verge-mihomo.sock";
  cfg = config.modules.desktop.clashVerge;
  domains = [ "+.tailscale.com" ] ++ cfg.extraRealIpDomains;
  python = pkgs.python3.withPackages (ps: [ ps.pyyaml ]);
  secret = key: {
    sopsFile = cfg.subscriptionSopsFile;
    key = "clash_subscription/${key}/url";
  };
  profile = name: ''
    - uid: R${name}
      type: remote
      name: ${name}
      file: R${name}.yaml
      url: |-
        ${config.sops.placeholder."clash-${name}"}
      updated: 0
      option: { allow_auto_update: true, update_interval: 720 }
  '';
  seed = pkgs.writeShellApplication {
    name = "clash-subscriptions";
    runtimeInputs = [
      pkgs.coreutils
    ]
    ++ lib.optionals (cfg.liveSubscriptions != null) [
      pkgs.gnupg
      pkgs.zenity
    ];
    text =
      let
        merge = ''${python}/bin/python3 -I ${./clash-profiles.py} "$1"'';
      in
      if cfg.liveSubscriptions == null then
        "exec ${merge} < ${config.sops.templates."clash-profiles.yaml".path}"
      else
        ''
          # The Live home is ephemeral. Ask once per boot after a successful unlock.
          marker="$XDG_RUNTIME_DIR/clash-subscriptions-unlocked"
          if [[ -f "$marker" && -f "$1" ]]; then exit 0; fi
          export GNUPGHOME
          GNUPGHOME=$(mktemp -d "$XDG_RUNTIME_DIR/clash-gnupg.XXXXXXXX")
          trap 'rm -rf -- "$GNUPGHOME"' EXIT
          for attempt in 1 2 3; do
            pass=$(zenity --password --title="Fisher Live · WallessPKU ($attempt/3)") || exit 0
            if profiles=$(gpg --no-options --no-autostart --batch --no-symkey-cache \
              --pinentry-mode loopback --passphrase-fd 0 --decrypt ${cfg.liveSubscriptions} \
              <<<"$pass" 2>/dev/null); then
              ${merge} <<<"$profiles"
              touch "$marker"
              exit 0
            fi
          done
          echo "Clash Verge: Live subscription unlock failed" >&2
          exit 1
        '';
  };
  seedCommand =
    lib.optionalString (cfg.subscriptionSopsFile != null || cfg.liveSubscriptions != null)
      (
        "ExecStartPre=-"
        + lib.optionalString (cfg.liveSubscriptions != null) "${pkgs.coreutils}/bin/timeout 75 "
        + "${seed}/bin/clash-subscriptions ${dir}/profiles.yaml"
      );

  # A second Verge invocation only raises the window on its original display.
  # Offer a local selector on the physical desktop using the same private IPC.
  selector = pkgs.writeShellApplication {
    name = "coral-proxy";
    runtimeInputs = with pkgs; [
      curl
      jq
      zenity
    ];
    text = ''
      api() {
        local endpoint=$1
        shift
        curl -q -fsS --noproxy '*' --max-time 5 --unix-socket ${socket} "http://localhost/$endpoint" "$@"
      }
      if [[ ''${1:-} == --status ]]; then
        api configs | jq '{mode, tun: .tun.enable, port: ."mixed-port"}'
        api proxies | jq -e '.proxies["🧱 GFW"] | {current: .now, auto: (.all | index("🛟 美国优先") != null)}'
        exit
      fi
      if [[ ''${1:-} == clash:* || ( ''${XDG_RUNTIME_DIR:-} == ${runtime} && $# == 0 ) ]]; then
        # Clash Verge Rev 2.5.2 singleton server. Never start a second GUI.
        base=http://127.0.0.1:33331/commands
        args=("$base/visible")
        if [[ $# != 0 ]]; then args=("$base/scheme" -G --data-urlencode "param=$1"); fi
        exec curl -q -fsS --noproxy '*' --max-time 8 "''${args[@]}" -o /dev/null
      fi
      error() {
        zenity --error --text="无法访问 Coral 的代理，请检查 coral-clash.service。"
        exit 1
      }
      config=$(api configs) || error
      mode=$(jq -r .mode <<<"$config")
      tun=$(jq -r 'if .tun.enable then "开启" else "关闭" end' <<<"$config")
      proxies=$(api proxies) || error
      mapfile -t groups < <(jq -r '.proxies | to_entries[] | select(.value.type=="Selector") | .key, .value.now' <<<"$proxies")
      group=$(zenity --list --title="Coral · Clash Verge" --width=520 --height=420 \
        --text="两个桌面共用。TUN 和模式是临时设置，Verge 重新加载配置后可能重置。" \
        --column="设置或代理组" --column="当前状态" -- TUN "$tun" 模式 "$mode" "''${groups[@]}") || exit 0
      patch=
      case "$group" in
        TUN)
          choice=$(zenity --list --title="Coral · TUN" --column="切换会影响整机联网" 开启 关闭) || exit 0
          case "$choice" in
            开启) patch='{"tun":{"enable":true}}' ;;
            关闭) patch='{"tun":{"enable":false}}' ;;
            *) exit 0 ;;
          esac ;;
        模式)
          choice=$(zenity --list --title="Coral · 模式" --column="模式" --column="说明" \
            rule 规则 global 全局 direct 直连) || exit 0
          [[ $choice =~ ^(rule|global|direct)$ ]] || exit 0
          patch=$(jq -cn --arg mode "$choice" '{mode: $mode}') ;;
        "") exit 0 ;;
      esac
      if [[ -n $patch ]]; then
        api configs -X PATCH -H 'Content-Type: application/json' -d "$patch" || error
        api configs | jq -e --argjson expected "$patch" 'contains($expected)' >/dev/null || error
        exit 0
      fi
      mapfile -t nodes < <(jq -r --arg g "$group" '.proxies[$g].all[]' <<<"$proxies")
      node=$(zenity --list --title="Coral · $group" --height=600 --column="新连接使用" -- "''${nodes[@]}") || exit 0
      [[ -n $node ]] || exit 0
      path=$(jq -rn --arg g "$group" '$g | @uri')
      jq -cn --arg name "$node" '{name: $name}' |
        api "proxies/$path" -X PUT -H 'Content-Type: application/json' --data-binary @- || error
    '';
  };

  # Keep the global merge editable, including any other fake-IP exclusions.
  ensureTailscaleDns = pkgs.writeShellApplication {
    name = "clash-tailscale-dns";
    runtimeInputs = [ pkgs.yq-go ];
    text = ''
      file=$1
      if [[ ! -e "$file" ]]; then
        printf 'profile:\n  store-selected: true\n' > "$file"
      fi

      if ! yq -e '(.dns.fake-ip-filter-mode // "blacklist") == "blacklist" and
                  ((.dns.fake-ip-filter // []) | tag == "!!seq")' "$file" >/dev/null; then
        echo "Skipping Tailscale DNS exclusion: expected a fake-ip-filter blacklist in $file" >&2
        exit 0
      fi

      export FILTERS=${lib.escapeShellArg (builtins.toJSON domains)}
      missing=$(yq -o=json -I=0 'env(FILTERS) - (.dns.fake-ip-filter // [])' "$file")
      if [[ $missing != '[]' ]]; then
        MISSING="$missing" yq -i '.dns.fake-ip-filter += env(MISSING)' "$file"
      fi
    '';
  };
in
{
  options.modules.desktop.clashVerge.headless =
    lib.mkEnableOption "run one silent Verge client on the independent Biri desktop at boot";
  options.modules.desktop.clashVerge.subscriptionSopsFile = lib.mkOption {
    type = lib.types.nullOr lib.types.path;
    default = null;
    description = "SOPS file containing the two WallessPKU subscription URLs.";
  };

  options.modules.desktop.clashVerge.liveSubscriptions = lib.mkOption {
    type = lib.types.nullOr lib.types.path;
    default = null;
    description = "Passphrase-encrypted Clash Verge template on Fisher Live.";
  };

  options.modules.desktop.clashVerge.extraRealIpDomains = lib.mkOption {
    type = lib.types.listOf lib.types.str;
    default = [ ];
    description = "Additional DNS names that interface-bound clients need to resolve to real IPs.";
  };

  config = lib.mkMerge [
    (lib.optionalAttrs (options ? sops) (
      lib.mkIf (cfg.subscriptionSopsFile != null) {
        sops.secrets.clash-wallesspku1 = secret "wallesspku_1";
        sops.secrets.clash-wallesspku2 = secret "wallesspku_2";
        sops.templates."clash-profiles.yaml" = {
          owner = myvars.username;
          mode = "0600";
          restartUnits = lib.optional cfg.headless "coral-clash.service";
          content = ''
            current: Rwallesspku1
            items:
            - uid: Merge
              type: merge
              file: Merge.yaml
            ${profile "wallesspku1"}${profile "wallesspku2"}
          '';
        };
      }
    ))
    {
      programs.clash-verge = {
        enable = true;
        package = pkgs-master.clash-verge-rev;
        autoStart = !cfg.headless;
        serviceMode = true;
        tunMode = true;
      };

      home-manager.users.${myvars.username}.xdg.configFile = lib.mkIf (!cfg.headless) {
        "systemd/user/app-clash\\x2dverge@autostart.service.d/tailscale-dns.conf".text = ''
          [Service]
          UMask=0077
          ExecStartPre=${pkgs.coreutils}/bin/mkdir -p ${dir}/profiles
          ${seedCommand}
          ExecStartPre=-${ensureTailscaleDns}/bin/clash-tailscale-dns ${dir}/profiles/Merge.yaml
        '';
      };
    }
    (lib.mkIf cfg.headless {
      assertions = [
        {
          assertion =
            cfg.subscriptionSopsFile != null && config.modules.desktop.remote-desktop.headless.enable;
          message = "Headless Clash Verge requires subscriptions and the independent Biri desktop.";
        }
      ];
      environment.systemPackages = [ selector ];
      home-manager.users.${myvars.username}.xdg.desktopEntries.clash-verge = {
        name = "Clash Verge";
        icon = "clash-verge";
        exec = "${lib.getExe selector} %u";
        categories = [ "Network" ];
        mimeType = [ "x-scheme-handler/clash" ];
      };
      systemd.services.coral-clash = {
        description = "Clash Verge on the independent Biri desktop";
        wantedBy = [ "multi-user.target" ];
        wants = [
          "coral-desktop.service"
          "clash-verge.service"
        ];
        after = [
          "coral-desktop.service"
          "clash-verge.service"
          "sops-install-secrets.service"
        ];
        partOf = [ "clash-verge.service" ];
        environment = {
          XDG_RUNTIME_DIR = runtime;
          XDG_DATA_DIRS = "/etc/profiles/per-user/${myvars.username}/share:/run/current-system/sw/share";
          XDG_SESSION_TYPE = "wayland";
          WAYLAND_DISPLAY = "${runtime}/vnc-wayland";
          GDK_BACKEND = "wayland";
        };
        path = with pkgs; [
          curl
          jq
          yq-go
        ];
        serviceConfig = {
          User = myvars.username;
          WorkingDirectory = "~";
          UMask = "0077";
          LimitCORE = 0;
          Restart = "always";
          RestartSec = 15;
          TimeoutStartSec = 100;
          # dbus-run-session otherwise looks up dbus-daemon on the unit's PATH.
          ExecStart = "${pkgs.dbus}/bin/dbus-run-session --dbus-daemon=${pkgs.dbus}/bin/dbus-daemon -- ${lib.getExe pkgs-master.clash-verge-rev}";
        };
        preStart = ''
          # During migration a manually started instance may still own the files.
          if (exec 3<>/dev/tcp/127.0.0.1/33331) 2>/dev/null; then
            echo "Close the existing Clash Verge instance to transfer it to coral-clash." >&2
            exit 1
          fi
          mkdir -p "${dataDir}/profiles"
          cd "${dataDir}"
          chmod 700 . profiles
          ${seed}/bin/clash-subscriptions profiles.yaml
          ${ensureTailscaleDns}/bin/clash-tailscale-dns profiles/Merge.yaml
          if [[ ! -e verge.yaml ]]; then echo '{}' > verge.yaml; fi
          yq -i '.enable_silent_start = true | .enable_auto_launch = false | .enable_tun_mode = true' verge.yaml
          test -S "$WAYLAND_DISPLAY"
          test -S /run/clash-verge-rev/service.sock
        '';
        # An overdue first download may race campus authentication. Retry
        # before the regular 720-minute timer if no subscription was usable.
        postStart = ''
          for attempt in $(seq 1 40); do
            if curl -q -fs --noproxy '*' --max-time 2 --unix-socket ${socket} http://localhost/proxies |
              jq -e 'any(.proxies[]; .type == "Selector" and .name != "GLOBAL" and (.all | length > 0))' >/dev/null; then
              exit 0
            fi
            sleep 2
          done
          echo "No subscription group available yet, retrying Clash Verge." >&2
          exit 1
        '';
      };
    })
  ];
}
