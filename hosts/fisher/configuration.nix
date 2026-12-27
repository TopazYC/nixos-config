# Edit this configuration file to define what should be installed on
# your system. Help is available in the configuration.nix(5) man page, on
# https://search.nixos.org/options and in the NixOS manual (`nixos-help`).

# NixOS-WSL specific options are documented on the NixOS-WSL repository:
# https://github.com/nix-community/NixOS-WSL

{
  config,
  lib,
  mylib,
  pkgs,
  nixpkgs-unstable,
  llm-agents,
  sops-nix,
  ...
}:

{
  system.stateVersion = "25.11";
  networking.hostName = "Fisher";

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;
  boot.loader.systemd-boot.windows = {
    "nvme0n1p1" = {
      title = "Win 11";
      efiDeviceHandle = "FS0";
    };
  };
  boot.kernelPackages = pkgs.linuxPackages_latest;

  # The internal touchpad also exposes a relative mouse interface that bypasses Niri's touchpad toggle.
  services.udev.extraRules = ''
    ACTION!="remove", SUBSYSTEM=="input", KERNEL=="event[0-9]*", \
      ATTRS{name}=="CUST0001:00 06CB:CE44 Mouse", ENV{LIBINPUT_IGNORE_DEVICE}="1"
  '';

  networking.networkmanager.enable = true;

  time.timeZone = "Asia/Shanghai";
  i18n.defaultLocale = "en_US.UTF-8";

  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
  ];

  networking.firewall = {
    enable = true;
    allowedUDPPorts = [
      38271
      38272
    ];
    # allowedTCPPorts = [ 3391 ];
  };

  # set the default editor to be vim
  # environment.variables.EDITOR = "vim";

  #  users.mutableUsers = false;
  #  users.users.Topaz = {
  #    isNormalUser = true;
  #    description = "Topaz";
  #    extraGroups = ["networkmanager" "wheel" "audio" "input"];
  #    uid = 1000;
  #
  #    packages = with pkgs; [ ];
  #    #hashedPassword = "$6$UoPit41NYB.9dn00$YeomG3oTeBqfQfQxezRJ0LszdDeuyRtuhoQ5mYOtTuyxQDxus773WHLjtxVJz.S33D1mFLA7catWSHc3VUxdX1";
  #    # hashedPasswordFile = config.sops.secrets.host_user_password.path;
  #    hashedPasswordFile = "/etc/nixos/passwd.file";
  #  };
  ##   services.fprintd.enable = true;
  ##   services.fprintd.tod.enable = true;
  ## services.fprintd.tod.driver = pkgs.libfprint-2-tod1-elan;
  environment.sessionVariables = {
    GTK_IM_MODULE = null;
    QT_IM_MODULE = null;
  };

  #  users.users.root = {
  #    # hashedPasswordFile = config.sops.secrets.host_root_password.path;
  #    hashedPasswordFile = "/etc/nixos/passwd.file";
  #    #hashedPassword = "$6$UoPit41NYB.9dn00$YeomG3oTeBqfQfQxezRJ0LszdDeuyRtuhoQ5mYOtTuyxQDxus773WHLjtxVJz.S33D1mFLA7catWSHc3VUxdX1";
  #  };

  nixpkgs.config.allowUnfree = true;

  environment.systemPackages = with pkgs; [
    git
    vim
    wget
    curl
    tree
    alacritty # Terminal Emulator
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

  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      PermitRootLogin = "no";
      PermitEmptyPasswords = false;
      KbdInteractiveAuthentication = false;
      ChallengeResponseAuthentication = false;
      X11Forwarding = lib.mkForce false;
      AllowTcpForwarding = true;
      AllowUsers = [ "Topaz" ];
      DenyUsers = [ "root" ];
    };
    ports = [ 35555 ];
    openFirewall = true;
  };

  programs.nh = {
    enable = true;
    clean.enable = true;
    clean.extraArgs = "--keep-since 7d --keep 15";
    flake = "/home/Topaz/nixos-config";
  };

  # Preserve any existing /etc/nixos directory until it has been backed up.
  systemd.tmpfiles.rules = [
    "L /etc/nixos - - - - ${config.programs.nh.flake}"
  ];

  # nh.clean already handles garbage collection; avoid a second nix.gc timer.
  nix.gc.automatic = false;

  # services.displayManager.gdm.enable = true;
  # services.desktopManager.gnome.enable = true;

  # programs.hyprland.enable = true;
  modules.desktop.fonts.enable = true;

  # Fisher Live has no persistent checkout or personal GitHub identity.
  modules.editors.emacs.doom.autoClone = config.disko.enableConfig;

  #modules.desktop.wayland.enable = true;

  ## networking.firewall = {

  ##    trustedInterfaces = [ "Mihomo" ];
  ##    extraReversePathFilterRules = ''
  ##      iifname { "Mihomo" } accept comment "trusted interface"
  ##    '';
  #};
}
