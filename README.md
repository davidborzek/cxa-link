<p align="center">
  <img src="docs/assets/icon.svg" width="96" alt="">
</p>

<h1 align="center">CXA Link</h1>

<p align="center">
  Control your Cambridge Audio <b>CXA61</b> or <b>CXA81</b> from Home Assistant:<br>
  power, input, mute and <b>volume</b>, with the state updating live.
</p>

<p align="center">
  <a href="https://github.com/davidborzek/cxa-link/releases/latest"><img src="https://img.shields.io/github/v/release/davidborzek/cxa-link?style=flat-square" alt="Release"></a>
  <a href="https://github.com/davidborzek/cxa-link/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/davidborzek/cxa-link/ci.yml?branch=main&style=flat-square&label=ci" alt="CI"></a>
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-custom-orange?style=flat-square" alt="HACS custom"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/davidborzek/cxa-link?style=flat-square" alt="MIT"></a>
</p>

---

## How it works

```mermaid
flowchart LR
    ha["Home Assistant<br/><i>CXA Link integration</i>"]
    pi["cxa-link<br/><i>Raspberry Pi or any Linux</i>"]
    amp["Cambridge Audio<br/>CXA61 / CXA81"]

    ha <-- "network: commands,<br/>live state" --> pi
    pi <-- "RS-232: power, input,<br/>mute, live state" --> amp
    pi -- "RC5 → Control In:<br/>volume" --> amp
```

A small daemon, **cxa-link**, runs on a Raspberry Pi (or any Linux box) next to
the amp. It talks to the amp over two cables and gives Home Assistant a media
player that updates the moment you touch the remote or the front panel.

| You get | Cable |
|---|---|
| power, input select, mute, live state | **Serial**: USB-to-RS-232 adapter → amp's RS-232 port |
| volume up / down | **RC5**: one RCA cable from a GPIO pin → amp's *Control In* |

The serial cable is required. The RC5 cable is optional, but it is the only
way to change the volume: the amp has no serial volume command and its
motorised knob has no absolute level. With it, volume works the way a
Cambridge CXN streamer does it, without needing one.

## Quick start

### 1. Connect the amp

![Wiring: Pi GPIO 7 and 9 over an RCA cable to Control In; Pi USB over a USB-RS-232 adapter to RS232C](docs/assets/wiring.svg)

| Raspberry Pi | Cable | Amp (rear) |
|---|---|---|
| USB port | USB-to-RS-232 adapter | **RS232C** |
| Pin 7 (GPIO4) | RCA cable, centre | **Control In** |
| Pin 9 (GND) | RCA cable, shield | **Control In** |

The serial cable is required; the RCA cable only for volume. No other parts
needed. Diagram, details and checks: [docs/wiring.md](docs/wiring.md).

### 2. Install the daemon

On a Raspberry Pi with Raspberry Pi OS (64-bit):

```sh
curl -fsSLo cxa-link https://github.com/davidborzek/cxa-link/releases/latest/download/cxa-link-aarch64
curl -fsSLO https://github.com/davidborzek/cxa-link/releases/latest/download/cxa-link.service
curl -fsSLO https://github.com/davidborzek/cxa-link/releases/latest/download/cxa-link.default

sudo install -m 755 cxa-link /usr/local/bin/
sudo install -m 644 cxa-link.service /etc/systemd/system/
sudo install -m 644 cxa-link.default /etc/default/cxa-link
sudo systemctl enable --now cxa-link
```

The defaults match the wiring above (`/dev/ttyUSB0`, GPIO 4, CXA61). Change
them in `/etc/default/cxa-link`, then `sudo systemctl restart cxa-link`.

Check it: `curl http://localhost:9696/state` shows the amp's power and input.

<details>
<summary>32-bit system, mestro, Nix</summary>

