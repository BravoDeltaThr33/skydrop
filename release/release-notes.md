skydrop 4.6.2 fixes the **live stream's yt-dlp on Linux Mint 21 and Ubuntu 22.04**: the README and `skydrop --check` give yt-dlp's own build for Linux, which brings its own Python, and the voice is ready for Piper 2.0. 4.6.1 brought **smooth jazz**: the four tracks that come with skydrop are now soft, smooth jazz by Kevin MacLeod (incompetech.com). 4.6.0 added **background music**: Local on the 8s plays it, and `~` plays it on any screen, from skydrop's own tracks or from the MP3s you put in your own music folder. 4.5.0 added the **credits**: every data source, map, font, voice, library and program skydrop uses, with the credit each asks for and its terms, in the app (`?` then `c`, or Settings > About), from `skydrop --credits` and in `CREDITS.md`. 4.4.0 added a **live stream on any screen**: `&` plays Ryan Hall, Y'all's live severe weather coverage from YouTube, with its sound, in a pop-up over the top-left corner, drawn the way skydrop draws its radar; and on Radar, Maps and Scenarios a button you click blinks once. 4.3.1 was a **check of every key, click and command-line option** against what it does, with fixes where they didn't match, and a help (`?`) that scrolls and lists every key. 4.3.0 gave **every row of the toolbox a key** on the Scenarios, Maps and Radar screens, shown beside it, and added **`I`**, a card on the data and technology behind each of those screens' pictures. 4.2.0 added a **Scenarios screen**: future radar from NOAA's HRRR model for your area, hour by hour up to two days ahead, from its last several runs, with the chance of rain and storms at home and when they're likely. 4.1.0 added a **Maps screen**: the National Weather Service's forecast maps for your area, a week ahead, quick to drag and zoom since 4.1.2. Since 3.18.0, skydrop's **Radar screen has become a full radar workstation**: Level 2 data, the airport radars, an archive back to the 1990s, a map that turns and redraws in about a second, up to four panes with their own settings, a toolbox of cards that roll up, and cards for radars, layers, alerts, placefiles, markers, color tables and keys.

## Downloads

| System | File | Install |
|---|---|---|
| Debian, Ubuntu, Mint | `skydrop_4.6.2_all.deb` | `sudo apt install ./skydrop_4.6.2_all.deb` |
| Any Linux | `skydrop-4.6.2-linux.tar.gz` | `tar xzf skydrop-4.6.2-linux.tar.gz && cd skydrop-4.6.2 && ./install.sh` |
| macOS | `skydrop-4.6.2-macos.zip` | unzip, then `cd ~/Downloads/skydrop-4.6.2-macos && bash install.sh` |
| Windows 10 and 11: the app | `skydrop-4.6.2-windows.exe` | download it and double-click it; nothing to install |
| Windows 10 and 11: in a terminal | `skydrop-4.6.2-windows.zip` | Extract All, then double-click `install.cmd` |
| Screenshots | `skydrop-4.6.0-screenshots.zip` | every screen, theme, CRT phosphor and drawing mode, sextants included, taken with 4.6.0 (before the smooth jazz) |

