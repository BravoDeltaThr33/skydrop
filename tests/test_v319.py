"""3.19: the Radar screen as a full radar workstation - Level 2 (a real volume's first radials,
saved in tests/data), a real Level 3 file, Open file for radar files and saved warning texts
(warntext), the GPS readers (a fake gpsd, NMEA through a pseudo terminal), the alarm's
warning types and places (alerts.alarm_place, at_place, alarm_events), its own sound file,
Settings > Radar's groups and new field types, the key layouts (skydrop, WASD, your own),
loop frames that blend their layers, nothing in the app naming another radar app, the
.deb's file times, the map drawn from pieces kept for the next view, and the national mosaic
read on its own grid and drawn smooth."""

import calendar
import gzip
import io
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from PIL import Image  # noqa: E402

from skydrop import VERSION, alerts, gps, guide, level2, nexrad, radarcards, sounds, warntext  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop import radar as RD  # noqa: E402
from skydrop.radar import RadarManager, View, layer_order, threat_of, warn_look  # noqa: E402
from skydrop.radarapp import (ACTION_NAMES, RADAR_ACTIONS, ZOOMS, RadarScreen, clipboard_ok, key_name,  # noqa: E402
                              parse_when)
from skydrop.term import KEY_F, KEY_LEFT, KEY_UP, Mouse  # noqa: E402

DATA = os.path.join(ROOT, "tests", "data")
L2_FILE = os.path.join(DATA, "KFWS20250516_220258_V06_part")
L3_FILE = os.path.join(DATA, "FWS_N0B_2025_05_16_22_02_58")
SCAN_TIME = 1747432978            # 2025-05-16 22:02:58 UTC, the volume both files come from

# A Tornado Warning and the statement that updated it, as the NWS sends them (made up, for Dallas)
WARNING_TEXT = """000
WFUS54 KFWD 291500
TORFWD
TXC113-121-291545-
/O.NEW.KFWD.TO.W.0012.261129T1500Z-261129T1545Z/

BULLETIN - EAS ACTIVATION REQUESTED
Tornado Warning
National Weather Service Fort Worth TX
900 AM CST Sun Nov 29 2026

* Tornado Warning for...
  Northwestern Dallas County in north central Texas...

LAT...LON 3280 9700 3300 9670 3285 9655
      3265 9685
TIME...MOT...LOC 1500Z 225DEG 30KT 3283 9690

TORNADO...RADAR INDICATED
MAX HAIL SIZE...1.00 IN

$$

WWUS54 KFWD 291520
SVSFWD
TXC113-291545-
/O.CON.KFWD.TO.W.0012.000000T0000Z-261129T1545Z/

Severe Weather Statement
National Weather Service Fort Worth TX
920 AM CST Sun Nov 29 2026

LAT...LON 3285 9690 3300 9670 3285 9655 3275 9675
TIME...MOT...LOC 1520Z 225DEG 30KT 3288 9680

TORNADO...OBSERVED
TORNADO DAMAGE THREAT...CONSIDERABLE
MAX HAIL SIZE...1.75 IN

$$
"""


