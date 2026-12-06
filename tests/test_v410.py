"""4.1.0: the Maps screen (M), NWS's forecast maps from the National Digital Forecast Database
(digital.weather.gov). Each map comes from NWS's map service and is read back to numbers with
the color tables NWS's own viewer uses (ndfd.Field), then drawn in skydrop's colors over the
Radar screen's map lines, with the towns' values, isotherms and a key (maps.MapsManager), and
shown as kitty pictures, sextants, half blocks or plain text (mapscreen.render_maps). The
toolbox (Map, Area, At home, Layers, Under the mouse, Source), the time strip, the keys and
the mouse, Settings > Maps, --maps, --screen M, read-aloud and the connection check.

Everything here is offline: FakeNDFD answers as digital.weather.gov does, with a made-up
forecast whose numbers are known at every spot."""

import calendar
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from PIL import Image  # noqa: E402

from skydrop import VERSION, cli, ndfd, scripts  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import maps as MP  # noqa: E402
from skydrop import mapscreen as MS  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.net import ApiError  # noqa: E402
from skydrop.radar import inv_merc  # noqa: E402
from skydrop.term import KEY_END, KEY_ESC, KEY_HOME, KEY_LEFT, KEY_RIGHT, KEY_SRIGHT, Mouse  # noqa: E402
from skydrop.text import seglen  # noqa: E402
from skydrop.tzfile import load as load_zone  # noqa: E402

from test_v310 import Pictures, rows_of  # noqa: E402

CHICAGO = load_zone("America/Chicago")
HOME = (32.78, -96.80)                       # Dallas
TOWNS = [("Fort Worth", 32.75, -97.33, 900), ("Denton", 33.21, -97.13, 800), ("Tyler", 32.35, -95.30, 700),
         ("Waco", 31.55, -97.15, 600), ("Sherman", 33.64, -96.61, 500), ("Corsicana", 32.10, -96.47, 400)]


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def text(line):
    return "".join(t for t, _s in line)


