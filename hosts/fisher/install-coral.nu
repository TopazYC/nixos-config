# Fisher Live supplies trusted store paths, devices and a private work directory.
def fail [message: string] {
  error make {msg: $"Coral: ($message)"}
}

def check-partition [devices: table, link: path] {
  let label = ($link | path basename)
  let matches = ($devices | where partlabel == $label)
  if ($matches | length) != 1 { fail $"expected exactly one partition named ($label)" }

  let part = $matches.0
  let dev = $part.path
  if ($link | path expand --strict) != $dev { fail $"unexpected device behind ($link)" }
  if $part.type != 'part' { fail $"($dev) is not a partition" }
  if ($part.pkname | is-empty) or ($part.partuuid | is-empty) or $part.size <= 0 {
    fail $"missing partition details for ($dev)"
  }
  # Depending on util-linux, an unused device can have [] or [null].
  if ($part.mountpoints | compact | is-not-empty) { fail $"($dev) is in use" }
  let signatures = (wipefs --no-act --json --output TYPE $dev | from json | get signatures)
  if ($signatures | is-not-empty) {
    fail $"($dev) already has a signature: ($signatures | get type | str join ', '). Use unformatted partitions."
  }
  $part
}

def check-targets [] {
  udevadm settle
  # Both checks must see the same inventory, including other disks with matching labels.
  let devices = (lsblk --json --list --bytes --paths --output PATH,TYPE,PKNAME,PARTLABEL,PARTUUID,PARTTYPE,SIZE,MOUNTPOINTS
    | from json
    | get blockdevices)
  let esp = (check-partition $devices $env.esp)
  let root = (check-partition $devices $env.root)
  if $esp.pkname != $root.pkname { fail 'partitions must be on the same drive' }
  if $esp.parttype != 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b' {
    fail 'set NixOS-EFI to the EFI System Partition type'
  }
  if ('/mnt' | path type) == 'symlink' { fail '/mnt is a symlink' }
  if ('/mnt' | path exists) and (mountpoint -q /mnt | complete).exit_code != 32 {
    fail '/mnt is in use or its mount status could not be determined'
  }
  [$esp $root] | select path size partlabel partuuid pkname | update size { into filesize }
}

def build-system [work: path] {
  let source = ($work | path join source)
  cp --recursive --no-dereference $env.configSource $source
  let hardware = ($source | path join hosts coral hardware-configuration.nix)
  if ($hardware | path type) != 'file' { fail 'missing hardware configuration in snapshot' }
  let generated = (nixos-generate-config --show-hardware-config --no-filesystems)
  if ($generated | is-empty) { fail 'empty hardware configuration' }
  $generated | save --force $hardware
  print 'Building Coral for this machine before formatting any partitions.'
  let link = ($work | path join system)
  nix build --no-update-lock-file --out-link $link $"path:($source)#nixosConfigurations.CoralInstall.config.system.build.toplevel"
  $link | path expand --strict
}

def --wrapped main [...args: string] {
  let bundle = match $args {
    [_] => '/run/ventoy/provision/coral'
    [_, '--provision', $dir] if $dir != '' => $dir
    _ => null
  }
  if $bundle == null or $args.0 not-in ['--static' '--auto-hardware'] {
    fail 'usage: install-coral-nu (--static | --auto-hardware) [--provision DIR]'
  }
  if not (is-admin) { fail 'run with sudo' }
  if ('/sys/firmware/efi/efivars' | path type) != 'dir' { fail 'boot Fisher Live in UEFI mode' }
  let work = $env.CORAL_WORK
  let targets = (check-targets)
  let system = if $args.0 == '--static' { $env.staticSystem } else { build-system $work }
  if (which ($system | path join bin switch-to-configuration) | is-empty) { fail 'missing Coral system' }

  coral-provision unlock $bundle $work
  print $"Installing ($system)"
  # Avoid terminal-width truncation of the identifiers used for confirmation.
  for part in $targets {
    print $"($part.path)  ($part.size)  ($part.partlabel)  PARTUUID=($part.partuuid)"
  }
  print 'Format NixOS-EFI as FAT32 and NixOS as Btrfs, then install Coral on these partitions.'
  if (input 'Type Coral to proceed: ') != 'Coral' { fail 'cancelled' }
  if (check-targets) != $targets { fail 'targets changed' }
  disko-format-mount
  mountpoint -q /mnt
  coral-provision install $work /mnt
  rm --permanent ($work | path join installer.key)
  ^$env.installer --system $system --substituters '' --no-channel-copy --no-root-passwd
}
