{
  config,
  osConfig,
  pkgs,
  ...
}:
{
  imports = [
    ../linux/gui.nix
    ../linux/ai
    ./seed-config.nix
    ./ssh-identity.nix
  ];

  home.homeDirectory = "/home/${config.home.username}";
  home.sessionVariables.BROWSER = "microsoft-edge";
  home.packages = [ pkgs.ssh-to-age ];
  # Let Home Manager create .ssh as the user, after sops-nix has installed the keys.
  home.file.".ssh/github_id".source =
    config.lib.file.mkOutOfStoreSymlink osConfig.sops.secrets.github_id.path;
  home.file.".ssh/github_id.pub".source =
    config.lib.file.mkOutOfStoreSymlink osConfig.sops.secrets.github_id_pub.path;
  programs.microsoft-edge.enable = true;
  modules.static.enable = false;

  modules.desktop = {
    camera.enable = false;
    gaming.enable = false;
    music.enable = false;
    niri.enable = true;
    office.enable = false;
    tencentChat.enable = false;
  };

  xdg.configFile."niri/niri-hardware.kdl".text = "// Coral-specific input and output settings.\n";

  programs.git = {
    enable = true;
    settings = {
      user.name = "TopazYC";
      user.email = "ycroaker@gmail.com";
      init.defaultBranch = "main";
      push.autoSetupRemote = true;
      pull.rebase = false;
    };
  };
}
