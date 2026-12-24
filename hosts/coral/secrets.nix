{
  config,
  lib,
  mysecrets,
  myvars,
  pkgs,
  sops-nix,
  ...
}:
let
  source = "${mysecrets}/secrets/coral.yaml";
  # The Live closure must not even evaluate the private input. Until enrollment
  # is committed and pinned, normal rebuilds keep using the installed ciphertext.
  external = config.coral.install || !(builtins.pathExists source);
  password = name: {
    hashedPassword = lib.mkForce null;
    hashedPasswordFile = config.sops.secrets.${name}.path;
  };
  github = {
    owner = myvars.username;
    mode = "0400";
  };
in
{
  imports = [ sops-nix.nixosModules.sops ];
  options.coral.install = lib.mkEnableOption "the offline Coral installation closure";

  config = {
    users.users.${myvars.username} = password "host_user_password_hash";
    users.users.root = password "host_root_password_hash";

    # Reject a Fisher-only draft or an installer copy before activation.
    system.checks = lib.optional (!external) (
      pkgs.runCommand "check-coral-recipients" { } ''
        ${pkgs.yq-go}/bin/yq -e '
          (.sops.age | length == 2) and
          ([.sops.age[].recipient | select(test("^ssh-ed25519 ")) | split(" ") | .[1]]
            | unique | length == 2)
        ' ${config.sops.defaultSopsFile} >/dev/null || {
          echo "Enroll Coral with Fisher before deploying coral.yaml" >&2
          exit 1
        }
        touch "$out"
      ''
    );

    sops = {
      defaultSopsFile =
        if external then
          "/var/lib/sops/coral.yaml"
        else
          builtins.path {
            path = source;
            name = "coral.yaml";
          };
      validateSopsFiles = !external;
      # Native SSH recipients, matching Fisher's .sops.yaml format.
      age.sshKeyFile = "/etc/ssh/ssh_host_ed25519_key";
      age.sshKeyPaths = [ ];
      gnupg.sshKeyPaths = [ ];
      secrets = {
        host_user_password_hash.neededForUsers = true;
        host_root_password_hash.neededForUsers = true;
        github_id = github;
        github_id_pub = github;
      };
    };
  };
}
