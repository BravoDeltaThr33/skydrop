"""4.0: the Radar toolbox as cards that roll up into their title bars (screens2.toolbox and
radar_sidebar, ui.cardify, text.card, radar_rolled, Settings > Radar > Toolbox), radar builds
that stop once the map has moved on and wake the app when a picture is ready, what's fetched
ahead for the next pan or zoom (map pieces a zoom step in and out, the mosaic around the view,
place names for a wider box, a radar listing that keeps its address), kitty pictures through
temporary files or as compressed pixels (gfx.kitty_transmit, the probe), a site radar's
smoothing in one pass, and the Now screen's humidity line: thinner, cool for dry air to warm
for humid air, edge to edge.

Far zooms and long drags: kept connections (net._Pool), the old picture across a change of
radar (View.look, _pick_preview), builds that stop for a view left (scans, drawing, storm
cells, map pieces), the next radar's newest scan fetched ahead (warm, warm_at), product
checks that wait for the map to rest, late storm cells, every place name from one download
(load_place_index) and the startup preload (preload, Settings > Radar > Map > Preload).

Outlined controls (ui.control's boxes, grids with a width per column, the overline in the
renderer and the Windows window), the map's focal point on the radar shown (RadarManager.focus,
_draw_home, the marker) and the humidity hairline."""

import base64
import json
import os
import re
import sys
import tempfile
import threading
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
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 0, 0))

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
                label = text_of(out[row])[x0:x1].strip(" ▏▕")       # boxed since 4.0.0
                self.assertTrue(label, (sw, action))
            for ln in out:
                self.assertLessEqual(seglen(ln), sw, text_of(ln))
            labels = {a: text_of(out[r])[x0:x1].strip(" ▏▕") for r, x0, x1, a in hits}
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
        first = list(http.urls)                  # two days' listings when the half hour spans midnight
        del http.urls[:]
        nexrad.list_keys(http, "https://b", "FWS", "N0B", t0 + 400)
        self.assertEqual(http.urls, first)
        stamp = time.strftime("%H_%M_%S", time.gmtime(t0 - 30))
        self.assertTrue(first and all("start-after=" in u and stamp in u for u in first))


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


