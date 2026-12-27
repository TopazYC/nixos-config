# just is a command runner, Justfile is very similar to Makefile, but simpler.

# Use nushell for shell commands
# To use this justfile, you need to enter a shell with just & nushell installed:
# 
#   nix shell nixpkgs#just nixpkgs#nushell
set shell := ["nu", "-c"]

utils_nu := absolute_path("utils.nu")

############################################################################
#
#  Common commands(suitable for all machines)
#
############################################################################

# List all the just commands
default:
    @just --list

# Run eval tests
[group('nix')]
test:
  nix eval .#evalTests --show-trace --print-build-logs --verbose

# Evaluate a NixOS host configuration without building it.
[group('nix')]
eval-host host:
  nix eval $".#nixosConfigurations.{{host}}.config.system.build.toplevel.drvPath" --raw --show-trace

# Build a NixOS host system closure without changing the current system.
[group('nix')]
build-host host:
  nix build $".#nixosConfigurations.{{host}}.config.system.build.toplevel" --no-link --print-build-logs

# Build a MicroVM runner locally. Deploy it with microvm-deploy so the closure is copied remotely.
# [group('nix')]
# build-microvm guest:
# nix build $".#nixosConfigurations.{{guest}}.config.microvm.declaredRunner" --no-link --print-build-logs

# Update all the flake inputs
[group('nix')]
up:
  nix flake update --commit-lock-file

# Update specific input
# Usage: just upp nixpkgs
[group('nix')]
upp input:
  nix flake update {{input}} --commit-lock-file

# List all generations of the system profile
[group('nix')]
history:
  nix profile history --profile /nix/var/nix/profiles/system

# Open a nix shell with the flake
[group('nix')]
repl:
  nix repl -f flake:nixpkgs

# remove all old generations
# on darwin, you may need to switch to root user to run this command
[group('nix')]
clean:
  # Wipe out NixOS's history
  sudo nix profile wipe-history --profile /nix/var/nix/profiles/system
  # Wipe out home-manager's history
  nix profile wipe-history --profile $"($env.XDG_STATE_HOME)/nix/profiles/home-manager"

# Garbage collect all unused nix store entries
[group('nix')]
gc:
  # garbage collect all unused nix store entries(system-wide)
  sudo nix-collect-garbage --delete-older-than 7d
  # garbage collect all unused nix store entries(for the user - home-manager)
  # https://github.com/NixOS/nix/issues/8508
  nix-collect-garbage --delete-older-than 7d

# Enter a shell session which has all the necessary tools for this flake
[linux]
[group('nix')]
shell:
  nix shell nixpkgs#git nixpkgs#neovim
  # nixpkgs#colmena

[group('nix')]
fmt:
  # format the nix files in this repo
  # (use external find so symlinked dirs like the `result` build output are not followed)
  ^find . -name '*.nix' -not -path './.git/*' | lines | each { |it| nixfmt $it | ignore }

# Show all the auto gc roots in the nix store
[group('nix')]
gcroot:
  ls -al /nix/var/nix/gcroots/auto/

# Verify all the store entries
# Nix Store can contains corrupted entries if the nix store object has been modified unexpectedly.
# This command will verify all the store entries,
# and we need to fix the corrupted entries manually via `sudo nix store delete <store-path-1> <store-path-2> ...`
[group('nix')]
verify-store:
  nix store verify --all

# Repair Nix Store Objects
[group('nix')]
repair-store *paths:
  nix store repair {{paths}}

# Update all Nixpkgs inputs
[group('nix')]
up-nix:
  nix flake update --commit-lock-file nixpkgs-stable nixpkgs-master nixpkgs-darwin nixpkgs-patched

# override nixpkgs's commit hash
[group('nix')]
override-pkgs hash:
  nix flake update --commit-lock-file nixpkgs --override-input nixpkgs github:NixOS/nixpkgs/{{hash}}

############################################################################
#
#  NixOS Desktop related commands
#
############################################################################

# Deploy the nixosConfiguration by hostname match
[linux]
[group('homelab')]
local mode="switch" verbosity="normal":
  #!/usr/bin/env nu
  use {{utils_nu}} *;
  nixos-switch (hostname) {{mode}} {{verbosity}}

