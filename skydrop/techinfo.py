"""The info card (I on the Maps, Radar and Scenarios screens): the data and the technology
behind each screen's pictures, from where the numbers come from to how they reach the
terminal, with what the screen shows right now at the top."""

import time

from .guide import section_lines

TITLES = {"radar": "Radar: data and technology", "maps": "Maps: data and technology",
          "scenarios": "Scenarios: data and technology"}


# ----------------------------------------------------------------------------
# what each screen is made of
# ----------------------------------------------------------------------------

RADAR = [
    ("Site radar: Level 3", [
        ("What it is", "the products each NEXRAD radar (WSR-88D) and each airport radar (TDWR) makes after "
                       "every elevation scan: reflectivity and velocity at several tilts, the dual-polarization "
                       "fields (CC, ZDR, KDP, HC), echo tops, VIL, rainfall and the storm algorithms. Each is a "
                       "small file in the NEXRAD Level 3 format (NWS ICD 2620001)."),
        ("Where from", "NOAA Open Data on Amazon Web Services (the unidata-nexrad-level3 bucket: every product, "
                       "with its history, for the loops) and the NWS tgftp server (the newest copy of each "
                       "product, and the storm products the bucket doesn't keep)."),
        ("Decoding", "skydrop's own decoder, in Python: the header and the product description (the radar, the "
                     "time, the elevation and the table that turns levels into dBZ, m/s or classes), then the "
                     "picture's packets, bzip2-compressed in the newer products: digital radials (packet 16), "
                     "run-length radials (AF1F), rasters and the generic XDR format (28). Each radial becomes a "
                     "row of 8-bit levels."),
        ("The picture", "the radials go into a polar grid, a row for each half degree (or degree) of azimuth "
                        "and a column for each range bin. For every pixel of the map, skydrop works out its "
                        "range and bearing from the radar along the tilted beam (the 4/3 Earth radius beam "
                        "model) and Pillow's mesh transform takes the bin there: the nearest one or, with Smooth "
                        "on, a blend of neighbors, only between real values (never into missing data or range "
                        "folding). The levels are then colored by the product's color table (GRLevelX .pal)."),
    ]),
    ("Site radar: Level 2", [
        ("What it is", "the radar's whole volume scan as it measured it: every elevation and every moment (REF, "
                       "VEL, SW, ZDR, PHI, RHO and CFP) at full resolution, in the Archive II format (NWS ICD "
                       "2620010, Message 31 radials; Message 1 before 2008)."),
        ("Where from", "unidata-nexrad-level2 on AWS (every volume since the 1990s, 4 to 20 MB each) and "
                       "unidata-nexrad-level2-chunks (the volume being scanned now, in pieces seconds old)."),
        ("Decoding", "skydrop's own decoder: the volume's LDM records are bzip2-compressed; each sweep becomes "
                     "radials of levels with a value table, so it is drawn the same way as Level 3."),
    ]),
    ("Storm overlays", [
        ("Storm cells", "the radar's own algorithms, from Level 3 files: storm tracking (SCIT, NST), hail "
                        "(NHI), mesocyclones (MDA, NMD) and tornado vortex signatures (NTV), read from their "
                        "symbol and table packets; cell attributes from the Iowa Environmental Mesonet."),
        ("Warnings", "storm-based warning outlines from the National Weather Service's alerts and the Iowa "
                     "Environmental Mesonet's VTEC polygons; SPC watch outlines from the Iowa Environmental "
                     "Mesonet. skydrop draws them as lines over the radar, in the Warning colors."),
        ("Temps", "the newest temperature at nearby stations, from the Iowa Environmental Mesonet's live "
                  "station feed."),
        ("Nowcast", "skydrop's own estimate: small maps of dBZ from the newest scans; the shift that lines two "
                    "of them up best is the storms' motion, which says when the rain reaches home."),
    ]),
    ("Mosaic", [
        ("Reflectivity", "NOAA's Multi-Radar Multi-Sensor (MRMS) base reflectivity: every radar in the lower 48 "
                         "merged on a 0.01 degree grid, from NCEP's opengeo GeoServer as WMS pictures (PNG). "
                         "skydrop reads each picture's colors back into dBZ and draws them in its own colors."),
        ("Precip type", "MRMS precipitation type, the same way."),
        ("Fallbacks", "the Iowa Environmental Mesonet's NEXRAD composite (n0q: 0.005 degrees, every 5 minutes), "
                      "then RainViewer's worldwide radar tiles (zoom 7 at most)."),
        ("Satellite", "NASA GIBS: GOES-East or GOES-West ABI band 13, the clean longwave infrared window "
                      "(10.3 micrometers), as WMS pictures every 10 minutes."),
    ]),
    ("The map", [
        ("Classic", "a gradient in the theme's map colors with the U.S. Census Bureau's TIGERweb drawings on it: "
                    "water, counties, states and roads, each downloaded as transparent PNG pieces of 512 by 512 "
                    "pixels (the ArcGIS REST export) and tinted in the theme's colors. City names and the ZIP "
                    "code outline come from TIGERweb's place and ZCTA layers."),
        ("Plain", "the same gradient with only the state lines on it."),
        ("Imagery, Topo", "USGS The National Map tiles."),
        ("OpenStreetMap", "OpenStreetMap's tiles, once switched on in Settings (off at first, as the OSM tile "
                          "policy asks)."),
        ("Custom", "map tiles from an address of your own (Settings > Radar > Custom map, with {z}, {x} and {y} "
                   "in it), tinted like the others. Every tile background gets the county, road and state "
                   "lines on top."),
        ("Projection", "every layer is Web Mercator (EPSG:3857), so they line up. The map's pieces snap to one "
                       "of 32 scales per doubling, so a moved or zoomed map reuses the pieces it has and "
                       "downloads only the new ones, 16 at a time, kept on the disk for 30 days."),
    ]),
]