def utc_day(days=0):
    """00Z of today's UTC date, plus days."""
    return (int(time.time()) // 86400 + days) * 86400


def utc_text(t):
    return time.strftime("%Y-%m-%dT%H:%M", time.gmtime(t))


# ---------------------------------------------------------------------------- digital.weather.gov, offline
def table_rows(lo, hi, step):
    """A color table as get_colortable.php sends it: [value, r, g, b], each color its own."""
    n = int(round((hi - lo) / step)) + 1
    return [[f"{round(lo + i * step, 2):g}", str(i % 256), str((i * 7 + 40) % 256), str(255 - i % 200)]
            for i in range(n)]


TABLES = {"maxt": (-30, 90, 0.5), "mint": (-30, 90, 0.5), "t": (-30, 90, 0.5), "apparentt": (-60, 100, 1),
          "td": (-30, 70, 0.5), "pop12": (0, 100, 1), "qpf": (0.01, 3.0, 0.01), "snowamt": (0.1, 30, 0.1),
          "iceaccum": (0.01, 2, 0.01), "sky": (0, 100, 1), "windspd": (0, 100, 1), "windgust": (0, 100, 1),
          "rh": (0, 100, 0.5)}
CATS = {"wx": {"0 160 0": "Rain likely", "200 200 255": "Snow likely", "255 215 0": "Severe"},
        "wwa": {"255 0 0": "Tornado Warning", "255 165 0": "Winter Storm Watch"},
        "convoutlook": {"0 128 0": "Thunderstorms", "255 255 0": "Slight Risk"}}
PERIODS = {"maxt": "Daytime High for", "mint": "Nighttime Low for", "pop12": "12 hours ending at",
           "qpf": "6 hours ending at", "snowamt": "6 hours ending at", "iceaccum": "6 hours ending at",
           "convoutlook": "24 hours ending at"}


def forecast(nd, lat, lon, vt, base):
    """The made-up forecast: warmer (wetter, windier) to the east, a degree warmer each day."""
    day = int((vt - base) // 86400)
    east = lon + 97.0
    if nd in ("maxt", "mint", "t", "apparentt", "td"):
        return float(round(50 + east * 5 + day))
    if nd in ("pop12", "sky", "rh"):
        return float(max(0, min(100, round(50 + east * 20))))
    if nd in ("windspd", "windgust"):
        return float(max(0, round(10 + east * 3)))
    if nd == "qpf":
        return 0.0 if east < 0 else round(min(2.5, 0.25 + east * 0.25), 2)
    if nd in ("snowamt", "iceaccum"):
        return 0.0
    if nd == "wx":
        return "Rain likely" if east >= 0 else None
    if nd == "wwa":
        return "Winter Storm Watch" if lat > 33.4 else None
    if nd == "convoutlook":
        return "Slight Risk" if east > 1 else "Thunderstorms"
    return None


LAT_ONLY = {"wwa"}                            # the made-up forecasts that change north to south


class FakeNDFD:
    """digital.weather.gov as the Maps screen asks it: the element list, color tables, valid
    times and map pictures of the made-up forecast (no network). fail: a part of an address
    to answer with the map service's error page."""

    def __init__(self, fail=None):
        self.base = utc_day(1)
        self.issued = utc_day(0) + 1800
        self.fail = fail
        self.urls = []
        self.lock = threading.Lock()
        self.tables = {nd: {tuple(int(c) for c in row[1:]): float(row[0]) for row in table_rows(*TABLES[nd])}
                       for nd in TABLES}
        self.colors = {nd: {v: rgb for rgb, v in tab.items()} for nd, tab in self.tables.items()}

    def times(self, nd):
        b = self.base
        if nd == "maxt":
            return [b + k * 86400 for k in range(7)]
        if nd == "mint":
            return [b - 43200 + k * 86400 for k in range(7)]
        if nd == "pop12":
            return [b + k * 43200 for k in range(10)]
        if nd in ("qpf", "snowamt", "iceaccum"):
            return [b + k * 21600 for k in range(12)]
        if nd == "convoutlook":
            return [b + 43200 + k * 86400 for k in range(3)]
        start = (int(time.time()) // 10800 + 1) * 10800
        return [start + k * 10800 for k in range(16)]

    def fetch(self, url, headers=None, ttl=0, disk_ttl=0, parse=None, keep=True, **kw):
        with self.lock:
            self.urls.append((url, dict(headers or {})))
        if self.fail and self.fail in url:
            raw = (b"<?xml version='1.0'?><ServiceExceptionReport><ServiceException>"
                   b"msWMSLoadGetMapParams(): WMS server error. Invalid layer(s) given</ServiceException>"
                   b"</ServiceExceptionReport>")
        else:
            raw = self.answer(url)
        return parse(raw) if parse else raw

    def answer(self, url):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
        if u.path.endswith("get_griddata.php"):
            els = []
            for nd in list(TABLES) + list(CATS):
                e = {"element": nd, "longelname": nd, "regions": "conusalaskahawaiiguampuertori",
                     "vtdesc": PERIODS.get(nd, "Valid at"), "round": 0}
                if nd in ("iceaccum", "convoutlook"):
                    e["regions"] = "conus"
                if nd in CATS:
                    e["colormap"] = CATS[nd]
                els.append(e)
            return json.dumps({"title": "x", "elements": els}).encode()
        if u.path.endswith("get_colortable.php"):
            return json.dumps(table_rows(*TABLES[q["element"]])).encode()
        if u.path.endswith("get_multivt.php"):
            return json.dumps([[utc_text(t), utc_text(self.issued)] for t in self.times(q["elmt"])]).encode()
        if u.path.endswith("/ndfd/wms"):
            return self.picture(q)
        raise ApiError(404, "not found")

    def picture(self, q):
        _ndfd, _region, nd = q["LAYERS"].split(".", 2)
        x0, y0, x1, y1 = (float(v) for v in q["BBOX"].split(","))
        w, h = int(q["WIDTH"]), int(q["HEIGHT"])
        vt = calendar.timegm(time.strptime(q["VTIT"], "%Y-%m-%dT%H:%M"))
        cats = {name: tuple(int(c) for c in rgb.split()) for rgb, name in CATS.get(nd, {}).items()}
        tab = self.colors.get(nd, {})

        def color(v):
            if v is None:
                return (0, 0, 0, 0)
            if isinstance(v, str):
                return cats[v] + (255,)
            if v == 0 and nd in ("qpf", "snowamt", "iceaccum"):
                return (128, 128, 128, 25)            # NWS's faint gray: none
            key = min(tab, key=lambda t: abs(t - v)) if v not in tab else v
            return tab[key] + (255,)

        # the made-up forecast changes only east to west (north to south for the hazards), so
        # it's worked out along one row (column) of pixels and stretched over the rest
        if nd in LAT_ONLY:
            lon = inv_merc((x0 + x1) / 2, y1)[1]
            strip = Image.new("RGBA", (1, h))
            strip.putdata([color(forecast(nd, inv_merc(x0, y1 - (j + 0.5) / h * (y1 - y0))[0], lon, vt, self.base))
                           for j in range(h)])
        else:
            lat = inv_merc(x0, (y0 + y1) / 2)[0]
            strip = Image.new("RGBA", (w, 1))
            strip.putdata([color(forecast(nd, lat, inv_merc(x0 + (i + 0.5) / w * (x1 - x0), y1)[1], vt, self.base))
                           for i in range(w)])
        img = strip.resize((w, h), Image.NEAREST)
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()


class FakeStore:
    def __init__(self, http, cfg, grid=None):
        self.http, self.cfg, self.grid = http, cfg, grid
        self.cfg_lock = threading.Lock()
        self.persisted = 0

    def cfg_copy(self):
        return dict(self.cfg)

    def get(self, key):
        return self.grid if key == "nws_grid" else None

    def persist(self):
        self.persisted += 1


class FakeRadar:
    """Only the place names the Maps screen asks the Radar screen's map for."""

    def _places(self, view, cfg):
        return list(TOWNS)


def config(**over):
    c = json.loads(json.dumps(DEFAULTS))
    c["sources"] = {s.id: {"enabled": False} for s in S.SOURCES}
    c["sources"]["ndfd"] = {"enabled": True}
    c.update(over)
    return c


class Pics(Pictures):
    def __init__(self, pixels=True, sextants=False):
        super().__init__(pixels)
        self.sextants = sextants


def make_view(gmode="kitty", ascii_only=False, theme="weatherstar", grid=None, fail=None, radar=True, **cfg):
    c = config(**cfg)
    http = FakeNDFD(fail)
    store = FakeStore(http, c, grid)
    mg = MP.MapsManager(store, FakeRadar() if radar else None)
    v = types.SimpleNamespace(cfg=c, fmt=Fmt("imperial", CHICAGO), ascii=ascii_only, theme=T.Theme(theme),
                              images=Pics(gmode == "kitty", sextants=gmode == "sextants"), maps=mg,
                              maps_state=MS.new_state(c), cell=(10, 20),
                              gmode="blocks" if gmode in ("sextants", "halves") else gmode, store=store)
    return v


def model():
    return {"loc": {"lat": HOME[0], "lon": HOME[1], "name": "Dallas, TX"}, "tz": CHICAGO}


def idle(mg, limit=60.0):
    t0 = time.time()
    while mg.busy() and time.time() - t0 < limit:
        time.sleep(0.02)


def drawn(v, W=120, H=40, m=None):
    """The Maps screen once its map has been drawn (the downloads run in the background)."""
    m = m or model()
    out = None
    for _ in range(12):
        out = MS.render_maps(m, v, W, H)
        if v.maps_state.get("_res") is not None:
            return out
        idle(v.maps)
    return out


def side_text(out):
    return [text(ln) for ln in out.get("side") or []]


# ---------------------------------------------------------------------------- the release
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 1, 0))

    def test_changelog_notes_readme_and_installers(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.1.0", log)
        entry = log.split("## 4.1.0", 1)[1].split("\n## ", 1)[0]
        for words in ("Maps", "M", "digital.weather.gov", "Settings > Maps", "--maps"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)
        readme = read("README.md")
        for words in ("| M | Maps |", "--maps", "--screen M", "digital.weather.gov"):
            self.assertIn(words, readme)
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))