`SHA256SUMS.txt` has the checksums. skydrop starts with the weather for Dallas,
TX (75201); press `z` to set your own ZIP code. No account or API key is needed.
Installing over 3.18.0 keeps your settings, and the Windows app shares them with
the terminal version. The app isn't signed with a paid certificate, so the first
time Windows SmartScreen may say it protected your PC: choose **More info**, then
**Run anyway**. The programs each feature needs beyond Python and Pillow (the
live stream's yt-dlp and mpv, a voice, a sound player, gpsd and the rest), with
the command that installs each on Linux, macOS and Windows, are in the README's
install instructions under *Programs skydrop uses*.

## What's new

* **4.6.2, the live stream's yt-dlp and the voice**: yt-dlp's versions after
  2026.10.21 need Python 3.11 or later, which Linux Mint 21 and Ubuntu 22.04
  don't have, so the README and `skydrop --check` now give yt-dlp's own build
  for Linux, which brings its own Python; when a yt-dlp says its Python is too
  old, the pop-up says so and `skydrop --live` gives the command that replaces
  it. The voice uses Piper's new package name (Piper 2.0 drops the old one),
  and the installers keep Piper below 2.0 for now.
* **4.6.1, smooth jazz**: the four tracks that come with skydrop are now soft,
  smooth jazz by Kevin MacLeod (incompetech.com): Night in Venice, Airport
  Lounge, Study And Relax and Bossa Antigua, at the same loudness as before.
  They come under the Creative Commons Attribution 4.0 license, and the
  credits, `skydrop --music` and `skydrop --licenses` give his credit, the
  license and what skydrop changed. The downloads are about 6 MB bigger.
* **4.6.0, background music** (`~`): Local on the 8s plays music, and `~`
  plays it, or stops it, on any screen: four tracks that came with skydrop
  until 4.6.1, all in the public domain (Midnight Cruiser and Apple Cider by
  Zane Little, Elevator Music 2 and Blue Rain by Alex McCulloch, from
  OpenGameArt.org), or the MP3s you put in your music folder (Settings >
  Music > *Open music folder*), shuffled. It pauses for an alarm and the live
  stream, and with mpv or Windows' own player goes quieter while skydrop
  reads aloud. Windows plays it with its own player; mpv, afplay, mpg123,
  ffplay, PipeWire or PulseAudio play it elsewhere, and `skydrop --music`
  says which one it found. `skydrop --check` now says what each feature found
  and how to install the rest.
* **4.5.0, the credits**: everyone whose data, maps, fonts, code, voices and
  programs skydrop uses, with the credit each asks for and the terms it comes
  under, on a card over any screen (`?` then `c`, or Settings > About), from
  `skydrop --credits` and in `CREDITS.md`, which comes with every download.
  The status line names Open-Meteo.com, the map keeps OpenStreetMap's and
  RainViewer's credits whenever their map or radar shows, and Settings gives
  each Piper voice's terms. The README's install instructions list every
  program skydrop uses, with the command that installs it on each system.
* **4.4.0, the live stream** (`&`): a pop-up over the top-left corner of any
  screen plays Ryan Hall, Y'all's YouTube live stream (or the channel you name
  in Settings > Live stream) with its sound, as real pictures in kitty,
  Ghostty, iTerm2 and sixel terminals and in block art or ASCII elsewhere,
  over the screen's own pictures without hiding them. `|` mutes it, *Browser*
  opens it in the web browser, and it goes quiet while skydrop reads aloud or
  a tornado alarm sounds. It needs yt-dlp (with deno) and mpv 0.36 or later,
  or ffmpeg: `skydrop --live` checks them. On Radar, Maps and Scenarios
  whatever you click now blinks once, so you see the click took.
* **4.3.1, checked and put right**: `skydrop --daily` prints the forecast
  again; the help (`?`) scrolls where it doesn't fit and lists the keys it
  left out; on Radar, `e` `E` step the tilts in the toolbox's order, your
  starred radars head the Sites list, a click under the toolbox no longer
  presses a row scrolled out of view, and the Plain background shows only
  the state lines; the Scenarios outlook says "starting between now and
  5 PM" when its runs start at different hours. The radar guide, Settings,
  the info card and `skydrop --help` match the app.
* **A key for every toolbox row** on Scenarios, Maps and Radar, shown right
  after the row's caption (and after each switch and button), so a setting is a
  key away instead of a click. Scenarios: `g` `G` the outlook's lines, `w` `W`
  the Show row, `e` `E` the runs, `a` the view. Maps: `T` `P` `S` `W` `H` `A`
  the Temp, Precip, Sky, Wind, Moisture and Alerts rows, `a` the view, `d`
  roads. Radar: `[` `]` the loop's length, `;` `'` its speed, `:` `"` its
  pause, `#` its frames, PgUp PgDn the archive a day, `g` auto radar, `T` the
  tracks, `%` opacity, `B` the background back, `!` the next alert in view, and
  `v` through 2 stacked panes.
* **`I`, the data and technology**: on Maps, Radar and Scenarios, a card on
  what's on screen now (the radar's file and scan, the NWS forecast layer, the
  model run and its file) and how each picture is made, from the download to
  the terminal.
