"""Settings file: ~/.config/skydrop/config.json (mode 600).

v2 reads a v1 config as-is; new settings simply take their defaults.
"""

import json
import os
import time

from .paths import CONFIG_DIR, CONFIG_PATH

DEFAULT_OWM_BASE = "https://api.openweathermap.org"
DEFAULT_NWS_BASE = "https://api.weather.gov"
DEFAULT_NWS_FLAGS = "forecast_temperature_qv,forecast_wind_speed_qv"

# First-run defaults. After the first launch the config file (edited from the
# Settings screen) wins.
DEFAULTS = {
    # --- carried over from v1 -------------------------------------------
    # Keys and IDs are yours to supply (Settings, key 0); none is needed to run.
    "owm_api_key": "",
    "owm_shared_secret": "",
    "nws_user_agent": "",          # empty: a generic skydrop User-Agent
    "nws_api_key": "",
    "nws_shared_secret": "",
    "nws_station": "",
    "nws_feature_flags": DEFAULT_NWS_FLAGS,
    "nws_base_url": DEFAULT_NWS_BASE,
    "owm_onecall_version": "auto",
    "owm_base_url": DEFAULT_OWM_BASE,
    "zip": "75201",                # downtown Dallas, TX until you pick your own (z)
    "country": "US",
    "location_name": "",           # empty: the name the NWS gives the place
    "lat": "",
    "lon": "",
    "units": "imperial",
    "owm_daily_cap": 900,
    # --- new in v2 -----------------------------------------------------
    "graphics": "auto",            # auto | kitty | sixel | iterm | blocks | ascii
    "block_art": "auto",           # auto | sextants | halves: pictures in text (blocks graphics)
    "color_mode": "auto",          # auto | truecolor | 256 | 16
    "crt": False,                  # CRT effect: the look of a cathode-ray tube (Settings > Display)
    "crt_phosphor": "green",       # green (P1) | amber (P3) | white (P4) | color (the theme's own)
    "crt_font": "own",             # own (the terminal's) | vt323 | glasstty | ibm3270 | px437 | terminus
    "crt_font_sizes": {},          # each font's size in points (none set: the size it starts at)
    "meter_style": "led",          # every meter: led | dots | bricks | raised | solid | shade
    "meter_blocks": "auto",        # auto | legacy (Unicode's legacy computing blocks) | plain
    "background": "theme",         # the page: theme (its own) | #RRGGBB | terminal (the terminal's own)
    "rounded_borders": "on",       # ╭╮ rounded box corners, or ┌┐ square ones
    "crt_levels": {                # each effect 0 (off) to 10, 5 the standard look (scale: which scale)
        "blacks": 5, "power": 5, "trails": 5, "burn": 5, "slips": 5, "type": 5, "post": 5, "blink": 5,
        "flash": 5, "scanlines": 5, "grille": 5, "bloom": 5, "focus": 5, "fringes": 5, "vignette": 5,
        "grain": 5, "flicker": 5, "hum": 5, "curve": 5, "glare": 5, "bezel": 5, "scale": 2},
    "theme": "weatherstar",        # weatherstar | midnight | retro8s | star4000 | magnetic
    "mouse": "on",
    "ticker": "paged",             # paged | crawl | off
    "clock_seconds": "on",
    "hourly_hours": 48,
    "daily_days": 10,
    "radar_span": 120,             # miles across the map
    "radar_frames": 20,            # most frames in a loop
    "radar_step": 10,              # minutes between mosaic loop frames
    "radar_layer": "reflectivity", # reflectivity | type | satellite | radar+sat
    "radar_basemap": "classic",    # classic | imagery | topo | osm | plain
    "radar_labels": "on",
    "radar_stations": "on",
    "radar_warnings": "on",
    "radar_speed": 4,              # loop frames per second
    "station_radius": 10,          # miles around the ZIP for the station feed
    "station_max": 40,
    "voice_engine": "auto",        # auto | piper | pico | espeak | festival | spd | off
    "voice": "en_US-ryan-medium",
    "voice_rate": 100,             # percent of normal speed
    "audio_player": "auto",        # auto | pw-play | paplay | aplay | ffplay
    "narrate": "off",              # read pages aloud in Local on the 8s
    "auto_read_warnings": "off",
    "local8s_seconds": 12,
    "sources": {},
    "sources_removed": [],
    # --- new in v3 -----------------------------------------------------
    "refresh_seconds": 30,         # how often to check for new data (alerts, radar, observations)
    "radar_source": "site",        # site (one NEXRAD) | mosaic (national MRMS)
    "radar_site": "auto",          # auto (nearest to the map) or a radar ID such as KFWS
    "radar_product": "ref",        # ref vel srv cc zdr kdp hc hhc et vil rate p1h pst cr
    "radar_panes": 1,              # 1, 2 or 4 linked maps
    "radar_pane_products": "vel,cc,zdr",   # products of panes 2 to 4
    "radar_smooth": "on",
    "radar_cells": "on",           # storm tracks, hail, mesocyclones, TVS
    "radar_min_dbz": 5,            # hide reflectivity weaker than this
    "radar_opacity": 90,           # percent
    # --- new in 3.19 ---------------------------------------------------
    "radar_home_site": "",         # the Home radar (empty: the one nearest home)
    "radar_presets": "",           # starred radar sites, comma separated
    "radar_center_new": "off",     # center the map on a radar when it's picked
    "radar_site_hover": "on",      # hover text for radar sites on the map
    "radar_site_span": 2000,       # radar site icons show on maps narrower than this (miles)
    "radar_rf_smooth": "off",      # show range folding while smoothing
    "radar_tracks_past": "on",     # storm tracks: past positions
    "radar_tracks_fcst": "on",     # storm tracks: forecast positions
    "radar_pane_stack": "off",     # two panes one above the other instead of side by side
    "radar_pane_tilts": "",        # elevations of panes 2 to 4 (slot, or tenths of a degree for Level 2)
    "radar_pane_basemaps": "",     # backgrounds of panes 1 to 4 (empty: the Background setting)
    "radar_pane_smooth": "",       # smoothing of panes 1 to 4 (empty: the Smoothing setting)
    "radar_split": 50,             # where the panes divide across, percent of the width
    "radar_split_y": 50,           # and down, percent of the height
    "radar_loop_min": 30,          # loop length in minutes (1 to 2880)
    "radar_loop_speed": 5,         # minutes of radar time per second of loop (1 to 99.99)
    "radar_loop_delay": 2500,      # pause at the end of the loop, milliseconds (0 to 15000)
    "radar_archive": "off",        # on: the Archive view, ending at radar_archive_time
    "radar_archive_time": "",      # YYYY-MM-DD HH:MM (UTC)
    "radar_map_url": "",           # Custom map: a tile address with {z} {x} {y}
    "radar_rotate": 0,             # map rotation, degrees clockwise from north up
    "radar_crosshair": "off",      # a crosshair at the map's center
    "radar_cursor": "ctrl",        # multi-pane cursor: off | ctrl | always
    "radar_cursor_size": 2,        # 1 to 5
    "radar_text_size": "normal",   # map text: small | normal | large
    "radar_attribution": "on",     # the map data credit in the corner
    "radar_layer_order": "",       # drawing order of the map layers (Layers card)
    "radar_layer_panes": {},       # which panes show each layer (Layers card): layer -> "1234"
    "radar_labels_above": "on",    # city names above the radar colors (off: under them)
    "radar_warn_types": "TO,SV,FF,SQ,MA,EW,DS",   # warning types drawn on the radar
    "radar_watches": "on",         # tornado and severe thunderstorm watches on the radar
    "radar_warn_colors": {},       # Warning colors card: type.threat -> "#rrggbb/width"
    "radar_alert_action": "go",    # Enter in the Alerts card: go (center the map) | view (full text)
    "radar_alert_active": "on",    # the Alerts card lists active alerts only
    "radar_tables": {},            # Color tables card: table -> built-in, a file or an address
    "radar_unit_speed": "auto",    # auto | kt | mph | m/s | km/h
    "radar_unit_dist": "auto",     # auto | mi | km | nm
    "radar_unit_tops": "auto",     # auto | kft | km
    "radar_unit_rain": "auto",     # auto | in | mm
    "radar_hover_where": "sidebar",   # hover text: sidebar | box (by the mouse) | both
    "radar_hover_wrap": 40,        # hover box width in characters
    "radar_pf_shadow": "on",       # drop shadow under placefile text
    "radar_tz": "local",           # radar times: local | radar (the radar's own zone) | utc
    "radar_clock": "auto",         # radar times: auto (the header's) | 12 | 24
    "radar_keys": "skydrop",       # key layout: skydrop | wasd
    "radar_keymap": {},            # your own keys: action -> key
    "radar_wireframe": "off",      # outline every radar bin when zoomed in (pictures)
    "radar_last_file": "",         # the radar file or address opened last (Open file)
    "radar_rolled": "",            # sidebar cards rolled up into their title bars: radar, product, tilt...
    "radar_preload": "on",         # at startup, fetch what the Radar screen needs (map, place names, scans)
    "maps_element": "high",        # the Maps screen (M): what's mapped (high, low, temp, chance, amount...)
    "maps_span": 450,              # miles across the forecast map: 120 Local, 450 Region, 3100 the country
    "maps_values": "on",           # the forecast's numbers at the towns and at home
    "maps_isotherms": "on",        # lines every 5 degrees on temperature maps (pictures)
    "maps_counties": "on",         # county lines
    "maps_roads": "off",           # interstates and highways
    "maps_barbs": "off",           # NWS's wind barbs (pictures)
    "maps_hazards": "off",         # watches, warnings and advisories, outlined
    "maps_hover": "on",            # read the forecast under the mouse pointer
    "maps_rolled": "",             # sidebar cards rolled up: map, area, home, layers, mouse, source
    "scen_view": "latest",         # the Scenarios screen (F): latest, chance, storms, best or worst
    "scen_span": 450,              # miles across its future radar map
    "scen_members": 6,             # how many of the HRRR model's latest runs make the scenarios (3 to 8)
    "scen_radius": 10,             # miles around home the outlook reads
    "scen_colors": "type",         # type (rain, snow, sleet, freezing rain) | radar (the dBZ color table)
    "scen_counties": "on",         # county lines
    "scen_roads": "off",           # interstates and highways
    "scen_towns": "on",            # town names
    "scen_ring": "on",             # the circle round home that the outlook reads
    "scen_hover": "on",            # read the forecast under the mouse pointer
    "scen_preload": "on",          # at startup, fetch the runs' hours in the background
    "scen_rolled": "",             # sidebar cards rolled up: outlook, scenario, home, area, layers, mouse, source
    "live_channel": "",            # the live stream's channel (&): empty is Ryan Hall, Y'all (@RyanHallYall)
    "live_play": "auto",           # auto | popup | window | browser: where the live stream plays
    "live_size": "medium",         # small | medium | large: the pop-up's share of the screen's width
    "live_fps": 12,                # pictures a second in the pop-up (2 to 30)
    "live_quality": 480,           # 360 | 480 | 720: the stream's lines asked of YouTube
    "live_volume": 100,            # 0 to 100
    "live_mpv_path": "",           # mpv, yt-dlp and ffmpeg, where they aren't found on their own
    "live_ytdlp_path": "",
    "live_ffmpeg_path": "",
    "music_play": "local8s",       # background music (~): off | local8s (in Local on the 8s) | always
    "music_volume": 60,            # 0 to 100
    "music_tracks": "mine",        # mine (your folder's; skydrop's while it's empty) | all | skydrop
    "music_shuffle": "on",
    "music_folder": "",            # your music: empty is the music folder beside config.json
    "music_player": "auto",        # auto | mpv | windows | afplay | mpg123 | ffplay | pw-play | paplay
    "gps": "off",                  # off | gpsd | serial | windows
    "gps_host": "localhost:2947",  # gpsd's address
    "gps_device": "",              # a serial GPS: /dev/ttyUSB0, /dev/tty.usbserial..., COM3
    "gps_baud": 4800,
    "radar_follow_gps": "off",     # keep the map centered on the GPS position
    "placefile_list": [],          # [{url, on, thresholds, title}] (the Placefiles card)
    "marker_list": [],             # [{name, lat, lon, icon, color, image}] (the Markers card)
    "alarm_types": "TO",           # warning types that sound the alarm
    "alarm_where": "zip",          # zip | point | gps | radar | county | office | anywhere
    "alarm_point": "",             # lat, lon for alarm_where point
    "alarm_radius": 50,            # miles around the radar site for alarm_where radar
    "alarm_county": "",            # county FIPS (such as 48113) for alarm_where county
    "alarm_office": "",            # NWS office (such as FWD) for alarm_where office
    "alarm_sound_file": "",        # your own sound for the alarm (wav, mp3, ogg...)
    "radar_hover": "on",           # show values under the mouse pointer
    "radar_extra_layers": "markers,placefiles",   # range, sites, markers, placefiles shown on the radar
    "placefiles": "",              # GRLevelX placefile URLs, one per line or comma separated
    "map_markers": "",             # Name: lat, lon; Name 2: lat, lon
    "alert_ticker": "on",          # the warnings crawl along the bottom
    "ticker_area": "100",          # zip | county | 25 | 50 | 100 | 200 (miles) | state
    "ticker_advisories": "on",     # include advisories and statements, not just watches and warnings
    "ticker_reports": "on",        # include storm reports (tornado, hail, wind damage) as they come in
    "ticker_speed": "normal",      # slow | normal | fast
    "tornado_alarm": "on",         # sound for a new Tornado Warning covering your ZIP code
    "tornado_alarm_sound": "noaa", # noaa (SAME bursts + 1050 Hz tone) | nwr (tone only) | eas (two-tone)
    "tornado_alarm_repeat": 0,     # minutes between repeats until you press a key; 0 = play once
    "tornado_alarm_voice": "on",   # read the warning aloud after the tone
    "warning_alarm": "chime",      # other new warnings covering your ZIP: off | chime | nwr
    "background_watch": "off",     # keep watching for tornado warnings after skydrop closes
    "window_font": "jetbrains",    # skydrop's own window (skydrop.exe, --window): jetbrains | dejavu
    "window_font_size": 12,        # the window's font size in points
}

