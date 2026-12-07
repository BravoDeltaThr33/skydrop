#!/usr/bin/env python3
"""Take skydrop's screenshots: every screen, the themes, CRT mode and the drawing modes.

    python3 tools/screenshots.py [--out FOLDER] [--size 193x53] [--zip 75201] [--only NAMES]

It runs the real app, with live data for the ZIP code (Dallas, TX by default), inside a
test terminal (tests/harness.py, tests/gfxharness.py) that understands kitty and sixel
pictures, pictures under the text included, with cells the size of the PNGs' (9 x 18
pixels, so pictures and the buttons' outlines are drawn for them exactly), and saves each
view as a PNG plus an index.png contact sheet and a README.txt.
The warnings-map picture shows a made-up severe weather day, and now-precipitation
made-up hours of rain turning to ice and snow; both say so. The Scenarios pictures show
NOAA's HRRR model's simulated radar for the hours ahead, as the screen itself says. The
live stream's pop-up (&) plays a made-up test picture that says so, never a real channel's:
no channel's page is fetched and no player runs. The background music (Local on the 8s)
shows its first track playing, but nothing plays: no player runs and nothing is heard.

Needs Linux with Pillow and pyte; the lettering is skydrop's own DejaVu Sans Mono (skydrop/fonts).
"""

import argparse
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from gfxharness import GfxTerm  # noqa: E402
from harness import run_app  # noqa: E402
from skydrop import icons  # noqa: E402

SCREENS = [("1", "now", "Now"), ("2", "hourly", "Hourly"), ("3", "ten-day", "10-Day"), ("M", "maps", "Maps"),
           ("4", "radar", "Radar"), ("F", "scenarios", "Scenarios"), ("5", "stations", "Stations"),
           ("6", "alerts", "Alerts"), ("7", "air", "Air & UV"), ("8", "sky", "Sky & Almanac"),
           ("9", "nws-radio", "NWS & Radio"), ("0", "settings", "Settings")]
WAIT = {"4": 9.0, "M": 9.0, "3": 3.0, "8": 3.0, "5": 5.0}  # seconds a screen gets before its picture is taken
# (5: the selected station's whole day of reports, about a megabyte, is fetched when it opens)


def scenarios_ready(app, term):
    """Wait (a minute at most) for the Scenarios screen's map and the model hours its outlook reads."""
    import time
    t0 = time.time()
    while time.time() - t0 < 60:
        st, mg = getattr(app, "scen_state", None) or {}, getattr(app, "scen", None)
        res = st.get("_res")
        if mg is not None and res is not None and mg.wanted == res.spec.key() and not res.lines_waiting \
                and not mg.busy():
            break
        time.sleep(0.25)
    return []


def scenarios_wettest(app, term):
    """Show the hour of the next 12 that the most runs bring rain to at home, as `skydrop
    --scenarios` does (the hour now may well be dry)."""
    st, mg = getattr(app, "scen_state", None), getattr(app, "scen", None)
    plan = (st or {}).get("_plan")
    if mg is None or plan is None or not plan.hours:
        return []
    rows = ((mg.outlook(plan) or {}).get("rows") or [])[:12]
    if any(r[2] and r[3] for r in rows):
        best = max(range(len(rows)), key=lambda i: (rows[i][3] / float(rows[i][2]) if rows[i][2] else 0, -i))
        st["vt"], st["playing"] = rows[best][0], False
    return []


def simulate_outbreak(app, term):
    """Color the counties around the location with a made-up set of watches and warnings."""
    m = app.model
    smap = m.get("state_map")
    if not smap:
        return []

    def middle(county):
        xs = [x for ring in county["rings"] for x, _y in ring]
        ys = [y for ring in county["rings"] for _x, y in ring]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    lat0, lon0 = m["loc"]["lat"], m["loc"]["lon"]

    def km(county):
        x, y = middle(county)
        return math.hypot((x - lon0) * 111 * math.cos(math.radians(lat0)), (y - lat0) * 111)

    near = sorted(smap["counties"], key=km)

    def same(counties):
        return ["0" + c["geoid"] for c in counties]

    m["state_alerts"] = [
        {"key": "demo.to.w", "event": "Tornado Warning", "rank": 1, "rgb": (230, 20, 30), "same": same(near[:2]), "ugc": []},
        {"key": "demo.sv.w", "event": "Severe Thunderstorm Warning", "rank": 4, "rgb": (255, 150, 0),
         "same": same(near[2:6]), "ugc": []},
        {"key": "demo.to.a", "event": "Tornado Watch", "rank": 8, "rgb": (255, 225, 0), "same": same(near[6:40]), "ugc": []},
        {"key": "demo.sv.a", "event": "Severe Thunderstorm Watch", "rank": 9, "rgb": (219, 112, 147),
         "same": same(near[40:70]), "ugc": []},
        {"key": "demo.ff.a", "event": "Flood Watch", "rank": 10, "rgb": (46, 139, 87), "same": same(near[70:95]), "ugc": []},
    ]
    app.cache.clear()
    return []


