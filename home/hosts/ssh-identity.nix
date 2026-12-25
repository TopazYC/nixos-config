{ config, osConfig, ... }:
let
  link = name: config.lib.file.mkOutOfStoreSymlink osConfig.sops.secrets.${name}.path;
in
{
  # Only links enter the home generation. The SSH client reads the current
  # generation of /run/secrets, including after an in-place key rotation.
  home.file.".ssh/id_ed25519".source = link "ssh_id";
  home.file.".ssh/id_ed25519.pub".source = link "ssh_id_pub";
}