KNOWN_KEYS = set(DEFAULTS)


def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))  # deep copy
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            _migrate_crt(data)
            for k, val in data.items():
                if (k in KNOWN_KEYS or k.startswith("_")) and k != "_runonly":
                    cfg[k] = val
    except FileNotFoundError:
        try:
            save_config(cfg)
        except OSError:
            pass
    except ValueError as e:
        # A typo in a hand edit: keep the file (it holds the user's ZIP and keys) and say so,
        # rather than quietly overwriting it with the defaults later.
        from .errlog import LOG
        bad = f"{CONFIG_PATH}.bad-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(CONFIG_PATH, bad)
            where = f"it was moved to {bad}"
        except OSError:
            where = "it couldn't be moved aside"
        LOG.report("config", "Settings file", f"config.json isn't valid JSON ({e}); {where}, and skydrop "
                                               "started with default settings. Fix that file and copy it back, "
                                               "or set things again on this screen.")
    except OSError as e:
        from .errlog import LOG
        LOG.report("config", "Settings file", f"couldn't read config.json: {e}")
    if not isinstance(cfg.get("sources"), dict):
        cfg["sources"] = {}
    from .theme import theme_name
    if cfg.get("theme") != theme_name(cfg.get("theme")):
        cfg["theme"] = theme_name(cfg.get("theme"))   # amber and green were retired in 3.1
    if not isinstance(cfg.get("sources_removed"), list):
        cfg["sources_removed"] = []
    _migrate_radar(cfg)
    return cfg


