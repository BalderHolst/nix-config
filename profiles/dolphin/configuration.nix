{ config, pkgs, user, ... }: {
    imports = [
        ./hardware-configuration.nix
        ../../system/niri.nix
        ../../system/steam.nix
        ../../system/general.nix
        ../../system/nas-sync
    ];

    networking.hostName = "dolphin"; # Define your hostname.

    # These are the previously configured NAS sync pairs. Initializing each
    # pair requires a reviewed resync; see system/nas-sync/README.md.
    nas = {
        enable = true;
        locations = let home = "/home/${user.username}"; in [
            { local = "${home}/Documents/opskrifter";  remote = "NAS:general/opskrifter"; }
            { local = "${home}/Documents/papirer";     remote = "NAS:private/papirer"; }
            { local = "${home}/Documents/job";         remote = "NAS:private/job"; }
            { local = "${home}/Documents/uni/bachelor"; remote = "NAS:uni/bachelor"; }
            { local = "${home}/Documents/uni/master";   remote = "NAS:uni/master"; }
        ];
    };

    # Cloud drives
    fileSystems = (
        let
        opts = [ "x-systemd.automount" "noauto" "x-systemd.after=network-online" ];
        nas = "192.168.0.200";
        in
    {
        "/media/uni-remote" = {
            device = "${nas}:/uni";
            fsType = "nfs";
            options = opts;
            };

        "/media/3d-print" = {
            device = "${nas}:/3d-print";
            fsType = "nfs";
            options = opts;
        };

        "/media/music" = {
            device = "${nas}:/music";
            fsType = "nfs";
            options = opts;
        };

        "/media/private" = {
            device = "${nas}:/private";
            fsType = "nfs";
            options = opts;
        };

        "/media/general" = {
            device = "${nas}:/general";
            fsType = "nfs";
            options = opts;
        };
    });


    # Enable Nvidia driver
    services.xserver.videoDrivers = [ "nvidia" ];
    hardware.nvidia = {
      modesetting.enable = true; # Required for Niri / Wayland
      powerManagement.enable = false;
      open = false; # Set to true if using modern Turing/Ampere+ GPUs with open kernel modules
      nvidiaSettings = true;
      package = config.boot.kernelPackages.nvidiaPackages.stable;
    };


    # Enable the Cinnamon Desktop Environment.
    services.xserver.displayManager.lightdm.enable = true;
    services.xserver.desktopManager.cinnamon.enable = true;

    # Enable touchpad support (enabled default in most desktopManager).
    services.xserver.libinput.enable = true;

    # https://nixos.org/nixos/options.html
    system.stateVersion = "26.05";
}
