{
  config,
  lib,
  myvars,
  pkgs,
  ...
}:
let
  role = config.modules.resticBackup.role;
  user = myvars.username;
  home = config.users.users.${user}.home;
  # Each name selects ~/NAME on Fisher and a separate ~/Backup/NAME repository on Coral.
  folders = [ "Garden" ];
  destination = "${home}/Backup";
  password = "${home}/.local/share/restic/coral-password";
  profileNames = map lib.toLower folders;
  # Keep initialization out of read/restore commands. Restic exits 10 only
  # when the repository is missing. Authentication and transport errors fail.
  prepare = pkgs.writeShellScript "prepare-coral-restic" ''
    set -eu
    test -d "$1" || { echo "Missing backup directory: $1" >&2; exit 1; }
    export RESTIC_REPOSITORY="$2" RESTIC_PASSWORD_FILE=${lib.escapeShellArg password}
    ${lib.getExe pkgs.restic} -o sftp.args=-oBatchMode=yes cat config --no-lock >/dev/null || {
      status=$?
      if [ "$status" -ne 10 ]; then exit "$status"; fi
      exec ${lib.getExe pkgs.restic} -o sftp.args=-oBatchMode=yes init
    }
  '';
  profile =
    folder:
    let
      name = lib.toLower folder;
      source = "${home}/${folder}";
      repository = "sftp:coral:${destination}/${folder}";
      arguments = lib.escapeShellArgs [
        source
        repository
      ];
    in
    lib.nameValuePair name {
      inherit repository;
      password-file = password;
      option = [ "sftp.args=-oBatchMode=yes" ];
      lock = "${home}/.local/share/restic/coral-${name}.lock";
      backup = {
        source = [ source ];
        run-before = [ "${prepare} ${arguments}" ];
      };
    };
  profiles = (pkgs.formats.json { }).generate "coral-restic-profiles.json" {
    version = "2";
    global.restic-binary = lib.getExe pkgs.restic;
    profiles = lib.listToAttrs (map profile folders);
    groups.daily = {
      profiles = profileNames;
      # With 0.33.1, continuing can hide a failed profile from systemd.
      continue-on-error = false;
    };
  };
in
{
  options.modules.resticBackup.role = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.enum [
        "sender"
        "receiver"
      ]
    );
    default = null;
    description = "Send home folders to Coral or prepare its Restic repository directories.";
  };

  config = lib.mkMerge [
    (lib.mkIf (role != null) {
      assertions = [
        {
          assertion =
            lib.all (folder: builtins.match "[A-Za-z][A-Za-z0-9_-]*" folder != null) folders
            && lib.length (lib.unique profileNames) == lib.length folders
            && !(lib.elem "daily" profileNames);
          message = "Use distinct home folder names for Restic profiles (letters, digits, _ or -). The group name daily is reserved.";
        }
      ];
    })

    (lib.mkIf (role == "receiver") {
      systemd.tmpfiles.rules = map (path: "d ${path} :0700 ${user} users -") (
        [ destination ] ++ map (folder: "${destination}/${folder}") folders
      );
    })

    (lib.mkIf (role == "sender" && folders != [ ]) {
      environment.systemPackages = [ pkgs.resticprofile ];
      environment.etc."resticprofile/profiles.json".source = profiles;

      # NixOS owns the one timer. resticprofile runs all members in order.
      systemd.timers.resticprofile-daily = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnCalendar = "*-*-* 22:00:00";
          Persistent = true;
        };
      };
      systemd.services.resticprofile-daily = {
        description = "Back up Fisher home folders to Coral";
        wants = [ "network-online.target" ];
        after = [
          "network-online.target"
          "home-manager-${user}.service"
        ];
        path = [ config.programs.ssh.package ];
        serviceConfig = {
          Type = "oneshot";
          User = user;
          UMask = "0077";
          PrivateTmp = true;
          ExecStart = "${lib.getExe pkgs.resticprofile} --config ${profiles} daily.backup";
        };
      };
    })
  ];
}