# ---------------------------------------------------------------------------- the database
class TestGrids(unittest.TestCase):
    def test_which_grid_a_place_is_on(self):
        self.assertEqual(ndfd.region_at(*HOME), "conus")
        self.assertEqual(ndfd.region_at(36.16, -86.78), "conus")            # Nashville
        self.assertEqual(ndfd.region_at(61.22, -149.90), "alaska")
        self.assertEqual(ndfd.region_at(21.31, -157.86), "hawaii")
        self.assertEqual(ndfd.region_at(18.47, -66.11), "puertori")
        self.assertEqual(ndfd.region_at(13.47, 144.75), "guam")
        self.assertIsNone(ndfd.region_at(51.5, -0.1))

    def test_seasons_match_the_color_tables(self):
        def at(month, region="conus"):
            return ndfd.season(region, calendar.timegm((2026, month, 15, 12, 0, 0)))
        self.assertEqual(at(12), ("winter", -1))
        self.assertEqual(at(1), ("winter", -1))
        self.assertEqual(at(7), ("summer", 1))
        self.assertEqual(at(4), ("spring", 0))
        self.assertEqual(at(10), ("fall", 0))
        self.assertEqual(at(7, "hawaii"), ("winter", None))              # no seasons there

    def test_map_address(self):
        src = ndfd.Source(FakeNDFD())
        cfg = config()
        url = src.map_url(cfg, "maxt", "conus", utc_day(2), (-1e7, 3e6, -9e6, 4e6), 400, 300)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.assertTrue(url.startswith("https://digital.weather.gov/ndfd/wms?"))
        self.assertEqual(q["LAYERS"], "ndfd.conus.maxt")
        self.assertEqual(q["CRS"], "EPSG:3857")
        self.assertEqual(q["VTIT"], utc_text(utc_day(2)))
        self.assertEqual((q["WIDTH"], q["HEIGHT"]), ("400", "300"))
        self.assertEqual(q["SEASON"], str(ndfd.season("conus")[1]))
        hawaii = src.map_url(cfg, "maxt", "hawaii", utc_day(2), (0, 0, 1, 1), 10, 10)
        self.assertNotIn("SEASON", hawaii)

    def test_generic_user_agent_unless_one_is_set(self):
        self.assertEqual(ndfd.headers(config()), {})
        self.assertEqual(ndfd.headers(config(nws_user_agent="me (someone@example.com)")),
                         {"User-Agent": "me (someone@example.com)"})
        self.assertNotIn("nws_key", json.dumps(ndfd.headers(config(nws_key="abc"))))

    def test_element_list_tables_and_times(self):
        http = FakeNDFD()
        src = ndfd.Source(http)
        cfg = config()
        meta = src.meta(cfg)
        self.assertEqual(meta["maxt"]["period"], "Daytime High for")
        self.assertIn("conus", meta["iceaccum"]["regions"])
        self.assertNotIn("hawaii", meta["iceaccum"]["regions"])
        self.assertEqual(meta["wx"]["names"][(0, 160, 0)], "Rain likely")
        tab = src.table(cfg, "maxt", "conus")
        self.assertEqual(len(tab), 241)
        self.assertEqual(min(tab.values()), -30.0)
        self.assertEqual(src.table(cfg, "wx", "conus")[(255, 215, 0)], "Severe")      # names, not a table
        times = src.times(cfg, "maxt", "conus")
        self.assertEqual([t for t, _i in times], http.times("maxt"))
        self.assertTrue(all(i == http.issued for _t, i in times))
        color_url = next(u for u, _h in http.urls if "get_colortable" in u)
        self.assertIn("season=" + ndfd.season("conus")[0], color_url)            # the name, not the number

    def test_the_services_own_words_on_a_failure(self):
        src = ndfd.Source(FakeNDFD(fail="/ndfd/wms"))
        with self.assertRaises(ApiError) as cm:
            src.picture(config(), src.map_url(config(), "maxt", "conus", utc_day(1), (0, 0, 1, 1), 8, 8))
        self.assertIn("Invalid layer", str(cm.exception))
        with self.assertRaises(ApiError):
            ndfd._json(b"<html>busy</html>")


class TestReadBack(unittest.TestCase):
    def picture(self, values, nd="maxt"):
        http = FakeNDFD()
        img = Image.new("RGBA", (len(values), 1), (0, 0, 0, 0))
        for i, v in enumerate(values):
            if v is not None:
                img.putpixel((i, 0), http.colors[nd][v] + (255,))
        return img, http.tables[nd]

    def test_every_color_back_to_its_number(self):
        vals = [-30.0, -12.5, 0.0, 32.0, 32.5, 75.0, 89.5, 90.0, None]
        img, tab = self.picture(vals)
        f = ndfd.Field("temp", img, tab)
        self.assertEqual([f.at(i, 0) for i in range(len(vals))], vals)
        self.assertEqual(f.range, (-30.0, 90.0))
        self.assertEqual((f.clamped(90.0), f.clamped(-30.0), f.clamped(75.0)), (1, -1, 0))

    def test_more_than_256_colors(self):
        tab = FakeNDFD().tables["qpf"]                        # 300 colors
        vals = sorted(tab.values())
        self.assertGreater(len(vals), 256)
        img, tab = self.picture(vals, "qpf")
        f = ndfd.Field("qpf", img, tab)
        self.assertEqual([f.at(i, 0) for i in range(len(vals))], vals)
        codes = [f.codes.getpixel((i, 0)) for i in range(f.codes.width)]
        self.assertEqual(codes, [ndfd.to_code("qpf", v) for v in vals])

    def test_amounts_faint_gray_is_none_not_a_gap(self):
        http = FakeNDFD()
        img = Image.new("RGBA", (3, 1), (0, 0, 0, 0))
        img.putpixel((0, 0), (128, 128, 128, 25))
        img.putpixel((1, 0), http.colors["qpf"][0.25] + (255,))
        f = ndfd.Field("qpf", img, http.tables["qpf"])
        self.assertEqual((f.at(0, 0), f.at(1, 0), f.at(2, 0)), (0.0, 0.25, None))
        self.assertEqual(f.range, (0.0, 0.25))

    def test_codes_round_trip(self):
        for kind, vals in (("temp", [-40, 0, 32, 75, 120]), ("pop", [0, 40, 100]), ("qpf", [0.01, 0.5, 1.0, 2.5]),
                           ("snow", [0.1, 3.5, 10.0, 20.0]), ("wind", [0, 15, 60])):
            for x in vals:
                self.assertAlmostEqual(ndfd.from_code(kind, ndfd.to_code(kind, x)), x, places=6, msg=(kind, x))


