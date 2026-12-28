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
  registration = "${mysecrets}/secrets/coral-host.json";
  signing = "${mysecrets}/secrets/coral-sign.yaml";
  hasSigning = !external && builtins.pathExists signing;
  shared = "${mysecrets}/secrets/coral-vnc.yaml";
  server = "${mysecrets}/secrets/coral-vnc-server.yaml";
  hasShared = !external && builtins.pathExists shared;
  hasServer = !external && builtins.pathExists server;
  hasVnc = hasShared && hasServer;
  vncSecret = key: {
    inherit key;
    sopsFile = builtins.path {
      path = if key == "private_key" then server else shared;
      name = if key == "private_key" then "coral-vnc-server.yaml" else "coral-vnc.yaml";
    };
    owner = "root";
    mode = "0400";
    restartUnits = [ "coral-wayvnc.service" ];
  };
  subscriptions = ./wallesspku.sops.yaml;
  # Do not break a fresh installation if the host key has since been replaced.
  forRegisteredHost =
    file:
    !external
    && builtins.pathExists registration
    && lib.hasInfix "recipient: ${(builtins.fromJSON (builtins.readFile registration)).hostKey}\n" (
      builtins.readFile file
    );
  enrolled = forRegisteredHost subscriptions;
  # Only the offline closure reads the recovery copy. Never probe mysecrets there.
  external = config.coral.install;
  recovery = "/var/lib/sops/coral.yaml";
  password = name: {
    hashedPassword = lib.mkForce null;
    hashedPasswordFile = config.sops.secrets.${name}.path;
  };
  userKey = {
    owner = myvars.username;
    mode = "0400";
  };
  signingKey = userKey // {
    sopsFile = builtins.path {
      path = signing;
      name = "coral-sign.yaml";
    };
  };
in
{
  imports = [ sops-nix.nixosModules.sops ];
  options.coral.install = lib.mkEnableOption "the offline Coral installation closure";
  options.coral.hasRepositorySecrets = lib.mkOption {
    type = lib.types.bool;
    readOnly = true;
    description = "Whether the daily deployment has a pinned Coral ciphertext.";
  };

  config = {
    coral.hasRepositorySecrets = !external && builtins.pathExists source;
    modules.desktop.remote-desktop.headless.enable = hasVnc;
    assertions = [
      {
        assertion =
          hasShared == hasServer && (!hasVnc || (forRegisteredHost shared && forRegisteredHost server));
        message = "Re-enroll both VNC files for the registered Coral host.";
      }
    ]
    ++ lib.optional hasSigning {
      assertion = forRegisteredHost signing;
      message = "Re-enroll Coral to encrypt coral-sign.yaml for the registered host.";
    };
    # The offline installer creates a new host key. Only the enrolled Coral
    # can decrypt this subscription-only snapshot.
    modules.desktop.clashVerge = lib.mkIf enrolled {
      subscriptionSopsFile = subscriptions;
      headless = hasVnc;
    };
    warnings =
      lib.optional (
        !external && !hasVnc
      ) "Coral: independent desktop disabled until coral-provision vnc is pinned in mysecrets."
      ++ lib.optional (
        !external && !enrolled
      ) "Coral: re-encrypt wallesspku.sops.yaml for the registered host to enable Clash subscriptions.";
    users.users.${myvars.username} = password "host_user_password_hash";
    users.users.root = password "host_root_password_hash";
    # Keep NixOS's authorized_keys.d and the user's own authorized_keys.
    # %u scopes the additional, root-owned file to this one account.
    services.openssh.authorizedKeysFiles = [ "/run/secrets/ssh-authorized-keys/%u" ];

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

    # NixOS continues running activation snippets after errors. Only refresh the
    # recovery copy if both sops-nix phases and the preceding snippets succeeded.
    system.activationScripts.coralRecovery = {
      deps = [
        "setupSecretsForUsers"
        "setupSecrets"
      ];
      text =
        if external then
          ''
            echo "CoralInstall: using local recovery ciphertext ${recovery} (may be outdated)." >&2
          ''
        else
          ''
            if [[ ''${_status:-1} == 0 ]]; then
              (
                set -eu
                umask 077
                install -d -m 0700 /var/lib/sops
                tmp=$(mktemp /var/lib/sops/.coral.yaml.XXXXXXXX)
                trap 'rm -f -- "$tmp"' EXIT
                cp -- ${config.sops.defaultSopsFile} "$tmp"
                mv -fT -- "$tmp" ${recovery}
              )
            else
              echo "Coral: activation failed, keeping the previous ${recovery}." >&2
            fi
          '';
    };

    sops = {
      defaultSopsFile =
        if external then
          recovery
        else if !config.coral.hasRepositorySecrets then
          throw "Coral: missing secrets/coral.yaml in pinned mysecrets. Check flake.lock or run just local on Coral to confirm recovery from ${recovery}."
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
        github_id = userKey;
        github_id_pub = userKey;
        github_sign = lib.mkIf hasSigning signingKey;
        github_sign_pub = lib.mkIf hasSigning signingKey;
        "coral-vnc/password" = lib.mkIf hasVnc (vncSecret "password");
        "coral-vnc/certificate" = lib.mkIf hasVnc (vncSecret "certificate");
        "coral-vnc/private_key" = lib.mkIf hasVnc (vncSecret "private_key");
        ssh_id = userKey;
        ssh_id_pub = userKey;
        # sops-nix templates index placeholders by attribute name.
        "ssh-authorized-keys/${myvars.username}" = {
          key = "fisher_ssh_pub";
          mode = "0444";
        };
      };
    };
  };
}
