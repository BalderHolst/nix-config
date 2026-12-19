# Edit this configuration file to define what should be installed on

# your system. Help is available in the configuration.nix(5) man page
# and in the NixOS manual (accessible by running ‘nixos-help’).

{ hostname, user, pkgs, ... }:

{
    imports =
        [
            ./hardware-configuration.nix
            ../../system/niri.nix
            ../../system/steam.nix
            ../../system/general.nix
            ../../system/nas-sync
            ../../system/distrobox.nix
            ../../system/gnome.nix
            ../../system/eduroam/dns.nix
            ../../system/eduroam/network.nix
        ];

    distrobox.enable = true;

    networking.hostName = hostname;

    services.logind.settings.Login.RuntimeDirectorySize="4G";
    services.gvfs.enable = true;
    services.displayManager.gdm.enable = true;

    services.upower.enable = true;
    services.upower.criticalPowerAction = "Hibernate";

    # virtual-machines.enable = false;

    # Sync only on the home Wi-Fi; each pair requires a reviewed resync first.
    nas = {
        enable = true;
        networkSSID = "TP-Link_96CC";
        locations = let home = "/home/${user.username}"; in [
            { local = "${home}/3d-print";               remote = "NAS:3d-print"; }
            # { local = "${home}/Pictures";               remote = "NAS:general/pictures"; }
            { local = "${home}/Documents/opskrifter";   remote = "NAS:general/opskrifter"; }
            { local = "${home}/Documents/papirer";      remote = "NAS:private/papirer"; }
            { local = "${home}/Documents/job";          remote = "NAS:private/job"; }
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

    environment.sessionVariables = {
        QT_XCB_GL_INTEGRATION = "none"; # Make Mathematica happy
        LD_LIBRARY_PATH = "$LD_LIBRARY_PATH:${pkgs.glib.out}/lib";
        WLR_NO_HARDWARE_CURSORS = "1";
        XDG_SESSION_TYPE = "wayland";
    };

    system.stateVersion = "23.05";
}