# ---------------------------------------------------------------------------- words, times, values
class TestWords(unittest.TestCase):
    F = Fmt("imperial", CHICAGO)

    def test_highs_lows_and_periods(self):
        vt = utc_day(3)                                    # a high: the daytime before 00Z
        d = self.F.local(vt - 12 * 3600).date()
        day = f"{d:%a} {d:%b} {d.day}"
        self.assertEqual(MS.when_text(self.F, "high", vt), f"{day}, daytime high")
        self.assertEqual(MS.when_text(self.F, "high", vt, style="title"), f"{d:%A}, {d:%b} {d.day} · daytime")
        self.assertEqual(MS.when_text(self.F, "high", vt, style="row"), day)
        low = utc_day(3) + 12 * 3600
        n = self.F.local(low - 12 * 3600).date()
        self.assertEqual(MS.when_text(self.F, "low", low, style="row"), f"{n:%a} night")
        self.assertTrue(MS.when_text(self.F, "low", low).endswith(", overnight low"))
        meta = {"pop12": {"period": "12 hours ending at"}}
        self.assertEqual(MS.period("chance", low, meta), (low - 43200, low))
        self.assertIsNone(MS.period("temp", low, meta))                     # a moment
        self.assertIn(" to ", MS.when_text(self.F, "chance", low, meta))

    def test_pick_time(self):
        now = 1_000_000.0
        times = [(now - 7200, None), (now - 1000, None), (now + 3600, None)]
        self.assertEqual(MS.pick_time(times, None, now), 1)              # the first that isn't past
        self.assertEqual(MS.pick_time(times, now + 3000, now), 2)        # the nearest to the one wanted
        self.assertIsNone(MS.pick_time([], None, now))
        self.assertEqual(MS.pick_time([(now - 9999, None)], None, now), 0)

    def test_values_as_the_map_writes_them(self):
        self.assertEqual(MP.value_text("temp", 68.0), "68°")
        self.assertEqual(MP.value_text("temp", 90.0, clamp=1), "≥90°")
        self.assertEqual(MP.value_text("temp", -30.0, clamp=-1), "≤-30°")
        self.assertEqual(MP.value_text("temp", 68.0, imperial=False), "20°")
        self.assertEqual(MP.value_text("pop", 40.0), "40%")
        self.assertEqual(MP.value_text("qpf", 0.25), ".25")
        self.assertEqual(MP.value_text("qpf", 0.0), "0")
        self.assertEqual(MP.value_text("snow", 3.5), "3.5")
        self.assertEqual(MP.value_text("wind", 10.0), "12")                       # knots to mph
        self.assertEqual(MP.value_text("wind", 10.0, imperial=False), "19")       # and km/h
        self.assertEqual(MS.value_words("amount", 0.25), ".25 in")
        self.assertEqual(MS.value_words("wind", 10.0), "12 mph")
        self.assertEqual(MS.value_words("high", None), "--")

    def test_value_styles_are_the_themes_own(self):
        th = T.Theme()
        for el, v in (("high", 95.0), ("high", 20.0), ("chance", 70.0), ("humidity", 30.0), ("wind", 25.0),
                      ("amount", 0.5), ("snow", 4.0), ("ice", 0.3), ("weather", "Rain likely"),
                      ("weather", "Snow likely"), ("weather", "Severe"), ("hazards", "Tornado Warning"),
                      ("severe", "Slight Risk")):
            st = MS.value_style(el, v)
            self.assertIn(st, th.styles, (el, v, st))
        self.assertEqual(MS.value_style("hazards", "Tornado Warning"), "alert")
        self.assertEqual(MS.value_style("weather", "Severe"), "p_storm")

    def test_contrast_of_every_style_used_on_every_theme(self):
        values = [x / 4.0 for x in range(-200, 600)] + [x / 100.0 for x in range(0, 400)] + [
            "Severe storms", "Chance rain", "Rain likely", "Chance snow", "Snow", "Freezing rain", "Sleet",
            "Wintry mix", "Fog", "Tornado Warning", "Winter Storm Watch", "Wind Advisory", "Marginal Risk",
            "Slight Risk", "Enhanced Risk", "Moderate Risk", "High Risk"]
        for name in T.THEMES:
            th = T.Theme(name)
            used = {"label", "dim", "warn", "value", "accent", "title", "text"}
            for el in ndfd.ORDER:
                for val in values:
                    used.add(MS.value_style(el, val, th))
            for st in used:
                fg, bg = th.spec(st)[:2]
                for back in (bg, th.pal["card_bg"]) if tuple(bg) == tuple(th.pal["bg"]) else (bg,):
                    self.assertGreaterEqual(T.contrast(fg, back), 3.0, (name, st))
        th = T.Theme("retro8s")                     # heavy rain's dark green: too dark for that card
        self.assertEqual(MS.value_style("amount", 1.5), "p_rain3")
        self.assertEqual(MS.value_style("amount", 1.5, th), "value")
        self.assertEqual(MS.value_style("amount", 1.5, T.Theme("weatherstar")), "p_rain3")

    def test_faint_is_never_words(self):
        for gmode in ("kitty", "sextants", "ascii"):
            out = drawn(make_view(gmode, ascii_only=gmode == "ascii"))
            for ln in out["lines"] + (out.get("side") or []):
                for t, stl in ln:
                    inner = stl[1] if isinstance(stl, tuple) and len(stl) == 2 else stl
                    if inner == "faint":
                        self.assertFalse(any(ch.isalnum() for ch in t), (gmode, t))


