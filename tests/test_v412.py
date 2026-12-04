"""4.1.2: the Maps screen keeps up when the map is dragged and zoomed, as the Radar screen does.

- The forecast is fetched wider than the map (field_box), at one of a few fixed scales, so a
  drag or a zoom in cuts the map's part out of a picture already here (cut, Field.crop)
  instead of downloading another; the zoom steps either way are fetched ahead (look_ahead).
- The map waits only a moment for its lines (LINES_WAIT_S) and the towns, and is drawn again
  when the rest has come; --maps still waits for all of it.
- What a map needs (the forecast, home's number, the towns, hazards, wind barbs) is fetched at
  once, and a map the screen has moved past is dropped (radar._Superseded).
- The lines of the far zooms are fetched to the disk ahead of time (_warm_far), unless the
  preload is off (Settings > Radar > Map > Preload).
- Isotherms: the regions cleaned up with box blurs (open_close: the same as the Min and Max
  filters on a mask), then counted and smoothed all at once, so thirty lines take about as
  long as three; they end at the coast instead of running along it.

- Settings: a setting's help at the foot is wrapped to its card (at 110 columns a letter was
  cut off at the card's edge).

Offline: test_v410's made-up forecast, and TIGERweb's map pieces made up here."""

import io
import os
import random
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from PIL import Image, ImageChops, ImageDraw, ImageFilter  # noqa: E402

from skydrop import VERSION, ndfd  # noqa: E402
from skydrop import maps as MP  # noqa: E402
from skydrop import mapscreen as MS  # noqa: E402
from skydrop import radar as RM  # noqa: E402
from skydrop import theme as T  # noqa: E402

from test_v410 import HOME, TOWNS, FakeNDFD, FakeStore, config, forecast, idle, read  # noqa: E402

NASHVILLE = (36.16, -86.78)
PAL = T.full_palette("weatherstar")


def _piece_png():
    img = Image.new("RGBA", (RM.PIECE, RM.PIECE), (0, 0, 0, 0))
    for x in range(0, RM.PIECE, 64):
        img.paste((0, 0, 0, 255), (x, 0, x + 1, RM.PIECE))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class Web(FakeNDFD):
    """digital.weather.gov (test_v410's made-up forecast) and TIGERweb's map pieces (a line
    every 64 pixels). delay / gates: what a kind of request waits for (kinds: a forecast
    layer such as maxt, wwa or windspd.windbarbs; point, home's small map; piece). disk: the
    addresses on the disk. Every request's (kind, start, end) is kept in spans."""

    PIECE_PNG = _piece_png()

    def __init__(self, fail=None):
        super().__init__(fail)
        self.delay = {}
        self.gates = {}
        self.disk = set()
        self.pieces = []
        self.warm = []
        self.spans = []

    @staticmethod
    def kind(url):
        if "tigerweb" in url:
            return "piece"
        u = urllib.parse.urlparse(url)
        if not u.path.endswith("/ndfd/wms"):
            return "page"
        q = dict(urllib.parse.parse_qsl(u.query))
        return "point" if q.get("WIDTH") == "17" else q["LAYERS"].split(".", 2)[2]

    def fetch(self, url, headers=None, ttl=0, disk_ttl=0, parse=None, keep=True, **kw):
        kind = self.kind(url)
        t0 = time.time()
        gate = self.gates.get(kind)
        if gate is not None:
            gate.wait(30)
        if self.delay.get(kind):
            time.sleep(self.delay[kind])
        try:
            if kind == "piece":
                with self.lock:
                    (self.pieces if keep else self.warm).append(url)
                return parse(self.PIECE_PNG) if parse else self.PIECE_PNG
            return super().fetch(url, headers, ttl, disk_ttl, parse, keep, **kw)
        finally:
            with self.lock:
                self.spans.append((kind, t0, time.time()))

    def get_image(self, url, headers=None, **kw):
        return self.fetch(url, headers, **kw)

    def on_disk(self, url, disk_ttl, headers=None):
        return url in self.disk

    def wms(self, kind="maxt"):
        """The forecast pictures of a kind asked for so far (their queries)."""
        with self.lock:
            urls = [u for u, _h in self.urls]
        return [dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query)) for u in urls if self.kind(u) == kind]


