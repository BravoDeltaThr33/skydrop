# Changelog

## 4.6.2

The live stream's yt-dlp for Linux Mint 21 and Ubuntu 22.04, and the voice
ready for Piper 2.0.

* **The live stream's yt-dlp**: yt-dlp's versions after 2026.10.21 need
  Python 3.11 or later, and Linux Mint 21 and Ubuntu 22.04 have 3.10, so the
  yt-dlp the README's command put in place didn't start there. The README and
  `skydrop --check` now give yt-dlp's own build for Linux, which brings its
  own Python (`yt-dlp_linux`, or `yt-dlp_linux_aarch64` on 64-bit ARM).
* When yt-dlp says its Python is too old, the live stream's pop-up says so and
  points to `skydrop --live`, which gives the command that puts yt-dlp's own
  build in its place; it no longer suggests `yt-dlp -U`, which can't help
  there.
* **The voice**: Piper 1.9 renamed its Python package, and Piper 2.0 drops
  the old name, which skydrop used. skydrop now uses the new name (and the old
  one with Piper 1.3 to 1.8), and no longer takes the piper package of a mouse
  settings tool for Piper. The installers keep Piper below 2.0 until skydrop
  has been checked with it.

## 4.6.1

Smooth jazz in place of the music skydrop came with.

* **New music**: the four tracks that come with skydrop are now soft, smooth
  jazz by Kevin MacLeod (incompetech.com): Night in Venice (alto sax and
  electric piano), Airport Lounge (electric piano and vibraphone), Study And
  Relax (saxophones and piano) and Bossa Antigua (bossa nova guitar). They
  play at the same loudness as the old ones, so your volume setting stays
  right. Your own music folder and every Settings > Music choice work as
  before.
* They come under the Creative Commons Attribution 4.0 license, which asks
  for a credit: the credits (`?` then `c`, `skydrop --credits`, CREDITS.md),
  `skydrop --music` and the .deb's copyright file give it, and
  `skydrop --licenses` prints the license, with what skydrop changed (it
  trimmed the silence at their ends, evened out their loudness and made them
  MP3s again).
* The downloads are about 6 MB bigger: the new tracks run 17 minutes, the
  old ones 9.

## 4.6.0

Background music, as the old Local on the 8s had, and a folder for your own.

* **New**: Local on the 8s plays background music, and `~` plays it, or
  stops it, on any screen. Four tracks come with skydrop, all in the public
  domain: Midnight Cruiser and Apple Cider by Zane Little, Elevator Music 2
  and Blue Rain by Alex McCulloch (Pro Sensory), from OpenGameArt.org. The
  status line names each track as it starts.
* **Your own music**: put MP3s in your music folder (`~/.config/skydrop/music`,
  or `%APPDATA%\skydrop\music` on Windows) and skydrop plays them instead,
  shuffled. Settings > Music > *Open music folder* makes it and opens it. Your
  music stays on your computer, and `uninstall --purge` keeps it.
* The music pauses for an alarm, a warning's chime and the live stream, then
  goes on where it was; with mpv or Windows' own player it also goes quieter
  while skydrop reads aloud.