# ---------------------------------------------------------------------------- drawing the maps
class TestBuild(unittest.TestCase):
    def spec(self, v, element="high", look="pixels", w=480, h=360, fine=None, **kw):
        times = v.maps.store.http.times(ndfd.ELEMENT[element][1])
        a = dict(home=HOME, home_name="Dallas", theme=v.theme, layers=MS.layers_on(v.cfg),
                 title=("High temperature", "Friday"))
        a.update(kw)
        return MP.MapSpec(element, "conus", times[0], HOME[0], HOME[1], 240, w, h, 1.0, look, fine or (w, h), **a)

    def test_towns_read_their_own_forecast(self):
        v = make_view()
        http = v.maps.store.http
        spec = self.spec(v)
        res = v.maps.build(spec, v.cfg)
        self.assertEqual(res.img.size, (480, 360))
        self.assertTrue(res.labels)
        for px, py, txt, name in res.labels:
            _n, lat, lon, _a = next(t for t in TOWNS if t[0] == name)
            want = forecast("maxt", lat, lon, spec.vt, http.base)
            got = res.value_at(lat, lon)
            self.assertLessEqual(abs(got - want), 1.0, name)
            self.assertEqual(txt, MP.value_text("temp", got))
            x, y = res.view.to_px(lat, lon)
            self.assertLessEqual(abs(px - x) + abs(py - y), 1.0)
        self.assertEqual(res.home_value, forecast("maxt", HOME[0], HOME[1], spec.vt, http.base))
        self.assertIn("Dallas", res.home[2])
        self.assertEqual(res.places[0][0], "Fort Worth")

    def test_every_look_has_the_same_numbers(self):
        v = make_view()
        got = {}
        for look, w, h in (("pixels", 480, 360), ("sextants", 96, 60), ("halves", 48, 40), ("ascii", 48, 20)):
            # the screen fetches the forecast as finely for every look (the window's pixels)
            res = v.maps.build(self.spec(v, look=look, w=w, h=h, fine=(480, 360), cols=48, rows=20), v.cfg)
            got[look] = {name: res.value_at(*next(t[1:3] for t in TOWNS if t[0] == name))
                         for _x, _y, _t, name in res.labels}
            if look != "pixels":
                lines = MP.text_lines(res, 48, 20)
                self.assertEqual(len(lines), 20)
                self.assertTrue(all(seglen(ln) == 48 for ln in lines))
        pix = got["pixels"]
        for look, vals in got.items():
            for name, val in vals.items():
                if name in pix:
                    self.assertEqual(val, pix[name], (look, name))

    def test_home_takes_nws_own_forecast_numbers(self):
        v0 = make_view()
        vt = v0.maps.store.http.times("maxt")[0]
        start = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(vt - 11 * 3600))
        grid = {"properties": {"updateTime": "x", "maxTemperature": {
            "uom": "wmoUnit:degC", "values": [{"validTime": f"{start}/PT13H", "value": 23.333333}]},
            "relativeHumidity": {"uom": "wmoUnit:percent", "values": [{"validTime": f"{start}/PT13H", "value": 64}]}}}
        v = make_view(grid=grid)
        self.assertEqual(v.maps.grid_value("high", vt), (74.0 if False else 23.333333 * 9 / 5 + 32, 0))
        self.assertEqual(v.maps.grid_value("humidity", vt), (64.0, 0))
        self.assertIsNone(v.maps.grid_value("high", vt + 86400))           # no period holds it
        self.assertIsNone(v.maps.grid_value("feels", vt))                   # the map's own
        self.assertIsNone(v.maps.grid_value("chance", vt))
        res = v.maps.build(self.spec(v), v.cfg)
        self.assertEqual(MP.value_text("temp", res.home_value), "74°")
        self.assertEqual(v.maps.point("high", "conus", vt, *HOME, home=True), (23.333333 * 9 / 5 + 32, 0))

    def test_isotherms_numbered_clear_of_the_towns(self):
        v = make_view()
        spec = self.spec(v, w=640, h=480)
        res = v.maps.build(spec, v.cfg)
        codes = Image.new("L", (640, 480))
        for x in range(640):
            for y in range(480):
                codes.putpixel((x, y), ndfd.to_code("temp", 50 + x / 640.0 * 30))
        mask = Image.new("L", (640, 480), 255)
        clear = MP.isotherms(codes, mask, 5, spec.pal)
        crowd = [(0, 400, 640, 480)]                   # the bottom edge taken: the numbers go up the sides
        moved = MP.isotherms(codes, mask, 5, spec.pal, avoid=crowd)
        self.assertNotEqual(clear.getchannel("A").crop((0, 400, 640, 480)).getbbox(), None)
        bottom = moved.crop((0, 440, 640, 480)).getchannel("A").point([0] * 200 + [255] * 56).getbbox()
        self.assertIsNone(bottom)                      # no label box there now (lines may cross it faintly)
        self.assertIsNotNone(res.img)

    def test_categories_and_their_key(self):
        v = make_view()
        res = v.maps.build(self.spec(v, element="weather"), v.cfg)
        self.assertEqual(sorted(res.field.names.values()), ["Rain likely"])
        row = text(MS.legend_row(v, "weather", res, 80))
        self.assertIn("Rain likely", row)
        self.assertFalse(any(txt for _x, _y, txt, _n in res.labels))       # names only, no numbers

    def test_the_hazards_layer(self):
        v = make_view(maps_hazards="on")
        res = v.maps.build(self.spec(v, layers=("hazards", "values")), v.cfg)
        self.assertEqual(res.hazards, ["Winter Storm Watch"])
        f, fview = res.hz
        self.assertEqual(f.at(*fview.to_px(33.64, -96.61)), "Winter Storm Watch")      # Sherman
        self.assertIsNone(f.at(*fview.to_px(*HOME)))

    def test_a_failure_says_what_went_wrong(self):
        v = make_view(fail="/ndfd/wms")
        with self.assertRaises(ApiError) as cm:
            v.maps.build(self.spec(v), v.cfg)
        self.assertIn("Invalid layer", str(cm.exception))
        off = make_view()
        off.cfg["sources"]["ndfd"] = {"enabled": False}
        with self.assertRaises(ApiError) as cm:
            off.maps.build(self.spec(off), off.cfg)
        self.assertIn("turned off in Settings", str(cm.exception))


