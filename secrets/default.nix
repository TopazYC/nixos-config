{
  config,
  lib,
  myvars,
  pkgs,
  sops-nix,
  mysecrets,
  ...
}:
let
  # Only installed Fisher imports this module. Live and Coral keep their own login setup.
  passwordFromSops = name: {
    hashedPassword = lib.mkForce null;
    hashedPasswordFile = config.sops.secrets.${name}.path;
  };
  noaccess = {
    mode = "0000";
    owner = "root";
  };
  high_security = {
    mode = "0500";
    owner = "root";
  };
  user_readable = {
    mode = "0500";
    owner = "Topaz";
  };
in
{
  imports = [ sops-nix.nixosModules.sops ];

  users.users.${myvars.username} = passwordFromSops "host_user_password_hash";
  users.users.root = passwordFromSops "host_root_password_hash";

  sops = {
    age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
    environment = {
      SOPS_AGE_SSH_PRIVATE_KEY_FILE = "/etc/ssh/ssh_host_ed25519_key";
    };

    # temporarily
    # validateSopsFiles = false;
  };
  sops.secrets = {
    "host_user_password_hash" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      neededForUsers = true;
    };
    "host_root_password_hash" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      neededForUsers = true;
    };
    "github_id" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      path = "/home/Topaz/.ssh/github_id";
    }
    // user_readable;
    "github_id_pub" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      path = "/home/Topaz/.ssh/github_id.pub";
    }
    // user_readable;
    "github_sign" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      path = "/home/Topaz/.ssh/github_sign";
    }
    // user_readable;
    "github_sign_pub" = {
      sopsFile = "${mysecrets}/secrets/fisher.yaml";
      path = "/home/Topaz/.ssh/github_sign.pub";
    }
    // user_readable;
  };
}
