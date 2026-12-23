{
  lib,
  mylib,
  osConfig,
  pkgs,
  ...
}:
let
  # The Live session only needs the snapshot. Installed hosts can acquire Git
  # history later, without blocking Home Manager or checking out over edits.
  bootstrap = pkgs.writeShellApplication {
    name = "bootstrap-nixos-config";
    runtimeInputs = with pkgs; [
      coreutils
      findutils
      git
      openssh
      rsync
    ];
    text = ''
      repo="$HOME/nixos-config"
      [[ -d "$repo" && ! -L "$repo" && ! -e "$repo/.git" && ! -L "$repo/.git" ]] || exit 0
      work=$(mktemp -d "$HOME/.nixos-config.XXXXXXXX")
      trap 'rm -rf -- "$work"' EXIT
      export GIT_TERMINAL_PROMPT=0
      export GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes"
      remote=git@github.com:TopazYC/nixos-config.git
      if ! git clone --quiet https://github.com/TopazYC/nixos-config.git "$work/checkout"; then
        git clone --quiet "$remote" "$work/ssh"
        checkout="$work/ssh"
      else
        checkout="$work/checkout"
      fi
      git -C "$checkout" remote set-url origin "$remote"

      # Keep the deployed files (including the actual hardware scan) and any edits.
      [[ ! -e "$repo/.git" && ! -L "$repo/.git" ]] || exit 0
      rsync -r --ignore-existing --exclude=/.git "$checkout/" "$repo/"
      # Git flakes omit untracked files. Include snapshot files newer than origin
      # without staging their contents or picking up unrelated files in $HOME.
      find ${mylib.configSource} -type f -printf '%P\0' |
        git -C "$repo" --git-dir="$checkout/.git" --work-tree="$repo" \
          add -N -f --pathspec-from-file=- --pathspec-file-nul
      mv -Tn "$checkout/.git" "$repo/.git"
    '';
  };
in
{
  home.activation.seedDesktopConfig =
    lib.hm.dag.entryBetween [ "installTuiosCodexIntegration" ] [ "writeBoundary" ]
      ''
        run ${pkgs.coreutils}/bin/mkdir -m 0700 -p "$HOME/.codex"
        repo="$HOME/nixos-config"
        if [[ ! -L "$repo" && ! -e "$repo/.git" && ! -L "$repo/.git" ]]; then
          run ${pkgs.rsync}/bin/rsync -r --perms --chmod=u+rwX --ignore-existing \
            ${mylib.configSource}/ "$repo/"
        fi
      '';

  systemd.user = lib.mkIf osConfig.disko.enableConfig {
    services.bootstrap-nixos-config = {
      Unit = {
        Description = "Complete the deployed NixOS configuration with Git history";
        ConditionPathExists = "!%h/nixos-config/.git";
      };
      Service = {
        Type = "oneshot";
        ExecStart = lib.getExe bootstrap;
        TimeoutStartSec = "5min";
      };
    };
    timers.bootstrap-nixos-config = {
      Unit.Description = "Retry the initial NixOS checkout after offline deployment";
      Timer = {
        OnStartupSec = "30s";
        OnUnitInactiveSec = "15min";
      };
      Install.WantedBy = [ "timers.target" ];
    };
  };
}
