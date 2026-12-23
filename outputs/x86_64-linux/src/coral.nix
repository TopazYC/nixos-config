{
  inputs,
  lib,
  mylib,
  myvars,
  system,
  genSpecialArgs,
  ...
}@args:
{
  nixosConfigurations.Coral = mylib.nixosSystem (
    args
    // {
      nixos-modules = map mylib.relativeToRoot [
        "modules/nixos/desktop.nix"
        "hosts/coral"
      ];
      home-modules = [ (mylib.relativeToRoot "home/hosts/coral.nix") ];
    }
  );
}
