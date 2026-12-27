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
  login = "${mysecrets}/secrets/fisher-ssh.yaml";
  registration = "${mysecrets}/secrets/coral-host.json";
  vnc = "${mysecrets}/secrets/coral-vnc.yaml";
  hasVnc = builtins.pathExists vnc;
  coralSocket = "${config.users.users.${myvars.username}.home}/.cache/coral-desktop/display.sock";
  coralAskpass = pkgs.writeShellScript "coral-askpass" ''
    exec ${pkgs.zenity}/bin/zenity --password --title="Fisher · sudo · Coral 远程桌面"
  '';
  coralProfile = pkgs.runCommand "coral-desktop.remmina" { } ''
    ${pkgs.python3}/bin/python3 -I ${./coral-desktop.py} --profile \
      ${lib.escapeShellArg coralSocket} '/run/current-system/sw/bin/coral-desktop --preconnect' > "$out"
  '';
  vncSecret = key: {
    inherit key;
    sopsFile = builtins.path {
      path = vnc;
      name = "coral-vnc.yaml";
    };
    owner = "root";
    mode = "0400";
  };
  hasLogin = builtins.pathExists login;
  enrolled = builtins.pathExists registration;
  coral =
    if enrolled then builtins.fromJSON (builtins.readFile registration) else { address = "coral"; };
  userKey = {
    sopsFile = builtins.path {
      path = login;
      name = "fisher-ssh.yaml";
    };
    owner = myvars.username;
    mode = "0400";
  };
in
{
  imports = [ sops-nix.nixosModules.sops ];

  modules.desktop.remote-desktop.streamClient.enable = enrolled;

  users.users.${myvars.username} = passwordFromSops "host_user_password_hash";
  users.users.root = passwordFromSops "host_root_password_hash";

  # Disabled as a whole on Fisher Live. Enrollment metadata is public and is
  # written only after an out-of-band fingerprint check by coral-provision.
  assertions = lib.optional enrolled {
    assertion =
      hasLogin
      && builtins.match "[a-zA-Z0-9:][a-zA-Z0-9_.:-]{0,252}" coral.address != null
      && builtins.match "ssh-ed25519 [A-Za-z0-9+/]{68}" coral.hostKey != null;
    message = "Check fisher-ssh.yaml and re-enroll Coral with a verified host fingerprint.";
  };
  programs.ssh.knownHosts = lib.optionalAttrs enrolled {
    coral = {
      publicKey = coral.hostKey;
      extraHostNames = [ "[coral]:35555" ];
    };
  };
  home-manager.users.${myvars.username} =
    { lib, config, ... }:
    {
      imports = lib.optional hasLogin ../home/hosts/ssh-identity.nix;
      # Remmina replaces symlinked profiles on first use. Seed a writable file
      # once, preserving user changes and other connections on later switches.
      home.activation = lib.optionalAttrs hasVnc {
        coralRemmina = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
          profile=${lib.escapeShellArg config.xdg.dataHome}/remmina/coral-desktop.remmina
          if [[ ! -e "$profile" && ! -L "$profile" ]]; then
            run ${pkgs.coreutils}/bin/install -Dm600 ${coralProfile} "$profile"
          fi
        '';
      };
      programs.ssh.settings = lib.optionalAttrs hasLogin {
        coral = {
          HostName = coral.address;
          User = myvars.username;
          Port = 35555;
          IdentityFile = "~/.ssh/id_ed25519";
          IdentitiesOnly = true;
          HostKeyAlias = "coral";
          HostKeyAlgorithms = "ssh-ed25519";
          StrictHostKeyChecking = true;
          # Manual entries for other hosts remain writable. A stale key in this
          # file must never override the verified system pin for the managed alias.
          UserKnownHostsFile = "none";
          UpdateHostKeys = false;
          ControlPath = "none";
        };
      };
    };

  environment.systemPackages = lib.optional hasVnc (
    pkgs.writeShellScriptBin "coral-desktop" ''
      if [[ "$1" == --preconnect ]]; then
        exec ${pkgs.python3}/bin/python3 -I ${./coral-desktop.py} --preconnect \
          ${pkgs.remmina}/bin/.remmina-wrapped ${lib.escapeShellArg coralSocket} \
          ${pkgs.coreutils}/bin/cat ${coralAskpass}
      fi
      exec ${pkgs.python3}/bin/python3 -I ${./coral-desktop.py} \
        ${pkgs.remmina}/bin/remmina ${pkgs.coreutils}/bin/cat
    ''
  );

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
  }
  // lib.optionalAttrs hasVnc {
    "coral-vnc/password" = vncSecret "password";
    "coral-vnc/certificate" = vncSecret "certificate";
  }
  // lib.optionalAttrs hasLogin {
    ssh_id = userKey;
    ssh_id_pub = userKey;
  };
}
