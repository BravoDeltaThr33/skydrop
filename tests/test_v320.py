"""3.20: the Radar toolbox as cards that roll up into their title bars (screens2.toolbox and
radar_sidebar, ui.cardify, text.card, radar_rolled, Settings > Radar > Toolbox), radar builds
that stop once the map has moved on and wake the app when a picture is ready, what's fetched
ahead for the next pan or zoom (map pieces a zoom step in and out, the mosaic around the view,
place names for a wider box, a radar listing that keeps its address), kitty pictures through
temporary files or as compressed pixels (gfx.kitty_transmit, the probe), a site radar's
smoothing in one pass, and the Now screen's humidity line: thinner, cool for dry air to warm
for humid air."""

import base64
import json
import os
import re
import sys
import tempfile
import time
import types
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from PIL import Image  # noqa: E402

from skydrop import VERSION, charts, gfx, nexrad, palettes, screens2, ui, window  # noqa: E402
from skydrop import radar as RD  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.canvas import _KittyLayer  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.radar import RadarManager, View  # noqa: E402
from skydrop.radarapp import RadarScreen  # noqa: E402
from skydrop.term import Mouse  # noqa: E402
from skydrop.text import seglen  # noqa: E402

DATA = os.path.join(ROOT, "tests", "data")
L3_FILE = os.path.join(DATA, "FWS_N0B_2025_05_16_22_02_58")
LOC = {"lat": 32.78, "lon": -96.80}


def config(**over):
    c = json.loads(json.dumps(DEFAULTS))
    c["sources"] = {s.id: {"enabled": False} for s in S.SOURCES}
    c.update(over)
    return c


def text_of(line):
    return "".join(t for t, _s in line)


class FakeApp(RadarScreen):
    """Just enough of the app for the toolbox, the sidebar and their clicks."""

    def __init__(self, source="site", ascii_only=False, **cfg):
        self.cfg = config(**cfg)
        self.radar_state = {"span": 120, "lat": LOC["lat"], "lon": LOC["lon"], "site": "KFWS", "source": source,
                            "panes": 1, "pane": 0, "product": "ref", "tilt": 0, "playing": False, "frame": None,
                            "nframes": 10, "range": False, "sites": False}
        self.model = {"loc": dict(LOC)}
        self.radar = None
        self.ascii = ascii_only
        self.flashes, self.saved = [], []
        self.layout = {"body_top": 2, "side_x": 100}
        self.fscroll, self.idx = [0], 0

    def flash(self, msg, secs=3.5):
        self.flashes.append(msg)

    def save_cfg(self, *keys):
        self.saved += keys


def toolbox(app, sw=44):
    return screens2.toolbox(app, app.model, None, sw, LOC, compact=True)


def heads(lines):
    return [(i, ln) for i, ln in enumerate(lines) if isinstance(ln, ui.Head)]


