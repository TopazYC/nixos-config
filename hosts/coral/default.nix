{
  config,
  lib,
  llm-agents,
  myvars,
  pkgs,
  ...
}:
{
  imports = [
    ../../modules/nixos/partlabel-btrfs.nix
    ./hardware.nix
    ./pku.nix
    ./secrets.nix
  ];

  networking.hostName = "Coral";
  modules.resticBackup.role = "receiver";
  networking.networkmanager.enable = true;
  networking.firewall.enable = true;

  # Run user services and timers even when only the Biri desktop is in use.
  users.users.${myvars.username}.linger = lib.mkIf (!config.coral.install) true;

  system.stateVersion = "25.11";
  time.timeZone = "Asia/Shanghai";
  i18n.defaultLocale = "en_US.UTF-8";

  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
  ];
  nixpkgs.config.allowUnfree = true;

  programs.niri.enable = true;
  modules.desktop = {
    fonts.enable = true;
    wayland.enable = true;
    gaming.enable = false;
    math.enable = false;
    remote-desktop.enable = false;
    syncthing.enable = false;
  };
  modules.editors.emacs = {
    enable = true;
    doom.autoClone = true;
    latex.enable = false;
  };

  environment.sessionVariables = {
    GTK_IM_MODULE = null;
    QT_IM_MODULE = null;
  };
  environment.systemPackages = with pkgs; [
    git
    vim
    wget
    curl
    tree
    alacritty
    microsoft-edge
  ];

  environment.etc."codex/config.toml".text =
    let
      ccusage = llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.ccusage;
    in
    ''
      sandbox_mode = "workspace-write"
      approval_policy = "on-request"
      approvals_reviewer = "auto_review"

      [features]
      tui_extensions_statusline = true

      [mcp_servers.ccusage]
      command = "${lib.getExe ccusage}"
      args = ["codex", "statusline", "--mcp"]

      [tui]
      status_line_provider = { server = "ccusage", tool = "ccusage_codex_statusline" }
    '';

  # Let the first unattended Git checkout verify GitHub before ~/.ssh/known_hosts exists.
  # https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
  programs.ssh.knownHosts."github.com".publicKey =
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl";

  services.openssh = {
    ports = [ 35555 ];
    # Keep direct IP access available when Tailscale is offline.
    openFirewall = true;
    settings = {
      AuthenticationMethods = "publickey";
      PermitRootLogin = "no";
      PasswordAuthentication = false;
      PermitEmptyPasswords = false;
      KbdInteractiveAuthentication = false;
      X11Forwarding = lib.mkForce false;
      AllowTcpForwarding = true;
      AllowUsers = [ myvars.username ];
      DenyUsers = [ "root" ];
    };
  };

  programs.nh = {
    enable = true;
    clean.enable = true;
    clean.extraArgs = "--keep-since 7d --keep 15";
    flake = "/home/${myvars.username}/nixos-config";
  };
  systemd.tmpfiles.rules = [
    "L /etc/nixos - - - - ${config.programs.nh.flake}"
  ];
  nix.gc.automatic = false;
}
