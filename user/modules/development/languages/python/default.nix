{ pkgs, lib, config, configDir, ... }:
let
    cfg = config.lang.python;

    jupyter-neovim = pkgs.writeShellScriptBin "jupyter-vscode-nvim" ''
        exec ${pkgs.neovim}/bin/nvim -u ${pkgs.writeText "jupyter-init.vim" ""} "$@"
    '';

    jupyter-vscode = rec {
        name = "Jupyter-VSCode";
        exec = "jupyter-vscode";
        aliases = [ "jcode" "jupyter-code" ];

        configDir = ".config/${name}";
        keybinds = [
            {
                "key" = "ctrl+enter";
                "command" = "notebook.cell.quitEdit";
                "when" = "inputFocus && notebookEditorFocused && !inlineChatFocused && notebookCellType == 'markup'";
            }
            {
                "key" = "ctrl+enter";
                "command" = "notebook.cell.execute";
                "when" = "notebookCellListFocused && notebookMissingKernelExtension && !notebookCellExecuting && notebookCellType == 'code' || !notebookCellExecuting && notebookCellType == 'code' && notebookCellListFocused || inlineChatFocused && notebookCellChatFocused && notebookKernelCount > 0 || !notebookCellExecuting && notebookCellType == 'code' && notebookCellListFocused || inlineChatFocused && notebookCellChatFocused && notebookKernelSourceCount > 0 || inlineChatFocused && notebookCellChatFocused && notebookMissingKernelExtension && !notebookCellExecuting && notebookCellType == 'code'";
            }
            {
                "key" = "ctrl+shift+enter";
                "command" = "jupyter.runPrecedentCells";
            }
        ];

        package = let

        codium = pkgs.writeShellScript name ''
            export PATH="${jupyter-neovim}/bin:$PATH"
            ${(pkgs.vscode-with-extensions.override {
                vscode = pkgs.vscodium;
                vscodeExtensions = with pkgs.vscode-extensions; [
                    ms-python.python
                    ms-toolsai.jupyter
                    asvetliakov.vscode-neovim
                    tomoki1207.pdf
                ];
            })}/bin/codium --user-data-dir ~/${configDir} $@
        '';

        desktopItem = pkgs.makeDesktopItem {
            name = name;
            exec = exec;
            desktopName = name;
            comment = "VSCode with Jupyter support";
            type = "Application";
            categories = [];
            icon = "jupyter";
            terminal = false;
            startupWMClass = name;
        };

        in
        pkgs.stdenv.mkDerivation {
            pname = name;
            name = exec;

            phases = [ "installPhase" ];

            installPhase = ''

                # Install executable
                mkdir -p $out/bin
                ${
                    builtins.concatStringsSep "\n" (map (alias: "ln -s ${codium} $out/bin/${alias}") (aliases ++ [exec]))
                }

                # Install desktop item
                mkdir -p $out/share/applications
                install -Dm444 -t $out/share/applications ${desktopItem}/share/applications/*

                '';
        };
    };

in
{

    options.lang.python = {
        enable = lib.mkEnableOption "Python language support";
        notebooks = lib.mkEnableOption "Jupyter notebooks";
    };

    config = lib.mkIf cfg.enable {
        home.packages = with pkgs; [
            (python3.withPackages (python-pkgs: with python-pkgs; [
                  pandas
                  requests
                  numpy
                  scipy
                  matplotlib
                  bpython
                  tqdm
                  pip
                  uv
            ] ++ (if cfg.notebooks then [ jupyter ] else [])
            ))
        ] ++ (if cfg.notebooks then [ jupyter-vscode.package ] else []);

        home.file."${jupyter-vscode.configDir}/User/settings.json".source =
            config.lib.file.mkOutOfStoreSymlink "${configDir}/user/modules/development/languages/python/settings.json";

        home.file."${jupyter-vscode.configDir}/User/keybindings.json".text = builtins.toJSON jupyter-vscode.keybinds;
    };
}