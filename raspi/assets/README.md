#README.md  ver 4

# POC Raspberry Pi display assets

The `splash` and `wallpaper` directories contain Middlesex-branded PNG files
for the supported test and target panels.

## Filenames and sizes

- `*_800x480.png`: original Raspberry Pi 7-inch touch display
- `*_1280x720.png`: Raspberry Pi Touch Display 2
- `*_1280x800.png`: legacy Waveshare 10.1-inch artwork (retained; not a supported installer mode)

The Raspberry Pi Touch Display 2 boot theme additionally uses:

- `splash/poc_splash_touch2_boot.png`: 720 x 1280, made by rotating the
  complete 1280 x 720 landscape artwork 90 degrees counter-clockwise.

Keep these filenames when replacing the artwork. Use non-interlaced,
8-bit RGB or RGBA PNG files. Keep important content at least 40 pixels from the
edge.

Install or refresh the common Plymouth splash from the live runtime with:

```bash
sudo ./raspi/install-display-assets.sh --user poc
```

The `poc-common` theme clones the installed stock Pi `pix` script and image.
On the 720 x 1280 native Touch 2 canvas it draws the pre-rotated POC artwork at
`(0,0)` without scaling; other canvases use the stock Pi renderer. It sets
Plymouth `DeviceScale=1` and the portable initramfs override `MODULES=most`,
then rebuilds all existing initramfs images. The original theme and previous
configuration are retained for recovery. Desktop and touch rotation are
independent and are handled by `display_config.py` at graphical login; the
1280 x 720 landscape wallpaper is fitted at login when PCManFM is running.
Use `sudo ./raspi/install-display-assets.sh --repair` if an OS update resets
the selected Plymouth theme. Reboot manually. See `raspi/README.md` for details.