# ---------------------------------------------------------------------------- the screen
class TestScreen(unittest.TestCase):
    def test_kitty_pictures(self):
        v = make_view()
        out = drawn(v)
        self.assertTrue(out["fixed"])
        x, y, w, h = out["map_rect"]
        self.assertEqual(w + 1 + out["side_w"], 120)
        cols, rows, build = v.images.asked["maps"]
        self.assertEqual((cols, rows), (w, h))
        img = build("pixels", w * 10, h * 20)
        self.assertEqual(img.size, (w * 10, h * 20))
        res = v.maps_state["_res"]
        self.assertEqual(res.spec.look, "pixels")
        self.assertEqual(res.spec.region, "conus")

    def test_the_toolbox_cards_in_order(self):
        v = make_view()
        side = side_text(drawn(v))
        titles = [ln for ln in side if ln.startswith("╭")]
        order = ["Map", "Area", "Highs at home", "Layers", "Under the mouse", "Source"]
        found = [next((k for k, name in enumerate(order) if f"▾ {name}" in t), None) for t in titles]
        self.assertEqual(found, list(range(len(order))))
        flat = "\n".join(side)
        caps = [next(i for i, ln in enumerate(side) if f"│ {caption} " in ln) for caption, _k in ndfd.GROUPS]
        self.assertEqual(caps, sorted(caps))                       # the groups in their order
        for k, (caption, keys) in enumerate(ndfd.GROUPS):          # every chip under its caption
            rows = "\n".join(side[caps[k]:caps[k + 1] if k + 1 < len(caps) else caps[k] + 3])
            for key in keys:
                self.assertIn(ndfd.ELEMENT[key][2], rows, caption)
        wide = side_text(drawn(make_view(), W=200, H=56))           # full size: a group a row
        for caption, keys in ndfd.GROUPS:
            row = next(ln for ln in wide if f"│ {caption} " in ln)
            for key in keys:
                self.assertIn(ndfd.ELEMENT[key][2], row, caption)
        self.assertIn("NWS National Digital Forecast Database", " ".join(ln.strip("│ ") for ln in side))
        for ln in side:                                             # nothing cut off at the card's edge
            self.assertTrue(ln.endswith("│") or ln.endswith("╮") or ln.endswith("╯"), ln)
        self.assertIn("Point at the map (or click it) to read the forecast there.",
                      " ".join(ln.strip("│ ") for ln in side))
        self.assertIn("450 mi across · Dallas", flat)

    def test_highs_at_home_and_the_colder_day(self):
        v = make_view()
        http = v.maps.store.http
        drawn(v)
        idle(v.maps)
        side = side_text(MS.render_maps(model(), v, 120, 40))
        times = http.times("maxt")
        rows = [ln for ln in side if "°" in ln and any(MS.when_text(v.fmt, "high", t, style="row") in ln
                                                    for t in times)]
        self.assertGreaterEqual(len(rows), 6)
        first = forecast("maxt", HOME[0], HOME[1], times[0], http.base)
        self.assertIn(f"{first:.0f}°", rows[0])
        self.assertIn("▸", rows[0])                                      # the map's own time

    def test_colder_flag_shortens_to_fit(self):
        v = make_view()
        st = v.maps_state
        F = v.fmt
        times = [(utc_day(1) + k * 86400, None) for k in range(3)]
        v.maps.point = lambda el, region, vt, lat, lon, home=False: ({times[0][0]: 70.0, times[1][0]: 55.0,
                                                                       times[2][0]: 54.0}[vt], 0)
        ctx = {"element": "high", "region": "conus", "times": times, "sel": 0, "meta": None, "res": None}
        for width, want in ((46, "15° colder"), (30, "−15°")):
            c = MS._Cards(v, width)
            MS.home_rows(v, c, st, ctx, HOME[0], HOME[1], 10)
            rows = [text(ln) for ln in c.out]
            self.assertTrue(any(want in r for r in rows), (width, rows))
            self.assertTrue(all(len(r) <= c.width for r in rows))
        self.assertTrue(F.imp)

    def test_time_strip_and_key(self):
        v = make_view()
        out = drawn(v)
        strip, key = text(out["lines"][-2]), text(out["lines"][-1])
        self.assertTrue(strip.lstrip().startswith("|◀"))
        self.assertIn("●", strip)
        self.assertIn("daytime high", strip)
        self.assertIn("°F", key)
        wide = drawn(make_view(), W=200, H=56)
        self.assertIn("NWS forecast of", text(wide["lines"][-2]))     # when it issued, where there's room
        actions = {a for _r, _x0, _x1, a in out["toolbar_hits"]}
        self.assertTrue({"time:begin", "time:back", "time:play", "time:next", "time:end"} <= actions)
        self.assertTrue(any(a.startswith("t:") for a in actions))

    def test_narrow_strip_drops_the_issue_time_whole(self):
        v = make_view()
        F = v.fmt
        times = [(utc_day(1) + k * 86400, utc_day(0)) for k in range(7)]
        for width in (60, 70, 80):
            line, _hits = MS.time_row(v, v.maps_state, times, 0, "high", None, width, 0)
            s = text(line)
            self.assertLessEqual(len(s), width)
            self.assertTrue("NWS forecast of" not in s or f"NWS forecast of {F.dtime(utc_day(0))}" in s, s)

    def test_sextants_halves_and_ascii(self):
        for gmode, look in (("sextants", "sextants"), ("halves", "halves"), ("ascii", "ascii")):
            v = make_view(gmode, ascii_only=gmode == "ascii")
            out = drawn(v)
            res = v.maps_state["_res"]
            self.assertEqual(res.spec.look, look, gmode)
            x, y, w, h = out["map_rect"]
            lines = out["lines"][y:y + h]
            self.assertEqual(len(lines), h)
            if gmode == "ascii":
                from skydrop.canvas import to_ascii
                self.assertTrue(all(ord(ch) < 128 for ln in lines for ch in text(ln)))   # the map: plain text
                body = "\n".join(text(ln) for ln in out["lines"] + out["side"])
                # the words around it: whatever isn't plain has a plain stand-in when drawn
                self.assertTrue(all(to_ascii(ch) != "?" for ch in body if ord(ch) >= 128), gmode)
                self.assertNotIn("█", body)

    def test_every_theme(self):
        for name in T.THEMES:
            v = make_view(theme=name)
            out = drawn(v, 100, 34)
            self.assertIsNotNone(v.maps_state["_res"], name)
            self.assertIn("Highs at home", "\n".join(side_text(out)), name)

    def test_small_windows(self):
        v = make_view()
        out = drawn(v, 110, 40)
        self.assertIn("side", out)
        tiny = make_view()
        out = drawn(tiny, 80, 24)
        self.assertNotIn("side", out)                                  # the bar above the map instead
        top = text(out["lines"][0])
        self.assertIn("High temperature", top)
        self.assertIn("mi across", top)
        actions = {a for _r, _x0, _x1, a in out["toolbar_hits"]}
        self.assertTrue({"el:prev", "el:next", "zoom:in", "zoom:out", "center:home"} <= actions)

    def test_off_the_grids_and_missing_elements(self):
        v = make_view()
        v.maps_state.update(lat=51.5, lon=-0.1)
        out = MS.render_maps(model(), v, 120, 40)
        self.assertIn("No NWS forecast grid covers this spot", "\n".join(rows_of(out["lines"])))
        h = make_view()
        h.maps_state.update(lat=21.31, lon=-157.86, element="ice")      # Honolulu: no ice grid
        drawn(h)
        out = MS.render_maps(model(), h, 120, 40)
        self.assertIn("doesn't forecast ice accumulation for Hawaii", "\n".join(rows_of(out["lines"])))

    def test_a_failure_shows_on_the_map_not_a_crash(self):
        v = make_view(fail="/ndfd/wms")
        out = None
        for _ in range(6):
            out = MS.render_maps(model(), v, 120, 40)
            idle(v.maps)
        body = "\n".join(rows_of(out["lines"]))
        self.assertIn("Forecast maps:", body)
        self.assertIn("Invalid layer", body)
        self.assertIn("Invalid layer", v.maps.error)

    def test_waiting_for_the_location(self):
        v = make_view()
        out = MS.render_maps({"loc": {}}, v, 120, 40)
        self.assertIn("Waiting for the location lookup", text(out["lines"][0]))

    def test_read_aloud(self):
        v = make_view()
        drawn(v)
        title, lines = scripts.maps_script(model(), v)
        self.assertEqual(title, "Forecast map")
        said = " ".join(lines)
        self.assertIn("High temperature", said)
        self.assertIn("At Dallas", said)
        self.assertIn("degrees", said)
        self.assertIn("Fort Worth", said)
        self.assertNotIn("°", said)
        self.assertEqual(scripts._spoken("temp", "≥90°"), "90 degrees or more")
        self.assertEqual(scripts._spoken("qpf", ".25"), "0.25 inches")
        self.assertEqual(scripts._spoken("pop", "40%"), "40 percent")

    def test_print_maps(self):
        v = make_view()
        out = MS.print_maps(model(), v, 100, v.maps_state)
        body = "\n".join(rows_of(out["lines"]))
        self.assertIn("Highs at Dallas", body)
        self.assertIn("daytime high", body)
        self.assertIn("digital.weather.gov", body)
        self.assertEqual(sum(1 for ln in out["lines"] if "°" in text(ln) and "Dec" in text(ln) or
                             "°" in text(ln) and any(d in text(ln) for d in ("Mon", "Tue", "Wed", "Thu", "Fri",
                                                                          "Sat", "Sun", "Today"))) >= 7, True)