# made-up next 12 hours for the precipitation picture: rain turning to ice, then snow
# (temperature °C, chance %, forecast, humidity %)
DEMO_HOURS = [(4.0, 10, "Mostly Cloudy", 64), (3.2, 20, "Chance Light Rain", 71), (2.5, 40, "Chance Rain", 79),
              (1.8, 60, "Rain Likely", 87), (1.0, 80, "Rain", 94), (0.4, 90, "Rain And Sleet", 97),
              (0.0, 85, "Freezing Rain", 98), (-0.6, 80, "Freezing Rain", 97), (-1.2, 70, "Wintry Mix", 95),
              (-1.8, 60, "Snow", 93), (-2.3, 50, "Snow", 90), (-2.6, 35, "Light Snow", 86),
              (-2.8, 20, "Chance Light Snow", 82)]


KEPT = {}


def simulate_precipitation(app, term):
    """Make the next 12 hours rain, then sleet and freezing rain, then snow, as it cools
    (restore_hours puts the real ones back)."""
    import copy
    import time
    KEPT["hourly"] = copy.deepcopy(app.model.get("hourly") or [])
    now = time.time()
    hours = [r for r in app.model.get("hourly") or [] if r.get("t") and r["t"] + 3600 > now]
    for r, (temp, pop, words, hum) in zip(hours, DEMO_HOURS):
        r.update(temp=temp, pop=pop, nws_desc=words, desc=words, kind=icons.from_text(words), hum=hum)
        r.pop("wmo", None)
    app.cache.clear()
    return []


def restore_hours(app, term):
    if "hourly" in KEPT:
        app.model["hourly"] = KEPT.pop("hourly")
        app.cache.clear()
    return []


class OnAppThread:
    """A script step the app takes between two frames, as it takes a key: a change made from
    the script's own thread could land while a frame is being drawn and leave cells in the
    last theme's colors."""

    def __init__(self, fn):
        self.fn = fn


def take_steps_between_frames():
    from skydrop import app as AP
    own = AP.App._on_event

    def on_event(self, k):
        if isinstance(k, OnAppThread):
            k.fn(self)
            return True
        return own(self, k)
    AP.App._on_event = on_event


def change(settings, term_mode=None):
    """A script step: change settings as the Settings screen would (and the test
    terminal's picture protocol along with Graphics)."""
    def apply(app, term):
        def now(app_):
            app_.cfg.update(settings)
            if term_mode:
                term.mode = term_mode
                term.caps.kitty = term_mode == "kitty"
                term.caps.sixel = term_mode == "sixel"
            app_.apply_display()
            app_.renderer.invalidate()
        return [OnAppThread(now)]
    return apply


