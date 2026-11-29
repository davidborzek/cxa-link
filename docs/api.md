# CLI and HTTP API

## Command line

```
cxa-link [OPTIONS] --device <DEVICE> <COMMAND>
```

| Option | Default | |
|---|---|---|
| `-d, --device <DEVICE>` | required | serial device of the RS-232 adapter |
| `-p, --pin <PIN>` | none | BCM GPIO of the RC5 link; without it there is no volume |
| `-a, --address <ADDRESS>` | `16` | RC5 system address |
| `-r, --repeat <REPEAT>` | `1` | RC5 codes per volume command |
| `-m, --model <MODEL>` | `cxa61` | `cxa61` or `cxa81`, picks the input names |

| Command | |
|---|---|
| `serve [--port <PORT>] [--no-mdns]` | run the daemon, HTTP on port `9696` by default |
| `state` | print the live state as JSON and exit |
| `run <ACTION> [DATA]` | run one action (below) and exit |
| `raw <CODE>` | send one RC5 code (needs `--pin`), for experiments |

The daemon logs to stderr with a UTC timestamp per line.

## Discovery

`serve` announces the daemon over mDNS as `_cxa-link._tcp` on every
non-loopback interface, with these TXT entries:

| Key | Value |
|---|---|
| `version` | cxa-link version |
| `model` | the `--model` it runs with |
| `auth` | `1` when `CXA_LINK_TOKEN` is set, else `0` |

Home Assistant uses this to offer the integration without typing an address.
`--no-mdns` turns the announcement off; the API works the same either way.

```sh
avahi-browse -rt _cxa-link._tcp
```

## Actions

| Action | Link | |
|---|---|---|
| `on`, `off` | serial | power |
| `muteon`, `muteoff` | serial | mute |
| `sourcenext`, `sourceprev` | serial | next / previous input |
| `sourceset <input>` | serial | select an input by name (`a1`, `d2`, `bluetooth`, ... see [wiring.md](wiring.md#models)); in standby the amp is powered on first |
| `volup`, `voldown` | RC5 | volume steps (needs `--pin`) |

## HTTP

All endpoints answer `GET`.

### `GET /state`

The current state as JSON:

```json
{"power":"on","mute":"off","source":"a1","sources":["a1","a2","a3","a4","d1","d2","d3","mp3","bluetooth","usb"],"protocol":"1.1","firmware":"05C00G01A61E","model":"cxa61","version":"0.2.0"}
```

| Field | |
|---|---|
| `power`, `mute` | `"on"`, `"off"`, or `null` while not known yet |
| `source` | input name, or `""` while unknown |
| `sources` | input names of the configured model |
| `protocol` | the amp's serial protocol version, `null` until it answered |
| `firmware` | the amp's raw firmware id, `null` until it answered |
| `model` | the `--model` the daemon runs with |
| `version` | the cxa-link daemon version |

### `GET /events`

Server-Sent Events. The first event is the current state, then one event per
change, each with the same JSON as `/state` in its `data:` field. A `ping`
comment is sent every 15 seconds; a client that sees nothing for longer
should reconnect. A client that falls behind receives a fresh snapshot.

```
data: {"power":"on","mute":"off","source":"a1","sources":[...]}

data: {"power":"on","mute":"on","source":"a1","sources":[...]}

: ping
```

The state comes from the amp itself: it announces every change, including
ones made with its remote or front panel. The daemon also re-queries it every
30 seconds as a safety net; the protocol and firmware versions are part of
that query.

### `GET /?cmd=<action>[&data=<input>][&repeat=<n>]`

Runs an action (any path except `/state` and `/events` works).

| Parameter | |
|---|---|
| `cmd` | action name |
| `data` | input name for `sourceset` |
| `repeat` | RC5 codes per volume command from now on (sticks until changed) |

The body is plain text: `OK ...` on success, otherwise the error, e.g.
`volume needs the RC5 link (--pin)`. `/?cmd=list` lists the actions.

```sh
curl 'http://pi:9696/?cmd=sourceset&data=d2'
curl 'http://pi:9696/?cmd=volup&repeat=2'
```

### Authentication

Without a token the API is open: run the daemon on a trusted network only.

Set `CXA_LINK_TOKEN` in the daemon's environment (`/etc/default/cxa-link`
with systemd, `/data/cxa-link.env` on mestro) to require a token. Every
request, `/events` included, then needs the header
`Authorization: Bearer <token>`; anything else gets `401 Unauthorized`.

```sh
curl -H "Authorization: Bearer $TOKEN" http://pi:9696/state
```

The token is never logged. It is not a command-line flag, because flags are
visible to every user in `ps`. Traffic is plain HTTP, so the token protects
against other devices on the network sending commands, not against someone
who can read the traffic.