# ---------------------------------------------------------------------------- keys and the mouse
class FakeApp(MS.MapsScreen):
    def __init__(self, **cfg):
        v = make_view(**cfg)
        self.v = v
        self.cfg = v.cfg
        self.store = v.store
        self.maps = v.maps
        self.maps_state = v.maps_state
        self.model = model()
        self.local8s = None
        self.flashes, self.saved = [], []
        self.layout = {"body_top": 2, "side_x": 75}
        self.fscroll, self.idx = [0], 0
        self.settings = types.SimpleNamespace(adopt=lambda *keys: None)
        self.theme, self.fmt, self.images, self.cell, self.gmode, self.ascii = (v.theme, v.fmt, v.images, v.cell,
                                                                                v.gmode, v.ascii)

    def screen_name(self):
        return "maps"

    def flash(self, msg, secs=3.5):
        self.flashes.append(msg)

    def click_blink(self, y, x0, x1, card=None):     # the app's (4.4.0): the clicked button blinks
        self.blinked = (y, x0, x1)

    def save_cfg(self, *keys):
        self.saved += keys

    def draw(self, W=120, H=40):
        out = drawn(self, W, H, self.model)
        self.layout["map_rect"] = out["map_rect"]
        self.layout["toolbar_hits"] = out["toolbar_hits"]
        self.layout["side_x"] = W - out.get("side_w", 0)
        return out


