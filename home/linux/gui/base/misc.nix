{
  config,
  lib,
  pkgs,
  ...
}:
{
  options.modules.desktop = {
    music.enable = lib.mkEnableOption "the Go MusicFox music player";
    tencentChat.enable = lib.mkEnableOption "sandboxed WeChat and QQ" // {
      default = true;
    };
  };

  config = {
    home.packages =
      with pkgs;
      [
        # GUI apps
        # e-book viewer(.epub/.mobi/...)
        # do not support .pdf
        foliate

        # KDE 归档管理器: 不解压就能浏览压缩包内容, 也可以只解压选中的文件.
        # NOTE: 必须用 kdePackages.ark; 顶层的 pkgs.ark 是 Posit 的 R kernel,
        # 名字相同但完全是另一个程序(装错会让 thunar-archive-plugin 失效).
        kdePackages.ark

        # Remote desktop clients
        remmina
        freerdp # required by remmina
        tigervnc
      ]
      ++ lib.optional config.modules.desktop.music.enable go-musicfox
      ++ lib.optionals config.modules.desktop.tencentChat.enable [
        nixpaks.qq
        bwraps.wechat
      ];

    # allow fontconfig to discover fonts and configurations installed through home.packages
    # Install fonts at system-level, not user-level
    fonts.fontconfig.enable = false;
  };
}
