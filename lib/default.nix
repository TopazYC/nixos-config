{ lib, ... }:
{
  nixosSystem = import ./nixosSystem.nix;

  attrs = import ./attrs.nix { inherit lib; };

  relativeToRoot = lib.path.append ../.;
  # A working flake for offline deployment. Do not copy the Git database,
  # unrelated checkout files, password files, or private flake inputs.
  configSource = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../flake.nix
      ../flake.lock
      ../assets
      ../hardening
      ../home
      ../hosts
      ../lib
      ../modules
      ../outputs
      ../overlays
      ../secrets/default.nix
      ../shell
      ../shells
      ../vars
      ../justfile
      ../utils.nu
    ];
  };
  scanPaths =
    path:
    builtins.map (f: (path + "/${f}")) (
      builtins.attrNames (
        lib.attrsets.filterAttrs (
          path: _type:
          (_type == "directory") || ((path != "default.nix") && (lib.strings.hasSuffix ".nix" path))
        ) (builtins.readDir path)
      )
    );
}
