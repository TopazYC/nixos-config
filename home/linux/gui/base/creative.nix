{
  lib,
  pkgs,
  pkgs-stable,
  pkgs-master,
  #pkgs-blender,
  ...
}:
{
  home.packages =
    with pkgs-stable;
    [
      # creative
      # gimp      # image editing, I prefer using figma in browser instead of this one
      inkscape # vector graphics
      # krita # digital painting
      # musescore # music notation
      # pkgs-master.orca-slicer # 3d printer slicer app
      # bambu-studio # bambu 3d printer slicer app
      # pkgs-blender.blender # 3d modeling
      # reaper # audio production
      # sonic-pi # music programming

      # 2d game design
      # aseprite # Animated sprite editor & pixel art tool

      # this app consumes a lot of storage, so do not install it currently
      # kicad     # 3d printing, electrical engineering

      # Astronomy
      # stellarium # See what you can see with your eyes, binoculars or a small telescope.
      # celestia # Real-time 3D simulation of space, travel throughout the solar system.

      # office suites live in home/linux/gui/base/office.nix
      # (modules.desktop.office.enable)
    ]
    ++ (lib.optionals pkgs.stdenv.hostPlatform.isx86_64 [
      # ldtk # A modern, versatile 2D level editor

      # live streaming: fetch Bilibili RTMP push address/key (works below the
      # 5000-follower threshold); pair with OBS custom RTMP server. Packaged in
      # overlays/bili-live-hime.
      pkgs.bili-live-hime
    ]);

  programs = {
    # live streaming
    obs-studio = {
      enable = pkgs.stdenv.hostPlatform.isx86_64;
      plugins = with pkgs.obs-studio-plugins; [
        # screen capture
        wlrobs
        # obs-ndi
        # obs-nvfbc
        # obs-teleport
        # obs-hyperion
        # droidcam-obs
        # obs-vkcapture
        obs-gstreamer
        input-overlay
        obs-multi-rtmp
        obs-source-clone
        # obs-shaderfilter
        # obs-source-record
        # obs-livesplit-one
        # looking-glass-obs
        # obs-vintage-filter
        # obs-command-source
        # obs-move-transition
        # obs-backgroundremoval
        # advanced-scene-switcher
        obs-pipewire-audio-capture
        obs-vaapi
        # obs-3d-effect
      ];
    };
  };
}
