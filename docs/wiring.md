# Wiring

CXA Link talks to the amp over two independent links. Wire the serial link
first; add the RC5 link if you want volume control.

![Wiring: Raspberry Pi GPIO 7 and 9 to the amp's Control In over an RCA cable; Pi USB to a USB-RS-232 adapter to the amp's RS232C port](assets/wiring.svg)

| Function | Serial | RC5 |
|---|:-:|:-:|
| Power on / off | ✓ | |
| Mute on / off | ✓ | |
| Input select, next / previous | ✓ | |
| Live state (power, mute, input) | ✓ | |
| Volume up / down | | ✓ |

## Serial link (required)

The CXA61 and CXA81 have an RS-232 port on the back (9-pin D-sub, labelled
RS232C). The protocol is Cambridge Audio's *CXA61/CXA81 serial control
protocol* (AP36646/2): 9600 baud, 8 data bits, no parity, 1 stop bit, ASCII
messages like `#1,02,1\r`.

You need:

- a **USB-to-RS-232 adapter** (real RS-232 levels, not a 3.3 V TTL adapter);
  FTDI- and Prolific-based ones work with stock Linux drivers
- a cable between the adapter and the amp's RS-232 port (D-sub 9 female to
  the amp). If the amp does not answer, try a null-modem adapter: whether you
  need one depends on the adapter's pinout.

Use the adapter's stable path so it survives reboots and other USB devices:

```sh
ls -l /dev/serial/by-id/
```

Check the link (the amp may be in standby):

```sh
cxa-link --device /dev/serial/by-id/usb-...-port0 state
# {"power":"on","mute":"off","source":"a1","sources":[...]}
```

`power` and `source` filled in means the link works. The user running the
daemon needs access to the device (group `dialout` on most distributions).

The amp announces every change made with its remote or front panel over this
link, so the state stays live without polling.

## RC5 link (for volume)

The serial protocol has no volume command, and the CXA's motorised volume
knob has no absolute level it could report or be set to. Volume is changed
the way a Cambridge streamer (CXN) does it: RC5 remote-control codes on the
amp's **Control In** socket (RCA, on the back), which is a wired input for the
Cambridge control bus, not the infrared receiver.

The signal is plain RC5 without an infrared carrier: Manchester-coded,
889 µs per half bit, system address 16, codes 16 (volume up) and 17 (volume
down). A Raspberry Pi GPIO drives it directly:

```
Pi GPIO 4 (BCM, pin 7) ──────── RCA centre ─┐
                                             ├─ amp "Control In"
Pi GND (pin 9)        ──────── RCA shield ──┘
```

- any RCA (cinch) cable: cut one end, or use an RCA-to-jumper-wire lead
- no resistor or transistor: the input takes the Pi's 3.3 V logic level
- any free GPIO works; pass its BCM number with `--pin`
- the socket is the one a CXN uses, so it is not free for a streamer at the
  same time

Check the link with the amp on:

```sh
cxa-link --device /dev/serial/by-id/usb-...-port0 --pin 4 run volup
```

The volume knob turns one step. If one step is too small, send several per
command with `--repeat N`, or over HTTP with `?repeat=N` (applies from then
on; the Home Assistant integration sends its *Volume steps per button press*
setting with every volume command).

`--address` changes the RC5 system address (16 for the CXA series).

The bit timing comes from a busy-wait loop: one code takes 25 ms of one CPU
core, followed by a 114 ms pause before the next repeat. On a heavily loaded
machine a step can occasionally be missed.

Credit: the wiring and codes follow
[andrew-bolin/pi_hifi_ctrl](https://github.com/andrew-bolin/pi_hifi_ctrl).

> The Control In input is not documented for third-party use. Wire it at your
> own risk.

## Models

| `--model` | Inputs |
|---|---|
| `cxa61` (default) | a1 a2 a3 a4 d1 d2 d3 mp3 bluetooth usb |
| `cxa81` | a1 a2 a3 a4 d1 d2 d3 bluetooth usb a1balanced |

The model only picks the input names; power, mute and volume are the same.
