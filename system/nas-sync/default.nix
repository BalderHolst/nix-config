{ config, lib, pkgs, user, ... }:

let
    cfg = config.nas;
    settings = pkgs.writeText "nas-sync.json" (builtins.toJSON {
        inherit (cfg) locations bandwidthLimit networkSSID;
        rclone = "${pkgs.rclone}/bin/rclone";
        notify = "${pkgs.libnotify}/bin/notify-send";
        nmcli = "${pkgs.networkmanager}/bin/nmcli";
    });
    nasSync = pkgs.writeShellApplication {
        name = "nas-sync";
        text = ''
            exec ${pkgs.python3}/bin/python3 ${./nas-sync.py} --config ${settings} "$@"
        '';
    };
    nasSyncNow = pkgs.writeShellApplication {
        name = "nas-sync-now";
        text = ''
            exec sudo ${pkgs.systemd}/bin/systemctl start --no-block nas-sync.service
        '';
    };
in
{
    options.nas = {
        enable = lib.mkEnableOption "periodic bidirectional NAS synchronization";
        locations = lib.mkOption {
            type = lib.types.listOf (lib.types.submodule {
                options = {
                    local = lib.mkOption { type = lib.types.str; };
                    remote = lib.mkOption { type = lib.types.str; };
                };
            });
            default = [];
            description = "Local paths and their rclone remote counterparts.";
        };
        interval = lib.mkOption {
            type = lib.types.str;
            default = "30min";
            description = "Time between the end of one sync and the next.";
        };
        bandwidthLimit = lib.mkOption {
            type = lib.types.str;
            default = "5M";
            description = "Maximum rclone transfer bandwidth per direction.";
        };
        networkSSID = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            description = "Only sync while connected to this Wi-Fi SSID, or null for any network.";
        };
    };

    config = lib.mkIf cfg.enable {
        assertions = [{
            assertion = cfg.locations != [];
            message = "nas.locations must contain at least one sync pair.";
        }];

        environment.systemPackages = [ nasSync nasSyncNow pkgs.rclone ];

        systemd.services.nas-sync = {
            description = "Synchronize local folders with the NAS";
            after = [ "network-online.target" ];
            wants = [ "network-online.target" ];
            environment.HOME = "/home/${user.username}";
            serviceConfig = {
                Type = "oneshot";
                User = user.username;
                ExecStart = "${nasSync}/bin/nas-sync";
                Nice = 10;
                CPUSchedulingPolicy = "batch";
                CPUQuota = "30%";
                IOSchedulingClass = "idle";
                IOWeight = 10;
                MemoryHigh = "512M";
                MemoryMax = "1G";
                KillSignal = "SIGINT";
                TimeoutStopSec = 120;
                TimeoutStartSec = "infinity";
            };
        };
        systemd.timers.nas-sync = {
            wantedBy = [ "timers.target" ];
            timerConfig = {
                OnBootSec = "3min";
                OnUnitInactiveSec = cfg.interval;
                Unit = "nas-sync.service";
            };
        };
    };
}