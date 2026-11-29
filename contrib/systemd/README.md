# CXA Link with systemd

For Raspberry Pi OS, DietPi, Debian, Ubuntu and other systemd distributions.

```sh
# binary: aarch64 for 64-bit systems, armv7 for 32-bit ones
sudo install -m 755 cxa-link-aarch64 /usr/local/bin/cxa-link

sudo install -m 644 cxa-link.service /etc/systemd/system/
sudo install -m 644 cxa-link.default /etc/default/cxa-link
sudoedit /etc/default/cxa-link     # DEVICE, and PIN for volume

sudo systemctl daemon-reload
sudo systemctl enable --now cxa-link
journalctl -u cxa-link -f
curl http://localhost:9696/state
```

The unit runs the daemon as root with access to the serial port and the GPIO.
Without root, `/dev/gpiomem` must be readable by the service user (group
`gpio` on Raspberry Pi OS) and the serial device by `dialout`; add `User=`
accordingly.
