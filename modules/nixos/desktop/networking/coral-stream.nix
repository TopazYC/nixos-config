# Enabled only on enrolled Fisher and Coral. No systemd service or firewall change.
{
  config,
  lib,
  myvars,
  pkgs,
  ...
}:
let
  cfg = config.modules.desktop.remote-desktop;
  client = cfg.streamClient.enable;
  role = if client then "client" else "host";
  tools =
    if client then
      [
        pkgs.openssh
        pkgs.moonlight-qt
      ]
    else
      [
        pkgs.sunshine-wayland
        pkgs.tailscale
      ];
  user = myvars.username;
  home = config.users.users.${user}.home;
  path = "${home}/.local/share/coral-stream";
  package = pkgs.writeShellScriptBin "coral-stream" ''
    export PATH=${lib.makeBinPath (tools ++ [ config.programs.niri.package ])}:$PATH
    ${lib.optionalString (!client) ''
      export CORAL_HEADLESS_GPU=${lib.escapeShellArg cfg.streamDevices.headless}
      export CORAL_MAIN_GPU=${lib.escapeShellArg cfg.streamDevices.main}
    ''}
    exec ${pkgs.python3}/bin/python3 -I ${./coral-stream.py} ${role} "$@"
  '';
  profile =
    mode: label:
    pkgs.writeText "coral-${mode}.remmina" ''
      [remmina]
      name=Coral · ${label}
      protocol=EXEC
      execcommand=${path}/bin/coral-stream ${mode}
      runasync=1
      kill_proc=1
    '';
  profiles = {
    headless = profile "headless" "无头桌面";
    main = profile "main" "主屏镜像";
  };
in
{
  options.modules.desktop.remote-desktop.streamClient.enable =
    lib.mkEnableOption "Remmina launchers for Coral's two Moonlight sessions";
  options.modules.desktop.remote-desktop.streamDevices = lib.mkOption {
    type = lib.types.attrsOf lib.types.str;
    default = { };
    description = "Render nodes keyed by the Sunshine desktop name.";
  };
  config = lib.mkIf (client || (cfg.headless.enable && cfg.streamDevices != { })) {
    system.build.coralStream = package;
    system.build.coralStreamProfiles = lib.mkIf client (
      pkgs.linkFarm "coral-stream-profiles" (
        lib.mapAttrs' (mode: source: lib.nameValuePair "coral-${mode}.remmina" source) profiles
      )
    );
    environment.systemPackages = [ package ];
    home-manager.users.${user} = { config, lib, ... }: {
      home.activation.coralStream = lib.hm.dag.entryAfter [ "linkGeneration" ] (
        ''
          run ${pkgs.coreutils}/bin/mkdir -p ${lib.escapeShellArg home}/.local/share
          launcher=${lib.escapeShellArg path}
          if [[ ! -e "$launcher" || -L "$launcher" ]]; then
            run ${pkgs.coreutils}/bin/ln -sfnT ${package} "$launcher"
          fi
        ''
        + lib.optionalString client (
          lib.concatStrings (
            lib.mapAttrsToList (mode: source: ''
              profile=${lib.escapeShellArg config.xdg.dataHome}/remmina/coral-${mode}.remmina
              if [[ ! -e "$profile" && ! -L "$profile" ]]; then
                run ${pkgs.coreutils}/bin/install -Dm600 ${source} "$profile"
              fi
            '') profiles
          )
        )
      );
    };
  };
}
