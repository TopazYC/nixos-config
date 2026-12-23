def measure [compsize: path, target: path] {
  let result = (^sudo $compsize -bx $target | complete)
  if $result.exit_code == 0 {
    print -e -n $result.stderr
    return $result.stdout
  }
  let message = ($result.stderr | str trim)
  if ($result.exit_code == 1) and ($message in ['No files.' 'All empty or still-delalloced files.']) {
    return ''
  }
  error make {msg: $"compsize failed with exit code ($result.exit_code): ($message)"}
}

def main [target: path] {
  let target = ($target | path expand --strict)
  let filesystem = (^findmnt --noheadings --output FSTYPE --target $target | str trim)
  if $filesystem != 'btrfs' {
    error make {msg: $"Target is not on Btrfs: ($target)"}
  }

  let compsize = (which compsize | where type == external | get --optional 0.path)
  if $compsize == null {
    error make {msg: 'compsize is required. Run this script with just btrfs-recompress.'}
  }

  let report_dir = (^mktemp -d | str trim)
  let before_file = ($report_dir | path join 'before.txt')
  let after_file = ($report_dir | path join 'after.txt')
  print $"Target: ($target)"
  print $"Reports: ($report_dir)"

  print 'Before recompression'
  ^sudo btrfs filesystem sync $target
  let before = (measure $compsize $target)
  if $before == '' {
    print 'No allocated file extents to recompress.'
    return
  }
  $before | save $before_file
  print $before
  ^df -B1 $target

  print 'Recompressing with zstd:3'
  ^sudo btrfs filesystem defragment -r -czstd -L 3 -f $target
  ^sudo btrfs filesystem sync $target

  print 'After recompression'
  let after = (measure $compsize $target)
  $after | save $after_file
  print $after
  ^df -B1 $target

  let comparison = (^diff -u $before_file $after_file | complete)
  if $comparison.exit_code > 1 {
    error make {msg: $comparison.stderr}
  }
  if $comparison.exit_code == 1 {
    print -n $comparison.stdout
  } else {
    print 'No change in the compsize report.'
  }
}
