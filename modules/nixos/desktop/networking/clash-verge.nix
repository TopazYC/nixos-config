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
  dir = "%h/.local/share/io.github.clash-verge-rev.clash-verge-rev";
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
        autoStart = true;
        serviceMode = true;
        tunMode = true;
      };

      home-manager.users.${myvars.username}.xdg.configFile."systemd/user/app-clash\\x2dverge@autostart.service.d/tailscale-dns.conf".text =
        ''
          [Service]
          UMask=0077
          ExecStartPre=${pkgs.coreutils}/bin/mkdir -p ${dir}/profiles
          ${seedCommand}
          ExecStartPre=-${ensureTailscaleDns}/bin/clash-tailscale-dns ${dir}/profiles/Merge.yaml
        '';
    }
  ];
}
