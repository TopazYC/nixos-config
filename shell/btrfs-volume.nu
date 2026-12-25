# All three operations share the same top-level mount and cleanup.
def recompress-all [mount: path, include_tmp: bool] {
  if $include_tmp and ($env.XDG_RUNTIME_DIR? | is-empty) {
    error make {msg: 'XDG_RUNTIME_DIR is required for reports outside /tmp'}
  }
  let targets = (['@home' '@persistent' '@root' '@nix/var' '@tmp' '@snapshots' '@nix/store']
    | where { |name| $include_tmp or $name != '@tmp' }
    | each { |name| {path: ($mount | path join $name), temporary: ($name == '@tmp')} })

  # These directories may only be accessible as root. Check the full list first.
  let missing = ($targets | where { |t| (sudo test -d $t.path | complete).exit_code != 0 })
  if ($missing | is-not-empty) {
    error make {msg: $"Missing Btrfs targets: ($missing | get path | str join ', ')"}
  }
  for target in $targets {
    let overrides = if $target.temporary { {TMPDIR: $env.XDG_RUNTIME_DIR} } else { {} }
    with-env $overrides { just btrfs-recompress $target.path }
  }
}

def cleanup [mount: path] {
  match (mountpoint -q -- $mount | complete).exit_code {
    0 => {
      try {
        sudo umount -- $mount
      } catch {
        error make {msg: $"Could not unmount ($mount). Unmount it before removing the directory."}
      }
    }
    32 => {} # The mount failed or was already unmounted.
    _ => { error make {msg: $"Could not check mount status of ($mount)"} }
  }
  # Never recurse here. Only an empty directory may be removed.
  rm --permanent $mount
}

def main [mode: string, tmp_mode: string = 'skip-tmp'] {
  if $mode not-in ['stats' 'store' 'all'] or $tmp_mode not-in ['skip-tmp' 'include-tmp'] {
    print -e 'Usage: btrfs-volume.nu stats|store|all [skip-tmp|include-tmp]'
    exit 2
  }
  let options = if $mode == 'stats' { 'ro,subvolid=5' } else { 'rw,subvolid=5' }
  let compsize = if $mode == 'stats' { which compsize | where type == external | get path.0 }
  let volumes = (findmnt --json --types btrfs --output UUID,SOURCE,FS-OPTIONS --mountpoint /nix
    | from json
    | get filesystems)
  if ($volumes | length) != 1 or ($volumes.0.uuid | is-empty) {
    error make {msg: 'Expected one Btrfs UUID for /nix'}
  }

  let mount = (mktemp -d -t btrfs-volume.XXXXXXXX)
  try {
    sudo mount -t btrfs -o $options $"UUID=($volumes.0.uuid)" $mount
    match $mode {
      'stats' => {
        print ($volumes | select source fs-options)
        sudo $compsize -b $mount
      }
      'store' => { just btrfs-recompress ($mount | path join '@nix/store') }
      'all' => { recompress-all $mount ($tmp_mode == 'include-tmp') }
    }
    # Consume the last external command's stream before unmounting.
    null
  } finally {
    cleanup $mount
  }
}
