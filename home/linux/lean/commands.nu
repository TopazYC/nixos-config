const template = path self flake-template.nix

def lean-project-root [] {
    mut dir = $env.PWD
    loop {
        if (($dir | path join lean-toolchain) | path type) == file {
            return $dir
        }
        let parent = $dir | path dirname
        if $parent == $dir {
            error make {msg: "No lean-toolchain found in this directory or its parents"}
        }
        $dir = $parent
    }
}

# Create a project flake for nix develop without overwriting an existing one.
export def lean-init-flake [] {
    let target = lean-project-root | path join flake.nix
    if ($target | path type) != null {
        error make {msg: $"Already exists: ($target)"}
    }
    open --raw $template | save $target
    print $"Created ($target)"
}

# Start Nushell with the nearest project's Lean and Lake, keeping the current directory.
export def lean-shell [] {
    let root = lean-project-root
    let tmp = mktemp --directory
    try {
        cp $template ($tmp | path join flake.nix)
        open --raw ($root | path join lean-toolchain) | save ($tmp | path join lean-toolchain)
        ^nix shell $"path:($tmp)" --command nu
    } finally {
        rm --recursive $tmp
    }
}
