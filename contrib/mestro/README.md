# CXA Link on mestro / piCore

[mestro](https://github.com/davidborzek/mestro) is a Raspberry Pi kiosk image
built on piCore. cxa-link ships for it as a piCore extension (`.tcz`): a
squashfs with `/usr/bin/cxa-link` and the init script
`/etc/init.d/S99cxa-link`, overlaid onto the root at boot.

## Install

1. Download `cxa-link-aarch64.tcz` from the
   [latest release](https://github.com/davidborzek/cxa-link/releases/latest)
   (or `nix build .#cxa-link-tcz`).
2. Copy it to the Pi's persistent extension directory as
   `/data/tce/cxa-link.tcz`.
3. Copy [cxa-link.env.example](cxa-link.env.example) to `/data/cxa-link.env`
   and set at least `DEVICE`; set `PIN` for volume. The `/data` partition is
   FAT, so you can also edit it from another computer.
4. Reboot (`mestro-reboot`).

## Operate

```sh
/etc/init.d/S99cxa-link restart   # after changing /data/cxa-link.env
tail -f /tmp/cxa-link.log         # daemon log
curl http://localhost:9696/state  # check
```

Wiring and API: [docs/wiring.md](../../docs/wiring.md),
[docs/api.md](../../docs/api.md).