def make(lines=False, web=None, **over):
    """A MapsManager over the made-up web, with the Radar screen's own map pieces (lines: the
    TIGERweb source on) and the towns of test_v410."""
    c = config(**over)
    if lines:
        c["sources"]["tigerweb"] = {"enabled": True}
    web = web or Web()
    store = FakeStore(web, c)
    radar = RM.RadarManager(store)
    radar._places = lambda view, cfg, held=False: list(TOWNS)
    return MP.MapsManager(store, radar), web, c


def spec(mg, lat=HOME[0], lon=HOME[1], span=450, element="high", w=600, h=400, look="pixels",
         layers=("values", "isotherms", "counties"), day=0):
    times = mg.store.http.times(ndfd.ELEMENT[element][1])
    return MP.MapSpec(element, "conus", times[day], lat, lon, span, w, h, 1.0, look, (w, h), layers,
                      T.Theme("weatherstar"), home=HOME, home_name="Dallas", title=("High", "Friday"))


def east(lat, lon, miles):
    import math
    return lat, lon + miles / (69.17 * math.cos(math.radians(lat)))


def until(cond, limit=20.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < limit:
        time.sleep(0.02)
    return cond()


def gradient(w, h, t0, t1, vertical=False):
    """Temperature codes from t0 (left, or top) to t1 (°F)."""
    img = Image.new("L", (w, h))
    if vertical:
        col = [ndfd.to_code("temp", t0 + (t1 - t0) * y / (h - 1)) for y in range(h)]
        img.putdata([col[y] for y in range(h) for _x in range(w)])
    else:
        row = [ndfd.to_code("temp", t0 + (t1 - t0) * x / (w - 1)) for x in range(w)]
        img.putdata(row * h)
    return img


def runs(values, at=100):
    """The middles of the runs of values above `at`."""
    out, start = [], None
    for i, v in enumerate(list(values) + [0]):
        if v > at and start is None:
            start = i
        elif v <= at and start is not None:
            out.append((start + i - 1) / 2.0)
            start = None
    return out


# ---------------------------------------------------------------------------- the release
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 1, 2))

    def test_changelog_notes_and_installers(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.1.2", log)
        entry = log.split("## 4.1.2", 1)[1].split("\n## ", 1)[0]
        for words in ("Maps", "drag", "zoom", "Radar"):
            self.assertIn(words, entry)
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", read("release", "release-notes.md"))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))

    def test_one_list_of_zooms(self):
        self.assertIs(MS.spans_for, MP.spans_for)
        self.assertEqual(MP.spans_for("conus"), MP.SPANS)


# ---------------------------------------------------------------------------- isotherms
class TestIsotherms(unittest.TestCase):
    def test_box_blurs_clean_up_as_the_min_and_max_filters_do(self):
        rnd = random.Random(412)
        for k in (5, 9):
            for size in ((40, 30), (73, 51), (150, 110)):
                m = Image.new("L", size)
                m.putdata([255 if rnd.random() < 0.5 else 0 for _ in range(size[0] * size[1])])
                m = m.filter(ImageFilter.GaussianBlur(1.5)).point([0] * 128 + [255] * 128)
                want = m.filter(ImageFilter.MinFilter(k)).filter(ImageFilter.MaxFilter(k))
                want = want.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
                self.assertIsNone(ImageChops.difference(MP.open_close(m, k), want).getbbox(), (k, size))

    def test_a_line_at_every_level_where_the_temperature_crosses_it(self):
        w, h = 600, 300
        codes = gradient(w, h, 20, 80)                   # 20 °F at the left edge, 80 °F at the right
        mask = Image.new("L", (w, h), 255)
        a = MP.isotherms(codes, mask, 5, PAL, label=False).getchannel("A")
        got = runs(a.getpixel((x, h // 2)) for x in range(w))
        # each where the temperature, in whole degrees as NWS sends it, reaches the line's
        want = [(t - 0.5 - 20) / 60.0 * (w - 1) for t in range(25, 80, 5)]
        self.assertEqual(len(got), len(want))
        for g, x in zip(got, want):
            self.assertLessEqual(abs(g - x), 4, (got, want))
        for x0, x1 in zip(want, want[1:]):                # nothing drawn between the lines
            self.assertLess(a.getpixel((int((x0 + x1) / 2), h // 2)), 30)

    def test_lines_end_at_the_coast_and_none_runs_along_it(self):
        w, h = 600, 400
        mask = Image.new("L", (w, h), 255)
        ImageDraw.Draw(mask).rectangle((400, 0, w, h), fill=0)          # the sea, no forecast
        codes = ImageChops.multiply(gradient(w, h, 30, 80, vertical=True), mask)
        a = MP.isotherms(codes, mask, 5, PAL, label=False).getchannel("A")
        rows = runs(a.getpixel((200, y)) for y in range(h))
        self.assertEqual(len(rows), 9)
        for y in rows:                                    # each line runs on to the coast
            y = int(round(y))
            self.assertGreater(max(a.getpixel((397, y + d)) for d in range(-3, 4)), 100)
        for x in (399, 397, 394):                         # and none follows it
            away = [a.getpixel((x, y)) for y in range(h) if all(abs(y - r) > 6 for r in rows)]
            self.assertLess(max(away), 40, x)
        self.assertEqual(a.crop((401, 0, w, h)).getextrema(), (0, 0))   # nothing over the sea

    def test_thirty_lines_take_about_as_long_as_three(self):
        w, h = 1200, 900
        mask = Image.new("L", (w, h), 255)

        def best(t0, t1):
            codes = gradient(w, h, t0, t1)
            out = []
            for _ in range(2):
                s = time.perf_counter()
                MP.isotherms(codes, mask, 5, PAL)
                out.append(time.perf_counter() - s)
            return min(out)
        few, many = best(40, 55), best(-30, 120)          # 3 lines, then 30
        self.assertLess(many, 3 * few + 0.15, (few, many))


# ---------------------------------------------------------------------------- the forecast's pictures
class TestBoxes(unittest.TestCase):
    def test_a_box_covers_the_map_and_more_on_a_fixed_grid(self):
        mg, _web, _c = make()
        s = spec(mg)
        view = s.view()
        need, mpp = s.field_need(view), s.field_scale(view)
        self.assertAlmostEqual(MP.math.log2(mpp) * MP.FIELD_STEPS, round(MP.math.log2(mpp) * MP.FIELD_STEPS), 6)
        box, w, h = MP.field_box(need, mpp)
        self.assertTrue(MP.covers(box, need))
        self.assertLessEqual(max(w, h), MP.FIELD_MAX)
        g = MP.BOX_GRID * mpp
        for edge in box:
            self.assertAlmostEqual(edge / g, round(edge / g), 6)
        ex = need[2] - need[0]
        self.assertGreaterEqual(need[0] - box[0], ex * MP.FIELD_PAD * 0.99)
        self.assertGreaterEqual(box[2] - need[2], ex * MP.FIELD_PAD * 0.99)
        # the whole country: as wide as fits
        wide = spec(mg, lat=39.5, lon=-98.35, span=3100, w=1460, h=1122)
        box, w, h = MP.field_box(wide.field_need(), wide.field_scale())
        self.assertLessEqual(max(w, h), MP.FIELD_MAX)
        self.assertTrue(MP.covers(box, wide.field_need()))

    def test_a_map_moved_a_little_reads_the_same_scale(self):
        mg, _web, _c = make()
        a, b = spec(mg), spec(mg, lat=HOME[0] + 0.3, lon=HOME[1] + 0.5)
        self.assertEqual(a.field_scale(), b.field_scale())

    def test_a_part_reads_the_same_numbers(self):
        mg, web, cfg = make()
        for element, kind in (("high", "temp"), ("amount", "qpf"), ("weather", "wx")):
            s = spec(mg, element=element)
            nd = ndfd.ELEMENT[element][1]
            table = mg.src.table(cfg, nd, "conus")
            need, mpp = s.field_need(), s.field_scale()
            box, w, h = MP.field_box(need, mpp)
            whole = ndfd.Field(kind, mg.src.picture(cfg, mg.src.map_url(cfg, nd, "conus", s.vt, box, w, h)), table)
            part, pview = MP.cut(whole, box, need)
            wview = MP.box_view(box[0], box[1], box[2], box[3], w, h)
            self.assertLess(part.size[0], w)
            for _n, lat, lon, _a in TOWNS:
                self.assertEqual(part.at(*pview.to_px(lat, lon)), whole.at(*wview.to_px(lat, lon)), (element, _n))
            if kind == "temp":
                lo, hi = part.range
                self.assertTrue(whole.range[0] <= lo <= hi <= whole.range[1])
                v = part.at(*pview.to_px(*HOME))
                self.assertEqual(v, forecast(nd, HOME[0], HOME[1], s.vt, web.base))

    def test_a_part_names_only_the_kinds_in_it(self):
        mg, _web, cfg = make()
        s = spec(mg, element="weather")
        table = mg.src.table(cfg, "wx", "conus")
        need, mpp = s.field_need(), s.field_scale()
        box, w, h = MP.field_box(need, mpp)
        whole = ndfd.Field("wx", mg.src.picture(cfg, mg.src.map_url(cfg, "wx", "conus", s.vt, box, w, h)), table)
        self.assertEqual(set(whole.names.values()), {"Rain likely"})
        dry = whole.crop((0, 0, 20, h))                  # the far west: no rain in the made-up forecast
        self.assertEqual(dry.names, {})
        self.assertIsNone(dry.range)


# ---------------------------------------------------------------------------- the maps
class TestMoving(unittest.TestCase):
    def test_a_drag_reuses_the_forecast_here(self):
        mg, web, cfg = make()
        a = spec(mg)
        res = mg.build(a, cfg)
        self.assertEqual(len(web.wms()), 1)
        lat, lon = east(HOME[0], HOME[1], 40)
        moved = mg.build(spec(mg, lat=lat + 0.4, lon=lon), cfg)
        self.assertEqual(len(web.wms()), 1)               # no new download
        for r in (res, moved):
            for _n, la, lo, _a in TOWNS:
                if r.view.to_px(la, lo)[0] > 0:
                    self.assertEqual(r.value_at(la, lo), forecast("maxt", la, lo, a.vt, web.base), _n)
        mg.build(spec(mg, lat=NASHVILLE[0], lon=NASHVILLE[1]), cfg)
        self.assertEqual(len(web.wms()), 2)               # far away: a new one

    def test_the_next_zoom_is_fetched_ahead(self):
        mg, web, cfg = make()
        a = spec(mg)
        mg.get(a)
        idle(mg)
        self.assertIsNotNone(mg.results.get(a.key()))
        n = len(web.wms())                                # this zoom's, and the next ones' (unless
        self.assertGreaterEqual(n, 2)                     # this one covers them already)
        for span in (240, 900):
            res = mg.build(spec(mg, span=span), cfg)
            self.assertEqual(len(web.wms()), n, span)
            self.assertEqual(res.value_at(*HOME), forecast("maxt", HOME[0], HOME[1], a.vt, web.base))

    def test_what_a_map_needs_is_fetched_at_once(self):
        web = Web()
        mg, web, cfg = make(web=web)
        for kind in ("maxt", "point", "wwa", "windspd.windbarbs"):
            web.delay[kind] = 0.5
        started = []

        def places(view, cfg, held=False):
            started.append(time.time())
            time.sleep(0.5)
            with web.lock:
                web.spans.append(("places", started[0], time.time()))
            return list(TOWNS)
        mg.radar._places = places
        s = spec(mg, layers=("values", "hazards", "barbs"))
        t0 = time.time()
        res = mg.build(s, cfg)
        took = time.time() - t0
        slow = [sp for sp in web.spans if sp[0] in ("maxt", "point", "wwa", "windspd.windbarbs", "places")]
        self.assertEqual(sorted({sp[0] for sp in slow}), sorted(["maxt", "point", "wwa", "windspd.windbarbs", "places"]))
        self.assertLess(max(sp[1] for sp in slow), min(sp[2] for sp in slow))   # all started before any ended
        self.assertLess(took, 2.0)                        # one after another: 2.5 s and more
        self.assertTrue(res.hazards)
        self.assertEqual(res.home_value, forecast("maxt", HOME[0], HOME[1], s.vt, web.base))

    def test_the_stand_in_is_the_map_last_shown(self):
        mg, web, cfg = make()
        a = spec(mg)
        mg.get(a)
        idle(mg)
        shown = mg.results[a.key()]
        nxt = spec(mg, day=1)
        mg.prefetch(nxt)                                  # the next day, drawn ahead of time
        idle(mg)
        self.assertIn(nxt.key(), mg.results)
        self.assertIs(mg.get(a.zoomed(900), start=False), shown)
        mg.get(nxt)                                       # shown: it stands in from now on
        self.assertIs(mg.get(nxt.zoomed(900), start=False), mg.results[nxt.key()])
        idle(mg)

    def test_a_map_moved_past_is_dropped(self):
        mg, web, cfg = make()
        gate = web.gates["maxt"] = threading.Event()
        a = spec(mg)
        b = spec(mg, lat=NASHVILLE[0], lon=NASHVILLE[1])
        mg.get(a)
        self.assertTrue(until(lambda: ("build", a.key(), False) in mg.running, 5))
        mg.get(b)                                         # the map moved on while a was drawn
        gate.set()
        idle(mg)
        self.assertNotIn(a.key(), mg.results)
        self.assertIn(b.key(), mg.results)
        self.assertIsNone(mg.failure(("build", a.key(), False)))
        self.assertEqual(mg.error, "")
        with self.assertRaises(RM._Superseded):
            mg.build(a, cfg, gone=lambda: True)


class TestLines(unittest.TestCase):
    def test_the_map_does_not_wait_for_its_lines(self):
        mg, web, cfg = make(lines=True)
        gate = web.gates["piece"] = threading.Event()
        a = spec(mg)
        t0 = time.time()
        mg.get(a)
        self.assertTrue(until(lambda: a.key() in mg.results, 10))
        self.assertLess(time.time() - t0, MP.LINES_WAIT_S + 3.0)
        res = mg.results[a.key()]
        self.assertTrue(res.lines_waiting)
        gate.set()                                        # the pieces come: it's drawn again
        self.assertTrue(until(lambda: not mg.ready(a), 10))
        mg.get(a)
        self.assertTrue(until(lambda: mg.ready(a) and not mg.results[a.key()].lines_waiting, 10))
        idle(mg)

    def test_printed_maps_wait_for_all_of_it(self):
        mg, web, cfg = make(lines=True)
        gate = web.gates["piece"] = threading.Event()
        threading.Timer(1.2, gate.set).start()
        t0 = time.time()
        res = mg.build(spec(mg), cfg, patient=True)
        self.assertGreaterEqual(time.time() - t0, 1.0)
        self.assertFalse(res.lines_waiting)
        self.assertEqual(res.places[0][0], "Fort Worth")

    def test_the_lines_around_and_a_zoom_either_way_are_asked_for_next(self):
        mg, web, cfg = make(lines=True)
        calls = []
        want = mg.radar._want_pieces

        def spy(cfg, keys, urgent=True, owner=None):
            calls.append((list(keys), urgent))
            return want(cfg, keys, urgent=urgent, owner=owner)
        mg.radar._want_pieces = spy
        a = spec(mg)
        mg.get(a)
        idle(mg)
        here = mg._line_keys(a.view(), cfg, a)[-1]
        self.assertTrue(any(urgent and set(here) <= set(keys) for keys, urgent in calls))
        later = [k for keys, urgent in calls if not urgent for k in keys]
        scales = {k[3] for k in later}
        for span in (240, 900):
            z = a.zoomed(span)
            self.assertIn(mg._line_keys(z.view(), cfg, z)[-1][0][3], scales, span)
        ring = [k for k in later if k[3] == here[0][3]]
        self.assertTrue(ring)
        self.assertFalse(set(ring) & set(here))

    def test_the_far_zooms_lines_are_fetched_to_the_disk_ahead(self):
        mg, web, cfg = make(lines=True)
        a = spec(mg)
        far = {}
        for span in MP.spans_for("conus"):
            z = a.zoomed(span)
            far[span] = [mg.radar._piece_url(cfg, k) for k in mg._line_keys(z.view(), cfg, z)[-1]]
        web.disk.add(far[3100][0])                        # one on the disk already
        mg.get(a)
        idle(mg)
        self.assertTrue(until(lambda: mg.warm_workers == 0 and not mg.warm_queue, 20))
        warm = set(web.warm)
        self.assertTrue(set(far[1800][1:]) - set(web.pieces) <= warm)
        self.assertTrue(set(far[3100][1:]) <= warm | set(web.pieces))
        self.assertNotIn(far[3100][0], warm)
        for span in (60, 120, 240, 450):
            self.assertFalse(set(far[span]) & warm, span)
        n = len(web.warm)
        lat, lon = east(HOME[0], HOME[1], 5)
        mg.get(spec(mg, lat=lat, lon=lon))
        idle(mg)
        self.assertTrue(until(lambda: mg.warm_workers == 0, 20))
        new = set(web.warm[n:])
        self.assertFalse(new & warm)                      # each looked for once

    def test_no_far_zooms_ahead_with_the_preload_off(self):
        mg, web, cfg = make(lines=True, radar_preload="off")
        a = spec(mg)
        mg.get(a)
        idle(mg)
        time.sleep(0.3)
        self.assertEqual((web.warm, mg.warm_queue, mg.warm_workers), ([], [], 0))
        self.assertTrue(web.pieces)                       # the map's own lines still come


class TestSettingsHelp(unittest.TestCase):
    def test_the_help_fits_its_card(self):
        from test_v317 import offline_cfg
        from test_v318 import run_in_window

        from skydrop.app import SCREENS
        from skydrop.settings import FIELD_BY_KEY
        want = " ".join(FIELD_BY_KEY["radar_preload"][4].split())
        start = [s[0] for s in SCREENS].index("settings")
        for size in ((110, 40), (193, 53)):
            text, _r = run_in_window(offline_cfg(graphics="blocks"), start, keys=("/", "Preload"), settle=0.6,
                                     size=size)
            rows = text.splitlines()
            top = next(i for i, r in enumerate(rows) if r.lstrip().startswith(("╭─ Preload", "+- Preload")))
            card = []
            for r in rows[top + 1:]:
                if r.lstrip().startswith(("╰", "+-")):
                    break
                card.append(r.strip().strip("│|").strip())
            self.assertIn(want, " ".join(" ".join(card).split()), size)


if __name__ == "__main__":
    unittest.main()
