skydrop looks its **best in every terminal**: kitty and Ghostty are the standard, and every other terminal now gets as close to them as it can.

## Downloads

| System | File | Install |
|---|---|---|
| Debian, Ubuntu, Mint | `skydrop_3.18.0_all.deb` | `sudo apt install ./skydrop_3.18.0_all.deb` |
| Any Linux | `skydrop-3.18.0-linux.tar.gz` | `tar xzf skydrop-3.18.0-linux.tar.gz && cd skydrop-3.18.0 && ./install.sh` |
| macOS | `skydrop-3.18.0-macos.zip` | unzip, then `cd ~/Downloads/skydrop-3.18.0-macos && bash install.sh` |
| Windows 10 and 11: the app | `skydrop-3.18.0-windows.exe` | download it and double-click it; nothing to install |
| Windows 10 and 11: in a terminal | `skydrop-3.18.0-windows.zip` | Extract All, then double-click `install.cmd` |
| Screenshots | `skydrop-3.18.0-screenshots.zip` | every screen, theme, CRT phosphor and drawing mode, sextants included |

`SHA256SUMS.txt` has the checksums. skydrop starts with the weather for Dallas,
TX (75201); press `z` to set your own ZIP code. No account or API key is needed.
Installing over 3.17.0 keeps your settings, and the Windows app shares them with
the terminal version. The app isn't signed with a paid certificate, so the first
time Windows SmartScreen may say it protected your PC: choose **More info**, then
**Run anyway**.

## What's new

* **skydrop knows which terminal it is in, and which version**, and what each
  one draws. `skydrop --probe`, the `?` help card and Settings' Terminal panel
  name it, for example "Tilix (VTE 0.76)".
* **Pictures in sextants**: in Tilix, GNOME Terminal and the other VTE
  terminals, and in Alacritty 0.13.2 and later, the radar, moon, warnings map,
  weather icons and the big temperature and AQI are drawn six pixels to a
  character instead of two, close to the kitty and Ghostty look.
  Settings > Display > **Block art** (and `--block-art`) chooses sextants or
  half blocks.
* **iTerm2 gets its own full-color pictures** (Graphics: iterm).
* **No flicker** in terminals that can hold a frame back until it is whole.
* **xterm in 24-bit color**, **mlterm with its page colors**, and **LED meters
  in Konsole and Alacritty**.
* **A shorter README**, about two thirds of its old length with the same
  information.