MAPS = [
    ("The forecast", [
        ("What it is", "the National Digital Forecast Database (NDFD): the forecast every NWS office keeps on a "
                       "2.5 km grid, the numbers its point, 7-day and hourly forecasts are made from, out to "
                       "seven days. The lower 48, Alaska, Hawaii, Puerto Rico and Guam each have a grid of their "
                       "own; the one under the map is used."),
        ("Where from", "digital.weather.gov's map service (WMS 1.3.0, the layer ndfd.<grid>.<element>), which "
                       "draws any element at any of its times as a PNG picture in the colors of NWS's own map "
                       "viewer, in Web Mercator. No key, no account."),
        ("Reading it", "skydrop asks for the picture at two pixels a grid cell, a little wider than the map (so "
                       "the next pan finds it here), and turns its colors back into numbers with the viewer's "
                       "color tables. A town shows the same number in pictures, in block art and in plain text, "
                       "and the same as Under the mouse."),
        ("Drawing it", "the numbers are drawn again in skydrop's colors: temperatures by warmth, rain and snow "
                       "in radar colors, humidity red to violet. Towns get their numbers, and the map's lines "
                       "come from TIGERweb, as on the Radar screen."),
        ("Elements", "High (maxt), Low (mint), Hourly (t), Feels (apparentt), Dew pt (td), Chance (pop12), "
                     "Amount (qpf), Snow (snowamt), Ice (iceaccum), Weather (wx), Clouds (sky), Speed "
                     "(windspd), Gusts (windgust), Humidity (rh), Hazards (wwa) and Severe (convoutlook, the "
                     "Storm Prediction Center's outlook)."),
    ]),
    ("Layers", [
        ("Isotherms", "skydrop's own: lines every 5 degrees, each the edge of the area at or above it, cleaned "
                      "up and smoothed (open and close filters made of box blurs and lookup tables) into the "
                      "broad curves a forecaster draws."),
        ("Wind barbs", "NWS's own barbs from the same map service (windspd.windbarbs), at the map's time."),
        ("Hazards", "the watches, warnings and advisories layer (wwa) from the same service."),
        ("Home", "home's temperatures, dew point and humidity come from NWS's gridpoint forecast "
                 "(api.weather.gov), the one the Now, Hourly and 10-Day screens show."),
    ]),
]

