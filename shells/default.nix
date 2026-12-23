{ nixpkgs, system }:
{
  disk-tools = import ./disk-tools.nix { inherit nixpkgs system; };
}
