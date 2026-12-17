{ mylib, pkgs, ... }:
{
  # wayland related
  home.sessionVariables = {
    "NIXOS_OZONE_WL" = "1"; # for any ozone-based browser & electron apps to run on wayland
    "MOZ_ENABLE_WAYLAND" = "1"; # for firefox to run on wayland
    "MOZ_WEBRENDER" = "1";
    # enable native Wayland support for most Electron apps
    "ELECTRON_OZONE_PLATFORM_HINT" = "auto";
    # misc
    "_JAVA_AWT_WM_NONREPARENTING" = "1";
    "QT_WAYLAND_DISABLE_WINDOWDECORATION" = "1";
    # NOTE: do NOT force SDL_VIDEODRIVER=wayland globally. Several native
    # Linux games ship their own SDL2 built WITHOUT the Wayland backend
    # (e.g. Don't Starve Together's bin64/lib64/libSDL2-2.0.so.0 has zero
    # wayland symbols). Forcing wayland makes them abort at startup with:
    #   Unable to initialize SDL: wayland,x11 not available
    # Let SDL auto-detect, or override per game in Steam launch options.
    "GDK_BACKEND" = "wayland";
    "XDG_SESSION_TYPE" = "wayland";
  };

  home.packages = with pkgs; [
    wl-clipboard # copying and pasting
    hyprpicker # color picker
    brightnessctl
    # audio
    alsa-utils # provides amixer/alsamixer/...
    # screen recording
    wf-recorder # screen recording

    virt-viewer # vnc connect to the libvirt VMs

    # Thunar 的 wrapper 只把 exo 塞进它自己的 PATH, 所以从 Thunar 里点
    # "Open Terminal Here" 能跑 exo-open, 但终端里敲却找不到. 这里也装一份,
    # 方便在终端直接复现/验证 (exo-open --launch TerminalEmulator).
    xfce4-exo
  ];

  # Thunar 的自定义动作 "Open Terminal Here" 执行的是:
  #   exo-open --working-directory %f --launch TerminalEmulator
  # exo 4.20 解析 category 时 (PATH 里没有 xfce4-mime-helper 的话) 会读
  # ~/.config/xfce4/helpers.rc, 找不到就报:
  #   Failed to launch preferred application for category TerminalEmulator
  # 所以在这里指定默认终端.
  # 注意: exo 读取时会自己给内容前面拼一行 "[Default]", 这里不能再写段头,
  # 否则 GLib 会因重复的组名解析失败.
  xdg.configFile."xfce4/helpers.rc".text = ''
    TerminalEmulator=foot
  '';

  # Emergency session-menu fallback; the normal flow uses Noctalia's session panel.
  programs.wlogout.enable = true;

  # auto mount usb drives
  services = {
    udiskie.enable = true;
    # syncthing.enable = true;
  };
}
