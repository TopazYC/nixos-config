{
  config,
  pkgs,
  ...
}:
{
  imports = [
    ../linux/gui.nix
    ../linux/ai
    ./seed-config.nix
  ];

  home.homeDirectory = "/home/${config.home.username}";
  home.sessionVariables.BROWSER = "microsoft-edge";
  home.packages = [ pkgs.ssh-to-age ];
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