def utc(s):
    return float(calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M")))


class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (3, 19, 0))

    def test_changelog_and_readme(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            self.assertIn(f"## {VERSION}", fh.read())
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        for words in ("Level 2", "TDWR", "WASD", "Settings > Radar > Keys", "saved warning text", "Layers card",
                      "Own sound file", "gpsd", "Product", "Elevation", "Loop", "Layers", "Tools"):
            self.assertIn(words, readme)

    def test_no_other_radar_app_named(self):
        """skydrop names no other radar app anywhere it ships (the word, in any case)."""
        word = "super" + "cell"
        hits = []
        for top in ("skydrop", "tests", "tools", "docs"):
            for dirpath, dirs, files in os.walk(os.path.join(ROOT, top)):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", "data")]
                for f in files:
                    if f.endswith((".png", ".ttf", ".ico", ".wav", ".gz", ".zip")):
                        continue
                    p = os.path.join(dirpath, f)
                    with open(p, "rb") as fh:
                        if word.encode() in fh.read().lower():
                            hits.append(os.path.relpath(p, ROOT))
        for f in ("README.md", "CHANGELOG.md", "install.sh", "install.ps1", "install.cmd", "uninstall.sh",
                  "uninstall.ps1", "uninstall.cmd", os.path.join("release", "release-notes.md")):
            with open(os.path.join(ROOT, f), "rb") as fh:
                if word.encode() in fh.read().lower():
                    hits.append(f)
        self.assertEqual(hits, [])


# ---------------------------------------------------------------------------- Level 2
class TestLevel2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(L2_FILE, "rb") as fh:
            cls.raw = fh.read()

    def test_a_real_volume(self):
        self.assertTrue(level2.is_level2(self.raw))
        v = level2.decode(self.raw, want=("REF", "ZDR", "RHO"), name="part")
        self.assertEqual((v.site, v.vcp, v.vol_num, v.legacy), ("KFWS", 212, 957, False))
        self.assertAlmostEqual(v.lat, 32.573, places=2)
        self.assertAlmostEqual(v.lon, -97.303, places=2)
        self.assertEqual(int(v.start), SCAN_TIME)
        self.assertEqual(list(v.cuts), [1])
        cut = v.cuts[1]
        self.assertEqual((cut.nrad, cut.elevation(), cut.complete), (24, 0.5, False))
        self.assertIn("REF", cut.moments)
        self.assertEqual(v.summary()["mode"], "precip")

    def test_a_sweep_reads_like_level3(self):
        v = level2.decode(self.raw, want=("REF",))
        self.assertEqual(v.angles("REF"), [])             # 24 radials: no complete cut yet
        cut = v.pick("REF", 0.5, complete=False)
        self.assertIsNotNone(cut)
        self.assertIsNone(v.pick("REF", 3.1, complete=False))
        sw = v.sweep("REF", cut.elnum)
        self.assertIsInstance(sw, nexrad.Level3)
        self.assertEqual((len(sw.radials), sw.elevation, sw.code), (24, 0.5, "L2"))
        self.assertEqual(sw.summary()["moment"], "REF")
        self.assertAlmostEqual(sw.bin_km, 0.25)
        levels = {q for _a, _w, row in sw.radials for q in row}
        echoes = [sw.values[q] for q in levels if q > 1 and sw.values[q] is not None]
        self.assertTrue(echoes and min(echoes) >= -32 and max(echoes) <= 95)
        azs = [a for a, _w, _r in sw.radials]
        self.assertEqual(azs, sorted(azs))
        self.assertTrue(all(abs(w - 0.5) < 0.01 for _a, w, _r in sw.radials))     # super-resolution radials
        with self.assertRaises(level2.L2Error):
            v.sweep("VEL", cut.elnum)

    def test_gzipped_and_damaged_files(self):
        v = level2.decode(gzip.compress(self.raw))
        self.assertEqual(v.cuts[1].nrad, 24)
        self.assertTrue(level2.is_level2(gzip.compress(self.raw)))
        with self.assertRaises(level2.L2Error):
            level2.decode(self.raw[:len(self.raw) - 4000])           # the radials' record cut short
        for junk in (b"", b"AR2V0006.", b"not radar data at all" * 10, gzip.compress(b"hello")):
            with self.assertRaises(level2.L2Error):
                level2.decode(junk)
        self.assertFalse(level2.is_level2(b"SDUS54 KFWD"))

    def test_keys_and_angles(self):
        self.assertEqual(level2.key_time("2025/05/16/KFWS/KFWS20250516_220258_V06"), SCAN_TIME)
        self.assertEqual(level2.key_time("KFWS/71/20250516-220258-001-S"), SCAN_TIME)
        self.assertIsNone(level2.key_time("KFWS/71/NOTAKEY"))
        angles = level2.nominal_angles(212)
        self.assertEqual(angles[0], 0.5)
        self.assertEqual(angles, sorted(angles))

    def test_l2_products(self):
        l2 = [p.key for p in nexrad.PRODUCTS if p.level2]
        self.assertEqual(l2, ["l2ref", "l2vel", "l2sw", "l2zdr", "l2phi", "l2rho", "l2cfp"])
        for key in ("ref8", "tref", "tzl", "vel8", "tvel", "sw", "et8", "vil8", "p3h", "p24"):
            self.assertIn(key, nexrad.PRODUCT_BY_KEY)


class TestLevel3File(unittest.TestCase):
    def test_a_real_product(self):
        with open(L3_FILE, "rb") as fh:
            raw = fh.read()
        self.assertFalse(level2.is_level2(raw))
        self.assertFalse(warntext.is_text_product(raw))       # a WMO heading, then binary data
        l3 = nexrad.decode(raw, name="N0B")
        self.assertEqual(nexrad.PRODUCT_BY_CODE[l3.code], "ref")
        self.assertEqual((len(l3.radials), l3.elevation, l3.vol_time), (720, 0.5, SCAN_TIME))
        self.assertAlmostEqual(l3.lat, 32.573, places=2)
        top = max(q for _a, _w, row in l3.radials for q in row)
        self.assertGreater(l3.values[top], 55)                  # a storm that evening


# ---------------------------------------------------------------------------- warning texts
class TestWarningText(unittest.TestCase):
    def test_a_warning_and_its_update(self):
        ws = warntext.parse(WARNING_TEXT)
        self.assertEqual(len(ws), 1)
        w = ws[0]
        self.assertEqual((w["phen"], w["sig"], w["wfo"], w["eventid"], w["year"], w["status"]),
                         ("TO", "W", "FWD", 12, 2026, "CON"))
        self.assertEqual(w["id"], "FWD.TO.W.12.2026")
        self.assertEqual(w["name"], "Tornado Warning")
        self.assertEqual(w["issue"], utc("2026-11-29 15:00"))
        self.assertEqual(w["expire"], utc("2026-11-29 15:45"))
        # the update's polygon and tags win
        self.assertEqual(w["rings"][0][0], (-96.9, 32.85))
        self.assertEqual(w["rings"][0][0], w["rings"][0][-1])
        self.assertEqual((w["tornado"], w["damage"], w["hail"]), ("OBSERVED", "CONSIDERABLE", 1.75))
        self.assertEqual(threat_of(w), "considerable")
        self.assertEqual([v for v, _t in w["parts"]], ["2026-11-29T15:00:00Z", "2026-11-29T15:20:00Z"])
        self.assertTrue(w["parts"][1][1].startswith("WWUS54 KFWD 291520"))
        self.assertIsNone(w["begin"])                   # drawn whatever the loop's time
        self.assertEqual(warntext.describe(w), "Tornado Warning 12 from FWD, continued")

    def test_sniffing(self):
        self.assertTrue(warntext.is_text_product(WARNING_TEXT.encode()))
        self.assertFalse(warntext.is_text_product(b"WFUS54 KFWD 291500\nno vtec here"))
        self.assertFalse(warntext.is_text_product(b"/O.NEW.KFWD.TO.W.0012.261129T1500Z-261129T1545Z/\x00"))
        self.assertFalse(warntext.is_text_product(b""))
        self.assertEqual(warntext.parse("nothing to see"), [])
        self.assertEqual(warntext.parse(""), [])

    def test_polygons(self):
        self.assertEqual(warntext.polygon("LAT...LON 3540 10189 3550 10150 3520 10160\n"),
                         [(-101.89, 35.4), (-101.5, 35.5), (-101.6, 35.2), (-101.89, 35.4)])
        # the old 4-digit habit for 100 W and beyond
        self.assertEqual(warntext.polygon("LAT...LON 3540 0189 3550 0150 3520 0160")[0], (-101.89, 35.4))
        self.assertIsNone(warntext.polygon("LAT...LON 3540 9700\n"))
        self.assertIsNone(warntext.polygon("no polygon"))
        self.assertIsNone(warntext.polygon("LAT...LON 9999 9700 3550 9650 3520 9660"))

    def test_times(self):
        self.assertIsNone(warntext.vtec_time("000000T0000Z"))
        self.assertEqual(warntext.vtec_time("261129T1500Z"), utc("2026-11-29 15:00"))
        self.assertIsNone(warntext.vtec_time("261399T1500Z"))
        self.assertEqual(warntext.product_time("1015 PM CDT Fri May 16 2025"), utc("2025-05-17 03:15"))
        # no issuing line: the WMO heading's day, in the hint's month
        self.assertEqual(warntext.product_time("WFUS54 KFWD 162202\n", hint=utc("2025-05-16 22:30")),
                         utc("2025-05-16 22:02"))
        self.assertIsNone(warntext.product_time("nothing"))

    def test_other_kinds(self):
        text = WARNING_TEXT.replace(".TO.W.", ".SV.W.").replace("TORNADO...", "X...")
        text = text.replace("TORNADO DAMAGE THREAT", "THUNDERSTORM DAMAGE THREAT").replace("CONSIDERABLE",
                                                                                             "DESTRUCTIVE")
        w = warntext.parse(text)[0]
        self.assertEqual((w["phen"], w["name"], w["damage"], threat_of(w)),
                         ("SV", "Severe Thunderstorm Warning", "DESTRUCTIVE", "destructive"))
        emerg = WARNING_TEXT.replace("Tornado Warning for", "TORNADO EMERGENCY for")
        self.assertTrue(warntext.parse(emerg)[0]["emergency"])
        winter = ("WWUS44 KFWD 291500\nWSWFWD\nTXZ119-300000-\n/O.NEW.KFWD.WS.W.0003.261129T1500Z-261130T0000Z/\n"
                  "Winter Storm Warning\n$$\n")
        w = warntext.parse(winter)[0]
        self.assertEqual((w["name"], w["rings"], w["bbox"]), ("Winter Storm Warning", [], None))


class FakeRadarApp(RadarScreen):
    """Just enough of the app for Open file and the radar keys."""

    def __init__(self, **cfg):
        c = json.loads(json.dumps(DEFAULTS))
        c["sources"] = {s.id: {"enabled": False} for s in S.SOURCES}
        c.update(cfg)
        self.cfg = c
        self.radar_state = {"span": 120, "lat": None, "lon": None, "warnings": False}
        self.model = {"loc": {"lat": 32.78, "lon": -96.80}}
        self.radar = types.SimpleNamespace(opened=[])
        self.flashes = []
        self.saved = []
        self.settings = types.SimpleNamespace(bump=lambda: None, version=0)
        self.store = types.SimpleNamespace(version=0, http=None)
        self.ascii = False
        self.card = None
        self.opened_pending = None

    def flash(self, msg, secs=3.5):
        self.flashes.append(msg)

    def save_cfg(self, *keys):
        self.saved += keys


class TestOpenFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sd-open-")

    def test_a_warning_text(self):
        path = os.path.join(self.dir, "tor.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(WARNING_TEXT)
        app = FakeRadarApp()
        app.open_file(path)
        st = app.radar_state
        self.assertEqual(st["opened"], (path, ("TO",)))
        self.assertTrue(st["warnings"])
        self.assertEqual([w["id"] for w in app.radar.opened], ["FWD.TO.W.12.2026"])
        self.assertAlmostEqual(st["lat"], 32.875)
        self.assertAlmostEqual(st["lon"], -96.725)
        self.assertLessEqual(st["span"], 120)
        self.assertIsInstance(app.card, radarcards.AlertsCard)
        self.assertIsNotNone(app.card.text)                          # the reader is open on it
        self.assertEqual(len(app.card.text_parts()), 2)
        self.assertIn("Esc clears it", app.flashes[-1])
        self.assertIsNone(st.get("file"))                           # the radar stays live
        app.radar_action("file:close")
        self.assertIsNone(st["opened"])
        self.assertEqual(app.radar.opened, [])

    def test_the_map_fits_the_warning(self):
        path = os.path.join(self.dir, "tor.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(WARNING_TEXT)
        for start in (5, 15, 2700):           # zoomed far in, about right, far out
            app = FakeRadarApp()
            app.radar_state["span"] = start
            app.open_file(path)
            st = app.radar_state
            x0, y0, x1, y1 = app.radar.opened[-1]["bbox"]
            wide = (x1 - x0) * 69.0 * math.cos(math.radians(st["lat"]))
            tall = (y1 - y0) * 69.0
            self.assertGreaterEqual(st["span"], wide, start)
            self.assertGreaterEqual(st["span"] * 0.66, tall, start)
            self.assertLessEqual(st["span"], max(15, 4 * max(wide, tall / 0.66)), start)

    def test_a_radar_file(self):
        app = FakeRadarApp()
        app.open_file(L3_FILE)
        self.assertEqual(app.radar_state["file"], L3_FILE)
        self.assertEqual(app.cfg["radar_last_file"], L3_FILE)
        self.assertIsNone(app.radar_state.get("opened"))

    def test_nothing_there(self):
        app = FakeRadarApp()
        app.open_file(os.path.join(self.dir, "nope.txt"))
        self.assertTrue(app.flashes[-1].startswith("No such file"))
        empty = os.path.join(self.dir, "empty.txt")
        with open(empty, "w") as fh:
            fh.write("WFUS54 KFWD 291500\n/O.NEW.KFWD.TO.W.0012.261129T1500Z-261129T1545Z/ but nothing else")
        app.open_file(empty)
        self.assertIn("has no polygon", app.flashes[-1])

    def test_an_address_finishes_on_the_main_loop(self):
        app = FakeRadarApp()
        app.opened_pending = ("text", "https://example.com/tor.txt", WARNING_TEXT.encode())
        app.open_pending()
        self.assertIsNone(app.opened_pending)
        self.assertEqual(app.radar_state["opened"][1], ("TO",))
        app.opened_pending = ("error", "https://example.com/x", "HTTP 404")
        app.open_pending()
        self.assertIn("HTTP 404", app.flashes[-1])


# ---------------------------------------------------------------------------- drawing
def _view(**style):
    return View(32.8, -96.8, 60, 240, 180, style=style)


class TestWheel(unittest.TestCase):
    """Ghostty reports each wheel notch three times: the map zooms one step a notch."""

    def setUp(self):
        self.app = FakeRadarApp()
        self.app.radar = types.SimpleNamespace(opened=[], hold=lambda secs: None)
        self.app.radar_hit = lambda ev: None
        self.app.layout = {}
        self.st = self.app.radar_state

    def wheel(self, kind):
        return self.app.radar_mouse(Mouse(kind, 0, 10, 10))

    def test_one_notch_one_step(self):
        self.assertEqual(self.st["span"], 120)
        self.assertTrue(self.wheel("wheel_up"))
        self.assertIsNone(self.wheel("wheel_up"))
        self.assertIsNone(self.wheel("wheel_up"))
        self.assertEqual(self.st["span"], ZOOMS[ZOOMS.index(120) - 1])
        self.st["wheel_at"] = (time.time() - 1.0, "wheel_up")          # the next notch, a moment later
        self.wheel("wheel_up")
        self.assertEqual(self.st["span"], ZOOMS[ZOOMS.index(120) - 2])
        self.wheel("wheel_down")                                        # the other way: a notch of its own
        self.assertEqual(self.st["span"], ZOOMS[ZOOMS.index(120) - 1])


class TestFrameLayers(unittest.TestCase):
    def warning(self, view):
        ring = [view.from_px(60, 45), view.from_px(180, 45), view.from_px(180, 135), view.from_px(60, 135)]
        ring = [(lon, lat) for lat, lon in ring]
        return {"phen": "TO", "name": "Tornado Warning", "rings": [ring + [ring[0]]], "id": "x", "begin": None}

    def test_a_loop_frame_blends_the_fill(self):
        view = _view()
        w = self.warning(view)
        fake = types.SimpleNamespace(http=None)
        fake._draw_warnings = lambda *a: RadarManager._draw_warnings(fake, *a)
        res = types.SimpleNamespace(warn_hits={}, warn_boxes=[], warn_src={"list": [w]})
        img = Image.new("RGBA", (view.w, view.h), (10, 20, 60, 255))
        t = time.time()
        RadarManager._draw_frame(fake, ["warn:TO"], img, view, {}, res, True, t, [t - 300, t])
        r, g, b, a = img.getpixel((120, 90))
        self.assertEqual(a, 255)
        self.assertLess(r, 120)                 # see-through: the map shows under the fill
        self.assertGreater(r, 20)
        self.assertGreater(max(img.getpixel((x, 90))[0] for x in range(57, 63)), 200)   # the outline is solid

    def test_opened_warnings_always_draw(self):
        view = _view(warn=("SV",), opened=("tor.txt", ("TO",)))
        self.assertTrue(RadarManager._wanted(view, "warn:TO"))
        self.assertTrue(RadarManager._wanted(view, "warn:SV"))
        self.assertFalse(RadarManager._wanted(_view(warn=("SV",)), "warn:TO"))
        w = dict(self.warning(view), id="FWD.TO.W.12.2026")
        live = dict(w, begin=time.time() - 60)
        fake = types.SimpleNamespace(http=None)
        snap = {"opened": [w], "sbw_all": [live]}
        cfg = {"sources": {}}
        got = RadarManager._frame_warnings(fake, view, cfg, snap, [])
        self.assertEqual(got["list"], [w])         # the opened one stands in for the live copy

    def test_an_empty_map_says_why(self):
        """No scans (an archive time a product doesn't reach): the map's time card says why,
        and shows the archive's time, not now."""
        from skydrop.radar import Result
        view = View(32.8, -96.8, 60, 960, 600, end=1795881600.0)
        heights = []
        for empty in (False, True):
            res = Result(view)
            res.empty = empty
            res.notes = ["no reflectivity (legacy) scans from KFWS then"]
            img = Image.new("RGBA", (view.w, view.h), (10, 20, 60, 255))
            RadarManager._stamp_time(None, img, view.end, view, res)
            heights.append(res.stamp_box[3] - res.stamp_box[1])
        self.assertGreater(heights[1], heights[0])

    def test_layer_order_and_colors(self):
        order = layer_order((), ["https://a/pf.txt"], labels_above=True)
        self.assertEqual(order[0], "radar")
        self.assertIn("pf:https://a/pf.txt", order)
        self.assertLess(order.index("warn:SV"), order.index("warn:TO"))
        below = layer_order((), [], labels_above=False)
        self.assertLess(below.index("labels"), below.index("radar"))
        look = warn_look({"phen": "TO"}, {"TO.base": {"line": "#00ff00", "width": 7, "fill": 300}})
        self.assertEqual((look["line"], look["width"], look["fill"]), ((0, 255, 0), 7, 255))
        self.assertEqual(threat_of({"tornado": "POSSIBLE"}), "possible")
        self.assertEqual(threat_of({"emergency": True}), "catastrophic")


# ---------------------------------------------------------------------------- GPS
def nmea(body):
    x = 0
    for ch in body:
        x ^= ord(ch)
    return f"${body}*{x:02X}"


class TestGps(unittest.TestCase):
    def test_sentences(self):
        rmc = nmea("GPRMC,220516,A,3247.0000,N,09648.0000,W,10.0,90.0,160525,,")
        self.assertTrue(gps.nmea_ok(rmc))
        self.assertFalse(gps.nmea_ok(rmc[:-2] + "00"))
        got = gps.parse_nmea(rmc)
        self.assertAlmostEqual(got["lat"], 32.78333, places=4)
        self.assertAlmostEqual(got["lon"], -96.8, places=4)
        self.assertAlmostEqual(got["speed"], 11.5078, places=3)
        self.assertEqual(got["course"], 90.0)
        self.assertEqual(gps.parse_nmea(nmea("GPRMC,220516,V,,,,,,,160525,,")), {})
        gga = gps.parse_nmea(nmea("GNGGA,220516,3247.0000,N,09648.0000,W,1,09,0.9,150.0,M,,M,,"))
        self.assertEqual(gga["sats"], 9)
        self.assertEqual(gps.parse_nmea(nmea("GPGGA,220516,,,,,0,00,,,M,,M,,")), {})
        self.assertIsNone(gps.parse_nmea(nmea("GPGSV,3,1,11")))
        self.assertIsNone(gps.parse_nmea("garbage"))

    def test_gpsd(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        lines = [{"class": "VERSION", "release": "3.25"}, {"class": "TPV", "mode": 1},
                 {"class": "SKY", "satellites": [{"used": True}, {"used": True}, {"used": False}]},
                 {"class": "TPV", "mode": 3, "lat": 32.78, "lon": -96.8, "speed": 10.0, "track": 45.0}]

        def serve():
            conn, _ = srv.accept()
            conn.recv(1024)                                   # ?WATCH=...
            for ln in lines:
                conn.sendall(json.dumps(ln).encode() + b"\n")
            time.sleep(1.5)
            conn.close()
        threading.Thread(target=serve, daemon=True).start()
        r = gps.start("gpsd", {"gps_host": f"127.0.0.1:{port}"}, ("gpsd",))
        try:
            t0 = time.time()
            while not r.fix.get("lat") and time.time() - t0 < 5:
                time.sleep(0.05)
            self.assertEqual((r.fix["lat"], r.fix["lon"], r.fix["sats"], r.fix["course"]), (32.78, -96.8, 2, 45.0))
            self.assertAlmostEqual(r.fix["speed"], 22.3694, places=3)
            self.assertEqual(r.status, "fix")
        finally:
            r.stop()
            srv.close()

    @unittest.skipUnless(hasattr(os, "openpty"), "needs a pseudo terminal")
    def test_serial_nmea(self):
        master, slave = os.openpty()
        path = os.ttyname(slave)
        r = gps.start("serial", {"gps_device": path, "gps_baud": 9600}, ("serial",))
        try:
            time.sleep(0.3)
            os.write(master, (nmea("GPRMC,220516,A,3247.0000,N,09648.0000,W,0.0,,160525,,") + "\r\n").encode())
            t0 = time.time()
            while not r.fix.get("lat") and time.time() - t0 < 5:
                time.sleep(0.05)
            self.assertAlmostEqual(r.fix.get("lat") or 0, 32.78333, places=4)
        finally:
            r.stop()
            time.sleep(1.2)
            os.close(master)
            os.close(slave)

    def test_nothing_set_and_not_windows(self):
        self.assertIsNone(gps.start("off", {}, ("off",)))
        r = gps.SerialReader({"gps_device": ""}, ("serial",))
        r.stop()
        r.run()
        self.assertIn("no serial port", r.status)
        if not sys.platform.startswith("win"):
            w = gps.WindowsReader({}, ("windows",))
            w.stop()
            w.run()
            self.assertIn("Windows only", w.status)
        r2 = gps.Reader({}, ())
        r2.take(0, 0)
        r2.take(95, 10)
        self.assertEqual(r2.fix, {})


# ---------------------------------------------------------------------------- the alarm
def alert(phen="TO", key="KFWD.TO.W.0012", **kw):
    a = {"key": key, "phen": phen, "sig": "W", "event": alerts.ALARM_KIND_NAMES[phen] + " Warning",
         "rank": 1, "issued": time.time() - 60, "rings": [[(-96.9, 32.7), (-96.7, 32.7), (-96.7, 32.9),
                                                           (-96.9, 32.9), (-96.9, 32.7)]]}
    a.update(kw)
    return a


class TestAlarmPlaces(unittest.TestCase):
    def test_types_and_codes(self):
        self.assertEqual(alerts.alarm_types({}), ["TO"])
        self.assertEqual(alerts.alarm_types({"alarm_types": "sv, to,XX,SV"}), ["SV", "TO"])
        self.assertEqual(alerts.office3("KFWD"), "FWD")
        self.assertEqual(alerts.office3("FWD (Dallas/Fort Worth, TX)"), "FWD")
        self.assertEqual(alerts.office3("PHFO"), "HFO")
        self.assertEqual(alerts.office3("TJSJ"), "SJU")
        self.assertEqual(alerts.office3(""), "")
        self.assertEqual(alerts.county_code("Dallas County, TX (TXC113)"), ("TXC113", "048113"))
        self.assertEqual(alerts.county_code("48113"), ("TXC113", "048113"))
        self.assertIsNone(alerts.county_code("nowhere"))
        self.assertEqual(alerts.county_name_of("Dallas County, TX (TXC113)"), "Dallas County, TX")
        self.assertEqual(alerts.county_name_of("TXC113"), "")
        self.assertEqual(alerts.parse_point("32.78, -96.80"), (32.78, -96.8))
        for bad in ("", "32.78", "91, 0", "0, 0", "1, 2, 3"):
            self.assertIsNone(alerts.parse_point(bad), bad)
        self.assertEqual(alerts.same_event({"phen": "SV"}), "SVR")
        self.assertEqual(alerts.same_event({"event": "Flash Flood Warning"}), "FFW")
        self.assertEqual(alerts.same_event({}), "TOR")

    def test_places(self):
        P = alerts.alarm_place
        self.assertEqual(P({})["kind"], "zip")
        self.assertEqual(P({"alarm_where": "point", "alarm_point": "32.78, -96.80"})["text"], "at 32.780, -96.800")
        self.assertIsNone(P({"alarm_where": "point", "alarm_point": "nope"}))
        self.assertIsNone(P({"alarm_where": "gps"}))
        self.assertTrue(P({"alarm_where": "gps"}, gps={"lat": 32.0, "lon": -97.0})["gps"])
        rad = P({"alarm_where": "radar", "alarm_radius": 40}, radar={"id": "KFWS", "lat": 32.57, "lon": -97.3})
        self.assertEqual((rad["kind"], rad["miles"], rad["text"]), ("radius", 40, "within 40 mi of KFWS"))
        cty = P({"alarm_where": "county", "alarm_county": "Dallas County, TX (TXC113)"})
        self.assertEqual((cty["ugc"], cty["same"], cty["text"]), ("TXC113", "048113", "covers Dallas County, TX"))
        mine = P({"alarm_where": "county"}, pts={"county": "https://api.weather.gov/zones/county/TXC113",
                                                 "county_name": "Dallas", "state": "TX"})
        self.assertEqual(mine["ugc"], "TXC113")
        off = P({"alarm_where": "office"}, pts={"cwa": "FWD"})
        self.assertEqual((off["office"], off["text"]), ("FWD", "issued by NWS FWD"))
        self.assertEqual(P({"alarm_where": "anywhere"})["kind"], "anywhere")

    def test_at_place(self):
        a = alert(ugc=["TXC113"], same=["048113"], office="KFWD")
        self.assertTrue(alerts.at_place(a, {"kind": "point", "lat": 32.8, "lon": -96.8}))
        self.assertFalse(alerts.at_place(a, {"kind": "point", "lat": 33.5, "lon": -96.8}))
        self.assertTrue(alerts.at_place(a, {"kind": "radius", "lat": 33.2, "lon": -96.8, "miles": 25}))
        self.assertFalse(alerts.at_place(a, {"kind": "radius", "lat": 33.5, "lon": -96.8, "miles": 25}))
        self.assertTrue(alerts.at_place(a, {"kind": "county", "ugc": "TXC113", "same": "048113"}))
        self.assertFalse(alerts.at_place(a, {"kind": "county", "ugc": "TXC085", "same": "048085"}))
        self.assertTrue(alerts.at_place(a, {"kind": "office", "office": "FWD"}))
        self.assertFalse(alerts.at_place(a, {"kind": "zip"}))
        self.assertTrue(alerts.at_place(dict(a, in_zip=True), {"kind": "zip"}))
        self.assertTrue(alerts.at_place(a, {"kind": "anywhere"}))

    def test_events(self):
        cfg = {"tornado_alarm": "on", "alarm_types": "TO,SV"}
        place = {"kind": "point", "lat": 32.8, "lon": -96.8}
        tor, svr = alert("TO"), alert("SV", key="KFWD.SV.W.0040", rank=3)
        ffw = alert("FF", key="KFWD.FF.W.0007", in_zip=True)
        got = alerts.alarm_events([svr, tor, ffw], cfg, place)
        self.assertEqual([(k, a["phen"]) for k, a, _c in got], [("tornado", "TO"), ("tornado", "SV"), ("warning", "FF")])
        # an emergency claims again
        got = alerts.alarm_events([dict(tor, emergency=True)], cfg, place)
        self.assertEqual(got[0][2], "KFWD.TO.W.0012.EMERGENCY")
        # the alarm's own feed counts even without a polygon at the place; the same event once
        far = alert("TO", key="KFWD.TO.W.0013", rings=[])
        got = alerts.alarm_events([], cfg, place, extra=[far, far])
        self.assertEqual(len(got), 1)
        # every warning in the country, for a place outside your state
        wide = [{"phen": "TO", "sig": "W", "wfo": "OUN", "eventid": 5, "rings": tor["rings"], "name": "Tornado Warning",
                 "expire": time.time() + 900, "issue": time.time() - 60}]
        got = alerts.alarm_events([], cfg, place, wide=wide)
        self.assertEqual([k for k, _a, _c in got], ["tornado"])
        self.assertEqual(alerts.alarm_events([], cfg, {"kind": "zip"}, wide=wide), [])
        self.assertEqual(alerts.alarm_events([tor], dict(cfg, tornado_alarm="off"), place), [])

    def test_feed_query(self):
        q = alerts.alarm_feed_query
        self.assertIsNone(q({"tornado_alarm": "on"}))
        self.assertEqual(q({"tornado_alarm": "on", "alarm_where": "point", "alarm_point": "32.78,-96.8"}),
                         "point=32.7800,-96.8000")
        self.assertEqual(q({"tornado_alarm": "on", "alarm_where": "county", "alarm_county": "TXC113"}), "zone=TXC113")
        self.assertEqual(q({"tornado_alarm": "on", "alarm_where": "gps"}, gps={"lat": 32.0, "lon": -97.0}),
                         "point=32.0000,-97.0000")
        self.assertIsNone(q({"tornado_alarm": "off", "alarm_where": "county", "alarm_county": "TXC113"}))

    def test_alarm_radar(self):
        sites = [{"id": "KFWS", "lat": 32.57, "lon": -97.3, "type": "WSR-88D"},
                 {"id": "TDFW", "lat": 33.06, "lon": -96.92, "type": "TDWR"},
                 {"id": "KGRK", "lat": 30.72, "lon": -97.38, "type": "WSR-88D"}]
        self.assertEqual(alerts.alarm_radar({}, sites, shown="TDFW")["id"], "TDFW")
        self.assertEqual(alerts.alarm_radar({"radar_site": "KGRK"}, sites)["id"], "KGRK")
        self.assertEqual(alerts.alarm_radar({}, sites, loc={"lat": 33.0, "lon": -96.9})["id"], "KFWS")
        self.assertIsNone(alerts.alarm_radar({}, sites))


class TestOwnSound(unittest.TestCase):
    def test_own_file(self):
        path = os.path.join(tempfile.mkdtemp(prefix="sd-wav-"), "mine.wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 12000)
        self.assertEqual(sounds.wav_seconds(path), 1.5)
        self.assertEqual(sounds.alarm_sound({"alarm_sound_file": path}), (path, 1.5, "own"))
        other = path[:-4] + ".mp3"
        with open(other, "wb") as fh:
            fh.write(b"ID3 not a wav")
        self.assertIsNone(sounds.wav_seconds(other))
        self.assertEqual(sounds.alarm_sound({"alarm_sound_file": other}), (other, 8.0, "own"))
        gone = sounds.alarm_sound({"alarm_sound_file": path + ".missing", "tornado_alarm_sound": "eas"})
        self.assertEqual(gone[2], "eas")


# ---------------------------------------------------------------------------- settings
class TestRadarSettings(unittest.TestCase):
    def test_the_groups(self):
        subs = [it[1] for it in ST.FIELDS if it[0] == "sub"]
        self.assertEqual(subs, ["Site and products", "Map", "Panes", "Timeline", "Layers", "Warnings", "Placefiles",
                                "Markers", "Color tables", "Units", "Hover text", "Toolbox", "Location (GPS)", "Time",
                                "Keys"])
        self.assertEqual(set(subs), set(ST.SUB_HELP))
        for it in ST.FIELDS:
            if ST.SECTION_OF.get(it) == "Radar" and it[0] in ("fld", "card"):
                self.assertIn(it, ST.SUB_OF, it[1])            # every Radar row is in a group
        row = ST.FIELD_BY_KEY["radar_loop_speed"]
        self.assertEqual(ST.sub_key(row), "Radar/Timeline")
        self.assertEqual(ST.sub_key(("sub", "Keys")), "Radar/Keys")
        self.assertIsNone(ST.sub_key(ST.FIELD_BY_KEY["zip"]))

    def test_every_row_has_a_default(self):
        for key, it in ST.FIELD_BY_KEY.items():
            self.assertIn(key, DEFAULTS, key)
        cards = [it[1] for it in ST.FIELDS if it[0] == "card"]
        for which in cards:
            self.assertIn(which, radarcards.CARDS, which)

    def test_new_field_types(self):
        F = ST.FIELD_BY_KEY

        def p(key, raw):
            return ST.parse_field(F[key], raw)
        self.assertEqual(p("radar_loop_speed", "2.5"), (2.5, None))
        self.assertEqual(p("radar_loop_speed", "5"), (5, None))
        self.assertIsNotNone(p("radar_loop_speed", "200")[1])
        self.assertEqual(p("radar_presets", "kfws, ktlx kfws"), ("KFWS,KTLX", None))
        self.assertIsNotNone(p("radar_presets", "KFWS, nope")[1])
        self.assertEqual(p("radar_home_site", ""), ("", None))
        self.assertEqual(p("radar_home_site", "tdfw"), ("TDFW", None))
        self.assertEqual(p("radar_archive_time", "2025-05-16T23:00Z"), ("2025-05-16 23:00", None))
        self.assertIsNotNone(p("radar_archive_time", "1980-01-01 00:00")[1])
        self.assertEqual(p("radar_map_url", "https://tiles.example.com/{z}/{x}/{y}.png")[1], None)
        self.assertIsNotNone(p("radar_map_url", "https://tiles.example.com/map.png")[1])
        self.assertEqual(p("radar_pane_tilts", "0, 1,5,"), ("0,1,5", None))
        self.assertIsNotNone(p("radar_pane_tilts", "low")[1])
        self.assertEqual(p("radar_pane_basemaps", "Topo,osm"), ("topo,osm", None))
        self.assertIsNotNone(p("radar_pane_basemaps", "mapbox")[1])
        self.assertEqual(p("radar_pane_smooth", "on,off,on,off,on"), ("on,off,on,off", None))
        self.assertEqual(p("alarm_point", "32.78,-96.8"), ("32.7800, -96.8000", None))
        self.assertIsNotNone(p("alarm_point", "north")[1])
        self.assertIsNotNone(p("alarm_sound_file", "/no/such/file.wav")[1])
        self.assertEqual(p("alarm_types", "TO,SV"), ("TO,SV", None))
        self.assertEqual(p("gps_baud", "9600"), (9600, None))
        self.assertEqual(ST.with_unit("radar_loop_speed", 2.5), "2.5 min/s")
        self.assertEqual(ST.with_unit("radar_rotate", 30), "30°")


# ---------------------------------------------------------------------------- keys
class TestKeys(unittest.TestCase):
    def test_skydrop_layout(self):
        km = FakeRadarApp().radar_keymap()
        for k, action in (("p", "product:next"), ("(", "rotate:left"), (KEY_UP, "pan:up"), ("A", "archive"),
                          ("O", "open"), ("W", "card:alerts"), ("@", "marker:add"), ("G", "gps:follow")):
            self.assertEqual(km.get(k), action, k)
        self.assertNotIn("1", km)                    # digits switch screens in skydrop's layout

    def test_wasd_layout(self):
        km = FakeRadarApp(radar_keys="wasd").radar_keymap()
        for k, action in (("w", "pan:up"), ("a", "pan:left"), ("s", "pan:down"), ("d", "pan:right"),
                          ("q", "rotate:left"), ("e", "rotate:right"), ("]", "tilt:up"), ("[", "tilt:down"),
                          ("`", "product:ref"), ("1", "product:vel"), ("0", "product:p1h"),
                          (KEY_F[1], "product:l2ref"), (KEY_F[7], "product:l2cfp"), (KEY_LEFT, "time:back"),
                          ("m", "marker:add"), ("z", "basemap:next")):
            self.assertEqual(km.get(k), action, k)

    def test_your_own_keys(self):
        app = FakeRadarApp(radar_keymap={"zoom:in": "z", "guide": "F9", "bogus": "x"})
        km = app.radar_keymap()
        self.assertEqual(km["z"], "zoom:in")
        self.assertNotIn("+", km)                     # the layout's own keys for it go
        self.assertEqual(km[KEY_F[9]], "guide")
        self.assertEqual(km["x"], "inspect")          # an unknown action takes nothing
        self.assertEqual(app.keys_of("zoom:in"), ["z"])

    def test_every_action_named_and_key_names(self):
        self.assertEqual(len(ACTION_NAMES), len(RADAR_ACTIONS))
        self.assertEqual(key_name(KEY_UP), "↑")
        self.assertEqual(key_name(KEY_F[3]), "F3")
        self.assertEqual(key_name(" "), "Space")
        self.assertEqual(key_name("p"), "p")

    def test_help_and_guide_follow_the_layout(self):
        from skydrop.app import App
        app = FakeRadarApp(radar_keys="wasd")
        keys = App.guide_keys(app)
        self.assertIn(("w", "Pan up"), keys)
        self.assertIn(("F1", "Level 2 REF"), keys)
        text = "\n".join("".join(t for t, _s in ln) for ln in guide.guide_lines(100, False, keys))
        self.assertIn("Keys", text)
        self.assertIn("Level 2 REF", text)
        plain = FakeRadarApp()
        plain.ascii = True
        self.assertIn(("up", "Pan up"), App.guide_keys(plain))

    def test_zoom_steps_and_times(self):
        ratios = [b / a for a, b in zip(ZOOMS, ZOOMS[1:])]
        self.assertTrue(all(1.3 <= r <= 1.5 for r in ratios), ratios)
        self.assertEqual(parse_when("2025-05-16 23:00"), utc("2025-05-16 23:00"))
        self.assertEqual(parse_when("2025-05-16T23:00:00Z"), utc("2025-05-16 23:00"))
        self.assertIsNone(parse_when("1985-01-01"))
        self.assertIsNone(parse_when("yesterday"))

    def test_clipboard(self):
        self.assertTrue(clipboard_ok("kitty"))
        self.assertTrue(clipboard_ok("ghostty"))
        saved = {k: os.environ.pop(k, None) for k in ("TERM_PROGRAM", "TERM", "WT_SESSION", "TMUX", "SKYDROP_WINDOW")}
        try:
            self.assertFalse(clipboard_ok("xterm"))
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v


class TestTypesCard(unittest.TestCase):
    def test_alarm_types(self):
        app = FakeRadarApp()
        card = radarcards.TypesCard(app, "settings", "alarm_types")
        rows = card.rows()
        self.assertEqual([r["code"] for r in rows], list(alerts.ALARM_KINDS))
        card.enter(rows[1])                                  # severe thunderstorm on
        self.assertEqual(app.cfg["alarm_types"], "TO,SV")
        card.enter(rows[0])
        card.enter(rows[1])                                  # the last one stays
        self.assertEqual(app.cfg["alarm_types"], "SV")
        self.assertIn("one type at least", card.note)
        card.act("a", None)
        self.assertEqual(app.cfg["alarm_types"], ",".join(alerts.ALARM_KINDS))
        card.act("t", None)
        self.assertEqual(app.cfg["alarm_types"], "TO")
        self.assertIn("alarm_types", app.saved)

    def test_radar_types_can_be_none(self):
        app = FakeRadarApp()
        app.radar = types.SimpleNamespace(invalidate=lambda: None)
        card = radarcards.TypesCard(app, "settings", "radar_warn_types")
        card.act("t", None)
        self.assertEqual(app.cfg["radar_warn_types"], "")
        self.assertEqual(card.chosen(), [])


class TestDebTimes(unittest.TestCase):
    @unittest.skipUnless(shutil.which("dpkg-deb"), "needs dpkg-deb")
    def test_every_file_in_the_deb_has_the_release_time(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import build_release
        out = tempfile.mkdtemp(prefix="sd-deb-")
        old = os.environ.get("SOURCE_DATE_EPOCH")
        os.environ["SOURCE_DATE_EPOCH"] = "4102444800"   # later than now: dpkg-deb leaves times alone
        try:
            deb = build_release.build_deb(out, VERSION)
            times = set()
            for part in ("--fsys-tarfile", "--ctrl-tarfile"):
                data = subprocess.run(["dpkg-deb", part, deb], check=True, capture_output=True).stdout
                with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                    times |= {m.mtime for m in tar.getmembers()}
        finally:
            if old is None:
                os.environ.pop("SOURCE_DATE_EPOCH", None)
            else:
                os.environ["SOURCE_DATE_EPOCH"] = old
            shutil.rmtree(out, ignore_errors=True)
        self.assertEqual(times, {4102444800})


if __name__ == "__main__":
    unittest.main()


def _png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class PieceServer:
    """TIGERweb export as the map pieces ask for it: ink on every 64th pixel column of the
    world at the piece's scale (so stitched pieces show whether they line up)."""

    def __init__(self):
        self.urls = []
        self.lock = threading.Lock()

    def get_image(self, url, headers=None, **kw):
        with self.lock:
            self.urls.append(url)
        q = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
        x0, _y0, x1, _y1 = (float(v) for v in q["bbox"].split(","))
        w, h = (int(v) for v in q["size"].split(","))
        r = (x1 - x0) / w
        px0 = int(round((x0 + RD.WORLD / 2) / r))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        for x in range(w):
            if (px0 + x) % 64 == 0:
                img.paste((0, 0, 0, 255), (x, 0, x + 1, h))
        return _png(img)


class TestMapPieces(unittest.TestCase):
    def manager(self, http):
        return RadarManager(types.SimpleNamespace(http=http))

    def test_views_snap_to_a_scale_step(self):
        for lat, span, w in ((32.8, 120, 1460), (45.1, 37, 300), (25.0, 2700, 900)):
            v = View(lat, -96.8, span, w, 400)
            step = math.log2(v.mpp) * RD.SCALE_STEPS
            self.assertAlmostEqual(step, round(step), places=6)
            exact = span * 1609.344 / w / math.cos(math.radians(lat))
            self.assertLess(abs(v.mpp / exact - 1), 0.011)
        # a small move north keeps the scale, so the pieces drawn for one view fit the next
        self.assertEqual(View(32.80, -96.8, 120, 1460, 920).mpp, View(32.95, -96.8, 120, 1460, 920).mpp)

    def test_pieces_line_up_and_a_move_downloads_only_new_ones(self):
        http = PieceServer()
        m = self.manager(http)
        view = View(32.8, -96.8, 120, 700, 450)
        res = RD.Result(view)
        img = m._basemap(view, {}, res, wait=20)
        self.assertEqual(img.size, (700, 450))
        self.assertEqual(res.base_waiting, [])
        first = len(http.urls)
        q, px0, py0, pw, ph, ij = RD._pieces(view, 1)
        self.assertEqual(first, len(ij) * len(m._map_lines(view, False)))
        ink = m._stitch(view, ("tigerWMS_Current", "82", 64), q, px0, py0, pw, ph, ij)
        cols = [x for x in range(view.w) if ink.getpixel((x, view.h // 2)) > 128]
        self.assertTrue(cols)
        self.assertTrue(all((px0 + x) % 64 == 0 for x in cols))      # every piece in its place
        # the same map moved a little: only the pieces it didn't have are downloaded
        lat, lon = view.from_px(view.w / 2 + 150, view.h / 2)
        moved = View(lat, lon, 120, 700, 450)
        m._basemap(moved, {}, RD.Result(moved), wait=20)
        new = len(http.urls) - first
        _q, _x, _y, _w, _h, ij2 = RD._pieces(moved, 1)
        self.assertEqual(new, len(set(ij2) - set(ij)) * len(m._map_lines(view, False)))
        self.assertLess(new, first)

    def test_pieces_at_another_scale_stand_in(self):
        http = PieceServer()
        m = self.manager(http)
        view = View(32.8, -96.8, 120, 600, 400)
        m._basemap(view, {}, RD.Result(view), wait=20)
        closer = View(32.8, -96.8, 85, 600, 400)               # one zoom step in: no pieces at its scale
        q, px0, py0, pw, ph, ij = RD._pieces(closer, 1)
        key0 = ("tigerWMS_Current", "80", 72)
        self.assertFalse(any(key0 + (q, i, j) in m.pieces for i, j in ij))
        ink = m._stitch(closer, key0, q, px0, py0, pw, ph, ij)
        self.assertIsNotNone(ink.getbbox())                       # drawn from the other scale's pieces
        bare = m._stitch(closer, key0, q, px0, py0, pw, ph, ij, standin=False)
        self.assertIsNone(bare.getbbox())

    def test_a_slow_piece_is_drawn_without_and_the_map_again_when_it_comes(self):
        gate = threading.Event()

        class Slow(PieceServer):
            def get_image(self, url, headers=None, **kw):
                if "Hydro" in url:
                    gate.wait(10)
                return PieceServer.get_image(self, url, headers, **kw)

        m = self.manager(Slow())
        view = View(32.8, -96.8, 120, 600, 400)
        res = RD.Result(view)
        t = time.time()
        m._basemap(view, {}, res, wait=0.3)
        self.assertLess(time.time() - t, 3.0)
        self.assertTrue(res.base_waiting)
        self.assertNotIn(view.base_key(), m.base_cache)          # an unfinished map isn't kept
        key = view.key()
        res.built_at = time.time()
        m.results[key] = res
        th = threading.Thread(target=m._redraw_when_pieces, args=(key, res, res.base_waiting))
        th.start()
        gate.set()
        th.join(15)
        self.assertEqual(res.built_at, 0.0)                       # drawn again with the water

    def test_a_moved_picture_is_filled_out_with_the_map_at_hand(self):
        for mode in ("pixels", "sextants"):
            m = self.manager(PieceServer())
            view = View(32.8, -96.8, 120, 300, 200, mode=mode)
            lat, lon = view.from_px(view.w / 2 + 100, view.h / 2)
            moved = View(lat, lon, 120, 300, 200, mode=mode)
            for v in (view, moved):
                m._basemap(v, {}, RD.Result(v), wait=20)         # the pieces are here
            gate = threading.Event()                              # the map from them waits for the first look

            def held(v, draw=m._standin_map):
                gate.wait(10)
                return draw(v)

            m._standin_map = held
            old = RD.Result(view)
            old.frames = [(time.time(), Image.new("RGB", (view.w, view.h), (200, 0, 0)))]
            old.sig = "old"
            m.results[view.key()] = old
            first = m.preview(moved)                              # at once: the old picture, moved
            edge = [first.frames[0][1].getpixel((x, 100)) for x in range(230, 290)]
            self.assertEqual(len(set(edge)), 1, mode)             # the part it didn't have is plain
            gate.set()
            until = time.time() + 10
            while (m._standin is None or m._standin[0] != moved.key()) and time.time() < until:
                time.sleep(0.02)
            filled = m.preview(moved)                             # then filled out from the pieces
            self.assertNotEqual(filled.sig, first.sig, mode)      # so the screen draws it again
            edge = [filled.frames[0][1].getpixel((x, 100)) for x in range(230, 290)]
            self.assertGreater(len(set(edge)), 1, mode)           # the map's lines
            self.assertEqual(filled.frames[0][1].getpixel((100, 100)), (200, 0, 0), mode)


class GridServer:
    """MRMS (opengeo WMS, EPSG:4326) as the mosaic boxes ask for it: one 40 dBZ cell per box,
    the rest clear."""

    def __init__(self, color):
        self.color = color
        self.urls = []

    def get_image(self, url, headers=None, **kw):
        self.urls.append(url)
        q = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
        img = Image.new("RGBA", (int(q["width"]), int(q["height"])), (255, 255, 255, 0))
        img.putpixel((img.size[0] // 2, img.size[1] // 2), self.color + (255,))
        return _png(img)


class TestMosaicGrid(unittest.TestCase):
    def test_mrms_colours_read_back_to_their_dbz(self):
        steps = [-27.0 + 0.5 * k for k in range(199)]           # -27 to 72 dBZ (the ramp is flat above)
        img = Image.new("RGBA", (len(steps), 2), (255, 255, 255, 0))
        for x, d in enumerate(steps):
            img.putpixel((x, 0), RD._ramp(d) + (255,))
        lv = RD.mrms_levels(img)
        got = [RD.level_dbz(lv.getpixel((x, 0))) for x in range(len(steps))]
        self.assertEqual([abs(g - d) <= 0.5 for g, d in zip(got, steps)], [True] * len(steps))
        self.assertGreater(sum(g == d for g, d in zip(got, steps)), 0.95 * len(steps))
        self.assertEqual({lv.getpixel((x, 1)) for x in range(len(steps))}, {0})     # clear: no echo
        # the colours the layer's pictures carry above 37.5 dBZ
        for rgb, dbz in (((255, 177, 0), 42.5), ((255, 89, 0), 45.0), ((255, 0, 0), 47.5), ((216, 0, 0), 50.0)):
            one = Image.new("RGBA", (1, 1), rgb + (255,))
            self.assertEqual(RD.level_dbz(RD.mrms_levels(one).getpixel((0, 0))), dbz)

    def view_and_grid(self, cells):
        """A north-up view 10 cells across, and a grid holding these {(col, row): dBZ}."""
        view = View(35.0, -100.0, 120, 200, 200)
        lo0, la0, lo1, la1 = view.lonlat_bounds()
        cell = (lo1 - lo0) / 10
        img = Image.new("L", (10, 14), 0)
        for (c, r), d in cells.items():
            img.putpixel((c, r), int(2 + 2 * (d + 32)))
        return view, RD.Grid(img, lo0, la1 + 2 * cell, cell)

    def test_smooth_blends_values_and_keeps_the_edges_where_the_cells_are(self):
        view, g = self.view_and_grid({(4, 6): 20.0, (5, 6): 40.0, (4, 7): 20.0, (5, 7): 40.0})
        lut = RD.palettes.lut(RD._GridLevels, RD.palettes.load("ref"), "value", min_value=5.0)
        img, lv = g.render(view, lut, smooth=True)
        near, nlv = g.render(view, lut, smooth=False)
        self.assertEqual(img.size, (200, 200))
        vals = {RD.level_dbz(v) for v in set(lv.tobytes()) if v}
        self.assertTrue(any(20 < d < 40 for d in vals))           # between the two: values in between
        self.assertGreaterEqual(min(vals), 20.0)                  # the edge doesn't fade below the echo
        self.assertEqual({RD.level_dbz(v) for v in set(nlv.tobytes()) if v}, {20.0, 40.0})
        covered = sum(1 for v in lv.tobytes() if v)
        square = sum(1 for v in nlv.tobytes() if v)
        self.assertLess(abs(covered - square), 0.2 * square)      # about the cells' own outline...
        self.assertLess(covered, square)                          # ...with the corners rounded off
        x0, y0, x1, y1 = nlv.getbbox()
        self.assertEqual(lv.getpixel((x0, y0)), 0)

    def test_the_box_is_snapped_holds_the_view_and_follows_the_zoom(self):
        near = View(35.0, -97.0, 60, 1460, 920)
        k, cell, box, need = RD.grid_box(near, RD.MRMS_GRID)
        self.assertEqual(k, 0)
        self.assertTrue(all(v % 64 == 0 for v in box[:2]))
        self.assertTrue(box[0] <= need[0] and box[1] <= need[1] and box[2] >= need[2] and box[3] >= need[3])
        wide = View(38.0, -96.0, 2700, 1460, 920)
        self.assertGreaterEqual(RD.grid_box(wide, RD.MRMS_GRID)[0], 1)
        self.assertIsNone(RD.grid_box(View(21.3, -157.8, 120, 400, 300), RD.MRMS_GRID))   # Hawaii: off the grid

    def test_a_held_box_serves_moves_inside_it(self):
        http = GridServer((255, 177, 0))
        m = RadarManager(types.SimpleNamespace(http=http))
        view = View(35.0, -97.0, 60, 600, 400)
        res = RD.Result(view)
        url = lambda t, bbox, pw, ph: f"https://x/ows?bbox={bbox}&width={pw}&height={ph}"  # noqa: E731
        frames = m._grid_frames(view, res, "noaa", "conus_bref_qcd", [1000.0, 1600.0], RD.MRMS_GRID, True, url)
        self.assertEqual(len(frames), 2)
        self.assertEqual(len(http.urls), 2)
        self.assertIs(res.table, RD.palettes.load("ref"))         # the dBZ legend
        self.assertEqual(len(res.grids), 2)
        lat, lon = view.from_px(view.w / 2 + 60, view.h / 2)
        moved = View(lat, lon, 60, 600, 400)
        m._grid_frames(moved, RD.Result(moved), "noaa", "conus_bref_qcd", [1000.0, 1600.0], RD.MRMS_GRID, True, url)
        self.assertEqual(len(http.urls), 2)                        # nothing new to fetch

    def test_hover_reads_the_dbz_from_the_grid(self):
        from skydrop.screens2 import inspect_lines
        view, g = self.view_and_grid({(5, 6): 42.5})
        res = RD.Result(view)
        res.frames, res.grids = [(1000.0, Image.new("RGB", (200, 200)))], [g]
        lat, lon = g.north - 6.5 * g.cell, g.west + 5.5 * g.cell
        v = types.SimpleNamespace(cfg={}, fmt=types.SimpleNamespace(imp=True), layout={})
        text = "".join(t for line in inspect_lines(res, (lat, lon), v.fmt, 80, v) for t, _s in line)
        self.assertIn("42.5 dBZ", text)
        text = "".join(t for line in inspect_lines(res, (lat + 2 * g.cell, lon), v.fmt, 80, v) for t, _s in line)
        self.assertIn("no precipitation here", text)

    def test_the_mosaic_legend_is_in_dbz(self):
        from skydrop import ui
        res = types.SimpleNamespace(table=RD.palettes.load("ref"), product=None)
        text = "".join(t for t, _s in ui.radar_legend(60, False, res)[0])
        self.assertIn("dBZ", text)
