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
in
{
  sops.secrets.clash-wallesspku1 = secret "wallesspku_1";
  sops.secrets.clash-wallesspku2 = secret "wallesspku_2";

  sops.templates."clash-profiles.yaml" = {
    owner = myvars.username;
    mode = "0600";
    content = ''
      current: Rwallesspku1
      items:
      ${profile "wallesspku1"}${profile "wallesspku2"}
    '';
  };

  # Seed once. Clash Verge owns the writable copy from then on.
  home-manager.users.${myvars.username}.xdg.configFile."systemd/user/app-clash\\x2dverge@autostart.service.d/subscriptions.conf".text =
    ''
      [Service]
      ExecStartPre=${pkgs.coreutils}/bin/mkdir -p ${dir}/profiles
      ExecStartPre=-${pkgs.coreutils}/bin/cp --update=none -T ${template} ${dir}/profiles.yaml
    '';
}
