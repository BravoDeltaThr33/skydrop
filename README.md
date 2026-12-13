# 💧 skydrop

Retro TV weather for your terminal on **Linux, macOS and Windows**: the look of
the 1990s Weather Channel "Local on the 8s", with serious weather tools. It
draws the best each terminal can show, with kitty and Ghostty as the standard;
on Windows, **skydrop.exe** runs it in a window of its own with nothing to
install.

![skydrop's Now screen in kitty](docs/screenshots/now.png)

| | | |
|---|---|---|
| ![Radar](docs/screenshots/radar.png) | ![Hourly](docs/screenshots/hourly.png) | ![Air & UV](docs/screenshots/air.png) |
| ![Warnings map (a simulated outbreak)](docs/screenshots/warnings-map.png) | ![CRT mode, amber phosphor](docs/screenshots/crt-amber.png) | ![Local on the 8s](docs/screenshots/local8s.png) |

Every screen, in every theme and drawing mode, is in the screenshots archive in
the [release](release) folder. **No account or API key is needed**: the
National Weather Service and other free, open sources cover everything.

## Features

* **Eleven screens**: now, 48 hours, 10 days, forecast maps, radar, future
  radar, a live station feed, alerts, air quality and UV, sky and almanac, and
  your NWS office's discussions and weather radio script.
* **Forecast maps**: the National Weather Service's own forecast for the week
  as a map of your area (or the whole country): highs and lows, rain, snow and
  ice, the weather, clouds, wind, humidity, hazards and the severe outlook,
  with each town's number.
* **Future radar**: NOAA's HRRR model's simulated radar for your area, hour by
  hour up to two days ahead, from its last several runs: the chance of rain and
  storms at home and when they're likely, the best and worst case, and each
  run on its own.
* **Radar**: one NEXRAD or TDWR radar at full resolution, every Level 3
  product and Level 2's own scans, up to four linked panes, a map that turns,
  the archive back to the 1990s, storm tracks, every warning with its text,
  GRLevelX color tables and placefiles, markers, a GPS, and the national
  mosaic.
* **Warnings**: a crawl along every screen in the NWS's colors with your county
  lit up, and a TV-style county map.
* **Tornado alarm**: the NOAA Weather Radio alarm, a red banner and the warning
  read aloud when a Tornado Warning covers your ZIP code (or the kinds and
  place you pick), even with skydrop closed.
* **Live storm coverage**: `&` plays Ryan Hall, Y'all's YouTube live stream (or
  another channel's) with its sound, in a pop-up over the top-left corner of
  any screen, drawn the way skydrop draws its radar.
* **Refreshes every 30 seconds** (alerts, radar scans, observations), and
  unchanged data costs almost nothing.
* **Its best in every terminal**: real pictures where the terminal shows them,
  sextant block art in Tilix, GNOME Terminal and Alacritty, half blocks
  elsewhere, and flicker-free redraws where the terminal allows.
* **A Windows app**: `skydrop.exe` needs no Python or installer;
  `skydrop --window` opens the same window on Linux and macOS.
* **Local on the 8s**, a full-screen WeatherSTAR-style show with optional
  narration, and **read aloud** (`s`) in an offline Piper voice.
* **Background music** in Local on the 8s, or on any screen with `~`:
  skydrop's own smooth jazz, or the MP3s you put in your music folder (see
  [Music](#music)).
* **Five themes**, and **CRT mode**: a power-on, a POST screen, phosphor colors
  and, in kitty or Ghostty, real glass, with 21 adjustable effects and
  bitmap-style fonts.
* **TV-style panels and charts**: rounded, titled cards with smooth area charts
  and outlined columns, as pictures where the terminal shows them and in
  eighth-cell blocks elsewhere.
* **Keyboard and mouse**: everything works from the keyboard (on Maps, Radar
  and Scenarios each toolbox row shows the key that steps through it); click,
  drag and scroll work too. `I` there opens a card on the data and technology
  behind the screen's pictures.

## Requirements

| | Linux | macOS | Windows |
|---|---|---|---|
| System | Ubuntu, Debian, Mint, Fedora and most others | macOS 12 or newer | Windows 10 or 11 (64-bit for the app) |
| Python | 3.8+ (usually there already) | 3.8+: Homebrew's (`brew install python`) or Apple's (`xcode-select --install`) | 3.8+, which the installer offers; the app needs none |
| Full pictures | kitty, Ghostty, WezTerm, Konsole, foot | kitty, Ghostty, iTerm2, WezTerm | the app, or Windows Terminal 1.22+ |

Other terminals get pictures in block characters (see
[Pictures in every terminal](#pictures-in-every-terminal)). Windows Terminal
comes with Windows 11 and is in the Microsoft Store for Windows 10. Everything
else a feature needs, and how to install it, is under
[Programs skydrop uses](#programs-skydrop-uses).

## Install

Download your system's file from the [release](release) folder (version
4.6.2). Running an installer again upgrades skydrop and keeps your settings.

### Debian, Ubuntu and Mint: the .deb

```bash
cd ~/Downloads && sudo apt install ./skydrop_4.6.2_all.deb && skydrop --version
```

apt adds Pillow, the DejaVu fonts, espeak-ng, an audio player and desktop
notifications. The program goes in `/usr/lib/skydrop` and runs on the system's
Python, so read-aloud uses espeak-ng; the installer archive has the Piper
voice. Upgrade with a newer .deb; remove with `sudo apt remove skydrop`.

### Any Linux: the installer archive

```bash
cd ~/Downloads && tar xzf skydrop-4.6.2-linux.tar.gz && cd skydrop-4.6.2 && ./install.sh && skydrop --version
```

It installs in your home folder (only optional system packages need root): a
private Python with Pillow and Piper (the offline voice, about 70 MB, with one
voice), the `skydrop` command and a menu entry, then offers to test the data
sources. On Debian-based systems it offers to apt-install `python3-venv`,
`espeak-ng`, `alsa-utils` and `libnotify-bin`, asking for your password only if
one is missing. Use the .deb or the archive, not both: whichever is first on
your PATH wins.

```
./install.sh --no-voice     skip the Piper voice (read-aloud uses espeak-ng)
./install.sh --voice NAME   use another Piper voice, e.g. en_US-lessac-medium
./install.sh --no-apt       never run sudo apt-get
./install.sh --yes          answer yes to every question
```

### macOS

Unzip `skydrop-4.6.2-macos.zip` (double-click it if your browser hasn't), then
in Terminal:

```bash
cd ~/Downloads/skydrop-4.6.2-macos && bash install.sh && ~/.local/bin/skydrop --version
```

It installs as on Linux, in `~/.local/share/skydrop`, with the command in
`~/.local/bin` (added to your PATH in `~/.zshrc`; open a new window). Sound,
the backup voice and notifications use `afplay`, `say` and Notification Center.

### Windows: the app

1. Download `skydrop-4.6.2-windows.exe` and put it anywhere: your Desktop,
   Documents or a folder of its own.
2. Double-click it. The app isn't signed with a paid certificate, so
   SmartScreen may say it protected your PC (choose **More info**, then **Run
   anyway**), and some antivirus programs distrust any unsigned PyInstaller
   program (use the installer below instead). To check the file,
   `certutil -hashfile skydrop-4.6.2-windows.exe SHA256` should print the
   number in `SHA256SUMS.txt`.

It draws skydrop as Ghostty does on Linux (JetBrains Mono, every picture, the
CRT glass), installs nothing, needs no Python, and shares its settings in
`%APPDATA%\skydrop` with the terminal version. Each start unpacks it to a
temporary folder for a second or two (removed when it closes); the window
reopens at the size and place you left it. Settings > Display sets its font
(JetBrains Mono or DejaVu Sans Mono) and size; its keys are under [Keys](#keys).
The one-shot flags work from a Command Prompt or PowerShell
(`skydrop-4.6.2-windows.exe --now`), but the prompt comes back before the
output.

### Windows: the installer (the terminal version)

1. Download `skydrop-4.6.2-windows.zip`, right-click it and choose **Extract
   All**.
2. Double-click **install.cmd** in the extracted folder. If SmartScreen stops
   it, choose **More info**, then **Run anyway** (it's a plain script you can
   read first).

It finds Python (or offers Python 3.13 with winget), sets up a private Python
with Pillow and Piper in `%LOCALAPPDATA%\skydrop`, and adds the `skydrop`
command to your PATH, a Start menu shortcut, and two Windows Terminal profiles:
**skydrop** and **skydrop CRT** (with Windows Terminal's scanline effect).
Options, from a terminal in that folder:

```
install.cmd -NoVoice       skip the Piper voice (read-aloud uses Windows' own voice)
install.cmd -Voice NAME    use another Piper voice, e.g. en_US-lessac-medium
install.cmd -Yes           answer yes to every question
```

Start it from the Start menu, Windows Terminal's new-tab menu, or `skydrop` in
a new terminal. Windows Terminal 1.22 or newer shows every picture (as sixel);
the older console window gets block characters. For the kitty and Ghostty
look, use the app.

### Programs skydrop uses

skydrop needs only Python and Pillow, which every download brings or installs.
These programs make each feature work; the installers add Piper and numpy.
`skydrop --check` says what each feature found and the command that installs
what it lacks (`skydrop --live` and `skydrop --music` say more).

| For | Debian, Ubuntu, Mint (`sudo apt install`) | macOS (`brew install`) | Windows (`winget install`) |
|---|---|---|---|
| Pictures | kitty (`kitty`), or Ghostty (`ghostty`, Ubuntu 26.04 and later) | kitty or Ghostty (`--cask kitty`, `--cask ghostty`) | the app, or Windows Terminal 1.22+ (`Microsoft.WindowsTerminal`) |
| Read aloud | Piper (the installer archive adds it); else espeak-ng (`espeak-ng`), pico2wave (`libttspico-utils`), festival's text2wave (`festival`) or spd-say (`speech-dispatcher`) | Piper (the installer); else `say`, built in, or espeak-ng (`espeak-ng`) | Piper (the installer); else Windows' voices, built in |
| Sound | pw-play (`pipewire-bin`), paplay (`pulseaudio-utils`), aplay (`alsa-utils`) or ffplay (`ffmpeg`) | afplay, built in, or ffplay (`ffmpeg`) | winsound, built in, or ffplay (`Gyan.FFmpeg`) |
| [Music](#music) | mpv (`mpv`), mpg123 (`mpg123`) or ffplay (`ffmpeg`); pw-play or paplay where libsndfile is 1.1 or later (Ubuntu 24.04, Debian 12) | afplay, built in, or mpv (`mpv`), ffplay (`ffmpeg`) or mpg123 (`mpg123`) | Windows' own player, built in, or mpv (`shinchiro.mpv`) or ffplay (`Gyan.FFmpeg`) |
| Desktop pop-ups | notify-send (`libnotify-bin`) | osascript, built in | PowerShell, built in |
| [Live stream](#live-stream) | yt-dlp and deno (their own downloads, below), mpv 0.36+ (`mpv`) or ffmpeg (`ffmpeg`); xdotool (`xdotool`) places mpv's own window | yt-dlp, deno, mpv or ffmpeg (`yt-dlp`, `deno`, `mpv`, `ffmpeg`) | yt-dlp (`yt-dlp.yt-dlp`), deno (`DenoLand.Deno`), mpv (`shinchiro.mpv`) or ffmpeg (`Gyan.FFmpeg`) |
| GPS | gpsd (`gpsd`) | gpsd (`gpsd`) | Windows location, built in |
| `skydrop --window` | tkinter (`python3-tk`) and ImageTk (`python3-pil.imagetk`) | tkinter (`python-tk`, for Homebrew's Python); ImageTk comes with the installer's Pillow | the app |
| Future radar | numpy, about five times faster: the installer archive adds it, the .deb wants `python3-numpy` | numpy: the installer adds it | numpy: the installer adds it, the app has it |

All of it at once (distributions' own yt-dlp is often too old for YouTube, so
take yt-dlp's own build, which brings the Python 3.11+ it needs, and update it
with `sudo yt-dlp -U`; on 64-bit ARM, take `yt-dlp_linux_aarch64` instead):

```bash
# Debian, Ubuntu, Mint
sudo apt install kitty espeak-ng pipewire-bin libnotify-bin mpv ffmpeg xdotool gpsd python3-tk python3-pil.imagetk python3-numpy
sudo curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux -o /usr/local/bin/yt-dlp && sudo chmod a+rx /usr/local/bin/yt-dlp
curl -fsSL https://deno.land/install.sh | sh
# macOS (Homebrew)
brew install --cask ghostty
brew install yt-dlp deno mpv ffmpeg gpsd python-tk
# Windows
winget install Microsoft.WindowsTerminal yt-dlp.yt-dlp DenoLand.Deno shinchiro.mpv Gyan.FFmpeg
```

### From a clone of this repository

Run `./install.sh` (Linux and macOS) or `install.cmd` (Windows) in its folder.

## First run

Type `skydrop`. It opens on **Dallas, TX (75201)**: press `z`, type your ZIP
code or a place (`Memphis, TN`) and press Enter to switch; it's saved. `1`-`9`
switch screens, `0` opens Settings, `?` lists every key, `q` quits.

### API keys (all optional)

skydrop ships with no keys and needs none. In Settings (`0`), Enter on a
section's title opens it:

* **OpenWeather > API key**: a free key from
  [openweathermap.org](https://openweathermap.org/api) adds OpenWeather's
  current conditions and air quality (and minute-by-minute rain with a One Call
  subscription); *Daily call cap* keeps you within your plan.
* **National Weather Service > User-Agent**: skydrop sends a generic one; set
  your own, such as `skydrop (you@example.com)`, so the NWS can reach you if
  your requests ever cause a problem.
* **National Weather Service > API key**: only if the NWS gave you one; the
  API is free without.

Keys stay in your settings file, readable only by you:
`~/.config/skydrop/config.json` (Linux, macOS) or
`%APPDATA%\skydrop\config.json` (Windows).

## Screens

Press a screen's key, or step through them with Tab and the arrow keys. A wide
terminal adds a sidebar with radar, stations, almanac and more.

| Key | Screen | What's on it |
|-----|--------|--------------|
| 1 | Now | the big temperature and icon; wind (with an arrow), humidity, pressure and its trend, visibility, clouds, UV; the NWS forecast; a 12-hour chart of temperature, humidity on its own 0 to 100% scale at the right, and the chance of precipitation, colored by type; the nearest official station beside the model |
| 2 | Hourly | a 48-hour chart (temperature and feels-like on the left scale, the chance of precipitation on a 0 to 100% scale at the right, each hour's amount, the wettest hour's tagged) over a scrolling table: temperature, feels-like, precipitation chance and amount, wind, gusts, humidity, dew point, clouds, UV, thunder chance, wet-bulb globe temperature, pressure, visibility; the hour's details, highlights and the best times to be outside |
| 3 | 10-Day | icons, temperature range bars and NWS HeatRisk, the outlook at a glance, a highs-and-lows chart, and each day's NWS text and hours |
| M | Maps | NWS forecast maps (digital.weather.gov) of 16 kinds, from the highs to the hazards, at every forecast time for about a week; each town's number, isotherms, counties, roads, wind barbs and hazards to lay over them; your home's forecast through the days beside the map, and the forecast under the mouse. Alaska, Hawaii, Puerto Rico and Guam have maps of their own |
| 4 | Radar | single-site NEXRAD or the national mosaic; see [The radar](#the-radar) |
| F | Scenarios | future radar: the HRRR model's simulated radar for every hour of the next 18 to 48 hours, from its last several runs; the outlook for home, each hour's chance of rain at home, the chance maps, the best and worst case and each run; see [Future radar](#future-radar) |
| 5 | Stations | live readings from every station in and around your ZIP code (airport ASOS/AWOS, citizen CWOP, state road sensors, co-op, river and soil networks): a map, each one's last 24 hours, the newest reports |
| 6 | Alerts | each watch, warning and advisory as What, Where, When, Impacts and What to do; a TV-style map of your state, each county colored by its most serious alert, with a key, the bigger cities and your location (or the regional radar with warning outlines); nearby storm-based warnings, SPC watches and storm reports; the SPC severe and WPC excessive-rain outlooks for your point, the storm risk scale and the Hazardous Weather Outlook |
| 7 | Air & UV | the US AQI, every pollutant and the AQI and UV scales; the AQI and PM2.5 over the past 24 hours and the AQI over the next 24; the UV index through the day, the daily peaks, sun safety and sunburn time (it fits in about 160 x 45) |
| 8 | Sky & Almanac | sunrise, sunset, twilight and the day's light; the moon, its phases (to the minute) and tonight's moon drawn; NOAA normals and records, the week ahead and this month's highs against the normal; the sun's path, the next solstice and clock change, daylight through the year |
| 9 | NWS & Radio | the NOAA Weather Radio script, your NWS office's briefing, stories and headlines, the Hazardous Weather Outlook and the Area Forecast Discussion, in newspaper columns on a wide window |
| 0 | Settings | every setting, the data sources, connection tests and Active errors |
| L | Local on the 8s | full-screen WeatherSTAR-style pages with background music; `n` narrates them |
| & | Live stream | a pop-up over the top-left corner of any screen, playing Ryan Hall, Y'all's live coverage (or another YouTube channel's) with its sound; see [Live stream](#live-stream) |

### The Settings screen

Its sections (Location, Display, Tornado alarm, Warnings crawl, Radar, Maps,
Scenarios, Station feed, Voice and sound, Live stream, Music, OpenWeather,
National Weather Service, Data sources, About)
start closed, each title counting its settings and unsaved changes; Radar's
are in 15 groups that open the same way, and its lists (radars, layers,
placefiles, markers, colors, keys) open as cards. About shows the version and
opens the [credits](CREDITS.md). *Save and refresh*, *Test
connections* and *Discard changes* stay at the foot. Its keys are under
[Keys](#keys).

## The radar

One radar at a time, at full resolution: a NEXRAD (WSR-88D) or an airport TDWR.
The orange diamond and the rings around it mark that radar, and move on with it
when the map roams to the next one (on the mosaic they mark home).

The toolbox on the right is a stack of cards. In kitty, Ghostty and the
Windows window each chip and key in it is a block of its own, with a thin
outline in its colors. Each row's key follows its caption and each switch's
and button's key its name, in the key layout in use, so the whole toolbox works
from the keyboard. A click on a card's title bar (its `▾`) rolls the card up
into the bar, which then sums it up, and down again; they stay as you leave
them (Settings > Radar > Toolbox).

* **Radar**: site radar or the national mosaic (NOAA's, in cells of about a
  kilometer, read back to dBZ; `m`); the radar (`n` `N` or `◀` `▶` step through
  the nearest; *Auto* (`g`) follows the one nearest the map's middle; *Home*
  (`H`) goes to your home radar; the Sites card (`S`) lists them all, your
  starred ones ★ first: `*` there stars one, `s` shows only those, `h` makes
  one your home radar), its scan time and VCP.
* **Product** (`p` `P`): Level 3's REF reflectivity, VEL velocity, SRM
  storm-relative velocity, SW spectrum width, CC correlation coefficient, ZDR
  differential reflectivity, KDP specific differential phase, HC hydrometeor
  classification, VIL, ET echo tops, rainfall (1, 3 and 24 hours, storm total)
  and rain rate, base or composite, and TDWR's own; or Level 2, the radar's
  whole scan: REF, VEL, SW, ZDR, PHI, RHO and CFP at every tilt (4 to 20 MB a
  scan).
* **Elevation** (`e` `E`): Level 3's 0.5° to 3.1° (and X, Y and Z, the tilts
  below 0.5° some radars send), Level 2's every angle.
* **Loop**: Live or *Archive* (`A`), another time (Level 3 back to 2020, Level 2
  to the 1990s; `{` `}` an hour, PgUp PgDn a day); play, pause, step and jump
  (space `,` `.` `<` `>`), loop length (`[` `]`), speed in minutes of radar a
  second (`;` `'`), end pause (`:` `"`) and frames (`#`).
* **Map**: the background (`b` `B`), opacity (`%`), smoothing (`o`) and turn,
  and 1, 2 (side by side or stacked) or 4 linked panes (`v`), each with its own
  product, tilt, background and smoothing.
* **Layers**: storm tracks (`a`; `T` steps past and forecast), warnings by
  kind, watches, cities, station temperatures, range rings, radar sites, your
  markers and placefiles; the Layers card sets their order and which panes
  show each.
* **Tools**: inspect (`x`, or click the map), the center crosshair, following
  the GPS, copying a place, opening a file (`O`: Level 2 or Level 3, or a
  saved warning text, from disk or an address), the guide card (`i`)
  explaining every color, symbol and key, and the data and technology card
  (`I`): where each picture's data comes from, how skydrop decodes it and how
  the picture is built and sent to the terminal, with what's on screen now.

The map turns (right-drag, `(` `)`, `^` for north up), zooms at the mouse with
the wheel and pans with a drag; `C` marks its center and `X` copies a place.
Right after startup skydrop fetches what the Radar screen needs in the
background (its picture, every place name, the map for the whole country and
around home, the nearby radars' newest scans: 40 to 60 MB the first time, kept
for a month; Settings > Radar > Map > Preload), so far zooms and drags keep up.
With a GPS (gpsd, a serial NMEA receiver or Windows' location: Settings >
Radar > Location), `G` keeps the map on you.

The sidebar, or a box by the mouse (Settings > Radar > Hover text), shows the
value under the mouse with distance, direction, beam height and the warnings
it's in; the sidebar also lists tracked storm cells (strength, motion, hail,
mesocyclone and TVS flags, when one could reach you), warnings in view (click
one, or press `!`, to go there) and a nowcast of when rain will reach you.

Cards open over the map: **Sites**, **Layers**, **Alerts** (every storm-based
warning in the country, nearest first, with its counties, full text and
updates), **Placefiles** (`f`), **Markers**, **Radar data** (`*`: each scan's
time, source and size), **Keys**, **Color tables** and **Warning colors**.
Settings > Radar has them too.

Colors are GRLevelX color tables (`.pal`): pick a file or an address for each
product on the Color tables card, or put your own `ref.pal`, `vel.pal`,
`sw.pal`, `cc.pal`, `zdr.pal`, `kdp.pal`, `phi.pal`, `hc.pal`, `et.pal`,
`vil.pal`, `rate.pal` or `precip.pal` in `~/.config/skydrop/palettes/`.

### Placefiles

The Placefiles card (Settings > Radar > Placefiles, or the toolbox) lists
placefiles, the overlays GRLevel3 and RadarScope read (spotters, lightning,
storm attributes and more), from an address or a local file such as
`~/wx/mine.txt`, each on or off with its own name and zoom thresholds, in
drawing order. skydrop draws their text, places, icons (rotated, from icon
sheets), lines, polygons, triangles and images, honors their refresh times, zoom
thresholds and time ranges, and shows an item's details under the mouse. Two
from the Iowa Environmental Mesonet:

```
https://mesonet.agron.iastate.edu/request/grx/l3attr.txt
https://mesonet.agron.iastate.edu/request/grx/time_mot_loc.txt
```

Your own markers are on the Markers card: a name, a place, a shape and a
color, or a picture, each; `@` on the Radar screen adds one at the mouse.

## Future radar

The Scenarios screen (`F`) shows what radar would look like in the hours
ahead, as NOAA's High-Resolution Rapid Refresh (HRRR) model simulates it on its
3 km grid over the lower 48 states. A new run starts every hour and reaches 18
hours ahead (48 for the runs of midnight, 6 AM, noon and 6 PM UTC), and each
hour is forecast by several runs started at different times: the newest six
(Settings > Scenarios > Runs) are the scenarios, as NOAA's time-lagged
ensembles use them.

* **Outlook**: what the runs bring home (within 10 miles, the ring on the map)
  in the next 12 hours, grouped: "4 of 6 runs bring rain to Dallas, starting
  Saturday between 4 and 6 AM. 2 bring storms, starting around 3 AM." A click
  on a group, or `g` `G`, shows its newest run at the hour its rain starts.
* **The map**: the latest run, the chance of rain or of storms (the share of the
  runs with rain, or storms, within 10 miles of each place), the best or the
  worst case for home (↑ ↓ step them all, `w` `W` the Show row), or any run on
  its own (`e` `E`). Rain is drawn in greens, storms gold, snow white, sleet
  pink, freezing rain magenta and a wintry mix violet, from the model's own
  precipitation type; `t` switches to the Radar screen's dBZ colors. Every map
  says it's simulated.
* **The hours**: the strip under the map shows each hour's chance of rain at
  home, colored by what comes; ← → step, space plays, and the At home card
  lists them. `a` steps the view (around home, the region, all of it), and `I`
  opens a card on the model, its files and how the picture is made.

Each hour is about a megabyte (the model's radar and its precipitation type,
cut from files of 150 MB). They're fetched in the background and kept on disk
for two days; at startup the preload fetches every hour of every run (about
200 MB the first time, kept as 50 MB, then each new run's hours), so the next
hour or another scenario draws in a tenth of a second or less, and a zoom or a
drag in a third of a second (Settings > Scenarios > Preload). It's a model's
forecast, not an observation: storms in it are possibilities, not appointments.

## Warnings crawl and tornado alarm

The crawl shows watches, warnings and storm reports as they're issued. When they
don't fit, they take turns, newest first (*1/3* at the right): each one's name,
end time and distance stay put while its counties and zones scroll by. While one
covers your county, the county's name (from the NWS for your location) is lit up
after the warning's: "FREEZE WARNING  Dallas County  until 9:00 AM".
Settings > Warnings crawl sets the area (your ZIP code, county, 25 to 200
miles, or state), whether advisories and storm reports show, and the speed.

When a **new Tornado Warning covers your ZIP code** (its polygon overlaps your
ZIP code's outline, or it lists your county), skydrop:

1. plays three SAME bursts with the warning's own codes, then the 1050 Hz tone,
   as NOAA Weather Radio does (or the tone alone, or the two-tone attention
   signal, as you choose);
2. flashes a red banner with the threat (radar indicated or observed), where
   the storm is and is heading, and what to do;
3. reads the warning aloud, then plays the end-of-message bursts.

Any key acknowledges it; the crawl (or, with the crawl off, a red bar under the
tabs) keeps it in view until it ends. An upgrade to a Tornado Emergency sounds
again. The alarm can repeat every few minutes until acknowledged, and other
warnings for your ZIP code can get a chime or tone.

Settings > Tornado alarm can add other warnings to it (severe thunderstorm,
flash flood, extreme wind, snow squall, special marine, dust storm) and move
where it listens: a point, your GPS position, a radius round the radar on the
Radar screen, a county, an NWS office's area or anywhere. *Own sound file*
plays a sound of yours instead of the tones.

**Watch when closed** (Settings > Tornado alarm) starts a small background watch
that keeps checking from login while skydrop is closed, with the same alarm and
a desktop notification; a warning sounds once either way. Test it with *Test
tornado alarm* (`A` on the Settings screen) or `skydrop --test-alarm`, which use
the Required Weekly Test code.

The alarm plays only on your computer. Please don't record it and broadcast or
stream it: FCC rules (47 CFR 11.45) forbid transmitting EAS codes or the
attention signal, or a simulation of them, except in a real emergency or an
authorized test. skydrop is not a replacement for a NOAA Weather Radio, a
weather radio app or local sirens; use more than one way to get warnings.

## Live stream

`&` on any screen opens a pop-up over the top-left corner, under the tabs, that
plays a YouTube channel's live stream with its sound: Ryan Hall, Y'all, who
streams live coverage when severe weather breaks out, unless Settings > Live
stream names another channel. The pop-up says when the channel isn't live.
`&` again closes it; `|` or its *Mute* button mutes it, and it goes quiet by
itself while skydrop reads aloud or a tornado alarm sounds; *Browser* opens
the stream in your web browser instead.

skydrop draws the stream as it draws the radar: real pictures in kitty,
Ghostty, iTerm2 and sixel terminals, sextants or half blocks elsewhere, ASCII
too. Free programs do the rest; none comes with skydrop (to install them, see
[Programs skydrop uses](#programs-skydrop-uses)):

* **yt-dlp** finds the stream, with **deno** for YouTube. Distributions' own
  yt-dlp is often too old for YouTube: take yt-dlp's own download (on Linux,
  its build that brings its own Python), and update it with `yt-dlp -U`.
* **mpv** 0.36 or later plays it and its sound. Without mpv, **ffmpeg** plays
  it (with sound through PulseAudio or ALSA on Linux and AudioToolbox on macOS,
  none on Windows); an older mpv plays it in its own window.

`skydrop --live` checks it all: whether the channel is live, the stream's
title, and the programs found. Settings > Live stream sets the channel, where
it plays (the pop-up, mpv's own window or the browser), the pop-up's size, the
quality and frames a second, the volume, and where the programs are if skydrop
doesn't find them.

## Music

Local on the 8s plays background music, and `~` plays it, or stops it, on any
screen. Four smooth jazz tracks come with skydrop: Night in Venice, Airport
Lounge, Study And Relax and Bossa Antigua, by Kevin MacLeod (incompetech.com),
licensed under Creative Commons: By Attribution 4.0 (CC BY 4.0). Put your own
MP3s in your music folder (`~/.config/skydrop/music`, or
`%APPDATA%\skydrop\music` on Windows; Settings > Music > *Open music folder*
makes it and opens it) and skydrop plays them instead, shuffled. They stay on
your computer; skydrop never sends or copies them.

Windows' own player plays it on Windows. Elsewhere mpv does where it's
installed, else afplay on a Mac, or on Linux mpg123, ffplay, or PipeWire's or
PulseAudio's player where it reads MP3s (`sudo apt install mpv` if none does;
see [Programs skydrop uses](#programs-skydrop-uses)).
Other formats (OGG, FLAC, M4A) play where the player can. The music pauses
for an alarm and for the live stream, and with mpv or Windows' own player it
goes quieter while skydrop reads aloud. Settings > Music sets when it plays (in
Local on the 8s, always, or only with `~`), the volume, which tracks (yours,
skydrop's or both), shuffle, another folder and the player; `skydrop --music`
says what it found.

## Pictures in every terminal

Terminals, and versions of them, draw skydrop differently, so skydrop gets as
close to kitty and Ghostty as each allows. It asks the terminal its name and
version (over ssh too), what it can show and whether it can hold a frame back,
checks its own tables of what each terminal draws, and picks a mode:

| Mode | Terminals | What you get |
|------|-----------|--------------|
| kitty | kitty, Ghostty, WezTerm, Konsole, skydrop's own window | true pixels: the radar, the forecast maps, shaded icons, the big temperature and AQI, the county map, smooth charts, a lifelike moon |
| iterm | iTerm2 | the same pictures as iTerm2 inline images (WezTerm shows these too) |
| sixel | Windows Terminal 1.22+, foot, mlterm, xterm (`xterm -ti vt340`), Contour, recent VTE builds | the same pictures as sixel images (up to 255 colors each, no CRT glass) |
| blocks | Tilix, GNOME Terminal, Xfce Terminal, Terminator, Alacritty, macOS Terminal, xterm, the Windows console, tmux and anything else with Unicode | pictures in colored block characters, and braille and block charts: six pixels per cell (sextants) where the terminal draws them itself (VTE 0.60+, Alacritty 0.13.2+, Konsole 23.08+, kitty, Ghostty, WezTerm, foot), close to the kitty look; two (half blocks) elsewhere and in tmux, with line-art icons and block digits |
| ascii | basic consoles, fonts without block characters | plain characters |

Colors are 24-bit where the terminal supports it (xterm does, unasked),
otherwise 256 or 16. Terminals that can hold a frame back (synchronized output:
kitty, Ghostty, WezTerm, foot, Alacritty and others that say so) get whole,
flicker-free redraws. mlterm and terminals skydrop doesn't know get colors in
short codes, which they all read.

`skydrop --probe` shows what skydrop found, as do the `?` help card and the
Terminal panel in Settings. To override it, set Graphics, Block art and Colors
in Settings > Display, or for one run:
`skydrop --graphics blocks --block-art halves`. The CRT effect always draws
pictures in half blocks, in the phosphor's exact colors. tmux doesn't pass
pictures through, so they're off inside it.

skydrop's own window (`skydrop.exe`, or `skydrop --window` anywhere) is a small
terminal that draws like Ghostty with its default font: kitty pictures, the CRT
glass, and box lines, blocks, sextants and braille drawn to the pixel. On Linux
and macOS it needs tkinter and Pillow's ImageTk (see
[Programs skydrop uses](#programs-skydrop-uses)). `skydrop --window --probe`
says what the window found.

## Themes

Pick one in Settings > Display > Theme, or for one run with
`skydrop --theme NAME`; every color, chart, icon and the radar map follow it.

| Theme | Looks like |
|-------|------------|
| weatherstar | royal blue, gold and white: the classic Local on the 8s (the default) |
| midnight | near-black with soft colors, easy on the eyes at night |
| retro8s | steel and sky-blue panels, gold headings, a navy-to-orange title bar |
| star4000 | WeatherSTAR 4000 blue-violet with red-orange bars and yellow numbers |
| magnetic | light: the pale blue 1970s TV weather board with yellow and black magnets |

## CRT mode

CRT mode puts skydrop on an old cathode-ray tube: turn it on with **CRT
effect** in Settings (`0`) > Display, or for one run with `skydrop --crt` (or
`skydrop --crt amber`). The tube powers on, runs a BIOS-style POST screen
(program, display, glass, font, config, cache, data sources, network) and types
your screen out as down a slow serial line; any key skips ahead. It needs color
(`--no-color` turns it off for a run), and skips all that during a tornado
warning for your ZIP code, so the alarm shows at once.

Its effects come in two layers, as on a real tube: those on every screen work
in any color terminal; those on the glass need kitty or Ghostty, with Graphics
on kitty (the automatic choice there), and lie over the real, selectable text
as see-through pictures. Graphics on blocks or ascii drops the glass and keeps
the rest.

The phosphor is green (P1), amber (P3), white (P4) or color (the theme's own).
A one-color phosphor puts every color, pictures included, on its brightness
ramp from the tube's raised black to a washed-out white, keeping text at least
half bright and dark letters on a lit bar dark; every page, even a light
theme's, becomes the tube's black.

### The Display rows

| Row | What it does |
|-----|--------------|
| Background | the theme's own, black, deep blue, blue black, ink, near black, dark slate, charcoal, any `#RRGGBB` (Enter types one), or the terminal's own, showing its background and transparency; magnetic keeps its own, and CRT mode uses the tube's black |
| Rounded corners | ╭╮ rounded or ┌┐ square box corners (ASCII mode uses `+-\|`) |
| Block art | auto, sextants (six pixels a cell) or halves (two, with line-art icons and block digits): how pictures are drawn when Graphics is blocks; see [Pictures in every terminal](#pictures-in-every-terminal). Under the CRT effect it's always halves |
| Meters | the look of every meter and of the next hour's rain columns: LED segments, LED dots, bricks, raised blocks, a solid bar or shaded blocks █▓▒░ |
| Meter blocks | auto, legacy blocks or plain blocks (▌ ▖ ▊ ▕). The first four meter looks use Unicode's Symbols for Legacy Computing; auto uses them where the terminal draws them itself: kitty, Ghostty, WezTerm, foot, Konsole 23.08+, the VTE terminals, and Alacritty 0.13.2+ for the LED looks |
| CRT effect | on or off; on plays the power-on and the POST screen |
| CRT phosphor | green (P1), amber (P3), white (P4) or color |
| CRT font | VT323, Glass TTY VT220, IBM 3270, Px437 IBM VGA, Terminus or the terminal's own, marked when installed or in use; see [Fonts](#fonts) |
| CRT font size | ← → step half a point, stopping at the font's pixel-sharp sizes (marked *sharp*); Enter goes back to its own sharp size. Each font keeps its size |
| CRT effects | a summary ("all standard", "2 changed · 1 off"); Enter, or `c` anywhere on Settings, opens the [CRT effects card](#the-crt-effects-card); `R` sets every effect back to 5 |

Meters, Meter blocks and the CRT rows apply and save as you change them (in
kitty the font and size too); Background, Rounded corners and Block art save
with the rest of the screen (`S`), like the theme.

### The CRT effects card

The card's top rows are CRT effect, Phosphor, Font, Font size and Meters, as on
the Display rows. Below them each effect has a level from 0 (off) through 5
(the standard look) to 10 (twice as strong); changes show and save at once, and
the line under the list says what the level comes to ("burns in after 45 s on
screen", "a black of #06160C").

* **On every screen**: Raised blacks; Power-on (0.85 s at 5); Persistence
  (trails behind moving text and highlights); Burn-in (a ghost of the
  longest-shown bars and borders, after 90 s at 5; 0 wipes it); Sync slips (a
  row jumps right and back, about every 13 s at 5); Typewriter (a full screen
  in about 0.9 s at 5; rows that keep changing, like the crawl, change at
  once); POST screen (it needs 56x18 cells); Blinking alerts (only a new
  warning on the status line blinks, until you press a key); Update flash
  (numbers flash when fresh data changes them).
* **On the glass**: Scanlines, Aperture grille, Bloom, Soft focus, Color
  fringes, Vignette, Grain, Flicker, Hum bar (a band drifting down every nine
  seconds), Curvature (text and scanlines stay straight), Glare and Bezel (a
  frame over the outer ring of cells; it needs 64x16 cells).

Keys on the card: `j` `k` (or the arrows, Tab, Shift-Tab, PgUp PgDn, Home End,
`g` `G`) pick a row; `h` `l` (or arrows, `-` `+`) lower or raise it, or change
a top row's choice; `0`-`9` set the level (`l` goes on to 10); Enter or space
switches an effect off and back, or acts on a top row (CRT mode on or off, the
next phosphor or meter look, the font set in kitty again or its lines copied,
the font's own size); `T` tries an effect now (replays the power-on, wipes the
burn-in, slips a row, types the screen again, runs the POST screen, shows a
test alert, flashes the numbers or restarts the hum bar); `R` puts it back to
5, `A` every effect; `U` restores the levels the card opened with; Esc, `q`,
`c` or Backspace closes it. With the mouse, click a meter's segment to set it,
◂ or ▸ to change a choice, or a row to pick it (again to switch a top row); the
wheel moves the pick, and a click outside closes the card.

### Fonts

A bitmap-style font finishes the look. Pick it on the CRT font row (or the
card's Font row) and its size on CRT font size (or the card's Font size row).

**In kitty, skydrop sets the font itself.** It writes `font_family` and
`font_size` between `# BEGIN skydrop font` and `# END skydrop font` at the end
of `kitty.conf`, where they win over earlier font lines, and has kitty reload,
so every kitty window changes at once. The first time, it saves a copy as
`kitty.conf.skydrop-backup`; nothing else in the file changes. To go back to
kitty's own font, pick *the terminal's own* font or delete the block. skydrop
uses the config kitty was started with (`--config` included), and only when
kitty is its own terminal on this computer: over ssh or inside tmux it copies
the lines instead. Very old kitty versions can't reload on request; update
kitty. A font that isn't installed is left out, so kitty doesn't fall back to
another.

**Elsewhere**, Enter on the CRT font row copies the lines for the terminal's
config: `font-family = "VT323"` and `font-size = 18.75` for Ghostty
(Ctrl+Shift+, reloads it); other terminals get the font's name.

The sizes ← → stop at are pixel-sharp on a screen at 100% or 200% scaling (a
little soft at 125% or 150%):

| Font | Sharp sizes (pt) | Where to get it |
|------|------------------|-----------------|
| VT323 | 18.75 (it starts there), 37.5 | [Google Fonts](https://fonts.google.com/specimen/VT323) |
| Glass TTY VT220 | 15 (it starts there), 30 | `sudo apt install fonts-glasstty` |
| IBM 3270 | any: smooth outlines (it starts at 13) | `sudo apt install fonts-3270` |
| Px437 IBM VGA 8x16 | 12 (it starts there), 24, 36 | the [Ultimate Oldschool PC Font Pack](https://int10h.org/oldschool-pc-fonts/) |
| Terminus | 9, 10.5, 12 (it starts there), 13.5, 15, 16.5, 18, 21, 24 | `sudo apt install fonts-terminus fonts-terminus-otb` (kitty draws no bitmap fonts, so it uses Terminus (TTF) from fonts-terminus) |

To install all five on Linux Mint or Ubuntu, then restart skydrop (it looks
for fonts when it starts):

```bash
sudo apt install -y fonts-glasstty fonts-3270 fonts-terminus fonts-terminus-otb curl unzip
mkdir -p ~/.local/share/fonts/skydrop-crt && cd ~/.local/share/fonts/skydrop-crt
curl -fL -o VT323-Regular.ttf https://raw.githubusercontent.com/google/fonts/main/ofl/vt323/VT323-Regular.ttf
curl -fL -o /tmp/oldschool_pc_fonts.zip https://int10h.org/oldschool-pc-fonts/download/oldschool_pc_font_pack_v2.2_linux.zip
unzip -jo /tmp/oldschool_pc_fonts.zip "ttf - Px (pixel outline)/Px437_IBM_VGA_8x16.ttf" "ttf - Px (pixel outline)/PxPlus_IBM_VGA_8x16.ttf"
rm /tmp/oldschool_pc_fonts.zip && cd ~ && fc-cache -f
```

On macOS and Windows, download them from the links above (Glass TTY VT220
from [github.com/svofski/glasstty](https://github.com/svofski/glasstty), IBM
3270 from [github.com/rbanffy/3270font](https://github.com/rbanffy/3270font),
Terminus TTF from [files.ax86.net/terminus-ttf](https://files.ax86.net/terminus-ttf/))
and double-click each to install it (Font Book on a Mac, **Install** on
Windows). In kitty on a Mac, skydrop sets the font as on Linux.

### In the config file

The display settings sit in `~/.config/skydrop/config.json` like this:

```json
"background": "theme", "rounded_borders": "on",
"meter_style": "led", "meter_blocks": "auto",
"crt": false, "crt_phosphor": "green", "crt_font": "own", "crt_font_sizes": {"vt323": 18.75},
"crt_levels": {"blacks": 5, "power": 5, "trails": 5, "burn": 5,
  "slips": 5, "type": 5, "post": 5, "blink": 5, "flash": 5,
  "scanlines": 5, "grille": 5, "bloom": 5, "focus": 5, "fringes": 5,
  "vignette": 5, "grain": 5, "flicker": 5, "hum": 5, "curve": 5,
  "glare": 5, "bezel": 5, "scale": 2}
```

`background` is `theme`, `terminal` or a `#RRGGBB` color; `meter_style` led,
dots, bricks, raised, solid or shade; `meter_blocks` auto, legacy or plain;
`crt_font` vt323, glasstty, ibm3270, px437, terminus or own; `crt_font_sizes`
each font's size in points (a font left out starts at its sharp size). `scale`
marks the levels' 0 to 10 scale; leave it as it is.

To save them from the command line: `skydrop --set crt=on crt_phosphor=amber
meter_style=dots crt.scanlines=8 crt_font=vt323 crt_font_size=18.75` (`crt.`
plus any effect in `crt_levels`; `crt_font_size` is the chosen font's size, or
`standard`). These reach kitty the next time you change the font or its size
in skydrop.

### Performance

The terminal blends the glass again on every redraw, so skydrop sends it once
per screen size, moves grain, flicker and the hum bar together at most ten
times a second, updates the glow at most every 0.3 s, and sends nothing when
nothing changed. On a slow machine, set Flicker, Grain and Hum bar to 0 (then
the terminal redraws only when skydrop draws), or set Graphics to *blocks*,
which drops the glass and keeps every text effect. A terminal without a
graphics card (a virtual machine, a remote desktop) draws the glass in
software, the heaviest case.

## Read aloud

Press `s` on any screen with a forecast (Now, Hourly, 10-Day, Maps, Radar,
Scenarios, Stations, Alerts, Air, Sky, NWS & Radio and every page of Local on
the 8s). The sentence
being read is highlighted at the bottom; `[` and `]` go back and forward a
sentence, and `s` or Esc stops. `skydrop --speak` reads current conditions,
`skydrop --speak daily` the forecast (any screen's name works: now, hourly,
daily, maps, radar, scenarios, stations, alerts, air, sky, office).

The voice is Piper, offline on your computer: pick a voice and speed in
Settings > Voice and sound, then Download voice. Without Piper, skydrop uses
pico2wave, espeak-ng, festival or speech-dispatcher on Linux, `say` on macOS
and the built-in voices on Windows. Sound plays through pw-play (PipeWire),
paplay (PulseAudio), aplay (ALSA) or ffplay on Linux, `afplay` on macOS and
Windows' own player on Windows.

## Keys

| Keys | What they do |
|------|--------------|
| 1-9, 0, M, F | jump to a screen (0 is Settings, M the forecast maps, F the future radar). On Radar, M and F are its markers and placefiles keys: Tab goes on to Scenarios, or click a screen's name in the tab row |
| Tab, ← →, h l | next or previous screen, Shift-Tab back (arrows pan the map on Radar and step through the times on Maps and Scenarios) |
| ↑ ↓, j k | move the selection or scroll |
| PgUp PgDn, space | page up and down |
| Home End, g G | top and bottom |
| J K | scroll the detail pane or sidebar |
| s | read this screen aloud (again, or Esc, to stop) |
| [ ] | previous / next sentence while reading |
| L | Local on the 8s (← → change pages, space pauses, n turns narration on or off, s reads the page, ~ music, Esc leaves) |
| ~ | plays the background music, or stops it, on any screen (Local on the 8s plays it by itself) |
| & | the live stream's pop-up, on any screen (`&` again closes it) |
| \| | mutes the live stream, and turns its sound back on |
| z | switch to another ZIP code or place (it's saved; `skydrop --zip` tries one without saving) |
| r, F5 | refresh now |
| u | switch between °F and °C |
| ? | help (↑ ↓ scroll it where it doesn't fit); `c` there opens the credits |
| Ctrl-L | redraw the screen |
| Ctrl-Z | suspend skydrop; `fg` brings it back (Linux and macOS) |
| q | quit |
| any key | acknowledges a tornado alarm |
| Radar | `p` `P` product, `e` `E` elevation, `n` `N` radar site, `g` auto radar, `H` home radar, `S` radar list, `m` site radar or mosaic, `v` panes (1, 2, 2 stacked, 4), `V` next pane, `+` `-` zoom, arrows pan, `(` `)` turn, `^` north up, `c` center on home, `C` crosshair, space `,` `.` `<` `>` loop, `[` `]` its length, `;` `'` its speed, `:` `"` its pause at the end, `#` its frames, `A` archive (`{` `}` an hour, PgUp PgDn a day), `O` open a file, `x` inspect, `X` copy the place, `a` storm tracks, `T` past or forecast tracks, `o` smoothing, `%` opacity, `l` `t` `w` cities, temperatures, warnings, `d` range rings, `D` radar sites, `M` markers, `@` add one, `F` placefiles (`f` their card), `Y` layers, `W` alerts, `!` the next alert in view, `*` the radar data, `G` follow the GPS, `y` mosaic layer, `b` `B` map background, `i` the radar guide, `I` the data and technology. Settings > Radar > Keys switches to WASD (W A S D pan, Q E turn, `=` `-` zoom, `[` `]` tilt, `,` `.` loop length, `` ` `` and 1-0 Level 3 products, F1-F7 Level 2, ← → step, Shift+← → first and last frame, `g` site radar or mosaic, `b` auto radar, `m` adds a marker, `z` `B` background, `k` storm tracks, `R` range rings, `W` warnings, `!` alerts card, `\` next alert; Tab changes screens) or sets your own key for any of them, the archive's Now, Set and 10 minutes included |
| Maps | `m` `M` or ↑ ↓ what to map, `T` `P` `S` `W` `H` `A` step the Temp, Precip, Sky, Wind, Moisture and Alerts rows, ← → the time (Shift a day), Home End the first and last, space plays them (Esc stops), `+` `-` zoom, `a` the area's view, `c` back home, `n` values, `i` isotherms, `o` counties, `d` roads, `b` wind barbs, `w` hazards, `I` the data and technology (on Radar, where `M` is markers, Tab or a click on the tab gets you here) |
| Scenarios | ↑ ↓ or `v` `V` the scenario (the latest run, the chance of rain or storms, the best or worst case, each run), `w` `W` the Show row, `e` `E` a run, `g` `G` an outlook line, ← → the hour (Shift 6 hours), Home End the first and last, space plays them (Esc stops), `t` colors, `+` `-` zoom, `a` the view, `c` back home, `o` counties, `i` roads, `n` towns, `d` the home ring, `I` the data and technology (on Radar, where `F` is placefiles, Tab or a click on the tab gets you here) |
| Stations | `f` filter, `o` sort, `+` `-` radius, Enter uses the selected station for current conditions |
| Settings | ↑ ↓ move, Enter or → on a section's title opens it, Enter or ← closes it, Esc leaves the section you're in, `+` `-` open or close them all, PgUp PgDn previous and next section, Home End first and last, `/` find a setting by name (it opens its section), ← → change a choice, switch or number, Enter edits or toggles, `S` or Ctrl-S save, `T` test connections, `D` `D` discard changes, `R` restore deleted sources, `A` test the tornado alarm, `x` delete a data source, `e` edit its address, `v` shows the API keys |
| Window | in skydrop's own window: F11 or Alt+Enter full screen, Ctrl+= Ctrl+- font size, Ctrl+0 the size in Settings, drag to select (Shift+drag while skydrop has the mouse), Ctrl+Shift+C or a right-click copies, Ctrl+V or Shift+Insert pastes |
| CRT effects card | `c` on the Settings screen; see [The CRT effects card](#the-crt-effects-card) |

On Radar, Maps and Scenarios each toolbox row shows its key after its caption
(and each switch or button after its name), so a setting is a key away.

The mouse works too: click a tab, a row on Hourly, 10-Day or Stations for its
details, or a section's title on Settings; scroll with the wheel; click or drag
the scroll bar of Hourly's table. On Radar, click the toolbox buttons (or a
card's title to roll it up), click the map to inspect a point, drag to pan,
scroll or double-click to zoom (a right double-click zooms out), right-drag to
turn, middle-click for the nearest NEXRAD, drag a pane divider, and click a
warning in the sidebar to go to it. On Maps and Scenarios, point at the map to
read the forecast there, drag it, scroll or double-click to zoom (a right
double-click zooms out), right-click to center it, and click the time strip, a
chip, an outlook line or a card's title. On these three screens whatever you
click (a button, a card's title, a warning, a mark on the time strip) blinks
once, its colors swapped for a fifth of a second, so you see the click took.

## Data sources

Settings > Data sources lists every source skydrop contacts: Enter turns one
off (it's never contacted while off), `x` deletes it, `e` changes its address
if a provider moves, and *Restore deleted sources* brings them all back. All
are free; none needs an account except the optional OpenWeather, with your own
key.

| Source | Used for | Terms |
|--------|----------|-------|
| National Weather Service API (api.weather.gov) | forecasts, hourly and gridpoint data, observations, alerts, office products, NOAA Weather Radio scripts, station, radar and county lists | U.S. Government, public domain |
| NWS National Digital Forecast Database (digital.weather.gov) | the forecast maps | U.S. Government, public domain |
| NOAA HRRR model on NOAA Open Data (AWS) | the future radar: simulated radar and precipitation type, every hour of its last several runs | NOAA Open Data Dissemination, public domain |
| NEXRAD Level 3 on NOAA Open Data (AWS) | single-site radar: every product and tilt, with history for loops | NOAA Open Data Dissemination, public domain |
| NEXRAD Level 2 archive and real-time feed on NOAA Open Data (AWS) | Level 2 products: every tilt at full resolution, back to the 1990s | NOAA Open Data Dissemination, public domain |
| TDWR list (api.weather.gov) | the airport radars | U.S. Government, public domain |
| NWS tgftp radar products | the latest storm tracks, hail, mesocyclone and TVS detections; backup for site radar | U.S. Government, public domain |
| NOAA MRMS radar (opengeo.ncep.noaa.gov) | the national radar mosaic | U.S. Government, public domain |
| Open-Meteo forecast | 16-day hourly and daily model forecasts, UV index | open source (AGPL-3.0), data CC BY 4.0 ("Weather data by Open-Meteo.com"); the free API is non-commercial |
| Open-Meteo air quality | US AQI and pollutants from CAMS | open source (AGPL-3.0), data CC BY 4.0, with modified Copernicus (CAMS) information; the free API is non-commercial |
| Iowa Environmental Mesonet | live station networks, SPC/WPC outlooks for your point, storm reports, warning polygons and texts, storm attributes, the NWS office list, radar backup | Iowa State University open data, open-source code |
| NOAA RCC ACIS | normals, records, month and year precipitation | NOAA Regional Climate Centers, public |
| U.S. Census TIGERweb | radar map lines, city names, ZIP code outlines, county outlines for the warnings map | U.S. Government, public domain |
| Zippopotam.us | ZIP code lookup without a key | open source (MIT), GeoNames data CC BY 4.0 |
| RainViewer | radar backup outside the U.S. | free for personal and educational use ("Weather data by RainViewer", kept on the map) |
| NASA GIBS | GOES infrared satellite layer | NASA open data, acknowledged as GIBS asks |
| USGS The National Map | imagery and topo map backgrounds | U.S. Government, public domain |
| OpenStreetMap tiles | street-map background (off unless you turn it on) | © OpenStreetMap contributors, ODbL; the credit stays on the map |
| Piper voices on Hugging Face | downloading voices | each voice under its recordings' license, some non-commercial or research only |
| OpenWeather (optional, your own key) | extra current conditions, air quality and, with a One Call subscription, minute-by-minute rain | commercial service with a free tier; data ODbL ("Weather data provided by OpenWeather") |

Placefiles you add are fetched from the addresses you give. The live stream
reaches YouTube only while its pop-up is open: the channel's live page, then
the stream through yt-dlp and the player. [CREDITS.md](CREDITS.md) gives the
credit each source asks for, and each voice's license.

## Command line

```
skydrop                    the full-screen app
skydrop --window           the app in a window of its own, drawn as Ghostty draws it (skydrop.exe always is)
skydrop --local8s          start in Local on the 8s
skydrop --screen M         start on a screen: 1-9, 0 (Settings), M (Maps) or F (Scenarios)
skydrop --zip 90210        another place for this run only ("City, ST" works too)
skydrop --now              print current conditions and exit
                            (also --hourly --daily --maps --radar --scenarios --stations --alerts --air --sky
                            --office)
skydrop --json             the merged data as JSON
skydrop --raw              the raw API responses as JSON
skydrop --width 100        the width of the one-shot printouts
skydrop --no-color         plain one-shot printouts (and the app without the CRT effect)
skydrop --speak [screen]   read a forecast aloud (now, hourly, daily, maps, radar, scenarios, stations,
                            alerts, air, sky or office)
skydrop --test-alarm       play the tornado alarm as it will sound
skydrop --watch            watch for tornado warnings without a window (Settings starts this for you)
skydrop --watch-stop       stop the background watch
skydrop --get-voice NAME   download a Piper voice and use it
skydrop --check            test every data source, and say what each feature found here
skydrop --live             whether the live stream's channel is on the air, and what plays it here
skydrop --music            when the music plays, the player found here, your music folder and its tracks
skydrop --probe            show which terminal this is and what it supports
skydrop --graphics MODE    auto, kitty, sixel, iterm, blocks or ascii for this run
skydrop --block-art ART    auto, sextants or halves (pictures in block characters) for this run
skydrop --theme NAME       weatherstar, midnight, retro8s, star4000 or magnetic for this run
skydrop --crt [PHOSPHOR]   CRT mode for this run: on, off, color, green, amber or white
skydrop --units metric     units for this run
skydrop --set KEY=VALUE    change a setting without opening the app
skydrop --licenses         the licenses of skydrop and of the fonts, code and music it includes
skydrop --credits          the credits: the data, maps, fonts, code, music, voices and programs it uses, and their terms
skydrop --version          the version
```

## Files

| Linux and macOS | What |
|------|------|
| `~/.config/skydrop/config.json` | your settings and keys (readable only by you); edit them on the Settings screen |
| `~/.config/skydrop/palettes/` | your own radar color tables (optional) |
| `~/.config/skydrop/music/` | your own music for the background music (optional) |
| `~/.config/autostart/skydrop-watch.desktop` (Linux), `~/Library/LaunchAgents/skydrop.watch.plist` (macOS) | starts the background tornado watch when you log in (only with Watch when closed on) |
| `~/.local/share/skydrop/` | the program, its private Python, voices, this README, the credits and `uninstall.sh` |
| `~/.cache/skydrop/` | cached data, map tiles, radar scans, the future radar's hours, speech audio, `skydrop.log` and `watch.log` |
| `~/.local/bin/skydrop` | the command |
| `/usr/lib/skydrop/`, `/usr/bin/skydrop` | the program and the command, when installed from the .deb |

| Windows | What |
|------|------|
| `%APPDATA%\skydrop\config.json` | your settings and keys |
| `%APPDATA%\skydrop\palettes\` | your own radar color tables (optional) |
| `%APPDATA%\skydrop\music\` | your own music for the background music (optional) |
| `%LOCALAPPDATA%\skydrop\` | the program, its private Python, voices, this README, the credits and `uninstall.cmd` |
| `%LOCALAPPDATA%\skydrop\cache\` | cached data, radar scans, the future radar's hours, speech audio, `skydrop.log` and `watch.log` |
| `%LOCALAPPDATA%\skydrop\bin\skydrop.cmd` | the command |
| `skydrop-4.6.2-windows.exe`, wherever you put it | the Windows app; while it runs, it is unpacked in a temporary folder (`%TEMP%\_MEI` and some digits) |
| the Run key under `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion` | starts the background tornado watch when you log in (only with Watch when closed on) |

## Troubleshooting

* **`skydrop: command not found`, or on Windows "not recognized"**: open a new
  terminal window, so it sees the PATH the installer set, or run
  `~/.local/bin/skydrop` (on Windows, use the Start menu).
* **No pictures**: check `skydrop --probe`; inside tmux they're off on purpose.
  In kitty or Ghostty, set Graphics to kitty to force them. On Windows they
  need Windows Terminal 1.22 or newer (`--probe` should say sixel) or the app.
  If your iTerm2 is too old for its own inline images, set Graphics to sixel.
* **Boxes or gaps in the radar, moon or icons in a block-character terminal**:
  set Settings > Display > Block art to halves, or run with
  `--block-art halves` (`--probe` says "pictures in sextants" when it uses
  them). Set it to sextants to try them in a terminal skydrop doesn't know.
* **Boxes or question marks instead of icons**: use a font like DejaVu Sans
  Mono, or set Graphics to ascii; the 💧 in the title bar needs an emoji font.
  **Boxes instead of meter segments**: set Meter blocks to plain blocks, or
  Meters to the solid bar or shaded blocks. **Broken box corners**: turn
  Rounded corners off.
* **SmartScreen or an antivirus program stops skydrop.exe**: see
  [Windows: the app](#windows-the-app).
* **`skydrop --window` says it needs tkinter**: see
  [Programs skydrop uses](#programs-skydrop-uses).
* **macOS: the installer asks for the command line developer tools**: that's
  Apple's Python asking to be installed. Accept, or `brew install python`, then
  run `bash install.sh` again.
* **No alarm sound**: `skydrop --test-alarm` names the audio player it uses; on
  Linux without one, install `alsa-utils`. Check the volume, and that Tornado
  alarm is on in Settings > Tornado alarm. The background watch logs what it
  sees to `~/.cache/skydrop/watch.log`; `skydrop --watch` in a terminal shows
  it as it happens.
* **No sound when reading aloud**: Settings > Voice and sound > Test voice; the
  Settings sidebar shows the speech engine and audio player found.
* **The radar says it has no data**: it may be down for maintenance; press `n`
  for the next nearest radar, or `m` for the national mosaic.
* **The live stream doesn't play**: `skydrop --live` says whether the channel is
  live and which programs skydrop found. A yt-dlp error is nearly always an old
  yt-dlp (`yt-dlp -U`) or a missing deno; a yt-dlp that needs a newer Python
  (Mint 21 and Ubuntu 22.04 have 3.10) wants its own build, and `skydrop --live`
  gives the command. If the pop-up stays on "Starting the stream", set Settings >
  Live stream > Play in to window (mpv's own window) or browser. *Browser* in
  the pop-up always works.
* **OpenWeather says "Invalid API key"**: new keys take a few hours to work;
  endpoints that need a paid plan are skipped.
* **Something in Active errors, or a source keeps failing**: Settings (`0`)
  lists every error since skydrop started, with its source; most clear on the
  next refresh. A failing source is skipped while the others fill in; turn it
  off to stop trying it. Open-Meteo's free tier allows 10,000 requests a day
  per network address.
* **CRT mode shows no scanlines, glow or bezel**: those need kitty pictures
  (kitty or Ghostty, not inside tmux). On Windows, the **skydrop CRT** profile
  in Windows Terminal has its own scanlines and glow.
* **CRT mode uses CPU while nothing changes**: set Grain, Flicker and Hum bar
  to 0 (see [Performance](#performance)). **The bezel cuts off a corner**: keep
  Bezel at 5 or below; above that its rounded corners cover the corner cells on
  purpose.
* **I want kitty's own font back, or skydrop can't set it**: see
  [Fonts](#fonts).
* **Something else**: details go to `~/.cache/skydrop/skydrop.log`
  (`%LOCALAPPDATA%\skydrop\cache\skydrop.log` on Windows).

## Uninstall

Run `~/.local/share/skydrop/uninstall.sh` (the installer archive on Linux and
macOS), `sudo apt remove skydrop` (the .deb), or
`%LOCALAPPDATA%\skydrop\uninstall.cmd` on Windows (or double-click it there).
Each stops the background tornado watch and removes its login entry, and keeps
your settings (`~/.config/skydrop`, or `%APPDATA%\skydrop`) unless you add
`--purge` (`-Purge` on Windows), which keeps the music you put in its music
folder. `kitty.conf` is left alone: delete its
`# BEGIN skydrop font` block to go back to your own font.

## Credits

[CREDITS.md](CREDITS.md) names everyone whose data, maps, fonts, code, music,
voices and programs skydrop uses, with the credit each asks for and its terms; the app
shows it too (`?` then `c`, or Settings > About), and `skydrop --credits`
prints it. In short: weather data from the U.S. National Weather Service, NOAA,
the Iowa Environmental Mesonet of Iowa State University, Open-Meteo.com (CC BY
4.0), NASA, the U.S. Census Bureau, USGS, RainViewer, © OpenStreetMap
contributors and GeoNames, and OpenWeather with your own key. The color tables
and placefiles follow the GRLevelX formats by Gibson Ridge Software. Voices by
the Piper project (Open Home Foundation), each under its recordings' license.
skydrop's window works out its cell and draws box lines, blocks and braille the
way Ghostty does (MIT License, Mitchell Hashimoto and Ghostty contributors), in
JetBrains Mono (SIL Open Font License 1.1) or DejaVu Sans Mono, with the 💧 from
Noto Color Emoji (SIL Open Font License 1.1); the licenses are in
`skydrop/fonts`. The music is by Kevin MacLeod (incompetech.com), licensed
under Creative Commons: By Attribution 4.0 (its credits, what skydrop changed
and the license are in `skydrop/music`).
skydrop.exe is built with PyInstaller and carries Python, Tcl/Tk, Pillow, numpy
and tzdata, each under its own license (`skydrop.exe --licenses` prints them
all).
The look is a tribute to The Weather Channel's WeatherSTAR 4000; skydrop isn't
affiliated with The Weather Channel, Ghostty, Gibson Ridge or any data
provider, nor with YouTube or Ryan Hall, Y'all, whose live stream `&`
plays.
