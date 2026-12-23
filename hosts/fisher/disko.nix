{
  config,
  lib,
  pkgs,
  ...
}:

{
  # dbus-broker requires tmp.mount. Even a new alias for the same device
  # makes switch-to-configuration restart the mount and disconnect logind.
  system.preSwitchChecks.fisherTmpMount = lib.mkIf config.disko.enableConfig ''
    case "$2" in
      switch|test) ;;
      *) exit 0 ;;
    esac

    tmp_source() {
      ${lib.getExe pkgs.gawk} '$1 !~ /^#/ && $2 == "/tmp" { print $1, $3 }' "$1"
    }
    current=$(tmp_source /etc/fstab)
    incoming=$(tmp_source "$1/etc/fstab")
    if [[ "$current" != "$incoming" ]]; then
      echo "Changing /tmp ($current -> $incoming) can disconnect the system D-Bus."
      echo "Run 'just local boot' in nixos-config and reboot before switching."
      exit 1
    fi
  '';
}
