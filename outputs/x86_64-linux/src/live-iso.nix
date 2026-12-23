{ inputs, system, ... }:
let
  # Keep the installer independent of Fisher's hardware, secrets and Home Manager.
  live = inputs.nixpkgs.lib.nixosSystem {
    inherit system;
    modules = [
      "${inputs.nixpkgs}/nixos/modules/installer/cd-dvd/installation-cd-minimal.nix"
      ({ pkgs, ... }: {
        isoImage.edition = "live-niri";
        nix.settings.experimental-features = [
          "nix-command"
          "flakes"
        ];

        programs.niri = {
          enable = true;
          useNautilus = false;
        };
        hardware.graphics.enable = true;
        fonts.fontconfig.enable = true;
        fonts.packages = [ pkgs.noto-fonts-cjk-sans ];

        # Use the installer's autologin. Leave a shell on exit or GPU failure.
        programs.bash.loginShellInit = ''
          if [[ $- == *i* && $USER == nixos && $(tty) == /dev/tty1 && -z $WAYLAND_DISPLAY ]]; then
            niri-session
          fi
        '';

        environment.etc."niri/config.kdl".text = ''
          spawn-at-startup "foot"
          binds {
              Mod+Space { spawn "foot"; }
              Mod+Return { spawn "fuzzel"; }
              Mod+E { spawn "emacs"; }
              Mod+N { spawn "foot" "nmtui"; }
              Mod+Shift+Slash { show-hotkey-overlay; }
              Mod+Q repeat=false { close-window; }
              Mod+O repeat=false { toggle-overview; }
              Mod+H { focus-column-left; }
              Mod+J { focus-window-down; }
              Mod+K { focus-window-up; }
              Mod+L { focus-column-right; }
              Mod+Left { focus-column-left; }
              Mod+Right { focus-column-right; }
              Mod+Up { focus-workspace-up; }
              Mod+Down { focus-workspace-down; }
              Mod+F { maximize-column; }
              Ctrl+Alt+Delete { quit; }
          }
        '';

        environment.variables.EDITOR = "emacs -nw";
        environment.systemPackages = with pkgs; [
          emacs-pgtk
          foot
          fuzzel
          wl-clipboard
          btop
          fd
          fzf
          just
          nushell
          ripgrep
          tmux
        ];
      })
    ];
  };
in
{
  packages.live-iso = live.config.system.build.isoImage;
}
