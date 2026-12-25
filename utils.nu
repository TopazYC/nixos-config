def repeat-str [s: string, n: int] {
  (1..$n | each { $s } | str join)
}

# ================= NixOS related =========================

def coral-target [] {
    # Only an explicit false from Nix permits recovery. Fetch/evaluation errors
    # and bad repository ciphertext must never select the offline system.
    let available = (^nix eval --json .#nixosConfigurations.Coral.config.coral.hasRepositorySecrets | from json)
    if $available == true { return "Coral" }
    if $available != false { error make { msg: "Cannot determine Coral secrets status" } }

    let file = "/var/lib/sops/coral.yaml"
    print --stderr "错误：锁定的 mysecrets 中缺少 secrets/coral.yaml。请先检查 flake.lock。"
    print --stderr $"警告：回退到 CoralInstall 会使用 ($file)，可能恢复旧密码、旧私钥和旧 SSH 授权。"
    if not (is-terminal --stdin) or not (is-terminal --stderr) {
        error make { msg: "没有交互终端，已取消回退。" }
    }
    if (input "确认本次使用旧密文？输入 Coral 确认，直接回车取消。Type Coral to proceed: ") != "Coral" {
        error make { msg: "已取消回退，未部署。" }
    }

    # Check the local host identity before scheduling a boot. Never collect stdout.
    ^sudo /run/current-system/sw/bin/env -i HOME=/var/empty SOPS_AGE_SSH_PRIVATE_KEY_FILE=/etc/ssh/ssh_host_ed25519_key /etc/profiles/per-user/Topaz/bin/sops decrypt $file out> /dev/null
    print --stderr $"警告：本次部署已选择 CoralInstall，使用本机密文 ($file)。"
    "CoralInstall"
}

export def nixos-switch [
    name: string
    mode: string
    verbosity: string
] {
    if $mode not-in ["switch" "boot"] {
        error make { msg: $"unsupported deployment mode '($mode)'; expected switch or boot" }
    }
    if $verbosity not-in ["normal" "debug"] {
        error make { msg: $"unsupported verbosity '($verbosity)'; expected normal or debug" }
    }

    print $"nixos-switch '($name)' in '($mode)' mode with '($verbosity)' verbosity..."
    print (repeat-str "=" 50)
    let debug_args = if $verbosity == "debug" {
        ["--show-trace" "--verbose" "--print-build-logs"]
    } else {
        []
    }
    let target = if $name == "Coral" { coral-target } else { $name }
    ^nh os $mode . --hostname $target --accept-flake-config ...$debug_args
}
