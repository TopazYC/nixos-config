{
  config,
  lib,
  llm-agents,
  myvars,
  pkgs,
  ...
}:
{
  # The installer can replace the hardware scan without changing the disk layout.
  imports = [
    ../../modules/nixos/partlabel-btrfs.nix
    ./hardware-configuration.nix
    ./pku.nix
    ./secrets.nix
  ];

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  networking.hostName = "Coral";
  networking.networkmanager.enable = true;
  networking.firewall.enable = true;

  system.stateVersion = "25.11";
  time.timeZone = "Asia/Shanghai";
  i18n.defaultLocale = "en_US.UTF-8";

  nix.settings = {
    substituters = [
      "https://mirrors.tuna.tsinghua.edu.cn/nix-channels/store"
      "https://cache.nixos.org"
    ];
    experimental-features = [
      "nix-command"
      "flakes"
    ];
  };
  nixpkgs.config.allowUnfree = true;
  boot.kernelPackages = pkgs.linuxPackages_latest;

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
      [features]
      tui_extensions_statusline = true

      [mcp_servers.ccusage]
      command = "${lib.getExe ccusage}"
      args = ["codex", "statusline", "--mcp"]

      [tui]
      status_line_provider = { server = "ccusage", tool = "ccusage_codex_statusline" }
    '';

  services.openssh = {
    ports = [ 35555 ];
    settings = {
      PermitEmptyPasswords = false;
      KbdInteractiveAuthentication = false;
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