SCENARIOS = [
    ("The model", [
        ("HRRR", "NOAA's High-Resolution Rapid Refresh: a weather model run every hour on a 3 km grid over the "
                 "lower 48 (1799 by 1059 points, on a Lambert conformal projection). The runs at 00, 06, 12 "
                 "and 18 UTC reach 48 hours ahead, the others 18."),
        ("Where from", "NOAA Open Data on Amazon Web Services (noaa-hrrr-bdp-pds): one GRIB2 file for each "
                       "run and hour (wrfsfcf, about 150 to 180 MB) and its .idx index. No key, no account."),
        ("Only what's drawn", "the index says where each field starts, so skydrop downloads just two parts "
                              "with HTTP range requests: composite reflectivity (REFC, the model's simulated "
                              "radar, about 0.7 MB) and the four precipitation-type flags (CRAIN, CSNOW, CICEP "
                              "and CFRZR, a few dozen KB)."),
    ]),
    ("Decoding", [
        ("GRIB2", "skydrop's own reader: the Lambert conformal grid (template 3.30) and NCEP's packings (simple, "
                  "complex, and complex with spatial differencing: templates 5.0, 5.2 and 5.3), in plain Python, "
                  "about five times faster with numpy where it's installed."),
        ("Kept", "each hour of each run as one byte a grid point (the type of precipitation, and its strength in "
                 "2 dBZ steps), on the disk for two days."),
    ]),
    ("The scenarios", [
        ("Time-lagged", "for each hour ahead, the newest runs that reach it (6; Settings > Scenarios takes 3 to "
                        "8) are its scenarios, newest first: where they agree, the forecast is surer."),
        ("Latest", "the newest run's simulated radar."),
        ("Rain %, Storm %", "how many of the runs bring 20 dBZ (light rain and up) or 40 dBZ (a storm's core) "
                            "within the home ring's distance of each spot."),
        ("Best, Worst", "the run that brings home the least, or the most, followed through the outlook's hours."),
        ("Outlook", "the runs sorted by what they bring home in the next 12 hours (dry, rain, snow, sleet, mix, "
                    "ice or storms); each line shows its newest run."),
        ("At home", "each hour, how many runs bring rain within the ring around home."),
    ]),
    ("The picture", [
        ("Projection", "the model's Lambert grid is laid on the Web Mercator map in 32-pixel squares by Pillow's "
                       "mesh transform."),
        ("Colors", "by precipitation type (rain green, storms gold, snow white, sleet pink, freezing rain "
                   "magenta, a wintry mix violet) or in radar colors by dBZ; the map's lines from TIGERweb, as "
                   "on the Radar screen."),
    ]),
]

STATIC = {"radar": RADAR, "maps": MAPS, "scenarios": SCENARIOS}


# ----------------------------------------------------------------------------
# what's on screen now
# ----------------------------------------------------------------------------

def _when(app, t):
    try:
        return app.fmt.dtime(t)
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _size(n):
    if not n:
        return ""
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def radar_now(app):
    lay = getattr(app, "layout", None) or {}
    results = [p[4] for p in lay.get("panes") or [] if len(p) > 4 and p[4] is not None]
    st = getattr(app, "radar_state", {}) or {}
    pane = min(st.get("pane") or 0, max(0, len(results) - 1))
    res = results[pane] if results else getattr(app, "last_radar", None)
    if res is None:
        return [("", "Nothing is drawn yet.")]
    rows = []
    if res.radar_src:
        rows.append(("Radar", res.radar_src))
    scans = list(res.scans or [])
    if scans:
        t, kind, ref, size = scans[-1]
        name = str(ref).replace("\\", "/").rsplit("/", 1)[-1]
        rows.append(("Newest file", " · ".join(x for x in (f"{kind} {name}", _size(size), _when(app, t)) if x)))
        if len(scans) > 1:
            rows.append(("Loop", f"{len(scans)} files, {_size(sum(s[3] or 0 for s in scans))} in all"))
    scan = res.scan or {}
    if scan.get("vcp"):
        rows.append(("Scan", f"VCP {scan['vcp']}, " + ("precipitation mode" if scan.get("mode") == "precip"
                                                       else "clear air mode")))
    table = getattr(res, "table", None)
    if table is not None and getattr(table, "name", ""):
        src = str(getattr(table, "path", "") or "")
        name = str(table.name).upper()
        rows.append(("Colors", f"your own {name} color table, " + src.replace("\\", "/").rsplit("/", 1)[-1] if src
                     else f"skydrop's {name} color table (built in, in the GRLevelX .pal format)"))
    if res.base_src:
        rows.append(("Map", res.base_src))
    if res.frames:
        img = res.frames[-1][1]
        rows.append(("Picture", f"{img.size[0]} x {img.size[1]} pixels, {len(res.frames)} frame"
                                f"{'s' if len(res.frames) != 1 else ''}"))
    return rows or [("", "Nothing is drawn yet.")]


