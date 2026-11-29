{
  description = "CXA Link: network control for Cambridge Audio CXA61/CXA81 amplifiers over RS-232 and RC5";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      version = "0.1.0"; # x-release-please-version

      # Statically linked (musl), so one binary runs on any Linux on the Pi:
      # Raspberry Pi OS, DietPi, NixOS, piCore. Cross-built from x86_64.
      static =
        crossPkgs:
        crossPkgs.pkgsStatic.rustPlatform.buildRustPackage {
          pname = "cxa-link";
          inherit version;
          src = pkgs.lib.cleanSource ./.;
          cargoLock.lockFile = ./Cargo.lock;
          # the tests run natively (cargo test); cross test binaries can't run here
          doCheck = false;
          meta.mainProgram = "cxa-link";
        };
    in
    {
      packages.${system} = rec {
        cxa-link-aarch64 = static pkgs.pkgsCross.aarch64-multiplatform;
        cxa-link-armv7 = static pkgs.pkgsCross.armv7l-hf-multiplatform;

        # piCore / mestro extension: squashfs overlaid onto / at boot
        cxa-link-tcz =
          pkgs.runCommand "cxa-link.tcz" { nativeBuildInputs = [ pkgs.squashfsTools ]; }
            ''
              mkdir -p root/usr/bin root/etc/init.d
              cp ${cxa-link-aarch64}/bin/cxa-link root/usr/bin/
              install -m 755 ${./contrib/mestro/S99cxa-link} root/etc/init.d/S99cxa-link
              mksquashfs root $out -comp xz -all-root -noappend -no-progress
            '';

        default = cxa-link-aarch64;
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          cargo
          rustc
          clippy
          rustfmt
          rust-analyzer
        ];
      };
    };
}
