{ pkgs, ... }:
let
  python = pkgs.python3.withPackages (ps: [ ps.dbus-python ]);
  client = pkgs.writeShellApplication {
    name = "coral-pku";
    runtimeInputs = with pkgs; [
      networkmanager
      # Only the gateway client needs per-interface DNS (libcurl with c-ares).
      (curlMinimal.override { c-aresSupport = true; })
      iproute2
      systemd
    ];
    text = ''
      export LC_ALL=C
      exec ${python}/bin/python3 -I -u ${./pku.py} "$@"
    '';
  };
  credentials = "/var/lib/coral-pku/credentials.cred";
  migrate = "coral-pku-migrate.service";
in
{
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "coral-pku-setup" ''
      exec ${client}/bin/coral-pku setup
    '')
  ];

  # request() in pku.py binds curl to the physical interface, bypassing the TUN.
  modules.desktop.clashVerge.extraRealIpDomains = [
    "its4.pku.edu.cn"
    "its.pku.edu.cn"
    "www.baidu.com"
    "www.qq.com"
  ];

  # Keep trying DHCP on hotplug, even if no desktop session is running.
  networking.networkmanager.ensureProfiles.profiles.coral-wired = {
    connection = {
      id = "coral-wired";
      type = "ethernet";
      autoconnect = true;
      autoconnect-priority = -50;
      autoconnect-retries = 0;
    };
    ipv4.method = "auto";
    ipv6.method = "auto";
  };

  # Credentials must exist before systemd prepares the login service's sandbox.
  systemd.services.coral-pku-migrate = {
    description = "Encrypt legacy Coral PKU credentials";
    unitConfig.ConditionPathExists = "/var/lib/coral-pku/credentials.json";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${client}/bin/coral-pku migrate";
      UMask = "0077";
      LimitCORE = 0;
    };
  };

  systemd.services.coral-pku = {
    description = "PKU wired gateway and standby Wi-Fi";
    wantedBy = [ "multi-user.target" ];
    wants = [
      "NetworkManager.service"
      migrate
    ];
    after = [
      migrate
      "NetworkManager.service"
      "NetworkManager-ensure-profiles.service"
    ];
    unitConfig.ConditionPathExists = credentials;
    serviceConfig = {
      ExecStart = "${client}/bin/coral-pku run";
      LoadCredentialEncrypted = "account:${credentials}";
      StateDirectory = "coral-pku";
      StateDirectoryMode = "0700";
      RuntimeDirectory = "coral-pku";
      RuntimeDirectoryMode = "0700";
      UMask = "0077";
      Restart = "on-failure";
      RestartSec = "20s";
      TimeoutStopSec = "30s";
      LimitCORE = 0;
      NoNewPrivileges = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      ReadWritePaths = [ "/run/NetworkManager/system-connections" ];
      PrivateTmp = true;
    };
  };
}
