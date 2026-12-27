{ config, ... }:
{
  modules.desktop.syncthing.enable = true;

  # Syncthing manages its local device identity. Declare only remote peers here.
  services.syncthing.settings = {
    devices.REDMI-K80U = {
      id = "JDHDOJQ-HE5T6OJ-YACPLBU-DKB5MSO-BTD4FCV-4QLT4LI-AN23ASX-PJP6RQD";
      addresses = [ "dynamic" ];
    };

    folders.RimeSync = {
      # Keep the folder ID already in use by the phone.
      id = "rqc6i-sysoa";
      label = "RimeSync";
      path = "${config.modules.desktop.syncthing.syncDir}/RimeSync";
      devices = [ "REDMI-K80U" ];
    };

    folders.Shared = {
      id = "mnrxg-iebkw";
      label = "Shared";
      path = "${config.modules.desktop.syncthing.syncDir}/Shared";
      devices = [ "REDMI-K80U" ];
      type = "sendreceive";
      versioning = {
        type = "trashcan";
        params = {
          cleanoutDays = "14";
          maxSize = "0";
        };
        cleanupIntervalS = 3600;
      };
    };
  };
}
