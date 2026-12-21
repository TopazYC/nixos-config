{
  inputs.lean4-nix.url = "github:lenianiva/lean4-nix";
  inputs.nixpkgs.follows = "lean4-nix/nixpkgs";

  outputs =
    { lean4-nix, nixpkgs, ... }:
    let
      forSystems = nixpkgs.lib.genAttrs [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      packages = forSystems (
        system:
        import nixpkgs {
          inherit system;
          overlays = [ (lean4-nix.readToolchainFile ./lean-toolchain) ];
        }
      );
    in
    {
      packages = forSystems (system: {
        default = packages.${system}.lean.lean-all;
      });
      devShells = forSystems (system: {
        default = packages.${system}.mkShell {
          packages = [ packages.${system}.lean.lean-all ];
        };
      });
    };
}