# ---------------------------------------------------------------------------- version
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (3, 20, 0))

    def test_changelog_readme_and_installers(self):
        def read(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
                return fh.read()
        self.assertIn(f"## {VERSION}", read("CHANGELOG.md"))
        readme = read("README.md")
        for words in ("Settings > Radar > Toolbox", "15 groups", "roll", "**Loop**", "**Map**", "**Tools**",
                      f"skydrop-{VERSION}-linux.tar.gz"):
            self.assertIn(words, readme)
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        with open(os.path.join(ROOT, "install.ps1"), "rb") as fh:
            ps1 = fh.read()
        self.assertIn(f'$Version = "{VERSION}"'.encode(), ps1)
        self.assertNotIn(b"\n", ps1.replace(b"\r\n", b""))       # CRLF only
        ps1.decode("ascii")                                         # plain ASCII
        notes = read("release", "release-notes.md")
        self.assertIn(f"skydrop-{VERSION}-windows.exe", notes)
        self.assertIn("15 groups", notes)


# ---------------------------------------------------------------------------- the toolbox
class TestToolbox(unittest.TestCase):
    def test_cards_in_order(self):
        out, _hits = toolbox(FakeApp())
        self.assertEqual([h.title for _i, h in heads(out)],
                         ["Radar", "Product", "Elevation", "Loop", "Map", "Layers", "Tools"])
        out, _hits = toolbox(FakeApp(source="mosaic"))
        self.assertEqual([h.title for _i, h in heads(out)], ["Radar", "Product", "Loop", "Map", "Layers", "Tools"])
        app = FakeApp()
        app.radar_state["product"] = "et"                           # one tilt: no Elevation card
        self.assertNotIn("Elevation", [h.title for _i, h in heads(toolbox(app)[0])])

    def test_every_title_bar_rolls_its_card(self):
        ids = {title: sid for sid, title in ui.RADAR_SECTIONS}
        out, hits = toolbox(FakeApp())
        for i, h in heads(out):
            self.assertIs(h.roll, False)
            self.assertIn((i, 0, 44, f"fold:{ids[h.title]}"), hits)

    def test_a_rolled_card_is_its_title_bar(self):
        app = FakeApp(radar_rolled="product,layers")
        out, hits = toolbox(app)
        hs = dict((h.title, (i, h)) for i, h in heads(out))
        i, prod = hs["Product"]
        self.assertIs(prod.roll, True)
        self.assertEqual(prod.note, "Reflectivity")                 # the summary in the bar
        self.assertIsInstance(out[i + 1], ui.Head)                  # nothing under it
        self.assertFalse(any(a.startswith("product:") for _r, _x0, _x1, a in hits))
        self.assertEqual(hs["Layers"][1].note, "8 of 10 on")
        self.assertFalse(any(a.startswith("toggle:cells") for _r, _x0, _x1, a in hits))
        cards, where = ui.cardify(out, 46)
        bar = text_of(cards[where[i]])
        self.assertTrue(bar.startswith("╶─ ▸ Product  Reflectivity"), bar)
        self.assertTrue(bar.endswith("╴"))
        self.assertEqual(len(bar), 46)
        self.assertEqual(where[i + 1], where[i] + 1)                # the next card right under it
        self.assertIn("▾ Radar", text_of(cards[0]))
        # in ASCII
        app.ascii = True
        out, _hits = toolbox(app)
        i = next(k for k, h in heads(out) if h.title == "Product")
        cards, where = ui.cardify(out, 46, ascii_only=True)
        self.assertIn("v Radar", text_of(cards[0]))
        self.assertTrue(text_of(cards[where[i]]).startswith("-- > Product  Reflectivity --"))

    def test_rolled_summaries(self):
        app = FakeApp(radar_rolled="radar,tilt,loop,map,tools", radar_opacity=80, radar_crosshair="on")
        app.radar_state.update(playing=True, rot=30.0, panes=2)
        notes = {h.title: h.note for _i, h in heads(toolbox(app)[0])}
        self.assertEqual(notes["Radar"], "KFWS")
        self.assertEqual(notes["Loop"], "Live · looping")
        self.assertEqual(notes["Map"], "Classic · 80% · 30° · 2 panes")
        self.assertEqual(notes["Tools"], "Crosshair")
        self.assertTrue(notes["Elevation"].endswith("0.5°"), notes["Elevation"])
        app.radar_state.update(archive=True, atime=1747432800.0, playing=False)
        notes = {h.title: h.note for _i, h in heads(toolbox(app)[0])}
        self.assertEqual(notes["Loop"], "Archive 2025-05-16 22:00Z")
        notes = {h.title: h.note for _i, h in heads(toolbox(FakeApp(source="mosaic", radar_rolled="radar,product"))[0])}
        self.assertEqual((notes["Radar"], notes["Product"]), ("national mosaic", "Reflectivity"))

    def test_buttons_sit_where_their_hits_are(self):
        for app, sw in ((FakeApp(), 44), (FakeApp(), 32), (FakeApp(source="mosaic"), 44),
                        (FakeApp(ascii_only=True), 32)):
            out, hits = toolbox(app, sw)
            for row, x0, x1, action in hits:
                if action.startswith("fold:"):
                    continue
                label = text_of(out[row])[x0:x1].strip()
                self.assertTrue(label, (sw, action))
            for ln in out:
                self.assertLessEqual(seglen(ln), sw, text_of(ln))
            labels = {a: text_of(out[r])[x0:x1].strip() for r, x0, x1, a in hits}
            self.assertEqual(labels["panes:4"], "4")
            self.assertEqual(labels["card:layers"], "Layers…")
            self.assertEqual(labels["card:data"], "Data…")
            self.assertIn(labels["toggle:smooth"], ("■ Smooth", "[x] Smooth"))

    def test_captions_share_a_column_and_the_steppers_line_up(self):
        out, hits = toolbox(FakeApp())
        at = {a: (r, x0) for r, x0, _x1, a in hits}
        firsts = {at[a][1] for a in ("source:site", "site:prev", "archive:off", "time:begin", "loop:-", "speed:-",
                                     "delay:-", "frames:-", "pbase:prev", "opacity:-", "rotate:left", "panes:1")}
        self.assertEqual(firsts, {2 + screens2.TOOL_CAP})          # every control column the same
        self.assertEqual(len({at[a][1] for a in ("loop:+", "speed:+", "delay:+", "frames:+", "opacity:+")}), 1)
        for cap, a in (("Length", "loop:-"), ("Speed", "speed:-"), ("Pause", "delay:-"), ("Frames", "frames:-"),
                       ("Opacity", "opacity:-"), ("Panes", "panes:1")):
            self.assertTrue(text_of(out[at[a][0]]).startswith("  " + cap), cap)
        # a narrow sidebar puts each caption in its row, padded so the steppers still line up
        out, hits = toolbox(FakeApp(), 32)
        at = {a: (r, x0) for r, x0, _x1, a in hits}
        self.assertEqual(len({at[a][1] for a in ("loop:-", "speed:-", "delay:-", "frames:-")}), 1)
        self.assertTrue(text_of(out[at["loop:-"][0]]).startswith("  Length"))
        self.assertTrue(any(text_of(ln).strip() == "Level 2" for ln in out))   # over its grid
        # the radar's four keys wrap two and two, not three and a lone one
        self.assertEqual(at["site:auto"][0], at["site:home"][0])
        self.assertEqual(at["site:menu"][0], at["card:data"][0])
        self.assertEqual(at["site:menu"][0], at["site:auto"][0] + 1)

    def test_no_button_alone_on_a_row_when_wide(self):
        for app in (FakeApp(), FakeApp(source="mosaic")):
            out, hits = toolbox(app)
            rows = {}
            for r, x0, x1, a in hits:
                if not a.startswith(("fold:", "toggle:")):         # (the layer switches are a grid)
                    rows.setdefault(r, []).append((x0, x1, a))
            for r, buttons in rows.items():
                if len(buttons) == 1:                               # a caption or a fact beside it
                    x0, x1, a = buttons[0]
                    line = text_of(out[r])
                    self.assertTrue((line[:x0] + line[x1:]).strip(), a)

    def test_info_cards_roll_up_too(self):
        app = FakeApp(radar_rolled="alerts,nowcast")
        side = screens2.radar_sidebar(app.model, app, None, 46, None, None, LOC, height=80)
        texts = [text_of(ln) for ln in side]
        self.assertTrue(any(t.startswith("╶─ ▸ Alerts in view  none") for t in texts))
        self.assertTrue(any(t.startswith("╶─ ▸ Nowcast") for t in texts))
        self.assertFalse(any("All alerts…" in t for t in texts))
        app = FakeApp()
        side = screens2.radar_sidebar(app.model, app, None, 46, None, None, LOC, height=80)
        texts = [text_of(ln) for ln in side]
        self.assertTrue(any("▾ Alerts in view" in t for t in texts))
        self.assertTrue(any("All alerts…" in t for t in texts))
        acts = [a for _r, _x0, _x1, a in app.radar_state["_side_hits"]]
        for sid in ("radar", "product", "tilt", "loop", "map", "layers", "tools", "alerts", "nowcast"):
            self.assertIn(f"fold:{sid}", acts)
        self.assertIn("card:alerts", acts)

    def test_a_click_on_a_title_bar_rolls_the_card_and_keeps_it(self):
        app = FakeApp()
        screens2.radar_sidebar(app.model, app, None, 46, None, None, LOC, height=80)
        row, x0, _x1, _a = next(h for h in app.radar_state["_side_hits"] if h[3] == "fold:map")
        lay = app.layout
        app.radar_side_click(Mouse("press", 1, lay["side_x"] + x0 + 3, lay["body_top"] + row))
        self.assertEqual(app.cfg["radar_rolled"], "map")
        self.assertIn("radar_rolled", app.saved)
        side = screens2.radar_sidebar(app.model, app, None, 46, None, None, LOC, height=80)
        self.assertTrue(text_of(side[row]).startswith("╶─ ▸ Map  Classic · 90%"), text_of(side[row]))
        app.radar_side_click(Mouse("press", 1, lay["side_x"] + x0 + 3, lay["body_top"] + row))
        self.assertEqual(app.cfg["radar_rolled"], "")

    def test_fold_keeps_the_cards_in_order_and_only_known_ones(self):
        app = FakeApp()
        for sid in ("tools", "nope", "radar", "mouse"):
            app.radar_action(f"fold:{sid}")
        self.assertEqual(app.cfg["radar_rolled"], "radar,tools,mouse")
        app.radar_state["frame"] = 3
        app.radar_action("fold:radar")
        self.assertEqual(app.cfg["radar_rolled"], "tools,mouse")
        self.assertEqual(app.radar_state["frame"], 3)               # the loop stays where it was
        self.assertEqual(ui.rolled_sections({"radar_rolled": " Tools, MAP "}), {"tools", "map"})

    def test_settings(self):
        row = ST.FIELD_BY_KEY["radar_rolled"]
        self.assertEqual(ST.sub_key(row), "Radar/Toolbox")
        self.assertIn("Toolbox", ST.SUB_HELP)
        self.assertEqual(DEFAULTS["radar_rolled"], "")
        self.assertEqual(ST.parse_field(row, "Tools, radar  loop"), ("radar,loop,tools", None))
        self.assertEqual(ST.parse_field(row, ""), ("", None))
        self.assertIsNotNone(ST.parse_field(row, "radar, sidebar")[1])
        for sid, _title in ui.RADAR_SECTIONS:
            self.assertIn(sid, row[4])                              # the help names every card

    def test_guide_and_card_edges(self):
        from skydrop import guide
        text = " ".join(t for _h, items in guide.RADAR_GUIDE for _k, t in items)
        self.assertIn("Settings > Radar > Toolbox", text)
        from skydrop.text import card
        bar = card("▸ Loop", [], 30, "Live", rolled=True)
        self.assertEqual(len(bar), 1)
        self.assertEqual(text_of(bar[0]), "╶─ ▸ Loop  Live " + "─" * 13 + "╴")
        tight = card("▸ Loop", [], 16, "a very long summary", rolled=True)
        self.assertEqual(text_of(tight[0]), "╶─ ▸ Loop ─────╴")      # no room: the summary waits


# ---------------------------------------------------------------------------- builds that stop
class TestSuperseded(unittest.TestCase):
    def manager(self, http=None):
        return RadarManager(types.SimpleNamespace(http=http, get=lambda *a, **k: None))

    def test_a_newer_view_of_the_same_kind_takes_over(self):
        m = self.manager()
        calls = []
        m._build = lambda view, snap, gen=None: calls.append(view.key())
        a = View(32.8, -96.8, 120, 300, 200)
        lat, lon = a.from_px(200, 100)
        b = View(lat, lon, 120, 300, 200)
        self.assertEqual(a.kind(), b.kind())
        self.assertNotEqual(a.key(), b.key())
        m.get(a, {})
        self.assertFalse(m._gone(a.key(), a.kind()))
        m.get(b, {})
        self.assertTrue(m._gone(a.key(), a.kind()))                 # a's build stops at its next check
        self.assertFalse(m._gone(b.key(), b.kind()))
        time.sleep(0.1)
        self.assertEqual(calls, [a.key(), b.key()])                 # b started without waiting for a
        other = View(32.8, -96.8, 120, 500, 200)                    # another pane's map: its own kind
        self.assertNotEqual(other.kind(), a.kind())

    def test_four_maps_at_once_at_most(self):
        m = self.manager()
        calls = []
        m._build = lambda view, snap, gen=None: calls.append(view.key())
        views = [View(32.8, -96.8, 120, 300 + k, 200) for k in range(5)]
        for v in views:
            m.get(v, {})
        time.sleep(0.1)
        self.assertEqual(len(calls), 4)                             # the fifth waits for one of them
        lat, lon = views[0].from_px(200, 100)
        moved = View(lat, lon, 120, 300, 200)
        m.get(moved, {})                                            # views[0] is superseded: it doesn't count
        time.sleep(0.1)
        self.assertEqual(len(calls), 5)
        m.building.pop(views[1].key())                              # one is done: the fifth starts
        m.get(views[4], {})
        time.sleep(0.1)
        self.assertEqual(calls[-1], views[4].key())

    def test_a_build_cleans_up_and_wakes_the_app(self):
        m = self.manager()
        pings, runs = [], []
        m.notify = lambda: pings.append(1)
        v = View(32.8, -96.8, 120, 300, 200, frames=8)
        m._build_once = lambda view, snap, quick=False, gen=0: runs.append(quick)
        m.building[v.key()] = v.kind()
        m.newest[v.kind()] = v.key()
        m._build(v, {})
        self.assertEqual(runs, [True, False])                       # the newest scan first, then the loop
        self.assertNotIn(v.key(), m.building)
        self.assertTrue(pings)
        # superseded after its first picture: the loop isn't drawn
        runs.clear()
        m.newest[v.kind()] = "something newer"
        m._build(v, {})
        self.assertEqual(runs, [True])
        m.notify = lambda: 1 / 0                                    # a broken wake-up is harmless
        m._poke()

    def test_the_mosaic_stops_between_frames(self):
        from test_v319 import GridServer
        m = self.manager(GridServer((255, 177, 0)))
        view = View(35.0, -97.0, 60, 600, 400)
        res = RD.Result(view)
        res.gone = lambda: True
        url = lambda t, bbox, pw, ph: f"https://x/ows?bbox={bbox}&width={pw}&height={ph}"  # noqa: E731
        with self.assertRaises(RD._Superseded):
            m._grid_frames(view, res, "noaa", "conus_bref_qcd", [1000.0], RD.MRMS_GRID, True, url)


# ---------------------------------------------------------------------------- fetched ahead
class TestAhead(unittest.TestCase):
    def manager(self, http=None):
        return RadarManager(types.SimpleNamespace(http=http, get=lambda *a, **k: None))

    def test_map_pieces_a_zoom_step_in_and_out(self):
        m = self.manager()
        got = []
        m._want_pieces = lambda cfg, keys, urgent=True: got.extend(keys)
        cfg = config()
        cfg["sources"]["tigerweb"] = {"enabled": True}
        view = View(32.8, -96.8, 120, 700, 450)
        q = RD._pieces(view, 1)[0]
        m._prefetch_ring(view, cfg)
        self.assertEqual({k[3] for k in got}, {q - RD.SCALE_STEPS // 2, q, q + RD.SCALE_STEPS // 2})
        zin = view.zoomed(1 / RD.ZOOM_STEP)
        self.assertAlmostEqual(zin.span_mi, 120 / RD.ZOOM_STEP)
        self.assertEqual((zin.lat, zin.lon, zin.w), (view.lat, view.lon, view.w))
        got.clear()
        m._prefetch_ring(View(32.8, -96.8, 120, 200, 150, mini=True), cfg)
        self.assertEqual(len({k[3] for k in got}), 1)                # a mini map: just its ring

    def test_the_mosaic_box_has_room_to_pan_and_the_next_zoom_out_is_fetched(self):
        from test_v319 import GridServer
        view = View(35.0, -97.0, 60, 600, 400)
        k, cell, box, need = RD.grid_box(view, RD.MRMS_GRID)
        self.assertGreaterEqual(box[2] - box[0], (need[2] - need[0]) * 2.1)   # 60% each side, then snapped
        big = View(38.0, -96.0, 1200, 1460, 920)
        _k, _c, bbox_, bneed = RD.grid_box(big, RD.MRMS_GRID)
        self.assertLessEqual(bbox_[2] - bbox_[0], max(2048 + 128, (bneed[2] - bneed[0]) * 1.5 + 128))
        http = GridServer((255, 177, 0))
        m = self.manager(http)
        res = RD.Result(view)
        url = lambda t, bbox, pw, ph: f"https://x/ows?bbox={bbox}&width={pw}&height={ph}"  # noqa: E731
        m._grid_frames(view, res, "noaa", "conus_bref_qcd", [1000.0], RD.MRMS_GRID, True, url)
        self.assertEqual(len(http.urls), 1)
        self.assertEqual(res.grid_ahead[2], 1000.0)
        m._prefetch_grid(view, res)                                  # its box holds the next zoom out too
        out = view.zoomed(RD.ZOOM_STEP)
        m._grid_frames(out, RD.Result(out), "noaa", "conus_bref_qcd", [1000.0], RD.MRMS_GRID, True, url)
        time.sleep(0.2)
        self.assertEqual(len(http.urls), 1)
        wide = View(35.0, -97.0, 480, 600, 400)                      # a wide view: its box has less room
        m._prefetch_grid(wide, res)
        until = time.time() + 10
        while len(http.urls) < 2 and time.time() < until:
            time.sleep(0.02)
        self.assertEqual(len(http.urls), 2)
        time.sleep(0.2)
        out = wide.zoomed(RD.ZOOM_STEP)
        m._grid_frames(out, RD.Result(out), "noaa", "conus_bref_qcd", [1000.0], RD.MRMS_GRID, True, url)
        self.assertEqual(len(http.urls), 2)                          # the zoom out found it here

    def test_place_names_for_a_wider_box(self):
        class Places:
            def __init__(self):
                self.urls = []

            def get_json(self, url, **kw):
                self.urls.append(url)
                return {"features": [{"attributes": {"BASENAME": "Dallas", "CENTLAT": "32.79",
                                                     "CENTLON": "-96.77", "AREALAND": 1e9}}]}
        http = Places()
        m = self.manager(http)
        cfg = config()
        cfg["sources"]["tigerweb"] = {"enabled": True}
        view = View(32.8, -96.8, 120, 700, 450)
        self.assertEqual(m._places(view, cfg, held=True), [])       # nothing here yet: no waiting
        self.assertEqual(http.urls, [])
        self.assertEqual(m._places(view, cfg)[0][0], "Dallas")
        self.assertEqual(len(http.urls), 1)
        self.assertIn("resultRecordCount=1000", http.urls[0])
        geo = re.search(r"geometry=([^&]+)", http.urls[0]).group(1).replace("%2C", ",")
        x0, y0, x1, y1 = (float(v) for v in geo.split(","))
        self.assertTrue(x0 < view.x0 and y0 < view.y0 and x1 > view.x1 and y1 > view.y1)
        lat, lon = view.from_px(view.w / 2 + 120, view.h / 2 + 60)
        m._places(View(lat, lon, 120, 700, 450), cfg)                # a pan inside the box
        m._places(View(32.8, -96.8, 120 / RD.ZOOM_STEP, 700, 450), cfg)   # a zoom step in
        self.assertEqual(len(http.urls), 1)
        far = View(32.8, -96.8, 30, 700, 450)                        # zoomed in a long way: asked again
        m._places(far, cfg)
        self.assertEqual(len(http.urls), 2)
        self.assertTrue(m._places(far, cfg, held=True))

    def test_a_listing_keeps_its_address_for_ten_minutes(self):
        class Listing:
            def __init__(self):
                self.urls = []

            def get_text(self, url, **kw):
                self.urls.append(url)
                return "<ListBucketResult></ListBucketResult>"
        http = Listing()
        now = time.time()
        t0 = now - now % 600 - 1800 + 30
        nexrad.list_keys(http, "https://b", "FWS", "N0B", t0)
        nexrad.list_keys(http, "https://b", "FWS", "N0B", t0 + 400)
        today = [u for u in http.urls if "start-after" in u]
        self.assertEqual(today[0], today[-1])
        stamp = time.strftime("%H_%M_%S", time.gmtime(t0 - 30))
        self.assertIn(stamp, today[0])


# ---------------------------------------------------------------------------- drawing
class TestSmoothInOnePass(unittest.TestCase):
    def test_the_same_picture_as_two_passes(self):
        with open(L3_FILE, "rb") as fh:
            l3 = nexrad.decode(fh.read(), name="N0B")
        view = View(32.57, -97.30, 120, 420, 300, source="site", site="KFWS")
        lut = palettes.lut(l3, palettes.load("ref"), "ref", min_value=5.0, opacity=1.0, show_rf=False)
        got = nexrad.render(l3, view, lut, smooth=True)
        # as 3.19 did it: the levels and the mask of special values each through the mesh
        src, nrows, daz = nexrad._polar_image(l3)
        mesh = nexrad._mesh(view, l3, nrows, daz, 8 if view.w >= 400 else 4)
        size = (view.w, view.h)
        near = src.transform(size, gfx.MESH, mesh, gfx.NEAREST)
        soft = src.transform(size, gfx.MESH, mesh, gfx.BILINEAR)
        edge = src.point([255 if v < 2 else 0 for v in range(256)]).transform(size, gfx.MESH, mesh, gfx.BILINEAR)
        keep = edge.point([0 if v == 0 else 255 for v in range(256)])
        want = nexrad.colorize(Image.composite(near, soft, keep), lut)
        self.assertEqual(got.tobytes(), want.tobytes())
        self.assertIsNotNone(got.getbbox())


# ---------------------------------------------------------------------------- kitty pictures
class TestKittyPictures(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sd-kitty-")

    def payload(self, esc):
        return "".join(re.findall(r"\x1b_G[^;]*;([^\x1b]*)\x1b\\", esc))

    def test_through_a_file(self):
        img = Image.new("RGB", (3, 2), (10, 20, 30))
        esc = gfx.kitty_transmit(7, img, self.dir)
        self.assertTrue(esc.startswith("\x1b_Ga=t,f=24,t=t,s=3,v=2,i=7,q=2;"), esc)
        path = base64.b64decode(self.payload(esc)).decode()
        self.assertEqual(os.path.dirname(path), self.dir)
        self.assertTrue(os.path.basename(path).startswith(gfx.KITTY_FILE_PREFIX))
        self.assertIn("tty-graphics-protocol", path)                 # kitty deletes such a file once read
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), img.tobytes())
        esc = gfx.kitty_transmit(8, img.convert("RGBA"), self.dir)
        self.assertIn("f=32", esc)
        # the files a terminal doesn't read and delete go once they're old, and all of them at the end
        gfx.kitty_sweep(time.time())
        self.assertTrue(os.path.exists(path))
        gfx.kitty_sweep(time.time() + 60)
        self.assertFalse(os.path.exists(path))
        gfx.kitty_transmit(9, img, self.dir)
        gfx.kitty_sweep()
        self.assertEqual(os.listdir(self.dir), [])

    def test_compressed_pixels_and_png(self):
        img = Image.effect_noise((200, 150), 60).convert("RGB")
        esc = gfx.kitty_transmit(5, img, z=True)
        self.assertTrue(esc.startswith("\x1b_Ga=t,f=24,o=z,s=200,v=150,t=d,i=5,q=2,m=1;"), esc[:60])
        self.assertIn("\x1b_Gm=0;", esc)
        self.assertEqual(zlib.decompress(base64.b64decode(self.payload(esc))), img.tobytes())
        esc = gfx.kitty_transmit(6, img)
        self.assertTrue(esc.startswith("\x1b_Ga=t,f=100,t=d,i=6,q=2,m=1;"))
        self.assertEqual(base64.b64decode(self.payload(esc))[:8], b"\x89PNG\r\n\x1a\n")
        # a folder that isn't there: the picture itself goes
        esc = gfx.kitty_transmit(7, img, os.path.join(self.dir, "gone"), z=True)
        self.assertIn("o=z", esc)

    def test_the_layer_uses_what_the_terminal_said(self):
        layer = _KittyLayer(types.SimpleNamespace(kitty_dir=self.dir, kitty_z=True))
        self.assertEqual((layer.folder, layer.z), (self.dir, True))
        layer = _KittyLayer()
        self.assertEqual((layer.folder, layer.z), ("", False))
        self.assertTrue(window.window_caps((10, 22)).kitty_z)       # the window reads compressed pixels

    def test_the_probe(self):
        from test_platform import win_terminal
        for reply, z, folder in (("\x1b_Gi=31;OK\x1b\\\x1b_Gi=32;OK\x1b\\\x1b_Gi=33;OK\x1b\\", True, True),
                                 ("\x1b_Gi=31;OK\x1b\\\x1b_Gi=32;OK\x1b\\\x1b_Gi=33;ENOENT:no\x1b\\", True, False),
                                 ("\x1b_Gi=31;OK\x1b\\", False, False)):
            t, k, out = win_terminal()
            k.type(reply + "\x1b[?62;4c")
            caps = t.probe(timeout=0.3)
            self.assertTrue(caps.kitty)
            self.assertEqual(caps.kitty_z, z)
            self.assertEqual(bool(caps.kitty_dir), folder)
            sent = out.data.decode("latin-1")
            self.assertIn("i=32,s=1,v=1,a=q,t=d,f=24,o=z;", sent)
            name = re.search(r"i=33,s=1,v=1,a=q,t=t,f=24;([^\x1b]+)", sent).group(1)
            path = base64.b64decode(name).decode()
            self.assertIn("tty-graphics-protocol", path)
            self.assertFalse(os.path.exists(path))                   # the probe's file is gone
            if folder:
                self.assertEqual(caps.kitty_dir, os.path.dirname(path))


# ---------------------------------------------------------------------------- humidity
class TestHumidity(unittest.TestCase):
    def test_cool_for_dry_warm_for_humid(self):
        dry, humid = T.humidity_rgb(0), T.humidity_rgb(100)
        self.assertGreater(dry[2], dry[1] + 100)                     # violet
        self.assertGreater(humid[0], humid[1] + 150)                 # red
        self.assertGreater(humid[0], humid[2] + 150)

    def test_a_thinner_line(self):
        img = Image.new("RGB", (240, 100), (0, 0, 0))
        out = charts._line_over(img, [50.0] * 12, (0.0, 100.0), lambda v: (255, 40, 40), 12, 0, 240, 10, 90,
                                20, (0, 0, 0))
        rows = [y for y in range(100) if out.getpixel((120, y))[0] > 128]
        self.assertTrue(1 <= len(rows) <= 3, rows)                   # 3.19 drew it 4 to 5 pixels thick
        self.assertTrue(all(abs(y - 50) <= 2 for y in rows))


if __name__ == "__main__":
    unittest.main()