def maps_now(app):
    from . import ndfd
    st = getattr(app, "maps_state", {}) or {}
    element = st.get("element")
    if element not in ndfd.ELEMENT:
        return [("", "Nothing is drawn yet.")]
    _key, nd, _chip, title, _kind = ndfd.ELEMENT[element]
    region = st.get("_region") or "conus"
    rows = [("Map", f"{title}: NDFD element {nd}, the layer ndfd.{region}.{nd}"),
            ("Grid", ndfd.REGION[region][1] if region in ndfd.REGION else region)]
    times = st.get("_times") or []
    sel = st.get("_sel") or 0
    if times and 0 <= sel < len(times):
        vt, issued = times[sel]
        rows.append(("Valid", _when(app, vt) + (f", forecast of {_when(app, issued)}" if issued else "")))
        rows.append(("Times", f"{len(times)} in the database, to {_when(app, times[-1][0])}"))
    return rows


def scenarios_now(app):
    from . import scenarios as SC
    from .scenscreen import run_text
    st = getattr(app, "scen_state", {}) or {}
    plan = st.get("_plan")
    if plan is None or not plan.hours:
        return [("", "No run is read yet.")]
    sel = min(st.get("_sel") or 0, len(plan.hours) - 1)
    vt = plan.hours[sel]
    what = st.get("what") or "latest"

    def short(c):
        t = run_text(app.fmt, c)
        return t[7:] if t.startswith("run of ") else t
    rows = [("Map", f"the {short(st.get('run'))} run" if what == "run" else SC.VIEW_NAMES.get(what, what))]
    rows.append(("Hour", _when(app, vt)))
    mem = plan.members.get(vt) or []
    if mem:
        rows.append(("Runs", ", ".join(f"{short(c)} (+{f} h)" for c, f in mem)))
        c, f = mem[0]
        g = time.gmtime(c)
        rows.append(("File", f"hrrr.{time.strftime('%Y%m%d', g)}/conus/hrrr.t{g.tm_hour:02d}z.wrfsfcf{int(f):02d}"
                             ".grib2 (REFC and the type flags)"))
    return rows


NOW = {"radar": radar_now, "maps": maps_now, "scenarios": scenarios_now}


def terminal_rows(app):
    """How the pictures reach this terminal (as the Keys card's foot line says it)."""
    mode = getattr(app, "gmode", "blocks")
    images = getattr(app, "images", None)
    color = getattr(app, "color_mode", "")
    caps = getattr(getattr(app, "term", None), "caps", None)
    who = ""
    try:
        who = caps.label() if getattr(caps, "family", "") else getattr(caps, "name", "")
    except Exception:
        pass
    if mode == "kitty":
        how = "the kitty graphics protocol: " + (
            "each picture goes through a temporary file the terminal reads" if getattr(images, "folder", None)
            else "each picture's pixels are sent compressed (zlib)" if getattr(images, "z", False)
            else "each picture is sent as a PNG")
    elif mode == "sixel":
        how = "sixel: skydrop's own encoder, up to 255 colors a picture"
    elif mode == "iterm":
        how = "iTerm2's inline images (PNG)"
    elif mode == "ascii":
        how = "plain text: one character a cell, picked by the value under it"
    else:
        art = getattr(images, "art", "halves")
        how = ("block characters: " + ("Unicode sextants, 2 by 3 pixels a cell" if art == "sextants"
                                       else "half blocks, 1 by 2 pixels a cell"))
    color = {"truecolor": "24-bit color", "256": "256 colors", "16": "16 colors"}.get(color, color)
    rows = [("Here", how + (f", {color}" if color and mode != "ascii" else "") + (f", in {who}" if who else "")),
            ("Built by", "Python and Pillow: each layer is drawn as a picture in the background (threads) and "
                         "composited in order, with downloads cached in memory and on the disk; the screen shows "
                         "a picture once it's ready, and moves the last one into place while the next is drawn."),
            ("Elsewhere", "kitty and Ghostty take kitty graphics; Windows Terminal 1.22+, foot and WezTerm take "
                          "sixel; iTerm2 takes its inline images; other terminals get block characters, and plain "
                          "ASCII is there for any terminal.")]
    return rows


def info_sections(app, screen):
    """[(heading, [(term, text)])] for the screen's info card: what it shows now, what it's made of,
    how its pictures reach the terminal."""
    try:
        now = NOW[screen](app)
    except Exception as e:           # a half-built screen says so, never stops the card
        now = [("", f"(not read: {e})")]
    return [("On screen now", now)] + list(STATIC.get(screen, [])) + [("Pictures in this terminal", terminal_rows(app))]


def info_lines(app, screen, width, ascii_only=False):
    return section_lines(info_sections(app, screen), width, ascii_only)
