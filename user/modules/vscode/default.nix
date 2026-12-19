{ config, configDir, pkgs, user, ... }:
let
    extensions = with pkgs.vscode-extensions; [
        bbenoist.nix
        ms-python.python
        asvetliakov.vscode-neovim
    ] ++ pkgs.vscode-utils.extensionsFromVscodeMarketplace [
        # {
        #     name = "lushay-code";
        #     publisher = "lushay-labs";
        #     version = "0.0.18";
        #     sha256 = "sha256-IEhdyb0s2ZzZc5Hx+PetsPVqNsWGdznTEDv9CX54DsA=";
        # }
        # {
        #     name = "vhdl-by-vhdlwhiz";
        #     publisher = "vhdlwhiz";
        #     version = "1.3.7";
        #     sha256 = "sha256-F/YWOW4aD+XEm0sol88vUbDckCaiFvWW6reCdzVVjFQ=";
        # }
    ];
    home-dir = "/home/${user.username}";
    neovim-config-file = "${home-dir}/.config/VSCodium/User/nvim/init.lua";
    my-vscodium = (pkgs.stdenv.mkDerivation {
        name = "vscodium";
        src = pkgs.vscode-with-extensions.override {
            vscode = pkgs.vscodium;
            vscodeExtensions = extensions;
        };

        installPhase = ''
            mkdir -p $out
            cp -r * $out
            ln -s $out/bin/codium $out/bin/vscodium
            ln -s $out/bin/codium $out/bin/code
            '';
    });
in
{
    home.packages = [ my-vscodium ];

    home.file."${home-dir}/.config/VSCodium/User/settings.json".source =
        config.lib.file.mkOutOfStoreSymlink "${configDir}/user/modules/vscode/settings.json";

    home.file."${neovim-config-file}".text = ''
    print("Hello, world!")
    '';
}