* **Settings > Music**: when it plays (in Local on the 8s, always, or only with
  `~`), the volume, which tracks (yours, skydrop's or both), shuffle, another
  folder, and the player: Windows' own on Windows; mpv where it's installed;
  afplay on a Mac; mpg123, ffplay, PipeWire's or PulseAudio's on Linux.
  *Play or stop* and *Next track* try it out, and the panel beside the
  settings shows what's playing. `skydrop --music` says what it found.
* The credits (`?` then `c`, `skydrop --credits`, CREDITS.md) name the tracks
  and their composers, `skydrop --licenses` prints their CC0 dedication, and
  the .deb's copyright file lists them.
* `skydrop --check` now also says what each feature found here (the sound
  player, the music's, desktop pop-ups, the live stream's programs, the
  window's and numpy) and the command that installs what it lacks; the
  installers' last words point to it, and to your music folder. The README's
  *Programs skydrop uses* has a row for the music.
* On a Mac, the installer and the uninstaller now show the folders in your
  home folder as `~/...`, not `\~/...`.

## 4.5.0

Credits for everyone whose work skydrop uses, in the app and in every
download.

* **New**: the credits: every data source, map, font, voice, library and
  program skydrop uses, with the credit each asks for and the terms it comes
  under. `?` then `c` shows them over any screen, Settings has them under its
  new *About* section (with the version), `skydrop --credits` prints them, and
  `CREDITS.md` comes with every download and the repository.
* The status line says **Open-Meteo.com**, the credit Open-Meteo asks for
  wherever its forecast shows, and **OpenWeather free** where it said OWM free.
* The map keeps **© OpenStreetMap contributors** (when you've turned
  OpenStreetMap on) and **RainViewer** (when its radar fills in) in its corner
  even with *Map credit* off, on the small maps too and in blocks and ASCII:
  both ask for their credit wherever their map or radar shows.
* Settings says each Piper voice's terms: ryan, the default, and the hfc
  voices are for non-commercial use, lessac for research, alan not for
  commercial use. Each data source's terms in Settings and the README name the
  credit it asks for.
* The DejaVu fonts' license now has its Arev part, and the .deb's copyright
  file lists the fonts and code from others that skydrop carries.
* The README's install instructions have a new part, **Programs skydrop
  uses**: every program a feature needs (pictures, read-aloud, sound, desktop
  pop-ups, the live stream, GPS, the window, the future radar's speed), with
  the package that installs it on Debian, Ubuntu and Mint, macOS and Windows,
  and one block of commands that installs them all.

## 4.4.0

A live stream on any screen, for the nights with bad weather, and buttons
that blink when you click them.

* **New**: `&` opens a pop-up over the top-left corner of any screen, under
  the tabs, that plays Ryan Hall, Y'all's YouTube live stream, his live
  coverage when severe weather breaks out, with its sound. It says so when the
  channel isn't live. `&` again closes it; `|` or its *Mute* button mutes it;
  *Browser* opens the stream in your web browser instead. It goes quiet by
  itself while skydrop reads aloud or a tornado alarm sounds.
* skydrop draws the stream as it draws the radar: real pictures in kitty,
  Ghostty, iTerm2 and sixel terminals, sextants or half blocks in the others,
  ASCII too. The pop-up lies over the screen's own pictures without hiding
  them: the radar loop keeps going around it.
* It needs yt-dlp (with deno, for YouTube) and mpv 0.36 or later, or ffmpeg;
  none comes with skydrop. Without them the pop-up says what to install, and
  *Browser* still works. `skydrop --live` says whether the channel is live
  and which programs it found.
* **Settings > Live stream**: another channel, where it plays (the pop-up,
  mpv's own window or the browser), the pop-up's size, the quality, frames a
  second, the volume, and where yt-dlp, mpv and ffmpeg are if skydrop doesn't
  find them.
* **New**: on Radar, Maps and Scenarios whatever you click blinks once, its
  own colors swapped for a fifth of a second, so you can see the click took:
  the toolbox's buttons and card titles, the warnings listed there, the
  buttons and time strip under the map, the panes' title bars, and the keys
  along the foot of the Radar cards. It works the same in every theme, with
  pictures, blocks or ASCII.

## 4.3.1

Every key, click and command-line option checked against what it does, and
the help, guide, info cards and Settings checked against both.

* **Fix**: `skydrop --daily` stopped with an error instead of printing the
  forecast.
* **Fix**: the Scenarios outlook said "starting now" for a line whose runs
  start at different hours when only the first was wet now; it says "starting
  between now and 5 PM" ("now-5 PM" on the card). A click on a line, or `g`
  `G`, shows its newest run at the hour that run's rain starts.
* **Fix**: on Radar, `e` from the highest tilt went on to the low tilts X, Y and
  Z, and `E` stopped at 0.5°. Both step in the toolbox's order now (X Y Z, then
  0.5° up), past the tilts the radar doesn't send.
* **Fix**: a click on the status lines under the Radar, Maps or Scenarios
  toolbox could press a toolbox row scrolled out of view.
* **Fix**: your starred radars head the Sites list (`S`), as Settings says, and
  the cursor stays on a radar you star.
* **Fix**: the Plain background drew the same map as Classic; it's the theme's
  map colors with only the state lines now.
* The help (`?`) scrolls where it doesn't fit (↑ ↓, PgUp PgDn, the wheel) and
  lists the keys it left out: `h` `l`, Shift-Tab, space, Home End, Esc to stop
  reading, F5, Ctrl-Z, Local on the 8s's keys, and Esc to stop playing and a
  right double-click to zoom out on Maps and Scenarios.
* `V` with one pane says how to get more; a tilt below 0.5° says so.
* Shift with an arrow is called Shift+← → in the radar's Keys list and guide
  (Ctrl or Alt with an arrow does the same).
* Texts put right: the radar guide (the timeline's dots, Home and the starred
  radars, the low tilts, `@` to add a marker, the middle and right clicks, the
  loop's rows; with WASD it says its keys are skydrop's layout's), Settings
  (Home radar, Markers, the WASD keys, Background), the info card's backgrounds
  (Plain, your own tiles), and `v` on Settings, which shows the API keys.
* `skydrop --help` lists `--set` and every screen `--speak` reads. The README
  adds `--raw`, `--width`, `--no-color` and `--version`, Scenarios to read
  aloud, and the keys above.

## 4.3.0

A key for every row of the toolbox on the Scenarios, Maps and Radar screens,
shown beside it, and a card on the data and technology behind each screen's
pictures.

* **Keys on the toolbox**: each row of the toolbox shows the key that steps
  through it right after its caption, and each switch and button shows its key
  after its name, so a setting is a key away instead of a click.
* **Scenarios**: `g` `G` step through the outlook's lines (each shows its
  group's newest run at the hour its rain starts), `w` `W` the Show row (the
  latest run, the chances, the best and worst case), `e` `E` the runs, newest
  first, and `a` the view (around home, the region, all of it).
* **Maps**: `T` `P` `S` `W` `H` `A` step through the Temp, Precip, Sky, Wind,
  Moisture and Alerts rows; the first press goes back to the map you last had
  from that row. `a` steps the view, and `d` turns the roads on and off.
* **Radar**: `[` `]` the loop's length, `;` `'` its speed, `:` `"` its pause at
  the end, `#` its frames, PgUp PgDn the archive a day at a time, `g` the auto
  radar, `T` the past and forecast storm tracks, `%` the radar's opacity, `B`
  the background back, `!` the next alert in view, `f` the placefiles card and
  `*` the radar data card. `v` steps through 1, 2 side by side, 2 stacked and 4
  panes. The WASD layout gets them too (`,` `.` the loop's length, `b` the auto
  radar, `\` the next alert), and Settings > Radar > Keys can give the archive's
  Now, Set and 10-minute steps and the Markers card keys of their own.
* **`I`, the data and technology**: on Maps, Radar and Scenarios, a card that
  says what's on the screen now (the radar, product, file and scan; the NWS
  forecast layer and its time; the model run and its file) and how its
  pictures are made: where the data comes from and in what format, how it's
  decoded and drawn, the map underneath, and how this terminal shows pictures.
  The toolbox's Info… button opens it too.
* With several panes on Radar, `b` and the Map card's Style row change the
  background of the pane you're in; with one pane they change the Background
  setting itself.
* While something is read aloud, `[` `]` still step through the sentences on
  Radar, and the loop's length waits.
* The help (`?`) shows the keys of the screen you're on first, and on a small
  window leaves other screens' keys for their own help.
* **Fix**: in a toolbox under about 168 columns wide, an outlook line's hours
  were cut short ("10 AM-12 P"); they read "10a-12p" there now.

## 4.2.0

A new screen, **Scenarios** (`F`): future radar from NOAA's HRRR model, for
your area, hour by hour up to two days ahead.

* **Future radar**: what radar would show in each of the next 18 to 48 hours,
  as NOAA's High-Resolution Rapid Refresh model simulates it on its 3 km grid,
  with the kind of precipitation it makes at the ground: rain in greens (storms
  gold), snow white, sleet pink, freezing rain magenta and a wintry mix violet.
  `t` switches to the Radar screen's dBZ colors. Every map says it's simulated.
* **Scenarios** from the model's last six runs (Settings > Scenarios > Runs, 3
  to 8): each hour is forecast by runs started at different times, the way
  NOAA's time-lagged ensembles use them. ↑ ↓ show the latest run, the chance of
  rain or of storms (the share of the runs with them within 10 miles of each
  place), the best and the worst case for home, and each run on its own.
* **The outlook for home**: what the runs bring in the next 12 hours, and when:
  "4 of 6 runs bring rain to Dallas, starting Saturday between 4 and 6 AM. 2
  bring storms, starting around 3 AM." A click on a line shows that group's
  newest run at the hour its rain starts. The At home card and the strip under
  the map show each hour's share of runs with rain at home.
* **Quick from the start**: each hour is about a megabyte (the model's radar and
  its precipitation type, cut out of files of 150 MB), fetched four at a time,
  kept on disk for two days and preloaded at startup (about 200 MB the first
  time; Settings > Scenarios > Preload). The next hour or another scenario
  shows in under a tenth of a second, and a zoom or the map after a drag in a
  third of a second or less; the hours and scenarios either side are drawn
  ahead of time.
* **In characters too**: in block art, and in plain text, where each spot's
  character says what falls there (`o` rain, `@` storms, `*` snow and the rest)
  and a chance map shows tens of percent.
* `skydrop --scenarios` prints the outlook, each hour at home and the map at the
  wettest hour; `--speak scenarios` reads the outlook aloud, `--screen F`
  starts there, and `--check` tests the HRRR download.
* The installers add **numpy** where they can: the HRRR's downloads decode about
  five times faster with it (the .deb recommends it, and skydrop.exe has it
  inside, which takes the .exe from 24 to 36 MB). Without it they decode in
  plain Python, one at a time.
* The model's grid covers the lower 48 states; elsewhere the screen says so.
* On the Radar screen, `F` stays its placefiles key (as `M` stays its markers
  key): Tab goes on from Radar to Scenarios, and a click on a screen's name in
  the tab row works everywhere.
* **Fix**: on the Maps screen, the map for where a drag ended could wait until
  the mouse moved again (or up to 30 seconds) before it started drawing.
* The retro8s theme's freezing rain is a touch lighter, so its name reads on the
  theme's lighter panels.

## 4.1.2

The Maps screen keeps up when you drag and zoom the map, as the Radar screen
does.

* **A new map in about half a second** after a drag or a zoom, and in a second
  or two when you zoom far out in a hurry. It took up to 4 seconds, and 7 to 10
  zooming far out. The forecast is fetched a good way wider than the map, so a
  drag or a zoom in cuts the new map out of it instead of downloading it again,
  and the zoom steps either way are fetched while you look at the map.
* **The map no longer waits for its lines**: it's drawn with the county, state,
  road and water lines already at hand and drawn again as the rest come in, as
  the Radar screen does. The lines for the far zooms (900 miles across and
  wider) are fetched ahead and kept on disk for a month, like the Radar
  screen's preload, and Settings > Radar > Map > Preload turns both off.
* **What a map needs comes at once**: the forecast, your home's number, the
  towns, the hazards and the wind barbs download side by side instead of one
  after another, and a map you've already dragged or zoomed past is dropped
  instead of finished.
* **Isotherms** are drawn about ten times faster on the widest maps, in the
  same places, and stop at the coast instead of running along it.
* **Fix**: while a new map was drawn, the map standing in for it could be the
  next forecast time's (drawn ahead of time), its title naming the wrong day.
  It's the map you were looking at now, moved and zoomed into place.
* `skydrop --maps` still waits for the whole map before printing it.
* **Fix**: in Settings, in a window narrower than about 120 columns, the help
  for a setting could lose a letter at the right edge of its card.

## 4.1.1

* **Maps**: the bars of your home's forecast beside the map (*Temperatures at
  home*, *Highs at home* and the rest) are each outlined in a darker shade of
  their own color, with a strip of the card between one bar and the next, so
  they no longer run together. In kitty, Ghostty, sixel and iTerm2 they are
  pictures; in characters (Tilix and the rest) each bar stops a little short of
  the top of its row, leaving a thin gap between the bars.

## 4.1.0

A new **Maps** screen (key `M`): the National Weather Service's forecast maps
for your area, from digital.weather.gov.

* **What to map**: the high and the low, the hourly temperature, feels like,
  the chance of rain or snow and how much, snow, ice, the weather, clouds, wind
  and gusts, dew point, humidity, hazards and the severe storm outlook, at
  every time NWS forecasts, out to about a week. `m` and `M` (or ↑ ↓) change
  what's mapped, ← → step through the times (with Shift, a day) and space plays
  them.
* **The map** starts on your ZIP code, 450 miles across. `+` and `-` (or the
  wheel) zoom from 60 miles to the whole country, a drag moves it, a
  right-click centers it and `c` brings it home. Each town carries its forecast
  number, and temperature maps have isotherms every 5 degrees. Counties, roads,
  NWS's wind barbs and the hazards in force can go over it (`n` `i` `o` `b`
  `w`). Alaska, Hawaii, Puerto Rico and Guam have maps of their own.
* **Beside the map**: your home's forecast through the coming days (a day
  10°F or more colder than the one before is flagged), the forecast under the
  mouse pointer, and when NWS issued the map. The cards roll up like the Radar
  toolbox's.
* **The numbers** are read back from the map's colors and match NWS's own
  point forecast from the same database. Your home's numbers come from your NWS
  office's forecast (api.weather.gov), the same as the 10-Day screen's highs
  and lows. NWS's national map rounds temperatures to whole degrees Celsius, so
  a town's number on the map can be a degree or two off its NWS point forecast.
* It draws in pictures (kitty, Ghostty, sixel, iTerm2), in sextants or half
  blocks and in plain ASCII, in every theme.
* **Settings > Maps**: the first map, how wide, the layers, the readout under
  the mouse and the cards rolled up. Settings > Data sources lists the NWS
  forecast maps, to turn them off.
* **Command line**: `skydrop --maps` prints the map in characters with the
  forecast at home, `skydrop --speak maps` reads it aloud, and
  `skydrop --screen M` starts on it. `s` on the screen reads the map: home,
  the towns and the range across it.
* The tab bar has the new **M Maps** tab between 10-Day and Radar; the number
  keys are as they were.

## 4.0.4

Every chart, map and panel says how to read it: no series without its scale,
no line without its name, no value cut off.

* **Now**: the humidity line over the *Next 12 hours* chart has a scale of its
  own at the chart's right (0%, 50% and 100%, each mark in the line's color
  there), so it no longer reads against the temperatures. On a narrow window the
  comfort and the HeatRisk take a line each; HeatRisk was cut to an *H*.
* **Stations**: in kitty and Ghostty the *Last 24 hours* chart tags the low
  temperature again, and the pressure bars carry the day's highest and lowest
  pressure, as the temperature bars do.
* **Hourly and 10-Day**: the tables' chance column is *Precip*, not *Rain* (it
  counts snow too), and so are the Hourly highlights, the *Best times outside*
  note and the 10-Day chart's title. In plain characters (ASCII) the 10-Day
  chart's rows are named *high* and *low*, with their ranges at the right. The
  hour-by-hour list beside a day names its columns.
* **Air & UV**: on a narrow window, where the AQI and PM2.5 charts have no
  scale, their dotted category lines say their numbers. The pollutants table's
  *OpenWeather* column is *OpenWeather 1-5*: OpenWeather's 1 to 5 index for each
  pollutant, whichever source measured it.
* **Sky & Almanac**: the moon's phases are worked out to the minute (they
  could be a day off), the Moon card gives each one's time, and a phase names
  only the day it falls on, so the Moon card, the week ahead and the phase
  dates agree. *This month* keeps to this month (it began with the last day of
  the month before), and *records since* is when the records begin (1913 for
  Dallas, not 1939). The almanac's record for rain or snow is *Record precip*,
  *set in* its year like the other records. The sun's path says how high the
  sun gets, in pictures too, and names the horizon; the daylight chart names
  its 12-hour line (*12h*); in ASCII the day-and-night bar's night is dotted,
  as its key says.
* **Alerts**: the **Warnings map** names your place beside its marker (a nearby
  town's name could pass for it), and the key lists it where the map is drawn
  in blocks. On a narrow sidebar the severe outlook shortens *General
  thunderstorms* and *15% chance of any severe* so the level shows whole.
* **Almanac sidebar**: the month's and year's precipitation put their
  comparison with normal under the amount when it doesn't fit beside it.
* **Radar**: the stations' temperatures on the map have their degree sign.
* **Stations and Local on the 8s**: a station's sky and weather are words
  (*Mostly cloudy*, *light rain; mist*), not the report's codes (*FEW BKN*,
  *-RA BR*), and Local on the 8s's air and UV bars mark their 0.

## 4.0.3

The Hourly screen's *Next 48 hours* chart says how to read its rain columns.

* **Hourly**: the chance of precipitation has a scale of its own, 0 to 100% up
  the right side of the chart in the columns' color, so a column's height reads
  as a percent instead of against the temperatures on the left.
* **The narrower, brighter columns** at the foot of the rain columns are the
  amount of rain or snow expected each hour (the table's *Amt*). The key above
  the chart now names them (*Precip amount*), and a tag over the wettest hours
  gives their amount (*0.06 in/hr*). They are drawn in proportion to each
  other: a tenth of an inch in an hour, or the wettest hour when wetter, stands
  a third of the chart high.
* The tags for the high, the low and the days stay inside the chart, clear of
  the new scale.
* **In characters** (Tilix, GNOME Terminal and the rest), the rain-chance
  columns are two rows high with *100%* marked at their top. In plain
  characters (ASCII) the two rows are named *temp* and *rain*, each with its
  range at the right (*0-100%*), and the hours run under them; the rain row was
  labeled with the low temperature.

## 4.0.2

The Stations screen's *Last 24 hours* chart covers the whole day.

* **Stations**: the chart under the station you pick shows all 24 hours, an
  hour a bar, from 24 hours ago on the left to now on the right, with the
  times along the bottom where they fall. At a station that reports every few
  minutes it showed only the last 12 hours or so, because skydrop asked the
  National Weather Service for at most 150 reports; it now gets every report
  of the day. The last bar is the last hour, so it no longer sits empty just
  after the clock turns over. An hour with no reports stays empty, and the
  count beside the title is the reports in the chart.
* **The line under the chart** keeps its parts apart (*41° to 58° · wind up to
  15 mph · pressure +0.36 inHg*); they ran together.
* **Now screen**: the 24-hour high and low and the 24-hour rain come from every
  report of the last day. At a station that reports every five minutes they
  covered only the last eight hours.
* The screenshots archive's Stations picture retaken.

## 4.0.1

The Radar screen's switches look as they did before 4.0.0, its buttons become
neat blocks of their own with a thin outline, and the Now screen's humidity
line is as wide as it was before 4.0.0's hairline.

* **Switches** (Auto, Smooth, the layers, Inspect and the rest) are a check box
  and a name again, the box green when on, without the lines 4.0.0 drew over,
  under and beside them, and they line up in columns as before.
* **Buttons** (the choices such as REF, VEL, Site radar, the tilts and panes,
  and the keys such as ◀ ▶ − +, in the toolbox, under the map and in the Keys
  card) each stand as a block of their own. In kitty, Ghostty and skydrop's
  Windows window each has a thin, smooth outline in its own colors (a lighter
  amber round the one chosen, a shade lighter than its fill round the rest),
  its corners rounded and a hair of the background round it, so buttons side
  by side or stacked no longer run together. The terminal draws the outline as
  a picture under the button's text. Other terminals (Tilix, GNOME Terminal,
  Konsole, WezTerm and the rest) show the buttons as plain filled chips, as
  before 4.0.0.
* **Humidity**: the line over the next 12 hours on the Now screen is two pixels
  wide again with a one-pixel darker edge, as before 4.0.0's hairline. Its
  colors, violet for the driest air to red for the most humid, stay.
* **Fix**: the quick picture shown while the map moves could keep an empty edge
  until the finished one came, when the map for that edge was ready just as
  the picture was being drawn. It's filled in now.
* README pictures and the screenshots archive retaken.

## 4.0.0

The Radar screen's toolbox becomes cards that roll up, with every control in it
outlined; the map's marker and rings follow the radar shown; the radar redraws
about twice as fast again (in kitty and Ghostty most of all), far zooms and long
drags keep up, what the Radar screen needs is preloaded at startup, and the Now
screen's humidity line is a hairline that reaches both edges of its chart and
runs from cool colors for dry air to warm ones for humid air.

* **The toolbox** is a stack of cards in the order you'd reach for them: Radar
  (site radar or the mosaic, the radar and its scan), Product, Elevation, Loop,
  Map (background, opacity, smoothing, turn and panes), Layers and Tools. In
  each card the captions share a column and the controls after them line up,
  and no button sits alone on a line of its own.
* **Outlined controls.** Each toggle, chip and key on the Radar screen (the
  toolbox, the loop's keys under the map, the Keys card) has a thin outline in
  the color of its lettering, so controls side by side or stacked no longer run
  together: a thin line down each side, in the cells that pad the label, and a
  line over and under it. A terminal that can't draw a line over text leaves the
  outline open at the top; skydrop's own Windows window draws all of it. A
  switch's ■ (on) or □ (off) is in the switch's own color now, not green, so the
  outline reads as one. The Layers and Tools switches line up in columns, each
  column as wide as its widest switch, so three still fit across.
* **The marker follows the radar.** On a site radar the orange diamond and the
  rings around it mark the radar shown instead of home, and jump to the next
  radar when the map roams to it (with *Auto* on) or you pick another; the
  rings make way for the radar's own when the Range layer is on. On the mosaic
  and the small maps they mark home, as before. Your ZIP code's outline stays.
* **Cards roll up.** A click on a card's title bar (its `▾`) rolls the card up
  into the bar, which then sums it up (*Product Reflectivity*, *Layers 8 of 10
  on*), and a second click opens it again. The cards under the toolbox (under
  the mouse, storm cells, alerts in view, the nowcast) roll up too. They stay
  as you leave them; Settings > Radar > Toolbox lists the ones rolled up.
* **Faster pans and zooms.** The new radar picture now comes in about a third
  of a second (it took about a second), and the finished loop in 0.6 to 1.2
  seconds on the mosaic and about 1.3 on a site radar (1 to 2 seconds and 3 to
  4 before). A build for a view you've already left is dropped instead of
  finished; keys and the wheel wait less before building; the map's pieces for
  the next zoom in and out and the mosaic around the view are fetched ahead;
  place names come from a wider area that the next views reuse; a site radar's
  frames are drawn one after another, which is quicker than all at once; and a
  picture is put on the screen the moment it's ready.
* **Far zooms and long drags.** Zooming from the whole country into a town or
  dragging the map across the country left the map empty for 2 to 4 seconds on
  a site radar. The picture from before now stays on screen, moved and zoomed,
  also when the map moves on to another radar (the wheel keeps zooming at the
  mouse); the new radar's picture follows in half a second to a second and its
  loop a second or two later (4 to 5 seconds before). While the wheel turns,
  the radar nearest the place it zooms on gets its whole loop fetched, newest
  scan first and ahead of the radars the map passes on the way; under a drag
  the radar gets its newest scan. The picture starts the moment the map rests
  instead of at the next redraw, and each scan is drawn in half the time, the
  same picture (the steps that bend the radar's circles onto the map go to
  Pillow worked out, once per view). Work for a view already left stops at
  once (downloads, drawing, storm cells); a scan wanted twice at once is read
  once; the check of which products a radar has waits until the map rests;
  storm cells, the nowcast and warnings come beside the loop's scans, and a
  slow storm-cell server no longer holds the loop back.
* **Kept connections.** Requests to the same server go over one connection
  instead of opening a new one (and its encryption handshake) each time: each
  map piece, listing or scan after the first comes 0.1 to 0.3 seconds sooner.
* **Preload** (Settings > Radar > Map, on): a moment after startup skydrop
  fetches in the background what the Radar screen needs: its picture, the radar
  list, every place name in the country (one download of about 20,000), the map
  for the whole country at every zoom from 680 miles across out, for the region
  around home at 340 and 480 miles and around home closer in, and the newest
  scans of the radars near home. The map is kept for a month: 40 to 60 MB the
  first time (depending on the window's size), and later startups only check
  it. What you're looking at always goes first.
* **Pictures in kitty and Ghostty** go through a temporary file that the
  terminal reads itself, when skydrop runs on the same computer, instead of as
  PNG through the terminal: handing a picture over takes 3 to 5 milliseconds
  instead of 40 to 80. Over SSH they go as compressed pixels. `skydrop --probe`
  says which.
* **kitty: the radar loop no longer goes blank.** Once skydrop had sent kitty
  about 40 pictures, freeing an old one made kitty free every picture not on
  screen, so a playing loop showed an empty map for most of its frames (since
  3.14.0). Old pictures now hand their place to new ones instead.
* **Humidity**: the line over the next 12 hours on the Now screen is a
  hairline, one pixel wide (it was about three) with a half-pixel darker edge so
  it still reads over the temperature's shading, reaches both edges of the
  chart (level beyond the first and last hours, as the temperature's area
  does), and its colors are reversed: violet for the driest air, then blue,
  cyan, green, yellow and orange, to red for the most humid. Its legend and the
  numbers beside it follow.

## 3.19.0

The Radar screen becomes a full radar workstation: Level 2 data, the airport
radars, an archive back to the 1990s, a map that turns, up to four panes with
their own settings, managers for layers, placefiles, markers, color tables and
keys, and an alert list with every warning's text.

* **Level 2**: the radar's whole scan, read by skydrop itself: REF, VEL, SW,
  ZDR, PHI, RHO and CFP at every tilt the radar scanned, live from NOAA's
  real-time feed (the newest sweep within about a minute) or from the archive.
  Level 3 stays the default; Level 2 downloads only when picked (4 to 20 MB a
  scan).
* **TDWR airport radars** with their reflectivity and velocity, and more Level
  3: spectrum width, the older 8-bit reflectivity and velocity, legacy VIL and
  echo tops, 3- and 24-hour rainfall, and the extra low tilts some radars make.
  Products and tilts a radar doesn't make are dimmed.
* **Radars**: the Sites card (`S`) lists every radar by distance, with a
  filter; `*` stars one for the toolbox's list, *Home* (`H`) goes back to
  yours, middle-click picks the nearest NEXRAD, and the mouse over a radar on
  the map names it.
* **Timeline and archive**: loop length in minutes (1 minute to 48 hours),
  speed in minutes of radar a second, a pause at the end; *Archive* (`A`, `{`
  `}` an hour) shows any past time, warnings included, and `O` opens a Level 2
  or Level 3 file or a saved warning text, from disk or an address.
* **The map** turns (right-drag, `(` `)`, `^` for north up), zooms at the mouse
  in finer steps (one a wheel notch; double-click too), marks its center (`C`),
  shows the mouse's place in every pane, and copies a place (`X`) through the
  terminal's clipboard. A status line under it gives the mouse's latitude and
  longitude and the radar's clock, in the time zone and 12- or 24-hour clock you
  pick. Your own map tile address, the map text size and the attribution are
  settings.
* **The national mosaic is sharp and smooth at every zoom.** It comes on its
  own grid (cells of about a kilometer) instead of as a picture the map's size
  drawn square by square, and is read back to dBZ: it is drawn with the
  reflectivity color table, blended from cell to cell with rounded edges
  (Smoothing off shows the cells), has a dBZ legend and the dBZ under the mouse,
  and *Hide below* applies to it. Precipitation type, the archive and the backup
  mosaic are drawn smooth too.
* **The map moves quickly.** A pan or zoom took about 5 seconds to redraw.
  Now the old picture moves into place at once, filled out with the map
  already at hand, and the new one follows in under a second (about a second
  at a zoom not seen before). The map's lines come in pieces that the next
  view reuses, loading alongside the radar; pieces from the zoom you came from
  stand in until the new ones arrive; and the mosaic is fetched with room
  around the view.
* **Panes**: 1, 2 side by side, 2 stacked or 4; click one (or `V`) to steer it
  from the toolbox; each has its own product, tilt, background and smoothing;
  drag the divider to resize them.
* **Layers card**: every layer in drawing order, each warning type its own
  layer, map labels above or below the radar, and which panes show each.
* **Warnings** in every impact level (considerable, destructive, catastrophic,
  observed, tornado possible), dimmed once over in loops and the archive, in
  colors you can change on the Warning colors card; the mouse over an outline
  names it. The **Alerts card** (`W`) lists every storm-based warning in the
  country, nearest first, with its counties, and shows its full text and every
  update.
* **Placefiles card** (each on or off, with its own name and thresholds, in
  drawing order), **Markers card** (a name, a place, a shape and a color, or a
  picture; `@` adds one at the mouse), **Color tables card** (each product's
  table built in, from a file or an address, with a preview), **Radar data
  card** (each scan's time, source and size), bin outlines when zoomed in, and
  radar units (speed, distance, echo tops, rain) of their own.
* **Hover text** in the sidebar, in a box by the mouse, or both, and a shadow
  under placefile text.
* **GPS**: gpsd, a serial NMEA receiver or Windows' location; `G` keeps the
  map on you, and the GPS card shows the fix. Not yet tried with real GPS
  hardware.
* **Keys**: every radar action has a key you can change on the Keys card, and
  Settings > Radar > Keys has a second layout, WASD (W A S D pan, Q E turn,
  `[` `]` tilt, `` ` `` and 1 to 0 Level 3 products, F1 to F7 Level 2). The
  help card, the guide card and the toolbox show the keys of the layout in use.
* **Settings > Radar** has its settings in 14 groups that open like sections,
  and every card above.
* **The tornado alarm** can take other warnings too (severe thunderstorm, flash
  flood, extreme wind, snow squall, special marine, dust storm) and listen at a
  point, your GPS position, a radius around the radar, a county or an NWS
  office's area instead of your ZIP code, with your own sound file if you like;
  the background watch does the same.
* New data sources: the Level 2 archive, the Level 2 real-time feed and the
  TDWR list, each with its own switch in Settings > Data sources; the NWS county
  lists and IEM's warning texts and office list come through the NWS and IEM
  sources.
* The .deb is the same file each time it is built from the same tree: every
  file in it gets the release's time.

## 3.18.0

skydrop looks its best in every terminal. kitty and Ghostty are the standard,
and every other terminal now gets as close to them as it can.

* **skydrop knows which terminal it is in, and which version.** It asks the
  terminal (its name and version answer over ssh too), falls back on what the
  environment says, and knows from its own tables what each terminal draws
  itself. `skydrop --probe`, the `?` help card and Settings' Terminal panel
  name it: "Tilix (VTE 0.76)", "Alacritty 0.13.2", "kitty 0.51.1".
* **Pictures in sextants.** Where a terminal shows no pixel pictures but draws
  Unicode's sextants itself (Tilix, GNOME Terminal, Xfce Terminal and the other
  VTE terminals, Alacritty 0.13.2 and later), the radar, the moon, the warnings
  map, the weather icons and the big temperature and AQI are drawn six pixels
  to a character instead of two: the same pictures as in kitty and Ghostty, in
  blocks. Elsewhere, inside tmux and under the CRT effect, pictures stay in half
  blocks, with line-art icons and block digits.
* Settings > Display: **Block art** (auto, sextants or halves) sets how
  pictures are drawn in text; `--block-art` sets it for one run.
* **iTerm2 gets its own pictures**: iTerm2's inline images, in every color a
  picture has (sixel has 255). Graphics has a new choice, iterm, and so has
  `--graphics`.
* **No more flicker where the terminal can help**: in terminals that can hold
  a frame back until it is whole (synchronized output: kitty, Ghostty, WezTerm,
  foot, Alacritty and others that say so) each redraw arrives at once.
* **xterm in 24-bit color**: xterm takes 24-bit color but says so nowhere, so
  skydrop used 256 colors there. It now uses the theme's exact colors.
* **mlterm keeps its page colors**: mlterm drops a color code longer than ten
  numbers, so its pages were black. skydrop now sends short codes there, and
  in terminals it doesn't know.
* **LED meters in Konsole and Alacritty**: Konsole 23.08 and later draws the
  meters' legacy computing characters itself, and Alacritty 0.13.2 and later
  the LED looks' ones, so Meter blocks on auto uses them there.
* Checked live in 15 terminal builds: Ghostty 1.4, kitty 0.32 and 0.51, WezTerm,
  foot 1.16, Alacritty 0.13.2 and 0.17, Konsole 23.08 and 26.08, Tilix and Xfce
  Terminal (VTE 0.76), GNOME Terminal (VTE 0.84), mlterm 3.9 and xterm 390 and
  411. iTerm2, macOS Terminal and the Windows terminals were checked against
  their published behavior and in CI.
* **A shorter README**: rewritten to about two thirds of its length, with the
  same information: every install step, setting, key, command, data source and
  fix is still there.

## 3.17.0

skydrop comes as a Windows app: `skydrop-3.17.0-windows.exe`, skydrop in a window
of its own that draws it the way Ghostty draws it on Linux.

* **The Windows app** is one file: download it and double-click. It needs no
  Python and installs nothing; it shares its settings (`%APPDATA%\skydrop`) with
  the terminal version. From a Command Prompt or PowerShell it takes the same
  flags (`--now`, `--version`, ...). Its sounds, read-aloud and the background
  tornado watch (Watch when closed starts the .exe itself at login) work as in
  the terminal version.
* **skydrop's own window** is a small terminal of skydrop's: the app runs in it
  unchanged and sends it what it sends kitty or Ghostty. It works out its cell
  from the font the way Ghostty does and draws the box lines, blocks, sextants,
  the other legacy computing blocks and braille itself, to the pixel, as
  Ghostty does; kitty pictures and the CRT glass show as in Ghostty. It comes
  with Ghostty's default font, JetBrains Mono, and with DejaVu Sans Mono; the 💧
  in the title bar is Noto Color Emoji's.
* In the window: F11 or Alt+Enter for full screen, Ctrl+= and Ctrl+- for the
  font size (Ctrl+0 back to the size in Settings), drag to select text
  (Shift+drag while skydrop has the mouse), Ctrl+Shift+C or a right-click to
  copy, Ctrl+V to paste. It comes back at the size and place it was left. `?`
  lists these keys in the window.
* `skydrop --window` opens the same window on Linux and macOS (it needs tkinter
  and Pillow's ImageTk: `sudo apt install python3-tk python3-pil.imagetk` on
  Debian and Ubuntu, which the .deb suggests).
* Settings > Display: **Window font** (JetBrains Mono or DejaVu Sans Mono) and
  **Window font size**; the window follows them as soon as they're saved.
* `skydrop --licenses` prints the licenses of skydrop and of the fonts and code
  it includes (in the Windows app: Python, Tcl/Tk, Pillow, tzdata and
  PyInstaller's bootloader too).
* CI builds the Windows app with PyInstaller (pinned, hash-checked build tools)
  on a Windows machine and checks it there: it opens its window's terminal,
  finds its fonts, time zones and Tk, and draws the Now screen with live
  weather. It also runs the copy in release/.

## 3.16.0

* The Now screen's Next 12 hours chart has a humidity line over the
  temperature: the relative humidity hour by hour, on its own scale (0% at the
  chart's foot, 100% at its top), colored along the whole spectrum, from red
  for the driest air through orange, yellow, green, cyan and blue to violet
  for the most humid. In kitty, Ghostty and sixel terminals it's a smooth line
  with a dark edge, so it reads over the shaded temperature; elsewhere it's
  drawn in braille dots, and in plain characters in ASCII mode.
* A key under the chart, Humidity, shows the spectrum from 0% to 100% and the
  lowest and highest humidity in the next 12 hours, each in its color.
* The title bar shows skydrop's version beside its name.

## 3.15.0

* The Now screen's Next 12 hours is one chart instead of two, three rows
  shorter: the temperature along the top and, under it, a bar for each hour
  precipitation may fall, as tall as its chance, with the chance over it.
* The bars are colored by what falls, as on weather radar: rain in shades of
  green from light to heavy, thunderstorms gold, snow white, sleet pink,
  freezing rain magenta and a wintry mix violet. The key under the chart, now
  called Precipitation, names the kinds in the next 12 hours.
* A forecast of "Wintry Mix" gets the wintry mix icon.

## 3.14.0

skydrop now runs on macOS and Windows as well as Linux.

* **macOS**: the same pictures as on Linux in kitty and Ghostty; sixel pictures in
  iTerm2 and WezTerm; a block-character look in Terminal (24-bit color on macOS 26).
  Read-aloud uses the macOS voice (`say`) or Piper, sound plays through `afplay`,
  and the background tornado watch starts at login as a launch agent. CRT fonts
  can be set in kitty's own config from Settings, as on Linux.
* **Windows 10 and 11**: a native console version. Windows Terminal 1.22 and later
  shows every picture (sixel); the older console window gets the block-character
  look. Read-aloud uses Windows' own voices or Piper, sound plays through Windows
  itself, notifications are Windows toasts, and the background tornado watch runs
  without a window and starts at login. The installer adds a Start menu shortcut
  and two Windows Terminal profiles, `skydrop` and `skydrop CRT` (with Windows
  Terminal's scanline effect).
* **Downloads for each system**: a Debian/Ubuntu package (`.deb`), a Linux
  installer archive, a macOS archive and a Windows archive, each with its own
  installer; see the README.
* The labels in pictures use the DejaVu Sans fonts that now come with skydrop,
  so maps and charts look the same everywhere.
* Settings shows only the speech engines and audio players the system has.
* The Now screen's measured-and-modeled table cuts a long sky report short
  (…) instead of running it into the model's column.
* The default User-Agent no longer names Linux.

## 3.13.0

* The big temperature (Now) and air quality number (Air & UV) are drawn in a
  rounded, squared display face.
* The AQI and PM2.5 charts on Air & UV are outlined solid columns.
* The Alerts screen's regional radar became a TV-style warnings map: every county
  in your state colored by the watch, warning or advisory it is under.

## Earlier

Versions up to 3.13.0 were Linux-only and shipped as `skydrop-VERSION.tar.gz`.
