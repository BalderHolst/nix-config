{ config, configDir, lib, pkgs, ... }:

let
  cfg = config.programs.vibecode;

  extensions = with pkgs.vscode-extensions; [
    # AI-assisted coding
    github.copilot
    github.copilot-chat

    # Languages
    ms-python.python
    ms-python.vscode-pylance
    ms-vscode.cpptools
    ms-vscode.cmake-tools
    rust-lang.rust-analyzer
    jnoortheen.nix-ide
    ms-toolsai.jupyter

    # Development tools
    eamodio.gitlens
    ms-azuretools.vscode-docker
    ms-vscode-remote.remote-ssh
    redhat.vscode-yaml
    esbenp.prettier-vscode
    dbaeumer.vscode-eslint
    editorconfig.editorconfig
  ];

  vscode = pkgs.vscode-with-extensions.override {
    vscodeExtensions = extensions ++ cfg.extraExtensions;
  };

  vibecode = pkgs.writeShellScriptBin "vibecode" ''
    exec ${vscode}/bin/code \
      --user-data-dir="$HOME/.config/VibeCode" \
      "$@"
  '';

in
{
  options.programs.vibecode = {
    enable = lib.mkEnableOption "VibeCode editor";

    extraExtensions = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = [];
      description = "Additional VS Code extensions.";
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ vibecode ];

    home.file.".config/VibeCode/User/settings.json".source =
      config.lib.file.mkOutOfStoreSymlink "${configDir}/user/modules/development/vibecode/settings.json";

    xdg.desktopEntries.vibecode = {
      name = "VibeCode";
      genericName = "AI Code Editor";
      comment = "Visual Studio Code for vibe coding";
      exec = "${vibecode}/bin/vibecode %F";
      icon = "vscode";
      terminal = false;
      type = "Application";
      categories = [
        "Development"
        "IDE"
        "TextEditor"
      ];
      mimeType = [
        "text/plain"
        "inode/directory"
      ];
      startupNotify = true;
    };
  };
}