# Build and deploy on the lowercase SSH alias, e.g. just remote Coral [switch|boot]
[linux]
[group('homelab')]
remote $host $mode="switch":
  #!/usr/bin/env -S nu -n
  if $env.host !~ '^[A-Za-z0-9][A-Za-z0-9-]*$' {
    error make {msg: "Expected a flake host name such as Coral"}
  }
  if $env.mode not-in ["switch" "boot"] {
    error make {msg: "Expected switch or boot"}
  }
  let target = $env.host | str lowercase
  ^nixos-rebuild $env.mode --flake $".#($env.host)" --build-host $target --target-host $target --ask-sudo-password

# Deploy the niri nixosConfiguration by hostname match
# [linux]
# [group('desktop')]
# niri mode="switch" verbosity="normal":
# #!/usr/bin/env nu
# use {{utils_nu}} *;
# nixos-switch $"(hostname)-niri" {{mode}} {{verbosity}}

# =================================================
#
# Other useful commands
#
# =================================================

[group('common')]
path:
   $env.PATH | split row ":"

[group('common')]
trace-access app *args:
  strace -f -t -e trace=file {{app}} {{args}} | complete | $in.stderr | lines | find -v -r "(/nix/store|/newroot|/proc)" | parse --regex '"(/.+)"' | sort | uniq

[linux]
[group('common')]
penvof pid:
  sudo cat $"/proc/($pid)/environ" | tr '\0' '\n'

# Recompress existing Btrfs data with zstd:3 and compare disk usage.
[linux]
[group('common')]
btrfs-recompress $target:
  ^nix shell nixpkgs#compsize -c nu shell/btrfs-recompress.nu $env.target

# Optionally recompress /tmp and keep the reports outside it.
[linux]
[group('common')]
btrfs-recompress-tmp:
  with-env { TMPDIR: $env.XDG_RUNTIME_DIR } { ^just btrfs-recompress /tmp }

# Recompress the Nix store through a temporary writable mount.
[linux]
[group('common')]
btrfs-recompress-store:
  ^bash shell/btrfs-volume.sh store

# Report compression of file extents across the Btrfs volume.
[linux]
[group('common')]
btrfs-compression-stats:
  ^nix shell nixpkgs#compsize -c bash shell/btrfs-volume.sh stats

# Recompress Fisher's writable data subvolumes, skipping swap.
[linux]
[group('common')]
btrfs-recompress-all $tmp_mode="skip-tmp":
  ^bash shell/btrfs-volume.sh all $env.tmp_mode

# Same volume operations with the Nushell implementation.
[linux]
[group('common')]
btrfs-compression-stats-nu:
  ^nix shell nixpkgs#compsize -c nu --no-config-file shell/btrfs-volume.nu stats

[linux]
[group('common')]
btrfs-recompress-store-nu:
  ^nu --no-config-file shell/btrfs-volume.nu store

[linux]
[group('common')]
btrfs-recompress-all-nu $tmp_mode="skip-tmp":
  ^nu --no-config-file shell/btrfs-volume.nu all $env.tmp_mode

# Remove all reflog entries and prune unreachable objects
[group('git')]
ggc:
  git reflog expire --expire-unreachable=now --all
  git gc --prune=now

# Amend the last commit without changing the commit message
[group('git')]
game:
  git commit --amend -a --no-edit

[linux]
[group('services')]
list-inactive:
  systemctl list-units -all --state=inactive

[linux]
[group('services')]
list-failed:
  systemctl list-units -all --state=failed

[linux]
[group('services')]
list-systemd:
  systemctl list-units systemd-*


# =================================================
#
# GitHub CLI + Nixpkgs Review via Github Action
# https://github.com/ryan4yin/nixpkgs-review-gha
#
# =================================================

[group('github')]
gh-login:
  gh auth login -h github.com --skip-ssh-key --git-protocol ssh

# Run nixpkgs-review for PR
[group('nixpkgs')]
pkg-review pr:
  gh workflow run review.yml --repo ryan4yin/nixpkgs-review-gha -f x86_64-darwin=no -f post-result=true -f pr={{pr}}

# Run package tests for PR
[group('nixpkgs')]
pkg-test pr pname:
  gh workflow run review.yml --repo ryan4yin/nixpkgs-review-gha -f x86_64-darwin=no -f post-result=true -f pr={{pr}} -f extra-args="-p {{pname}}.passthru.tests"

# View the summary of a workflow
[group('nixpkgs')]
pkg-summary:
  gh workflow view review.yml --repo ryan4yin/nixpkgs-review-gha
