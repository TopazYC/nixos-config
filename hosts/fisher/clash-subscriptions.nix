{
  config,
  mysecrets,
  myvars,
  pkgs,
  ...
}:
let
  dir = "%h/.local/share/io.github.clash-verge-rev.clash-verge-rev";
  template = config.sops.templates."clash-profiles.yaml".path;
  secret = key: {
    sopsFile = "${mysecrets}/secrets/topaz.yaml";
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

      present=$(yq '(.dns.fake-ip-filter // []) | any_c(. == "+.tailscale.com")' "$file")
      if [[ $present == false ]]; then
        yq -i '.dns.fake-ip-filter += ["+.tailscale.com"]' "$file"
      fi
    '';
  };
in
{
  sops.secrets.clash-wallesspku1 = secret "wallesspku_1";
  sops.secrets.clash-wallesspku2 = secret "wallesspku_2";

  sops.templates."clash-profiles.yaml" = {
    owner = myvars.username;
    mode = "0600";
    # Without this entry Clash Verge overwrites Merge.yaml on first launch.
    content = ''
      current: Rwallesspku1
      items:
      - uid: Merge
        type: merge
        file: Merge.yaml
      ${profile "wallesspku1"}${profile "wallesspku2"}
    '';
  };

  # Seed subscriptions once and reconcile the DNS exclusion on every start.
  home-manager.users.${myvars.username}.xdg.configFile."systemd/user/app-clash\\x2dverge@autostart.service.d/subscriptions.conf".text =
    ''
      [Service]
      ExecStartPre=${pkgs.coreutils}/bin/mkdir -p ${dir}/profiles
      ExecStartPre=-${pkgs.coreutils}/bin/cp --update=none -T ${template} ${dir}/profiles.yaml
      ExecStartPre=-${ensureTailscaleDns}/bin/clash-tailscale-dns ${dir}/profiles/Merge.yaml
    '';
}
