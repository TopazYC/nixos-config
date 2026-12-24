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
  coral =
    install:
    mylib.nixosSystem (
      args
      // {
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
