{
  description = "Squaredrop - Monosquare floating drag-and-drop staging shelf for Wayland";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    {
      self,
      nixpkgs,
    }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      py = pkgs.python3.withPackages (ps: [ ps.pygobject3 ]);
    in
    {
      packages.${system} = {
        squaredrop = pkgs.callPackage ./package.nix { };
        default = self.packages.${system}.squaredrop;
      };

      checks.${system} = {
        unit-tests =
          pkgs.runCommand "squaredrop-tests"
            {
              nativeBuildInputs = [ py ];
              src = nixpkgs.lib.cleanSource ./.;
            }
            ''
              export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
              python3 -m py_compile "$src/src/squaredrop.py"
              python3 -m unittest discover -s "$src/tests" -v
              touch "$out"
            '';

        format-check =
          pkgs.runCommand "squaredrop-format"
            {
              nativeBuildInputs = [ pkgs.nixfmt ];
              src = nixpkgs.lib.cleanSource ./.;
            }
            ''
              find "$src" -type f -name '*.nix' -exec nixfmt --check {} +
              touch "$out"
            '';
      };

      formatter.${system} = pkgs.nixfmt-tree;

      devShells.${system}.default = pkgs.mkShellNoCC {
        packages = [
          py
          pkgs.gtk4
          pkgs.gobject-introspection
          pkgs.ruff
          pkgs.nixfmt
        ];
      };
    };
}