class TestKeys(unittest.TestCase):
    def test_m_steps_through_the_maps_in_the_cards_order(self):
        a = FakeApp()
        a.draw()
        seen = [a.maps_state["element"]]
        for _ in range(len(ndfd.ORDER)):
            self.assertTrue(a.maps_key("m"))
            seen.append(a.maps_state["element"])
        self.assertEqual(seen[:-1], ndfd.ORDER)
        self.assertEqual(seen[-1], ndfd.ORDER[0])                        # round again
        a.maps_key("M")
        self.assertEqual(a.maps_state["element"], ndfd.ORDER[-1])

    def test_arrows_step_the_times(self):
        a = FakeApp()
        a.draw()
        times = a.maps_state["_times"]
        a.maps_key(KEY_RIGHT)
        self.assertEqual(a.maps_state["vt"], times[1][0])
        a.maps_key(KEY_END)
        self.assertEqual(a.maps_state["vt"], times[-1][0])
        a.maps_key(KEY_HOME)
        self.assertEqual(a.maps_state["vt"], times[0][0])
        a.maps_key(KEY_SRIGHT)                                           # a day on
        self.assertEqual(a.maps_state["vt"], times[1][0])
        a.maps_key(KEY_LEFT)
        self.assertEqual(a.maps_state["vt"], times[0][0])
        a.maps_action("t:3")
        self.assertEqual(a.maps_state["vt"], times[3][0])

    def test_play_and_stop(self):
        a = FakeApp()
        a.draw()
        a.maps_key(" ")
        self.assertTrue(a.maps_state["playing"])
        self.assertIsNotNone(a.maps_next_at())
        a.maps_key(KEY_ESC)
        self.assertFalse(a.maps_state["playing"])
        self.assertIsNone(a.maps_next_at())

    def test_play_waits_for_the_next_map(self):
        a = FakeApp()
        a.draw()
        a.maps_key(" ")
        a.maps_state["tick"] = time.time() - 10
        sel = a.maps_state["_sel"]
        for _ in range(200):
            if a.maps_animate(time.time()):
                break
            idle(a.maps)
            time.sleep(0.03)          # the next try comes a quarter of a second on, however quick the map
        self.assertEqual(a.maps_state["_sel"], sel + 1)

    def test_zoom_center_and_the_whole_grid(self):
        a = FakeApp()
        a.draw()
        a.maps_key("+")
        self.assertEqual(a.maps_state["span"], 240)
        a.maps_key("-")
        a.maps_key("-")
        self.assertEqual(a.maps_state["span"], 900)
        a.maps_action("view:all")
        self.assertEqual(a.maps_state["span"], 3100)
        self.assertEqual((a.maps_state["lat"], a.maps_state["lon"]), ndfd.REGION["conus"][3])
        a.maps_key("c")
        self.assertIsNone(a.maps_state["lat"])
        a.maps_action("view:local")
        self.assertEqual(a.maps_state["span"], MP.LOCAL)

    def test_layer_keys_toggle_and_save(self):
        a = FakeApp()
        for key, layer in MS.LAYER_KEYS.items():
            before = a.cfg["maps_" + layer]
            a.maps_key(key)
            self.assertNotEqual(a.cfg["maps_" + layer], before)
            self.assertIn("maps_" + layer, a.saved)
        self.assertTrue(a.flashes)

    def test_fold_a_card(self):
        a = FakeApp()
        a.maps_action("fold:home")
        a.maps_action("fold:map")
        self.assertEqual(a.cfg["maps_rolled"], "map,home")
        out = a.draw()
        flat = "\n".join(side_text(out))
        self.assertIn("▸ Map", flat)
        self.assertNotIn("Precip", flat)
        a.maps_action("fold:map")
        self.assertEqual(a.cfg["maps_rolled"], "home")

    def test_mouse_hover_wheel_drag_and_click(self):
        a = FakeApp()
        out = a.draw()
        x, y, w, h = out["map_rect"]
        top = a.layout["body_top"]
        a.maps_mouse(Mouse("move", 0, x + w // 4, top + y + h // 4))
        hover = a.maps_state["hover"]
        self.assertIsNotNone(hover)
        view = a.maps_state["_view"]
        self.assertLess(hover[0], view.lat + 5)
        side = "\n".join(side_text(a.draw()))
        self.assertIn(MS.latlon_text(*hover, 2), side)                    # Under the mouse
        a.maps_mouse(Mouse("wheel_up", 0, x + w // 2, top + y + h // 2))
        self.assertEqual(a.maps_state["span"], 240)
        a.draw()
        a.maps_mouse(Mouse("press", 0, x + 10, top + y + 10))
        a.maps_mouse(Mouse("drag", 0, x + 20, top + y + 15))
        a.maps_mouse(Mouse("release", 0, x + 20, top + y + 15))
        lat, lon = a.maps_state["lat"], a.maps_state["lon"]
        self.assertLess(lon, HOME[1])                                       # dragged right: the map moved west
        self.assertGreater(lat, HOME[0])
        a.maps_mouse(Mouse("press", 2, x + 5, top + y + 5))                 # right click: centered there
        self.assertNotEqual((a.maps_state["lat"], a.maps_state["lon"]), (lat, lon))
        self.assertTrue(any("centered" in f for f in a.flashes))

    def test_a_click_reads_the_forecast_there(self):
        a = FakeApp()
        out = a.draw()
        x, y, w, h = out["map_rect"]
        top = a.layout["body_top"]
        a.maps_mouse(Mouse("press", 0, x + w // 2, top + y + h // 2))
        a.maps_mouse(Mouse("release", 0, x + w // 2, top + y + h // 2))
        self.assertIsNotNone(a.maps_state["hover"])
        self.assertIsNone(a.maps_state["drag"])

    def test_a_sidebar_click(self):
        a = FakeApp()
        a.draw()
        row, x0, _x1, action = next(h for h in a.maps_state["_side_hits"] if h[3] == "el:low")
        a.maps_side_click(Mouse("press", 0, a.layout["side_x"] + x0, a.layout["body_top"] + row))
        self.assertEqual(a.maps_state["element"], "low")

    def test_persisted(self):
        a = FakeApp()
        a.maps_state.update(element="chance", span=900)
        a.persist_maps()
        self.assertEqual((a.cfg["maps_element"], a.cfg["maps_span"]), ("chance", 900))
        self.assertEqual(a.store.persisted, 1)
        a.persist_maps()
        self.assertEqual(a.store.persisted, 1)                              # nothing changed


# ---------------------------------------------------------------------------- the app, Settings, the command line
class TestApp(unittest.TestCase):
    def test_the_tab_between_10_day_and_radar(self):
        names = [s[0] for s in AP.SCREENS]
        self.assertEqual(names.index("maps"), names.index("daily") + 1)
        self.assertEqual(names.index("radar"), names.index("maps") + 1)
        self.assertEqual(AP.TAB_KEYS["maps"], "M")
        self.assertEqual(AP.KEY_SCREEN["M"], names.index("maps"))
        self.assertEqual(AP.KEY_SCREEN["4"], names.index("radar"))          # the numbers keep their screens
        self.assertEqual(AP.KEY_SCREEN["0"], names.index("settings"))
        self.assertEqual(sorted(AP.TAB_KEYS.values()), sorted("1234567890") + ["F", "M"])   # F: 4.2.0's Scenarios

    def test_help(self):
        flat = " ".join(" ".join(x) if isinstance(x, (list, tuple)) else str(x) for x in AP.HELP)
        self.assertIn("M the forecast maps", flat)
        self.assertIn("Maps", flat)

    def test_settings_maps_section(self):
        keys = [f[1] for f in ST.FIELDS if f[0] == "fld"]
        for k in ("maps_element", "maps_span", "maps_values", "maps_isotherms", "maps_counties", "maps_roads",
                  "maps_barbs", "maps_hazards", "maps_hover", "maps_rolled"):
            self.assertIn(k, keys)
            self.assertIn(k, DEFAULTS)
        self.assertIn("Maps", ST.SECTION_HELP)
        item = next(f for f in ST.FIELDS if f[0] == "fld" and f[1] == "maps_rolled")
        self.assertEqual(ST.parse_field(item, "home, map"), ("map,home", None))
        val, err = ST.parse_field(item, "home, radar")
        self.assertIsNone(val)
        self.assertIn("radar isn't one of the cards", err)
        span = next(f for f in ST.FIELDS if f[0] == "fld" and f[1] == "maps_span")
        self.assertEqual(ST.parse_field(span, "900"), (900, None))
        el = next(f for f in ST.FIELDS if f[0] == "fld" and f[1] == "maps_element")
        self.assertEqual(set(el[3].split(":", 1)[1].split(",")), set(ndfd.ELEMENT))
        self.assertEqual(ST.with_unit("maps_span", 450), "450 mi across")

    def test_settings_go_back_to_the_screen(self):
        st = MS.new_state(config(maps_element="snow", maps_span=99999))
        self.assertEqual(st["element"], "snow")
        self.assertEqual(st["span"], MP.SPANS[-1])
        st = MS.new_state(config(maps_element="nonsense"))
        self.assertEqual(st["element"], "high")

    def test_source_listed_and_free(self):
        src = next(s for s in S.SOURCES if s.id == "ndfd")
        self.assertEqual(src.url, "https://digital.weather.gov")
        self.assertIn("none", src.key_note if hasattr(src, "key_note") else src[4])
        self.assertTrue(S.enabled(config(), "ndfd"))

    def test_screen_argument(self):
        self.assertEqual(cli.screen_arg("M"), "M")
        self.assertEqual(cli.screen_arg("maps"), "M")
        self.assertEqual(cli.screen_arg("4"), "4")
        with self.assertRaises(Exception):
            cli.screen_arg("11")
        names = [s[0] for s in AP.SCREENS]
        self.assertEqual(cli.start_screen(types.SimpleNamespace(screen="M")), names.index("maps"))
        self.assertEqual(cli.start_screen(types.SimpleNamespace(screen="4")), names.index("radar"))
        self.assertEqual(cli.start_screen(types.SimpleNamespace(screen="0")), names.index("settings"))
        self.assertIn(("--maps", "maps", "print the NWS forecast map (text) and the forecast at home"), cli.ONE_SHOT)

    def test_connection_check_names_the_maps(self):
        src = read("skydrop", "store.py")
        self.assertIn('probe("NWS forecast maps", "ndfd", ndfd_maps)', src)

    def test_layers_and_motion(self):
        src = read("skydrop", "app.py")
        call = src.split("self.term.set_motion(", 1)[1].split("\n            wait", 1)[0]
        self.assertIn('(on_maps and on(self.cfg, "maps_hover"))', call)


if __name__ == "__main__":
    unittest.main()