def _migrate_radar(cfg):
    """3.19.0: panes list only panes 2-4; placefiles and markers became lists."""
    pp = [x.strip() for x in str(cfg.get("radar_pane_products") or "").split(",") if x.strip()]
    if len(pp) == 4 and pp[0] == (cfg.get("radar_product") or "ref"):
        cfg["radar_pane_products"] = ",".join(pp[1:])
    for k in ("radar_warn_colors", "radar_tables", "radar_keymap", "radar_layer_panes"):
        if not isinstance(cfg.get(k), dict):
            cfg[k] = {}
    if not isinstance(cfg.get("placefile_list"), list):
        cfg["placefile_list"] = []
    if not cfg["placefile_list"] and str(cfg.get("placefiles") or "").strip():
        import re as _re
        cfg["placefile_list"] = [{"url": u, "on": True, "thresholds": True, "title": ""}
                                 for u in _re.split(r"[\s,]+", str(cfg["placefiles"])) if u]
    if not isinstance(cfg.get("marker_list"), list):
        cfg["marker_list"] = []
    if not cfg["marker_list"] and str(cfg.get("map_markers") or "").strip():
        import re as _re
        for part in _re.split(r"[;\n]+", str(cfg["map_markers"])):
            m = _re.match(r"\s*(.*?)\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$", part)
            if m:
                cfg["marker_list"].append({"name": m.group(1) or "Marker", "lat": float(m.group(2)),
                                           "lon": float(m.group(3)), "icon": "pin", "color": "", "image": ""})