- **32-bit Raspberry Pi OS** (Pi 2 and older): use `cxa-link-armv7` instead.
- **[mestro](https://github.com/davidborzek/mestro) / piCore:** install the
  `cxa-link-aarch64.tcz` extension, see [contrib/mestro](contrib/mestro/).
- **Nix:** `nix build github:davidborzek/cxa-link#cxa-link-aarch64`.

The binaries are statically linked: one file, no dependencies, any distro.
More on the systemd setup: [contrib/systemd](contrib/systemd/).
</details>

### 3. Add it to Home Assistant

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidborzek&repository=cxa-link&category=integration)

1. Click the button above (or in HACS: *⋮ → Custom repositories*, add
   `https://github.com/davidborzek/cxa-link`, type *Integration*).
2. Download **CXA Link** and restart Home Assistant.
3. The daemon announces itself on the network: Home Assistant shows
   *Discovered: CXA Link* under *Settings → Devices & services*. Click
   *Add*. If it doesn't show up (other subnet, mDNS blocked),
   [![add it by hand](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=cxa_link)
   with the Pi's address and port `9696`.

Your amp shows up as a media player.

## In Home Assistant

- **Power, mute, input:** as on any media player. Under *Configure* you can
  name inputs (`d2` → "TV") and hide the ones you don't use.
- **Automations by input id:** `select_source` takes a name or the id, and the
  media player's `source_id` attribute always holds the id, so conditions
  keep working when you rename an input:

  ```yaml
  condition: state
  entity_id: media_player.cxa
  attribute: source_id
  state: d2
  ```
- **Volume:** up/down buttons. *Volume steps per button press* (also under
  *Configure*) sets how big one press is. There is no slider: the amp has no
  absolute volume.
- **Live state:** the daemon pushes every change, including ones made with the
  amp's own remote or knob; no polling.
- **Device info:** the model and the cxa-link version, and a diagnostic
  *Amplifier firmware* sensor with the firmware id the amp reports.

## FAQ

**Can I use it without the RC5 cable?**
Yes. Everything works except volume.

**Does it need a Raspberry Pi?**
For volume, a Linux board with a GPIO pin (any Raspberry Pi works). Serial
alone works on any Linux machine with a USB port.

**Does it work with other Cambridge amps?**
Today the CXA61 and CXA81, which share the serial protocol. Other Cambridge
amps with an RS-232 port or a *Control In* socket may work with small changes
(an input table, other codes). Have one? [Open an issue](https://github.com/davidborzek/cxa-link/issues)
with the model and its protocol document, or send a pull request: adding a
model is mostly one table in `src/main.rs`.

**Can I lock the API down?**
Yes: set `CXA_LINK_TOKEN` on the daemon (`/etc/default/cxa-link`) and enter
the same token when adding the integration. Without the token every request
gets `401`. See [docs/api.md](docs/api.md#authentication).

**Can other tools use it?**
Yes: the daemon has a small HTTP API with a live event stream, and a command
line. See [docs/api.md](docs/api.md).

## Alternatives

- [lievencoghe/cambridge_cxa](https://github.com/lievencoghe/cambridge_cxa):
  Home Assistant component on the serial port only (directly or via ser2net);
  volume needs a Cambridge CXN.
- The RC5 wiring and codes follow
  [andrew-bolin/pi_hifi_ctrl](https://github.com/andrew-bolin/pi_hifi_ctrl).

## Development

```sh
cargo test                                  # daemon
pip install -r requirements_test.txt && pytest   # Home Assistant integration

# static binaries for the Pi, no cross toolchain needed (rust-lld links)
rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-musleabihf
cargo build --release --target aarch64-unknown-linux-musl

# or with Nix, including the mestro .tcz
nix build .#cxa-link-aarch64 .#cxa-link-armv7 .#cxa-link-tcz
```

## License

MIT. Not affiliated with or endorsed by Cambridge Audio. The *Control In*
input is not documented for third-party use; wire it at your own risk.