class TestQuickerMesh(unittest.TestCase):
    MESH = [((0, 0, 40, 30), (1.5, 2.0, 3.0, 45.5, 60.2, 47.0, 62.0, 0.5)),
            ((40, 0, 80, 30), (62.0, 0.5, 60.2, 47.0, 20.0, 30.0, 10.0, 5.0)),
            ((0, 30, 80, 60), (3.0, 45.0, 3.0, 47.0, 63.0, 47.0, 63.0, 45.0))]

    def test_the_same_picture_as_pillows_own_loop(self):
        self.assertTrue(gfx._fast_mesh_ok())                         # this Pillow takes the quick way
        src = Image.frombytes("L", (64, 48), bytes((i * 7) % 256 for i in range(64 * 48)))
        qs = gfx.quads(self.MESH)
        for rs in (gfx.NEAREST, gfx.BILINEAR):
            want = src.transform((80, 60), gfx.MESH, self.MESH, rs)
            self.assertEqual(gfx.mesh_transform(src, (80, 60), self.MESH, rs, qs).tobytes(), want.tobytes())

    def test_two_bands_blend_apart_either_way(self):
        src = Image.frombytes("L", (64, 48), bytes((i * 7) % 256 for i in range(64 * 48)))
        la = Image.merge("LA", (src, src.point(lambda v: 255 - v)))
        qs = gfx.quads(self.MESH)
        got = gfx.mesh_transform(la, (80, 60), self.MESH, gfx.BILINEAR, qs).split()
        for band, want in zip(got, la.split()):
            self.assertEqual(band.tobytes(), want.transform((80, 60), gfx.MESH, self.MESH, gfx.BILINEAR).tobytes())
        saved = gfx._FAST_MESH[0]
        gfx._FAST_MESH[0] = False                                    # a Pillow where it can't be used
        try:
            again = gfx.mesh_transform(la, (80, 60), self.MESH, gfx.BILINEAR, qs).split()
        finally:
            gfx._FAST_MESH[0] = saved
        self.assertEqual([b.tobytes() for b in again], [b.tobytes() for b in got])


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

    def test_old_pictures_give_their_ids_not_a_delete(self):
        # kitty frees every picture not on screen on a d=I (a loop's other frames went blank):
        # old pictures' ids take new ones instead, and the loop's frames stay with the terminal
        class Reg:
            tint_key = None

            def __init__(self):
                self.current = {}

            def image(self, slot, w, h):
                return Image.new("RGB", (w, h), (len(self.current), 0, 0))
        reg, layer = Reg(), _KittyLayer()
        out, sent = [], []
        for n in range(90):
            reg.current["map"] = types.SimpleNamespace(key=("frame", n % 60))
            before = len(out)
            layer.update([("map", 0, 0, 50, 20)], reg, (8, 16), out)
            sent += [o for o in out[before:] if "a=t" in o]
        esc = "".join(out)
        self.assertNotIn("d=I", esc)
        self.assertLessEqual(len(layer.ids), _KittyLayer.MAX_PICTURES)
        ids = {int(re.search(r"i=(\d+)", o).group(1)) for o in sent}
        self.assertLessEqual(len(ids), _KittyLayer.MAX_PICTURES + 1)       # ids come round again
        # a loop of 8 frames shown over and over: sent once each, then only placed
        out = []
        for n in range(40):
            reg.current["map"] = types.SimpleNamespace(key=("loop", n % 8))
            layer.update([("map", 0, 0, 50, 20)], reg, (8, 16), out)
        self.assertEqual(sum(1 for o in out if "a=t" in o), 8)

    def test_big_pictures_shrink_old_ones_to_a_pixel(self):
        class Reg:
            tint_key = None
            current = {}

            def image(self, slot, w, h):
                return Image.new("RGB", (w, h))
        reg, layer, out = Reg(), _KittyLayer(), []
        for n in range(20):                    # small pictures first (2400 x 96)
            reg.current["a"] = types.SimpleNamespace(key=("small", n))
            layer.update([("a", 0, 0, 300, 6)], reg, (8, 16), out)
        for n in range(12):                    # then 2400 x 1600 ones, 15 MB each: past the bytes
            reg.current["a"] = types.SimpleNamespace(key=("big", n))
            layer.update([("a", 0, 0, 300, 100)], reg, (8, 16), out)
            self.assertLessEqual(sum(layer.sizes.values()), _KittyLayer.MAX_BYTES)
        esc = "".join(out)
        self.assertIn("s=1,v=1", esc)                                        # old ones shrunk to a pixel
        self.assertNotIn("d=I", esc)
        for n in range(30):                    # two panes: each keeps its own picture
            reg.current["a"] = types.SimpleNamespace(key=("a", n))
            reg.current["b"] = types.SimpleNamespace(key=("b", n))
            layer.update([("a", 0, 0, 300, 100), ("b", 0, 0, 300, 100)], reg, (8, 16), out)
            self.assertEqual(len({v[0] for v in layer.placed.values()}), 2)
            self.assertLessEqual(sum(layer.sizes.values()), _KittyLayer.MAX_BYTES)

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

    def test_the_line_reaches_both_edges_of_the_chart(self):
        # as the temperature's area does: level from the first hour out to the left edge and
        # from the last out to the right one (it stopped at the first and last hours' middles)
        img = Image.new("RGB", (240, 100), (0, 0, 0))
        out = charts._line_over(img, [30.0] + [50.0] * 10 + [70.0], (0.0, 100.0), lambda v: (255, 40, 40), 12,
                                0, 240, 10, 90, 20, (0, 0, 0))
        for x in (0, 239):
            self.assertTrue(any(out.getpixel((x, y))[0] > 128 for y in range(100)), x)
        left = [y for y in range(100) if out.getpixel((0, y))[0] > 128]
        right = [y for y in range(100) if out.getpixel((239, y))[0] > 128]
        self.assertTrue(all(abs(y - 66) <= 2 for y in left), left)          # 30%, level
        self.assertTrue(all(abs(y - 34) <= 2 for y in right), right)        # 70%
        # in a chart with a scale on its left, from where the plot starts
        img = Image.new("RGB", (240, 100), (0, 0, 0))
        out = charts._line_over(img, [50.0] * 12, (0.0, 100.0), lambda v: (255, 40, 40), 12, 40, 200, 10, 90,
                                20, (0, 0, 0))
        self.assertFalse(any(out.getpixel((38, y))[0] > 128 for y in range(100)))
        self.assertTrue(any(out.getpixel((40, y))[0] > 128 for y in range(100)))

    def test_text_charts_too(self):
        from skydrop import columns as CO
        cells = CO.line_cells([30] + [None] * 4 + [60], (0, 100), 30, 4, 21)
        self.assertEqual(sorted({c for _r, c in cells}), list(range(30)))
        cells = CO.line_cells([30] * 6, (0, 100), 30, 3, 21, ascii_only=True)
        self.assertEqual(sorted({c for _r, c in cells}), list(range(30)))