* **Scenarios** (`F`): future radar from NOAA's High-Resolution Rapid Refresh
  model: what radar would show in each of the next 18 to 48 hours, simulated on
  its 3 km grid, rain, storms, snow, sleet and freezing rain each in its color.
  The model's last six runs are the scenarios: the latest, the chance of rain or
  of storms, the best and worst case for home, and each run on its own, with an
  outlook for home ("4 of 6 runs bring rain, starting between 4 and 6 AM").
  Every hour is preloaded and kept on disk for two days, so the next hour or
  another scenario shows in under a tenth of a second. `skydrop --scenarios`
  prints it. The installers add numpy, which decodes the model's downloads
  faster.
* **Maps** (`M`): NWS's forecast maps from digital.weather.gov, centered on
  your ZIP code: highs and lows, the hourly temperature, feels like, rain and
  snow chances and amounts, ice, the weather, clouds, wind and gusts, dew
  point, humidity, hazards and the severe outlook, at every forecast time out
  to about a week. Each town has its number; isotherms, counties, roads, wind
  barbs and hazards can go over the map; your home's forecast runs down the
  side, the same numbers as the 10-Day screen. A drag or a zoom brings the
  new map in about half a second. `skydrop --maps` prints it.
* **Level 2**: the radar's whole scan (REF, VEL, SW, ZDR, PHI, RHO, CFP) at
  every tilt, live or from the archive. Level 3 stays the default.
* **TDWR airport radars**, more Level 3 products (spectrum width, legacy
  products, 3- and 24-hour rainfall) and the extra low tilts.
* **Archive** (`A`): any past time, warnings included. **Open file** (`O`): a
  Level 2 or Level 3 file, or a saved warning text.
* **The national mosaic is sharp and smooth at every zoom**, in the reflectivity
  color table with a dBZ legend.
* **The map moves quickly**: a pan or zoom shows at once, the new radar picture
  follows in about a third of a second and the whole loop in about a second
  (about 5 seconds in 3.18.0). A zoom from the whole country into a town or a
  drag across the country keeps the old picture on screen, brings the new
  radar's in half a second to a second and its loop a second or two later. In
  kitty and Ghostty pictures go through a temporary file the terminal reads
  itself.
* **kitty**: a playing radar loop no longer goes blank after a while.
* **Preload**: right after startup, what the Radar screen needs (its picture,
  every place name, the map for the whole country and around home, the nearby
  radars' newest scans) is fetched in the background and the map kept for a
  month.
* **The toolbox is a stack of cards** (Radar, Product, Elevation, Loop, Map,
  Layers, Tools) with their controls lined up; a click on a card's title bar
  rolls it up into the bar and opens it again. In kitty, Ghostty and the
  Windows app each chip and key is a block of its own with a thin, smooth
  outline in its colors, so buttons side by side or stacked don't run together.
* **The map's diamond and rings mark the radar shown**, and jump to the next
  radar when the map roams to it (home on the mosaic).
* **The map turns**, zooms at the mouse, marks its center and copies a place;
  **panes** can stack, and each has its own product, tilt, background and
  smoothing.
* **Cards** for radars, layers (order and panes), alerts (every warning's full
  text and updates), placefiles, markers, color tables, warning colors, radar
  data and keys.
* **Keys you can change**, and a WASD layout in Settings > Radar > Keys.
* **GPS**: gpsd, a serial NMEA receiver or Windows' location; `G` follows it.
* **Settings > Radar** in 15 groups.
* **The tornado alarm** can take other warnings and listen at a point, your
  GPS position, a radius around the radar, a county or an NWS office's area,
  with your own sound file.
* **Humidity** on the Now screen: a thinner line across the whole chart, violet
  for dry air to red for humid air.
* **Stations**: a station's *Last 24 hours* chart shows the whole day, an hour a
  bar, ending now (stations that report every few minutes showed about 12
  hours).
* **Hourly**: the *Next 48 hours* chart has a 0 to 100% scale for the chance of
  precipitation at its right, and its key names the brighter columns, each
  hour's amount, with the wettest hours' amount in a tag.
* **Charts and maps say how to read them**: the Now chart's humidity on its own
  0 to 100% scale, every Stations value tagged, *Precip* for the chance of rain
  or snow, named lines on narrow Air charts, the moon's phases to the minute,
  your place named on the warnings map, and nothing cut off in the sidebars.