def test_card(w, h):
    """The simulated live stream's picture: color bars over a band that says it's a test."""
    img = Image.new("RGB", (w, h), (14, 16, 38))
    d = ImageDraw.Draw(img)
    top = int(h * 0.64)
    bars = [(192, 192, 192), (192, 192, 0), (0, 192, 192), (0, 192, 0), (192, 0, 192), (192, 0, 0), (0, 0, 192)]
    for i, rgb in enumerate(bars):
        d.rectangle([i * w // 7, 0, (i + 1) * w // 7, top], fill=rgb)
    fonts = os.path.join(ROOT, "skydrop", "fonts")
    big = ImageFont.truetype(os.path.join(fonts, "DejaVuSans-Bold.ttf"), max(10, h // 9))
    small = ImageFont.truetype(os.path.join(fonts, "DejaVuSans.ttf"), max(8, h // 20))
    d.text((round(w * 0.05), round(top + h * 0.05)), "SIMULATED STREAM", font=big, fill=(255, 214, 0))
    d.text((round(w * 0.05), round(top + h * 0.2)), "a test picture for these screenshots, not a real broadcast",
           font=small, fill=(232, 234, 242))
    return img


def simulate_live_stream():
    """The live stream's pop-up (&) plays test_card: no channel's page is fetched, no player runs."""
    import time
    from skydrop import live as LV

    class QuietPlayer:
        """Stands in for mpv, so the pop-up shows its Mute button: it plays nothing."""
        kind = "mpv"            # what the live stream and the music ask of a player (live.Player)
        can_mute = True

        def mute(self, on):
            return True

        def volume(self, value):
            return True

        def stop(self):
            pass

    class SimulatedStream(LV.LiveStream):
        def open(self, size=None):
            if size:
                self.size = size
            self.player = QuietPlayer()
            self.info = LV.LiveInfo(live=True, title="Severe weather coverage (simulated)",
                                    channel="Simulated stream", started=int(time.time()) - 7200)
            img = test_card(*self.size)
            self._picture(img.width, img.height, "RGB", img.tobytes())
            return self
    LV.LiveStream = SimulatedStream


def simulate_music():
    """The background music (~, Local on the 8s) "plays" through a stand-in for mpv that plays
    nothing: no player runs and nothing is heard, but the screens show the track as they would."""
    from skydrop import music as MU

    class QuietMusic:
        name = "mpv"
        live_volume = True
        offset = True

        def __init__(self, exe):
            self.path, self.paused = None, False

        def play(self, path, volume, offset=0.0):
            self.path, self.paused = path, False

        def poll(self):
            return "playing" if self.path else "ended"

        def why(self):
            return ""

        def position(self):
            return 0.0

        def pause(self, on):
            self.paused = bool(on)

        def volume(self, value):
            return True

        def stop(self):
            self.path = None

    class SimulatedMusic(MU.Music):
        def __init__(self, cfg, notify=None, **kw):
            kw.update(chooser=lambda cfg_, finder=None: ("mpv", "mpv", ""), backends={"mpv": QuietMusic})
            super().__init__(cfg, notify, **kw)
    MU.Music = SimulatedMusic


def fit_label(draw, label, font, width):
    """A caption cut short (…) where it would run into the next picture's."""
    while len(label) > 2 and draw.textlength(label, font=font) > width:
        label = label[:-2].rstrip(" ,:;") + "…"
    return label


def contact_sheet(out, names, labels, cols=4, width=420):
    tiles = []
    for name in names:
        path = os.path.join(out, name + ".png")
        if os.path.exists(path):
            im = Image.open(path).convert("RGB")
            h = round(im.height * width / im.width)
            tiles.append((name, im.resize((width, h), Image.LANCZOS)))
    if not tiles:
        return
    th = max(t.height for _n, t in tiles)
    pad, cap = 14, 22
    rows_n = math.ceil(len(tiles) / cols)
    sheet = Image.new("RGB", (pad + cols * (width + pad), pad + rows_n * (th + cap + pad)), (12, 14, 24))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(os.path.join(ROOT, "skydrop", "fonts", "DejaVuSans.ttf"), 13)
    except OSError:
        font = ImageFont.load_default()
    for i, (name, tile) in enumerate(tiles):
        x = pad + (i % cols) * (width + pad)
        y = pad + (i // cols) * (th + cap + pad)
        d.text((x, y), fit_label(d, labels.get(name, name), font, width), font=font, fill=(225, 228, 238))
        sheet.paste(tile, (x, y + cap))
    sheet.save(os.path.join(out, "index.png"), optimize=True)


def main():
    ap = argparse.ArgumentParser(description="Take skydrop's screenshots.")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist", "screenshots"))
    ap.add_argument("--size", default="193x53", help="terminal size in cells (default 193x53)")
    ap.add_argument("--zip", default="75201", help="the place (default 75201, Dallas, TX)")
    ap.add_argument("--only", default="", help="comma-separated groups: screens,demo,themes,crt,modes,narrow")
    ap.add_argument("--home", help="the home folder the app runs in (its cache is reused between runs)")
    args = ap.parse_args()
    cols, rows = map(int, args.size.lower().split("x"))
    os.makedirs(args.out, exist_ok=True)
    home = args.home or tempfile.mkdtemp(prefix="skydrop-shots-home-")
    groups = set((args.only or "screens,demo,themes,crt,modes,narrow").split(","))
    names, labels = [], {}

    def add(name, label):
        names.append(name)
        labels[name] = label

    # One session for everything, so the forecast is downloaded once.
    script = []

    def press(key):
        script.append((0.3, key))

    def snap(name, label, wait=2.5):
        script.append((wait, f"SNAP:{name}"))
        add(name, label)

    if "screens" in groups:
        for key, name, label in SCREENS:
            if key in ("M", "F"):
                press("1")                 # on Radar, M and F are the radar's markers and placefiles keys
            press(key)
            if key == "F":
                script += [(0.5, scenarios_ready), (0.1, scenarios_wettest), (0.5, scenarios_ready)]
                label += ": future radar at the wettest hour ahead (simulated)"
            snap(name, label, WAIT.get(key, 2.0))
        press("1")
        press("L")
        snap("local8s", "Local on the 8s (L), its music playing", 3.5)
        press("L")
        press("?")
        press("c")
        snap("credits", "Credits (? then c): everyone whose work skydrop uses", 1.5)
        press("c")
    if "demo" in groups:
        press("6")
        script.append((1.5, simulate_outbreak))
        snap("warnings-map", "Alerts: warnings map (simulated outbreak)", 1.0)
    press("1")
    if "demo" in groups:
        script.append((0.5, simulate_precipitation))
        snap("now-precipitation", "Now: rain turning to ice and snow (simulated)", 2.5)
        script.append((0.3, restore_hours))
        press("4")
        press("&")
        snap("live-stream", "Live stream (&): its pop-up over Radar (a simulated test picture)", WAIT["4"])
        press("&")
        press("1")
    if "themes" in groups:
        for theme in ("midnight", "retro8s", "star4000", "magnetic"):
            script.append((0.3, change({"theme": theme})))
            snap(f"theme-{theme}", f"Theme: {theme}")
        script.append((0.3, change({"theme": "weatherstar"})))
    if "crt" in groups:
        for phosphor in ("green", "amber", "color"):
            script.append((0.3, change({"crt": True, "crt_phosphor": phosphor})))
            snap(f"crt-{phosphor}", f"CRT mode: {phosphor} phosphor", 7.0)
        script.append((0.3, change({"crt": False})))
    if "narrow" in groups:
        script.append((0.5, "RESIZE:110x40"))
        snap("narrow-110x40", "A smaller window (110 x 40)", 3.0)
        script.append((0.5, f"RESIZE:{cols}x{rows}"))
    if "modes" in groups:
        for name, mode, art, label in (
                ("sixel", "sixel", "auto", "Sixel: Windows Terminal, foot, mlterm"),
                ("sextants", "blocks", "sextants", "Sextants: Tilix, GNOME Terminal, Alacritty"),
                ("blocks", "blocks", "halves", "Half blocks: macOS Terminal, xterm, the Windows console"),
                ("ascii", "ascii", "auto", "Plain characters (ASCII)")):
            script.append((0.3, change({"graphics": mode, "block_art": art}, mode)))
            snap(f"mode-{name}", label, 3.0)
            if name == "sextants":
                press("4")
                snap("mode-sextants-radar", "Sextants: the radar", WAIT["4"])
                press("&")
                snap("mode-sextants-live", "Sextants: the live stream's pop-up (simulated)", 2.0)
                press("&")
                press("1")
                press("M")
                snap("mode-sextants-maps", "Sextants: the forecast maps", WAIT["M"])
                press("F")
                script += [(0.5, scenarios_ready), (0.1, scenarios_wettest), (0.5, scenarios_ready)]
                snap("mode-sextants-scenarios", "Sextants: the future radar (Scenarios)", 2.0)
                press("1")

    # the forecast maps and the future radar 240 miles across: the default 450 reaches well into the next states;
    # and no warnings crawl: on a stormy day it lists every county of each watch within 100 miles, the next
    # states' too
    base = {"graphics": "kitty", "zip": args.zip, "location_name": "", "refresh_seconds": 3600,
            "maps_span": 240, "scen_span": 240, "alert_ticker": "off", "music_shuffle": "off",
            "sources": {"owm": {"enabled": False}}}
    take_steps_between_frames()
    simulate_live_stream()
    simulate_music()
    app, _term, errors = run_app(base, cols, rows, script, home=home, shots_dir=args.out,
                                 term=GfxTerm(cols, rows, "kitty", cell=(9, 18)), wait_data=40)
    failed = app.store.errors()
    if failed:
        print("data sources that failed while the pictures were taken (they show in the status bar):",
              file=sys.stderr)
        for key, err in failed.items():
            print(f"  {key}: {err}", file=sys.stderr)
    for name in names:
        txt = os.path.join(args.out, name + ".txt")
        if os.path.exists(txt):
            os.remove(txt)
    if errors:
        print("\n".join(errors), file=sys.stderr)
    ok = not errors

    contact_sheet(args.out, names, labels)
    with open(os.path.join(args.out, "README.txt"), "w", encoding="utf-8") as fh:
        fh.write("skydrop screenshots\n\nLive weather for ZIP code %s, taken in a test terminal that draws the\n"
                 "pictures the way kitty and Ghostty do (the mode- pictures show the other drawing modes).\n"
                 "warnings-map.png shows a made-up severe weather day: the watches and warnings\n"
                 "in it are simulated. now-precipitation.png shows made-up hours of rain turning\n"
                 "to ice and snow, to show the Next 12 hours chart's colors. The scenarios pictures\n"
                 "show NOAA's HRRR model's simulated radar (a forecast) at the hour, of the next 12,\n"
                 "when the most of its runs bring rain to the ZIP code. The live stream's pop-up\n"
                 "plays a made-up test picture, not a real broadcast. In local8s.png the background\n"
                 "music shows its first track, but nothing played while the pictures were taken.\n\n" % args.zip)
        for name in names:
            fh.write(f"{name}.png  {labels[name]}\n")
        fh.write("index.png  all of them on one sheet\n")
    print(("done: " if ok and not failed else "finished with errors: ") + args.out)
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