# ---------------------------------------------------------------------------- far zooms and long drags
class KeepAliveServer:
    """A local HTTP/1.1 server that keeps connections open (and can close them under the client)."""

    def __init__(self):
        import http.server
        import socketserver
        import threading
        srv = self
        self.hits, self.conns = [], set()

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                srv.hits.append(self.path)
                srv.conns.add(self.client_address)
                if self.path.startswith("/gone"):
                    body = b"no such thing"
                    self.send_response(404)
                elif self.path.startswith("/moved"):
                    self.send_response(302)
                    self.send_header("Location", "/ok?from=moved")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                elif self.path.startswith("/etag") and self.headers.get("If-None-Match") == '"v1"':
                    self.send_response(304)
                    self.send_header("ETag", '"v1"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                else:
                    body = json.dumps({"path": self.path}).encode()
                    self.send_response(200)
                    self.send_header("ETag", '"v1"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        self.httpd = Srv(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class TestKeptConnections(unittest.TestCase):
    def setUp(self):
        from skydrop import net
        self.net = net
        net.POOL.clear()
        self.srv = KeepAliveServer()
        self.old_proxy = {k: os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")}

    def tearDown(self):
        self.srv.close()
        self.net.POOL.clear()
        os.environ.update(self.old_proxy)

    def test_one_connection_for_several_requests(self):
        h = self.net.Http(timeout=5)
        opened, reused = self.net.POOL.opened, self.net.POOL.reused
        for k in range(4):
            self.assertEqual(h.get_json(f"{self.srv.base}/ok?n={k}")["path"], f"/ok?n={k}")
        self.assertEqual(self.net.POOL.opened - opened, 1)
        self.assertEqual(self.net.POOL.reused - reused, 3)
        self.assertEqual(len(self.srv.conns), 1)                     # the server saw one connection

    def test_errors_redirects_and_not_changed(self):
        h = self.net.Http(timeout=5)
        with self.assertRaises(self.net.ApiError) as cm:
            h.fetch(f"{self.srv.base}/gone")
        self.assertEqual(cm.exception.code, 404)
        self.assertIn("no such thing", str(cm.exception))
        self.assertEqual(h.get_json(f"{self.srv.base}/moved")["path"], "/ok?from=moved")   # urllib follows it
        first = h.get_json(f"{self.srv.base}/etag", ttl=0.01, min_age=0)
        time.sleep(0.05)
        again = h.get_json(f"{self.srv.base}/etag", ttl=0.01, min_age=0)               # 304: the copy held
        self.assertEqual(first, again)

    def test_a_connection_the_server_closed_is_replaced(self):
        h = self.net.Http(timeout=5)
        h.get_json(f"{self.srv.base}/ok?n=1")
        with self.net.POOL.lock:                                     # the server hangs up while it waits
            for conns in self.net.POOL.idle.values():
                for conn, _t in conns:
                    conn.sock.shutdown(2)
        self.assertEqual(h.get_json(f"{self.srv.base}/ok?n=2")["path"], "/ok?n=2")

    def test_an_old_idle_connection_is_not_used(self):
        h = self.net.Http(timeout=5)
        h.get_json(f"{self.srv.base}/ok?n=1")
        with self.net.POOL.lock:
            for key, conns in self.net.POOL.idle.items():
                self.net.POOL.idle[key] = [(c, t - 60) for c, t in conns]
        opened = self.net.POOL.opened
        h.get_json(f"{self.srv.base}/ok?n=2")
        self.assertEqual(self.net.POOL.opened - opened, 1)

    def test_a_post_and_a_socks_proxy_go_through_urllib(self):
        self.assertIsNone(self.net.POOL.get("ftp://x/y", {}, 5))
        os.environ["https_proxy"] = "socks5://127.0.0.1:9"
        try:
            self.assertIs(self.net.POOL._proxy("https", "example.com"), False)
        finally:
            os.environ.pop("https_proxy")
        os.environ["https_proxy"] = "http://me:pw@127.0.0.1:3128"
        try:
            host, port, hdrs = self.net.POOL._proxy("https", "example.com")
        finally:
            os.environ.pop("https_proxy")
        self.assertEqual((host, port), ("127.0.0.1", 3128))
        self.assertEqual(dict(hdrs)["Proxy-Authorization"], "Basic " + base64.b64encode(b"me:pw").decode())

    def test_kept_on_disk_only(self):
        h = self.net.Http(timeout=5)
        url = f"{self.srv.base}/ok?disk=1"
        self.assertFalse(h.on_disk(url, 3600))
        h.get_json(url, disk_ttl=3600, keep=False, ttl=0, min_age=0)
        self.assertTrue(h.on_disk(url, 3600))
        self.assertFalse(any(k[0] == url for k in h.cache))          # not in memory
        n = len(self.srv.hits)
        self.assertEqual(h.get_json(url, disk_ttl=3600, keep=False, ttl=0, min_age=0)["path"], "/ok?disk=1")
        self.assertEqual(len(self.srv.hits), n)                     # from disk


class TestFarMoves(unittest.TestCase):
    def manager(self, http=None):
        m = RadarManager(types.SimpleNamespace(http=http, get=lambda *a, **k: None, cfg={}, cfg_copy=lambda: config()))
        m._sites, m._sites_t = [{"id": "KFWS", "name": "Fort Worth", "lat": 32.57, "lon": -97.30, "type": "WSR-88D"},
                                {"id": "KFTG", "name": "Denver", "lat": 39.79, "lon": -104.55, "type": "WSR-88D"},
                                {"id": "KOHX", "name": "Nashville", "lat": 36.25, "lon": -86.56, "type": "WSR-88D"}], \
            time.time()
        return m

    def result(self, view, sig="a"):
        res = RD.Result(view)
        res.frames = [(1000.0, Image.new("RGB", (view.w, view.h), (40, 60, 90)))]
        res.cells = [{"id": "A1", "lat": view.lat, "lon": view.lon}]
        res.scan = {"vcp": 212}
        res.site = {"id": view.site, "name": "old"}
        res.built_at, res.sig = time.time(), sig
        return res

    def test_the_old_picture_stays_when_the_radar_changes(self):
        m = self.manager()
        old = View(32.8, -96.8, 2700, 400, 250, source="site", site="KFWS")
        m.results[old.key()] = self.result(old)
        new = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        self.assertEqual(old.look(), new.look())                    # the radar isn't part of the look
        p = m.preview(new)
        self.assertIsNotNone(p)
        self.assertTrue(p.preview)
        self.assertIs(p.view, new)
        self.assertEqual(p.site["id"], "KFTG")                      # the toolbox names the new radar
        self.assertEqual((p.cells, p.scan, p.l3_frames), ([], {}, []))   # not the old one's storms and scan
        same = View(32.9, -96.8, 2700, 400, 250, source="site", site="KFWS")
        self.assertTrue(m.preview(same).cells)                      # the same radar keeps them

    def test_which_old_picture(self):
        here = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        national = View(38.0, -96.0, 2700, 400, 250, source="site", site="KFWS")
        close = View(39.85, -104.65, 170, 400, 250, source="site", site="KFTG")
        far = View(32.8, -96.8, 120, 400, 250, source="site", site="KFWS")
        pick = RadarManager._pick_preview
        rn, rc, rf = self.result(national), self.result(close), self.result(far)
        self.assertIs(pick(here, [rf, rn, rc]), rc)                 # covers it, the nearest in scale
        self.assertIs(pick(here, [rf, rn]), rn)                     # one far away shows nothing of it
        self.assertIs(pick(here, [rf]), rf)                         # the only one there is
        other = self.result(View(39.85, -104.65, 170, 400, 250, source="site", site="KOHX"))
        self.assertIs(pick(here, [other, rc]), rc)                  # the same radar, all else equal

    def test_a_build_for_a_view_left_stops_after_its_listing(self):
        m = self.manager()
        view = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG", frames=8)
        res = RD.Result(view)
        res.gone = lambda: True
        decoded = []
        m.product_keys = lambda *a, **k: ([(1000.0, "https://b/FTG_N0B_x")], [])
        m._decoded = lambda url, ttl, imm: decoded.append(url)
        with self.assertRaises(RD._Superseded):
            m._site_frames(view, config(), res)
        self.assertEqual(decoded, [])                               # nothing downloaded for it
        with self.assertRaises(RD._Superseded):
            m._layer("u", None, view, nexrad.PRODUCTS[0], palettes.load("ref"), lambda: True)
        cells = RD.Result(view)
        cells.gone = lambda: True
        m._storm_cells(view, config(), cells)                       # no storm cells either
        self.assertEqual(cells.cells, [])

    def test_waiting_for_map_pieces_stops_too(self):
        m = self.manager()
        m.piece_busy.add(("k",))
        t = time.time()
        self.assertEqual(m._await_pieces([("k",)], t + 5, lambda: True), [("k",)])
        self.assertLess(time.time() - t, 1.0)

    def test_pieces_of_a_view_left_fall_behind(self):
        m = self.manager()
        cfg = config()
        cfg["sources"]["tigerweb"] = {"enabled": True}
        m.piece_workers = RD.PIECE_WORKERS                          # nothing downloads in this test
        a = [("Hydro", "1", 96, 100, i, 5) for i in range(3)]
        b = [("Hydro", "1", 96, 100, i, 9) for i in range(3)]
        m._want_pieces(cfg, a, owner="pane1")
        m._want_pieces(cfg, b, owner="pane1")                       # the same pane moved on
        q = {k: (g, o) for k, _u, g, o in m.piece_queue}
        self.assertTrue(all(q[k] == (True, "pane1") for k in b))
        self.assertTrue(all(q[k] == (False, None) for k in a))      # behind, until the next look-ahead
        self.assertEqual([j[0] for j in m.piece_queue[:3]], b)
        c = [("Hydro", "1", 96, 100, i, 1) for i in range(2)]
        m._want_pieces(cfg, c, owner="pane2")                       # another pane's stay wanted
        self.assertTrue(all(dict((k, g) for k, _u, g, _o in m.piece_queue)[k] for k in b))
        m._want_pieces(cfg, [], urgent=False)                       # the look-ahead drops the old ones
        keys = [j[0] for j in m.piece_queue]
        self.assertFalse(any(k in keys for k in a))
        self.assertFalse(any(k in m.piece_busy for k in a))

    def test_radar_availability_waits_for_the_map_to_rest(self):
        m = self.manager()
        cfg = config()
        cfg["sources"]["nexrad_aws"] = {"enabled": True}
        m.cfg = lambda: cfg
        started = []
        m._find_products = lambda *a: started.append(a)
        m.hold(0.5)
        self.assertIsNone(m.site_products("KFTG"))
        time.sleep(0.05)
        self.assertEqual(started, [])                               # not while the map moves
        self.assertTrue(m._avail_wait)
        m.hold_until = 0.0
        m.building["k"] = "kind"
        m.newest["kind"] = "k"
        self.assertIsNone(m.site_products("KFTG"))
        time.sleep(0.05)
        self.assertEqual(started, [])                               # nor while its picture is drawn
        m.building.clear()
        m.site_products("KFTG")
        time.sleep(0.1)
        self.assertEqual(len(started), 1)

    def test_the_next_radar_scan_comes_ahead(self):
        m = self.manager()
        cfg = config()
        m.cfg = lambda: cfg
        lists, scans = [], []
        m.product_keys = lambda c, site, prod, tilt, n, win, end: (lists.append(site) or
                                                                   [(1.0, f"https://b/{site}_old"),
                                                                    (2.0, f"https://b/{site}_new")], [])
        m._decoded = lambda url, ttl, imm: scans.append(url)
        view = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        m.warm(view)
        m.warm(view)                                                # once a minute at most
        until = time.time() + 5
        while m._warm_busy and time.time() < until:
            time.sleep(0.02)
        self.assertEqual(lists, ["KFTG"])
        self.assertEqual(scans, ["https://b/KFTG_new", "https://b/KFTG_old"])   # the newest first, then the loop
        m.warm_at(view, 36.2, -86.6)                                # a zoom heading for Nashville
        until = time.time() + 5
        while (m._warm_busy or len(scans) < 4) and time.time() < until:
            time.sleep(0.02)
        self.assertEqual(scans[2:], ["https://b/KOHX_new", "https://b/KOHX_old"])
        m.warm(View(39.8, -104.6, 120, 400, 250))                    # the mosaic: nothing to do
        m.warm(View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG", end=1.7e9))   # nor the archive
        time.sleep(0.1)
        self.assertEqual(len(scans), 4)

    def test_a_loop_fetched_ahead_gives_way_to_a_newer_place(self):
        m = self.manager()
        cfg = config()
        m.cfg = lambda: cfg
        m.product_keys = lambda c, site, prod, tilt, n, win, end: ([(t, f"https://b/{site}_{t}") for t in (1, 2, 3)], [])
        go, scans = threading.Event(), []

        def decoded(url, ttl, imm):
            scans.append(url)
            if url == "https://b/KFTG_3":
                go.wait(5)
        m._decoded = decoded
        m.warm(View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG"))
        until = time.time() + 5
        while not scans and time.time() < until:
            time.sleep(0.01)
        m.warm(View(36.2, -86.6, 120, 400, 250, source="site", site="KOHX"))     # the map moved on
        go.set()
        until = time.time() + 5
        while (m._warm_busy or len(scans) < 4) and time.time() < until:
            time.sleep(0.02)
        time.sleep(0.05)
        self.assertEqual(scans[:2], ["https://b/KFTG_3", "https://b/KOHX_3"])   # Denver's older scans left
        self.assertEqual(sorted(scans[2:]), ["https://b/KOHX_1", "https://b/KOHX_2"])

    def test_where_a_zoom_heads_comes_before_the_places_passed(self):
        m = self.manager()
        cfg = config()
        m.cfg = lambda: cfg
        m.product_keys = lambda c, site, prod, tilt, n, win, end: ([(1.0, f"https://b/{site}")], [])
        go, scans = threading.Event(), []

        def decoded(url, ttl, imm):
            scans.append(url)
            if url == "https://b/KFWS":
                go.wait(5)
        m._decoded = decoded
        m.warm(View(32.6, -97.3, 120, 400, 250, source="site", site="KFWS"))
        until = time.time() + 5
        while not scans and time.time() < until:
            time.sleep(0.01)
        m.warm(View(35.2, -101.7, 480, 400, 250, source="site", site="KAMA"))    # the map passing by
        m.warm_at(View(36.0, -102.5, 480, 400, 250, source="site", site="KAMA"), 39.7, -104.6)   # zooming on Denver
        go.set()
        until = time.time() + 5
        while (m._warm_busy or len(scans) < 3) and time.time() < until:
            time.sleep(0.02)
        self.assertEqual(scans, ["https://b/KFWS", "https://b/KFTG", "https://b/KAMA"])

    def test_a_held_picture_starts_when_the_map_rests(self):
        m = self.manager()
        built, pings = [], []
        m._build = lambda view, snap, gen: built.append(view.key())
        m.notify = lambda: pings.append(1)
        m.warm = lambda view, first=False: None
        m.hold(0.15)
        a = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        b = View(40.5, -104.6, 120, 400, 250, source="site", site="KFTG")
        m.get(a, {})
        m.get(b, {})                                                # the map moved on before it rested
        self.assertEqual(built, [])
        until = time.time() + 2
        while not built and time.time() < until:
            time.sleep(0.01)
        time.sleep(0.05)
        self.assertEqual(built, [b.key()])            # with no drawing in between: the newest view only
        self.assertTrue(pings)

    def test_a_longer_hold_waits_on(self):
        m = self.manager()
        built = []
        m._build = lambda view, snap, gen: built.append(view.key())
        m.warm = lambda view, first=False: None
        a = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        m.hold(0.1)
        m.get(a, {})
        time.sleep(0.05)
        m.hold(0.3)                                                 # still moving
        time.sleep(0.2)
        self.assertEqual(built, [])
        until = time.time() + 2
        while not built and time.time() < until:
            time.sleep(0.01)
        self.assertEqual(built, [a.key()])

    def test_one_scan_read_once_when_two_want_it(self):
        m = self.manager()
        with open(L3_FILE, "rb") as fh:
            raw = fh.read()
        calls = []

        def get_bytes(url, **kw):
            calls.append(url)
            time.sleep(0.2)
            return raw
        m.http = types.SimpleNamespace(get_bytes=get_bytes)
        got = []
        threads = [threading.Thread(target=lambda: got.append(m._decoded("https://b/x", 60, True))) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(calls, ["https://b/x"])                     # fetched ahead and wanted: read once
        self.assertEqual(len(got), 3)
        self.assertTrue(got[0] is got[1] is got[2])
        self.assertEqual(m._decoding, {})

    def test_a_held_map_fetches_its_radar_ahead(self):
        m = self.manager()
        warmed = []
        m.warm = lambda view: warmed.append(view.site)
        m._build = lambda *a, **k: None
        m.hold(0.3)
        v = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        m.get(v, {})
        self.assertEqual(warmed, ["KFTG"])
        self.assertNotIn(v.key(), m.building)                       # its picture waits for the map to rest

    def test_late_storm_cells_draw_the_picture_again(self):
        m = self.manager()
        pings = []
        m.notify = lambda: pings.append(1)
        view = View(39.8, -104.6, 120, 400, 250, source="site", site="KFTG")
        res = self.result(view)
        m.results[view.key()] = res
        job = RD._Job(time.sleep, 0.2)
        self.assertFalse(job.wait(0.01))
        m._redraw_when_done(view.key(), res, job, 5)
        self.assertEqual(res.built_at, 0.0)                         # stale: drawn again with them
        self.assertTrue(pings)

    def test_every_place_name_from_one_download(self):
        class Index:
            def __init__(self):
                self.urls = []

            def get_json(self, url, **kw):
                self.urls.append((url, kw))
                feats = [{"attributes": {"BASENAME": f"Town{k}", "CENTLAT": str(30 + k * 0.001),
                                         "CENTLON": str(-97 + k * 0.001), "AREALAND": 1000 + k}}
                         for k in range(1500)]
                feats.append({"attributes": {"BASENAME": "Denver", "CENTLAT": "+39.7621", "CENTLON": "-104.8759",
                                             "AREALAND": 5e7}})
                return {"features": feats}
        http = Index()
        m = self.manager(http)
        cfg = config()
        cfg["sources"]["tigerweb"] = {"enabled": True}
        self.assertTrue(m.load_place_index(cfg))
        self.assertEqual(len(http.urls), 1)
        url, kw = http.urls[0]
        self.assertIn("where=1%3D1", url)
        self.assertEqual(kw.get("disk_ttl"), RD.PIECE_DISK_S)
        self.assertFalse(kw.get("keep", True))
        self.assertEqual(m.place_index[0][2], "Denver")            # the biggest first
        view = View(39.8, -104.6, 120, 700, 450)
        got = m._places(view, cfg, held=True)                       # no download, no waiting
        self.assertEqual([p[0] for p in got], ["Denver"])
        self.assertEqual(len(http.urls), 1)
        dallas = m._places(View(30.7, -96.3, 240, 700, 450), cfg, held=True)
        self.assertEqual(len(dallas), 1000)                         # the biggest thousand, as before
        self.assertEqual(dallas[0][0], "Town1499")
        self.assertTrue(m.load_place_index(cfg))                    # once
        self.assertEqual(len(http.urls), 1)

    def test_the_preload(self):
        class Fetches:
            def __init__(self, disk=()):
                self.images, self.disk = [], set(disk)

            def on_disk(self, url, ttl):
                return url in self.disk

            def get_image(self, url, **kw):
                assert kw.get("keep") is False and kw.get("disk_ttl") == RD.PIECE_DISK_S
                self.images.append(url)
                self.disk.add(url)
                return b""

            def get_json(self, url, **kw):
                return {"features": []}
        http = Fetches()
        m = self.manager(http)
        cfg = config()
        cfg["sources"]["tigerweb"] = {"enabled": True}
        m.cfg = lambda: cfg
        warmed = []
        m.warm = lambda v: warmed.append(v.site)
        home = View(32.8, -96.8, 120, 700, 450, source="site", site="KFWS")
        spans = [120, 240, 480, 1360, 2700]
        m.preload([home], spans, cfg)
        st = m.preload_state
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["done"], st["total"])
        self.assertEqual(len(http.images), len(set(http.images)))  # each piece once
        self.assertEqual(st["total"], len(http.images))
        self.assertEqual(warmed[0], "KFWS")                         # the radars nearest home, nearest first
        qs = {}
        for key in m._preload_pieces(home, [2700]):
            qs.setdefault(key[3], set()).add(key[4:])
        self.assertGreater(len(qs), 1)                              # the whole country, at each latitude's scale
        xs = [i for ij in qs.values() for i, _j in ij]
        q = min(qs)
        r = 2.0 ** (q / RD.SCALE_STEPS)
        west, east = RD.merc(38, -122)[0], RD.merc(38, -72)[0]
        self.assertLessEqual(min(xs) * RD.PIECE * r - RD.WORLD / 2, west)
        self.assertGreaterEqual((max(xs) + 1) * RD.PIECE * r - RD.WORLD / 2, east)
        n = len(http.images)
        m.preload([home], spans, cfg)                               # a later startup only checks
        self.assertEqual(len(http.images), n)
        self.assertEqual(m.preload_state["done"], m.preload_state["total"])

    def test_the_preload_setting_and_the_app(self):
        self.assertEqual(DEFAULTS["radar_preload"], "on")
        fields = {f[1]: f for f in ST.FIELDS if f[0] == "fld"} if hasattr(ST, "FIELDS") else {}
        if fields:
            self.assertIn("radar_preload", fields)
        from skydrop import app as A
        calls = []

        class Radar:
            def get(self, view, m):
                calls.append(("get", view.w))

            def preload(self, views, spans):
                calls.append(("preload", len(views), spans[0]))

        class Term:
            def size(self):
                return (193, 53, 0, 0)

        for want in ("on", "off"):
            calls.clear()
            fake = FakeApp(radar_preload=want)
            fake.radar = Radar()
            fake.term = Term()
            fake.preload_at = 0.0
            fake.gmode, fake.cell, fake.images, fake.radar_state["span"] = "pixels", (8, 16), None, 240
            fake.fmt, fake.theme = types.SimpleNamespace(imp=True), T.Theme("classic", None)
            fake.radar_state["lat"] = fake.radar_state["lon"] = None
            A.App.preload_tick(fake, time.time())
            time.sleep(0.1)
            self.assertIsNone(fake.preload_at)                      # once
            if want == "on":
                self.assertEqual(calls[0][0], "get")                # the Radar screen's picture first
                self.assertEqual(calls[-1][0], "preload")
                self.assertEqual(calls[-1][2], 240)                 # the zoom in use first
            else:
                self.assertEqual(calls, [])


# ---------------------------------------------------------------------------- outlined controls
class Out:
    def __init__(self):
        self.writes = []

    def write(self, s):
        self.writes.append(s)

    def flush(self):
        pass


class TestOutlines(unittest.TestCase):
    KINDS = (("sel", "boxsel"), ("opt", "boxopt"), ("na", "boxna"), ("act", "boxact"), ("on", "boxon"),
             ("off", "boxoff"))

    def test_every_control_is_boxed(self):
        for kind, style in self.KINDS:
            (text, sty), = ui.control("REF", kind)          # one piece, one color: the lines round it meet
            self.assertEqual(sty, style)
            self.assertTrue(text.startswith("\u258f") and text.endswith("\u2595"), text)
            (atext, _asty), = ui.control("REF", kind, ascii_only=True)
            # as wide in ASCII, the sides left out (a switch's [x] takes two more than its ■)
            self.assertEqual(len(atext), len(text) + (2 if kind in ("on", "off") else 0))
            self.assertTrue(atext.isascii() and atext[0] == atext[-1] == " ", atext)
            for name in T.THEMES:
                _fg, _bg, attrs, _f16, _b16, a16 = T.Theme(name).spec(style)
                self.assertTrue(set("uo") <= set(attrs) and set("uo") <= set(a16), (name, style))
        self.assertEqual(ui.control("Smooth", "on")[0][0], "\u258f■ Smooth\u2595")
        self.assertEqual(ui.control("Smooth", "off", ascii_only=True)[0][0], " [ ] Smooth ")
        self.assertEqual(ui.control("90%", "val"), [("90%", "btnval")])      # values and captions aren't
        self.assertEqual(ui.control("Speed", "lbl"), [("Speed", "btnlbl")])

    def test_the_renderer_overlines(self):
        from skydrop.canvas import Renderer
        for mode in ("truecolor", "256", "16"):
            r = Renderer(Out(), T.Theme("midnight"), mode, "blocks")
            codes = r.sgr("boxopt")[2:-1].split(";")
            self.assertIn("4", codes)
            self.assertIn("53", codes)
            self.assertNotIn("53", r.sgr("btnopt")[2:-1].split(";"))       # Settings' keys stay as they were

    def test_the_window_draws_it(self):
        from skydrop import paint, vt
        s = vt.Screen(10, 2)
        s.feed("\x1b[53mA\x1b[55mB\x1b[53mC\x1b[0mD")
        self.assertEqual([bool(st[2] & vt.OVERLINE) for st in s.styles[0][:4]], [True, False, True, False])
        p = paint.Painter("jetbrains", 12, 96)
        s = vt.Screen(4, 2, p.cell)
        s.feed("\x1b[48;2;0;0;160m\x1b[2J\x1b[H\x1b[38;2;255;255;0;4;53m  ")
        p.paint(s)
        img = p.snapshot()
        cw, ch = p.cell
        self.assertEqual(img.getpixel((cw // 2, 0)), (255, 255, 0))          # along the top of the cell
        self.assertEqual(img.getpixel((cw // 2, ch // 2)), (0, 0, 160))
        self.assertTrue(any(img.getpixel((cw // 2, y)) == (255, 255, 0) for y in range(ch // 2, ch)))  # and under
        self.assertEqual(img.getpixel((cw * 3 + cw // 2, 0)), (0, 0, 160))   # not past the text

    def test_switches_line_up_in_columns_as_wide_as_they_need(self):
        lay = ["Tracks", "Past", "Forecast", "Warnings", "Cities", "Temps", "Range", "Sites", "Markers", "Placefiles"]
        lines, hits = ui.buttons([(lab, "on" if k % 4 else "off", f"t:{lab}") for k, lab in enumerate(lay)], 43,
                                 grid=3)
        self.assertEqual(len(lines), 4)                     # three across, as before the boxes
        self.assertTrue(all(seglen(ln) <= 43 for ln in lines))
        spans = {}
        for _r, x0, x1, _a in hits:
            spans.setdefault(x0, set()).add(x1 - x0)
        self.assertEqual(len(spans), 3)
        self.assertTrue(all(len(w) == 1 for w in spans.values()), spans)   # a column's boxes: one width
        self.assertEqual(sorted(w for ws in spans.values() for w in ws), [10, 12, 14])
        for row in lines:                                   # one cell between boxes
            text = text_of(row)
            self.assertNotIn("\u2595\u258f", text)
        chips, chit = ui.buttons([(k, "opt", k) for k in ("REF", "VEL", "SRM", "SW", "CC")], 43, grid=4)
        self.assertEqual(text_of(chips[0]).split()[:3], ["\u258fREF\u2595", "\u258fVEL\u2595", "\u258fSRM\u2595"])
        self.assertEqual({x1 - x0 for _r, x0, x1, _a in chit}, {5})      # chips: one width, labels centered
        self.assertEqual(text_of(chips[1]).strip(), "\u258f CC\u2595")

    def test_the_toolbox_and_the_loop_keys(self):
        app = FakeApp()
        out, hits = toolbox(app)
        boxed = [text_of(out[r])[x0:x1] for r, x0, x1, a in hits if not a.startswith("fold:") and a != "site:menu"]
        self.assertTrue(boxed)
        self.assertTrue(all(b[0] == "\u258f" and b[-1] == "\u2595" for b in boxed), boxed)
        self.assertIn("KFWS", [text_of(out[r])[x0:x1] for r, x0, x1, a in hits if a == "site:menu"])   # a value
        line, keys = screens2.timeline_line(app, None, 120, 30)
        texts = [text_of(line)[x0:x1] for _r, x0, x1, _a in keys]
        self.assertEqual([t.strip("\u258f\u2595") for t in texts], ["|◀", "◀", "▶", "▶", "▶|"])
        styles = {sty for _t, sty in line}
        self.assertTrue({"boxact"} <= styles and "btnact" not in styles)
        app.radar_state["playing"] = True
        line, keys = screens2.timeline_line(app, None, 120, 30)
        self.assertIn("boxsel", {sty for _t, sty in line})


# ---------------------------------------------------------------------------- the focal point
class TestFocalPoint(unittest.TestCase):
    HOME = (32.78, -96.80)

    def manager(self):
        m = RadarManager(types.SimpleNamespace(http=None, get=lambda *a, **k: None, cfg={}, cfg_copy=lambda: config()))
        m._sites, m._sites_t = [{"id": "KFWS", "name": "Fort Worth", "lat": 32.57, "lon": -97.30, "type": "WSR-88D"},
                                {"id": "KOHX", "name": "Nashville", "lat": 36.25, "lon": -86.56, "type": "WSR-88D"}], \
            time.time()
        return m

    def view(self, **kw):
        a = dict(lat=33.0, lon=-96.5, span_mi=400, w=400, h=300, source="site", site="KFWS", home=self.HOME)
        a.update(kw)
        return View(a.pop("lat"), a.pop("lon"), a.pop("span_mi"), a.pop("w"), a.pop("h"), **a)

    def drawn(self, m, view, res=None):
        img = Image.new("RGBA", (view.w, view.h), (0, 0, 0, 0))
        m._draw_static(["home"], img, view, {}, res or RD.Result(view), True)
        px = img.load()
        diamond = [(x, y) for y in range(view.h) for x in range(view.w) if px[x, y] == (255, 140, 0, 255)]
        rings = [(x, y) for y in range(view.h) for x in range(view.w) if px[x, y] == (150, 175, 255, 60)]
        return diamond, rings

    def near(self, pts, at, d):
        return pts and all(abs(x - at[0]) <= d and abs(y - at[1]) <= d for x, y in pts)

    def test_the_radar_shown_not_home(self):
        m = self.manager()
        view = self.view()
        self.assertEqual(m.focus(view), (32.57, -97.30))
        diamond, rings = self.drawn(m, view)
        site = view.to_px(32.57, -97.30)
        self.assertTrue(self.near(diamond, site, 9))                 # the diamond on the radar
        home = view.to_px(*self.HOME)
        self.assertFalse(any(abs(x - home[0]) <= 3 and abs(y - home[1]) <= 3 for x, y in diamond))
        # the rings around it: 100 miles apart at 400 miles across, 1 mile a pixel
        for dx, dy in ((100, 0), (-100, 0), (0, 100), (0, -100)):
            self.assertTrue(any(abs(x - site[0] - dx) <= 2 and abs(y - site[1] - dy) <= 2 for x, y in rings),
                            (dx, dy))

    def test_it_moves_on_with_the_radar(self):
        m = self.manager()
        view = self.view(lat=36.0, lon=-87.0, site="KOHX")         # the map roamed to Nashville
        self.assertEqual(m.focus(view), (36.25, -86.56))
        diamond, _rings = self.drawn(m, view)
        self.assertTrue(self.near(diamond, view.to_px(36.25, -86.56), 9))
        old = self.view()
        res = RD.Result(old)
        res.frames = [(1000.0, Image.new("RGB", (old.w, old.h), (40, 60, 90)))]
        res.site, res.built_at, res.sig = {"id": "KFWS"}, time.time(), "a"
        m.results[old.key()] = res
        p = m.preview(view)                                         # the old picture, moved, at once
        self.assertIsNotNone(p)
        self.assertEqual(p.marker, view.to_px(36.25, -86.56))       # the text modes' ◆ jumps with it

    def test_home_on_the_mosaic_and_the_small_maps(self):
        m = self.manager()
        for view in (self.view(source="mosaic"), self.view(mini=True)):
            self.assertEqual(m.focus(view), self.HOME)
            diamond, _rings = self.drawn(m, view)
            self.assertTrue(self.near(diamond, view.to_px(*self.HOME), 9))

    def test_a_radar_the_list_lacks(self):
        m = self.manager()
        view = self.view(site="KXXX")
        self.assertEqual(m.focus(view), self.HOME)                   # nothing known yet
        res = RD.Result(view)
        res.l3_frames = [types.SimpleNamespace(lat=33.1, lon=-96.1)]    # an opened file's radar
        self.assertEqual(m.focus(view, res), (33.1, -96.1))

    def test_the_range_layer_brings_its_own_rings(self):
        m = self.manager()
        view = self.view(layers=("range",))
        res = RD.Result(view)
        res.l3_frames = [types.SimpleNamespace(lat=32.57, lon=-97.30)]
        diamond, rings = self.drawn(m, view, res)
        self.assertTrue(diamond)
        self.assertEqual(rings, [])
        self.assertTrue(self.drawn(m, view)[1])                      # no scan yet: no range rings yet either

    def test_layer_name_and_guide(self):
        from skydrop import guide, radarcards
        self.assertEqual(RD.LAYER_NAMES["home"], "Focal point, rings and ZIP outline")
        self.assertIn("radar shown", radarcards.LAYER_HELP["home"])
        self.assertTrue(any("roams" in text for _t, rows in guide.RADAR_GUIDE for _l, text in rows))


# ---------------------------------------------------------------------------- the humidity hairline
class TestHairline(unittest.TestCase):
    def test_one_pixel_and_a_thin_edge(self):
        bg = (90, 90, 90)
        img = Image.new("RGB", (240, 100), bg)
        out = charts._line_over(img, [50.0] * 12, (0.0, 100.0), lambda v: (255, 40, 40), 12, 0, 240, 10, 90, 20, bg)
        for x in (5, 60, 120, 200):
            touched = [y for y in range(100) if sum(abs(a - b) for a, b in zip(out.getpixel((x, y)), bg)) > 24]
            colored = [y for y in range(100) if out.getpixel((x, y))[0] > 160]
            self.assertTrue(1 <= len(colored) <= 2, (x, colored))
            self.assertLessEqual(len(touched), 3, (x, touched))     # 3.19 drew it 4 to 5 pixels thick
        big = charts._line_over(Image.new("RGB", (480, 200), bg), [50.0] * 12, (0.0, 100.0),
                                lambda v: (255, 40, 40), 12, 0, 480, 20, 180, 40, bg)
        colored = [y for y in range(200) if big.getpixel((240, y))[0] > 160]
        self.assertTrue(1 <= len(colored) <= 2, colored)            # one and a half on big cells


if __name__ == "__main__":
    unittest.main()
