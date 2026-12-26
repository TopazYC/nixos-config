{
  inputs,
  lib,
  mylib,
  myvars,
  genSpecialArgs,
  system,
  ...
}@args:
let
  # The upstream platform filter forces every package, including autolith's
  # network fetch. Use the lazy overlay with the same pinned package set.
  inherit (inputs) llm-agents;
  agentPkgs = import llm-agents.inputs.nixpkgs { inherit system; };
  coral =
    install:
    mylib.nixosSystem (
      args
      // {
        specialArgs =
          genSpecialArgs system
          // lib.optionalAttrs install {
            llm-agents = llm-agents // {
              packages.${system} = (llm-agents.overlays.shared-nixpkgs agentPkgs agentPkgs).llm-agents;
            };
          };
        nixos-modules =
          (map mylib.relativeToRoot [
            "modules/nixos/desktop.nix"
            "hosts/coral"
          ])
          ++ [ { coral.install = install; } ];
        home-modules = [ (mylib.relativeToRoot "home/hosts/coral.nix") ];
      }
    );
  pkgs = inputs.nixpkgs.legacyPackages.${system};
in
{
  nixosConfigurations = {
    Coral = coral false;
    CoralInstall = coral true;
  };

  packages.coral-provision = pkgs.writeShellApplication {
    name = "coral-provision";
    runtimeInputs = with pkgs; [
      age
      coreutils
      mkpasswd
      openssh
      sops
    ];
    text = ''
      exec ${lib.getExe pkgs.python3} -I ${../../../hosts/coral/provision.py} "$@"
    '';
  };
}