def _migrate_crt(data):
    """3.2.0 named some CRT settings differently: carry them over."""
    if "crt_meter" in data and "meter_style" not in data:
        data["meter_style"] = {"segments": "led"}.get(data["crt_meter"], data["crt_meter"])
    data.pop("crt_meter", None)
    if isinstance(data.get("crt"), str):
        data["crt"] = data["crt"].strip().lower() in ("on", "true", "1", "yes")
    if data.get("crt_phosphor") == "colour":
        data["crt_phosphor"] = "color"
    if data.get("meter_style") == "shaded":                 # 3.3's name for the shaded blocks
        data["meter_style"] = "shade"
    fonts = {"VT323": "vt323", "Glass TTY VT220": "glasstty", "IBM 3270": "ibm3270",
             "Px437 IBM VGA 8x16": "px437", "Terminus": "terminus"}
    if data.get("crt_font") in fonts:                       # 3.2 and 3.3 kept the family's name
        data["crt_font"] = fonts[data["crt_font"]]
    lv = data.get("crt_levels")
    if isinstance(lv, dict):
        old = {"poweron": "power", "burnin": "burn", "typewriter": "type", "humbar": "hum", "curvature": "curve"}
        for a, b in old.items():
            if a in lv:
                v = lv.pop(a)
                lv.setdefault(b, v)
        full = dict(DEFAULTS["crt_levels"])
        full.update(lv)
        data["crt_levels"] = full


def run_only(cfg, **vals):
    """Use these settings for this run without writing them to the config file."""
    keep = cfg.setdefault("_runonly", {})
    for k, val in vals.items():
        if k not in keep:
            keep[k] = cfg.get(k, DEFAULTS.get(k))
        cfg[k] = val


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    snapshot = dict(cfg)
    for k, orig in (snapshot.pop("_runonly", None) or {}).items():
        snapshot[k] = orig
    tmp = CONFIG_PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, indent=2, sort_keys=True)
    os.replace(tmp, CONFIG_PATH)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass


def on(cfg, key):
    """Boolean settings are stored as "on"/"off" (true/false also accepted)."""
    val = cfg.get(key, DEFAULTS.get(key))
    if isinstance(val, str):
        return val.strip().lower() in ("on", "true", "yes", "1")
    return bool(val)


def intval(cfg, key, lo=None, hi=None):
    try:
        val = int(float(cfg.get(key, DEFAULTS.get(key))))
    except (TypeError, ValueError):
        val = int(DEFAULTS.get(key) or 0)
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val
