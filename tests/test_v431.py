"""4.3.1: every key, click and command-line option checked against what it does.

skydrop --daily stopped with an error; the Scenarios outlook says when a line's runs start (now,
or between now and a later hour) and a click on a line shows its newest run at the hour that
run's rain starts; e and E step the radar's tilts in the toolbox's order; a click under the
toolbox presses nothing; starred radars head the Sites list; Plain draws only the state lines;
the help scrolls where it doesn't fit and names the keys it left out; Shift+← is called that;
and the texts that said the wrong key.

Everything here is offline."""

import contextlib
import io
import os
import re
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli, guide, nexrad, radarcards, techinfo  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import crt as C  # noqa: E402
from skydrop import radarapp as RA  # noqa: E402
from skydrop import scenarios as SCN  # noqa: E402
from skydrop import scenscreen as SS  # noqa: E402
from skydrop import screens as SC  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.radar import RadarManager, View as RadarView  # noqa: E402
from skydrop.term import KEY_END, KEY_SLEFT, KEY_SRIGHT, Mouse  # noqa: E402
from skydrop.tzfile import load as load_zone  # noqa: E402

import test_v318 as T318  # noqa: E402
import test_v400 as R4  # noqa: E402
import test_v430 as V430  # noqa: E402

CHICAGO = load_zone("America/Chicago")


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def text(line):
    return "".join(t for t, _s in line)


# ---------------------------------------------------------------------------- the release
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 3, 1))

    def test_changelog_and_readme(self):
        self.assertIn("## 4.3.1", read("CHANGELOG.md"))
        readme = flat(read("README.md"))
        for words in ("skydrop --raw", "skydrop --width 100", "skydrop --no-color", "skydrop --version",
                      "Maps, Radar, Scenarios, Stations, Alerts", "| Ctrl-L | redraw the screen |",
                      "| Home End, g G | top and bottom |", "| PgUp PgDn, space |", "| r, F5 | refresh now |",
                      "Shift+← → first and last frame", "`k` storm tracks", "`R` range rings", "`!` alerts card",
                      "`v` shows the API keys", "scroll or double-click to zoom (a right double-click zooms out)",
                      "your starred ones ★ first", "X, Y and Z, the tilts below 0.5°", "space plays them (Esc stops)"):
            self.assertIn(words, readme)
        self.assertNotIn("the ★ starred ones", readme)

    def test_the_help_names_every_key(self):
        joined = " ".join(k + " " + w for k, w in AP.HELP)
        for words in ("Tab, ← →, h l", "Shift-Tab back", "PgUp PgDn, space", "Home End, g G",
                      "s again or Esc stops", "r, F5", "Ctrl-Z", "v show API keys", "space plays (Esc stops)",
                      "(a right double-click out)", "n narration", "right-click centers"):
            self.assertIn(words, joined)
        self.assertTrue(all(len(what) <= 100 for _k, what in AP.HELP))
        self.assertTrue(all(len(k) <= 17 for k, _w in AP.HELP))          # the key column is 18 wide

    def test_settings_texts(self):
        texts = {f[1]: f[-1] for f in ST.FIELDS if f[0] in ("fld", "card")}
        self.assertIn("h in the radar list (S) makes", texts["radar_home_site"])
        self.assertIn("only the state lines", texts["radar_basemap"])
        self.assertIn("@ adds one where the mouse is (m with the WASD keys)", texts["markers"])
        for words in ("g site radar or mosaic", "k storm tracks", "R range rings", "W warnings",
                      "! the alerts card", "Shift: its first and last frames"):
            self.assertIn(words, texts["radar_keys"])
        self.assertIn(("v", "show API keys"), ST.KEY_LEGEND)

    def test_command_line_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"COLUMNS": "100"}), \
                self.assertRaises(SystemExit):
            cli.main(["--help"])
        words = flat(out.getvalue())
        self.assertIn("--set KEY=VALUE", words)
        self.assertIn("scenarios, stations, alerts, air, sky, office", words)
        from skydrop.scripts import SCRIPTS
        for name in SCRIPTS:                                    # every screen --speak reads is named
            self.assertIn(name, words)


# ---------------------------------------------------------------------------- --daily
class TestPrintedDaily(unittest.TestCase):
    def tearDown(self):
        C.METER.update(blocks=True, ascii=False, style="led")

    def view(self, mode="blocks"):
        cfg = T318.offline_cfg()
        utf8 = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.dict(os.environ, T318.clean_env(VTE_VERSION="7600", TERM="xterm-256color"), clear=True), \
                mock.patch.object(sys, "stdout", utf8):
            return cli.PrintView(cfg, None, Fmt("imperial", None), mode)

    def test_the_printed_ten_days(self):
        import datetime as dt
        for mode in ("blocks", "ascii"):
            v = self.view(mode)
            self.assertEqual(v.meter_look(), C.meter_style(v.cfg))
            F = v.fmt
            today = F.today()
            rows = [{"date": today + dt.timedelta(days=i), "hi": 20.0 + i, "lo": 8.0, "pop": 10 * i, "desc": "Sunny",
                     "kind": "clear", "wind": 3.0, "wind_deg": 90, "src": "NWS"} for i in range(7)]
            m = {"daily": rows, "errors": {}, "loc": {"lat": 32.78, "lon": -96.80}}
            out = SC.render_daily(m, v, 120, 40, printing=True)       # an AttributeError before 4.3.1
            lines = [text(ln) for ln in out["lines"]]
            self.assertTrue(any("Conditions" in ln for ln in lines), mode)
            self.assertTrue(any(F.day_label(rows[3]["date"]) in ln for ln in lines), mode)


# ---------------------------------------------------------------------------- the Scenarios outlook
class TestOutlookWords(unittest.TestCase):
    def setUp(self):
        self.F = Fmt("imperial", CHICAGO)
        self.h0 = (int(time.time()) // 3600 + 1) * 3600
        self.o = {"n": 6, "window": (self.h0, self.h0 + 11 * 3600), "groups": []}

    def group(self, kind, first, last, runs=5):
        h = 3600
        return {"kind": kind, "runs": list(range(runs)), "first": None if first is None else self.h0 + first * h,
                "last": None if last is None else self.h0 + last * h, "peak_vt": None, "rep": runs - 1,
                "rep_first": None}

    def test_when_a_line_starts(self):
        F, o = self.F, self.o
        spread = self.group("storms", 0, 7)
        later = self.h0 + 7 * 3600
        day = SS.day_word(F, later)
        self.assertEqual(SS.group_when(o, F, spread), f"between now and {F.hour(later)}" + (f" {day}" if day else ""))
        self.assertEqual(SS.group_when_short(o, F, spread), "now-" + SS.day_hour(F, later))
        all_now = self.group("rain", 0, 0)
        self.assertEqual((SS.group_when(o, F, all_now), SS.group_when_short(o, F, all_now)), ("now", "now"))
        ahead = self.group("rain", 3, 5)
        self.assertEqual(SS.group_when(o, F, ahead), SS.span_words(F, ahead["first"], ahead["last"]))
        self.assertEqual(SS.group_when_short(o, F, ahead), SS.span_short(F, ahead["first"], ahead["last"]))
        dry = self.group("dry", None, None, runs=1)
        self.assertEqual((SS.group_when(o, F, dry), SS.group_when_short(o, F, dry)), ("", ""))

    def test_the_headline_says_it(self):
        o = dict(self.o, groups=[self.group("storms", 0, 7), self.group("dry", None, None, runs=1)])
        title, _style, words = SS.headline(o, self.F, "Dallas")
        self.assertTrue(title.startswith("Storms"))
        self.assertIn("5 of 6 runs bring storms to Dallas, starting between now and ", words)
        o = dict(self.o, groups=[self.group("rain", 0, 0, runs=6)])
        self.assertIn("starting now.", SS.headline(o, self.F, "Dallas")[2])

    def test_a_group_knows_its_newest_runs_start(self):
        h = 3600
        older, newer = 1000 * h, 1003 * h
        stories = {older: ("rain", 5000 * h, 5002 * h, 40, 5001 * h, 12, 12),
                   newer: ("rain", 5002 * h, 5004 * h, 45, 5003 * h, 12, 12)}
        g = SCN._group("rain", [older, newer], stories)
        self.assertEqual((g["first"], g["last"], g["rep"], g["rep_first"]), (5000 * h, 5002 * h, newer, 5002 * h))

    def test_a_click_on_a_line_shows_that_runs_start(self):
        a = V430.ready_scen()
        st = a.scen_state
        groups = a.scen.outlook(st["_plan"])["groups"]
        wet = [i for i, g in enumerate(groups) if g["kind"] != "dry"]
        self.assertTrue(wet)
        for i in wet:
            a.scen_group(str(i))
            self.assertEqual((st["what"], st["run"], st["vt"]), ("run", groups[i]["rep"], groups[i]["rep_first"]))
        a.scen_key("g")
        self.assertRegex(a.flashes[-1], r"^Outlook \d+ of \d+: ")


# ---------------------------------------------------------------------------- the radar's tilts
class TestTiltKeys(unittest.TestCase):
    def app(self, tilt, avail=None):
        a = R4.FakeApp()
        a.radar_state["tilt"] = tilt
        a.radar_avail = lambda: avail
        return a

    def test_the_keys_follow_the_toolbox(self):
        order = [k for k in nexrad.SLOT_ORDER if k < len(nexrad.PRODUCT_BY_KEY["ref"].tilts)]
        self.assertEqual(order, [6, 7, 8, 0, 1, 2, 3, 4, 5])          # X Y Z 0.5 0.9 1.3 1.8 2.4 3.1
        for i, tilt in enumerate(order):
            a = self.app(tilt)
            a.radar_action("tilt:up")
            self.assertEqual(a.radar_state["tilt"], order[min(i + 1, len(order) - 1)], tilt)
            a = self.app(tilt)
            a.radar_action("tilt:down")
            self.assertEqual(a.radar_state["tilt"], order[max(i - 1, 0)], tilt)
        a = self.app(5)                                                # 3.1°: the highest
        a.radar_action("tilt:up")
        self.assertEqual((a.radar_state["tilt"], a.flashes[-1]), (5, "Already at the highest tilt"))
        a = self.app(0)
        a.radar_action("tilt:down")                                    # 0.5° down: Z
        self.assertEqual(a.radar_state["tilt"], 8)
        self.assertIn("Z, a tilt below 0.5°", a.flashes[-1])

    def test_past_the_tilts_a_radar_doesnt_send(self):
        prod = nexrad.PRODUCT_BY_KEY["ref"]
        avail = {pid for k in range(6) for pid in prod.tilts[k]}       # no X, Y or Z here
        a = self.app(0, avail)
        a.radar_action("tilt:down")
        self.assertEqual((a.radar_state["tilt"], a.flashes[-1]), (0, "Already at the lowest tilt"))
        a = self.app(0, avail)
        a.radar_action("tilt:up")
        self.assertEqual(a.radar_state["tilt"], 1)
        a = self.app(6, avail)                                         # on X all the same: up to 0.5°
        a.radar_action("tilt:up")
        self.assertEqual(a.radar_state["tilt"], 0)

    def test_a_chip_still_picks_any_tilt(self):
        a = self.app(0)
        a.radar_action("tilt:7")
        self.assertEqual(a.radar_state["tilt"], 7)

    def test_one_pane_says_how_to_get_more(self):
        a = R4.FakeApp()
        a.radar_action("pane:next")
        self.assertEqual(a.flashes[-1], "One pane: v shows 2 or 4")


# ---------------------------------------------------------------------------- clicks under the toolbox
def mouse_app(screen):
    a = V430.app_for_keys(screen)
    a.ring_off, a.sb_drag, a.alarm = (0, 0), None, None
    a.maps_state, a.scen_state = {}, {}
    a.layout = {"body_top": 3, "body_h": 40, "side_x": 150, "side_h": 40, "tabs": []}
    a.sides, a.maps_ = [], []
    a.radar_side_click = lambda ev: a.sides.append(ev.y) or True
    a.maps_side_click = lambda ev: a.sides.append(ev.y) or True
    a.scen_side_click = lambda ev: a.sides.append(ev.y) or True
    a.radar_mouse = a.maps_mouse = a.scen_mouse = lambda ev: a.maps_.append(ev.y) or True
    return a


class TestClicksUnderTheToolbox(unittest.TestCase):
    def test_the_status_lines_press_nothing(self):
        for screen in ("radar", "maps", "scenarios"):
            a = mouse_app(screen)
            a.on_mouse(Mouse("press", 0, 160, 3 + 40))                 # the first line under the toolbox
            a.on_mouse(Mouse("press", 0, 160, 3 + 42))
            self.assertEqual(a.sides, [], screen)
            a.on_mouse(Mouse("press", 0, 160, 3 + 39))                 # its last row
            self.assertEqual(a.sides, [42], screen)


# ---------------------------------------------------------------------------- the help card
class Canvas:
    def __init__(self):
        self.rows = {}

    def put(self, y, x, segs, maxw=None):
        self.rows[y] = self.rows.get(y, "") + text(segs)


def help_app(screen="radar"):
    a = V430.app_for_keys(screen)
    a.ring_off, a.sb_drag, a.alarm = (0, 0), None, None
    a.maps_state, a.scen_state, a.layout = {}, {}, {}
    a.gmode, a.color_mode = "blocks", "truecolor"
    a.images = types.SimpleNamespace(art="sextants")
    a.term = types.SimpleNamespace(caps=types.SimpleNamespace(family="", name="xterm-256color"),
                                   size=lambda: (80, 24))
    a.shadow = lambda *args: None
    a.help, a.help_top, a.help_page = False, 0, 0
    return a


class TestHelpCard(unittest.TestCase):
    def test_nothing_is_cut_off(self):
        body, bw = AP.help_body(list(AP.HELP), "radar", 80, 24, "Drawing: blocks graphics")
        self.assertGreater(len(body), 24 - 5)                          # more than fits: it scrolls
        words = flat(" ".join(text(r) for r in body))
        self.assertIn("WASD or your own keys", words)                  # the Radar group's last line
        self.assertIn("Other screens' keys: press ? on them.", words)
        self.assertTrue(all(len(text(r)) <= bw - 4 for r in body))

    def test_it_scrolls_where_it_doesnt_fit(self):
        a = help_app()
        self.assertTrue(a._on_event("?"))
        cv = Canvas()
        AP.App.draw_help(a, cv, 24, 80)
        self.assertEqual(a.help_page, 19)
        shown = "\n".join(cv.rows[y] for y in sorted(cv.rows))
        self.assertRegex(shown, r"1-19 of \d+, ↑ ↓ scroll")
        a._on_event("j")
        a._on_event("j")
        self.assertEqual((a.help, a.help_top), (True, 2))
        a._on_event(KEY_END)
        cv = Canvas()
        AP.App.draw_help(a, cv, 24, 80)
        total = int(re.search(r"of (\d+),", "\n".join(cv.rows.values())).group(1))
        self.assertEqual(a.help_top, total - 19)                       # the end, and no further
        self.assertIn("press ? on them", "\n".join(cv.rows.values()))
        a.on_mouse(Mouse("wheel_up", 0, 40, 10))
        self.assertEqual(a.help_top, total - 19 - 3)
        self.assertTrue(a._on_event("x"))                              # any other key closes it
        self.assertFalse(a.help)

    def test_where_it_fits_any_key_closes_it(self):
        a = help_app("maps")
        a._on_event("?")
        cv = Canvas()
        AP.App.draw_help(a, cv, 53, 193)
        self.assertEqual(a.help_page, 0)
        self.assertIn("any other key closes this", "\n".join(cv.rows.values()))     # 4.5.0: c, the credits
        a._on_event("j")
        self.assertFalse(a.help)

    def test_plain_text_help(self):
        a = help_app()
        a.gmode = "ascii"
        a._on_event("?")
        cv = Canvas()
        AP.App.draw_help(a, cv, 24, 80)
        self.assertIn("up/down scroll", "\n".join(cv.rows.values()))


# ---------------------------------------------------------------------------- the Sites list
SITES = [{"id": "KFWS", "lat": 32.573, "lon": -97.303, "name": "DALLAS/FT WORTH", "type": "WSR-88D"},
         {"id": "KGRK", "lat": 30.722, "lon": -97.383, "name": "CENTRAL TEXAS", "type": "WSR-88D"},
         {"id": "KDYX", "lat": 32.538, "lon": -99.254, "name": "DYESS AFB", "type": "WSR-88D"},
         {"id": "KSHV", "lat": 32.451, "lon": -93.841, "name": "SHREVEPORT", "type": "WSR-88D"},
         {"id": "TDAL", "lat": 32.926, "lon": -96.968, "name": "DALLAS LOVE", "type": "TDWR"}]


def sites_app(presets=""):
    saved = []
    a = types.SimpleNamespace(radar=types.SimpleNamespace(sites=lambda block=False: SITES),
                              radar_center=lambda: (32.78, -96.80),
                              cfg={"radar_presets": presets, "radar_home_site": ""},
                              radar_state={"site": "KFWS"}, last_radar=None, fmt=types.SimpleNamespace(imp=True),
                              settings=types.SimpleNamespace(bump=lambda: None),
                              save_cfg=lambda *keys: saved.extend(keys), saved=saved)
    return a


class TestStarredFirst(unittest.TestCase):
    def ids(self, card):
        return [r["site"]["id"] for r in card.visible()]

    def test_starred_radars_head_the_list(self):
        card = radarcards.SitesCard(sites_app())
        self.assertEqual(self.ids(card), ["TDAL", "KFWS", "KDYX", "KGRK", "KSHV"])     # nearest first
        card = radarcards.SitesCard(sites_app("KSHV,KDYX"))
        self.assertEqual(self.ids(card), ["KDYX", "KSHV", "TDAL", "KFWS", "KGRK"])     # starred, nearest first

    def test_the_cursor_goes_with_the_radar_starred(self):
        app = sites_app("KSHV")
        card = radarcards.SitesCard(app)
        rows = card.visible()
        card.cursor = self.ids(card).index("KGRK")
        self.assertTrue(card.act("*", rows[card.cursor]))
        self.assertEqual(app.cfg["radar_presets"], "KSHV,KGRK")
        self.assertEqual(self.ids(card), ["KGRK", "KSHV", "TDAL", "KFWS", "KDYX"])
        self.assertEqual(card.picked()["site"]["id"], "KGRK")
        self.assertTrue(card.act("*", card.picked()))                  # and back when unstarred
        self.assertEqual(card.picked()["site"]["id"], "KGRK")
        self.assertEqual(self.ids(card)[0], "KSHV")
        self.assertIn("radar_presets", app.saved)


# ---------------------------------------------------------------------------- markers' key
class TestMarkerKey(unittest.TestCase):
    def test_the_key_of_the_layout_in_use(self):
        self.assertEqual(radarcards.marker_key(R4.FakeApp()), "@")
        self.assertEqual(radarcards.marker_key(R4.FakeApp(radar_keys="wasd")), "m")
        mine = R4.FakeApp(radar_keymap={"marker:add": "K"})
        self.assertEqual(radarcards.marker_key(mine), "K")
        self.assertEqual(radarcards.marker_key(types.SimpleNamespace()), "")

    def test_the_cards_say_it(self):
        for cfg, key in (({}, "@"), ({"radar_keys": "wasd"}, "m")):
            a = R4.FakeApp(**cfg)
            card = radarcards.MarkersCard(a)
            self.assertEqual(card.empty_text(),
                             f"No markers yet: a adds one at the mouse (or the map's center); so does {key} on the map.")
            summary = ST.Settings.card_summary(types.SimpleNamespace(app=a), "markers")
            self.assertEqual(summary, f"none yet ({key} on the Radar screen adds one)")

    def test_sites_summary(self):
        a = R4.FakeApp(radar_presets="KFWS,KSHV")
        self.assertEqual(ST.Settings.card_summary(types.SimpleNamespace(app=a), "sites"),
                         "every radar, your 2 starred first, then the nearest")


# ---------------------------------------------------------------------------- key names
class TestKeyNames(unittest.TestCase):
    def test_shift_arrows(self):
        self.assertEqual((RA.key_name(KEY_SLEFT), RA.key_name(KEY_SRIGHT)), ("Shift+←", "Shift+→"))
        for name, k in (("Shift+←", KEY_SLEFT), ("Shift+→", KEY_SRIGHT), ("Ctrl+←", KEY_SLEFT),
                        ("Ctrl+→", KEY_SRIGHT)):
            self.assertEqual(RA._key_from_name(name), k)

    def test_keys_saved_by_4_3_0_still_work(self):
        a = R4.FakeApp(radar_keymap={"time:end": "Ctrl+→"})
        self.assertEqual(a.radar_keymap()[KEY_SRIGHT], "time:end")

    def test_the_toolbox_shortens_them(self):
        from skydrop import screens2
        self.assertEqual(screens2.KEY_SHORT["Shift+←"], "S-←")
        self.assertEqual(screens2.ASCII_KEYS["S-→"], "S-rt")

    def test_wasd_lists_them(self):
        a = V430.app_for_keys("radar")
        a.cfg["radar_keys"] = "wasd"
        a.gmode = "blocks"
        keys = dict((what, k) for k, what in AP.App.guide_keys(a))
        self.assertEqual(keys["First frame"], "Shift+←")
        self.assertEqual(keys["Last frame"], "Shift+→")


# ---------------------------------------------------------------------------- the Plain background
class TestPlainBackground(unittest.TestCase):
    def lines(self, basemap, span=120):
        view = RadarView(32.78, -96.80, span, 400, 300, basemap=basemap)
        return [(svc, lay) for svc, lay, *_r in RadarManager._map_lines(None, view, False)]

    def test_each_backgrounds_lines(self):
        water, counties, roads, states = (("Hydro", "1"), ("tigerWMS_Current", "82"), ("Transportation", "0,1,2"),
                                          ("tigerWMS_Current", "80"))
        self.assertEqual(self.lines("classic"), [water, counties, roads, states])
        self.assertEqual(self.lines("plain"), [states])
        for tiles in ("imagery", "topo", "osm", "custom"):
            self.assertEqual(self.lines(tiles), [counties, roads, states], tiles)
        self.assertEqual(self.lines("classic", span=960), [water, counties, states])     # no roads that far out


# ---------------------------------------------------------------------------- the guide and the info card
class TestGuideAndInfo(unittest.TestCase):
    def words(self, **kw):
        return flat(" ".join(text(ln) for ln in guide.guide_lines(110, False, [("@", "Add a marker")], **kw)))

    def test_what_the_guide_says_now(self):
        words = self.words()
        for w in ("each dot is a scan in the loop", "● is the one on screen", "LIVE, ARCHIVE or FILE",
                  "your starred ones (★) first", "h makes one your home radar", "X, Y and Z",
                  "@ adds one at the mouse (m with the WASD keys", "a middle click shows the nearest NEXRAD",
                  "a right click centers the map", "up to Frames of them", "Settings > Radar > Timeline"):
            self.assertIn(w, words)
        for w in ("each square is one scan", "Home ★", "M (or the key in Keys) adds", "a right or middle click recenters",
                  "End pause"):
            self.assertNotIn(w, words)
        self.assertNotIn("skydrop's own layout", words)

    def test_with_other_keys_it_says_so(self):
        self.assertIn("The keys this guide names are skydrop's own layout", self.words(own_keys=True))

    def test_the_app_tells_the_guide(self):
        a = help_app()
        a.guide, a.guide_kind = 0, "radar"
        a.cfg["radar_keys"] = "wasd"
        cv = Canvas()
        AP.App.draw_guide(a, cv, 40, 110)
        self.assertIn("skydrop's own layout", flat(" ".join(cv.rows.values())))

    def test_the_info_cards_backgrounds(self):
        words = flat(" ".join(t + " " + w for _h, rows in techinfo.info_sections(V430.blank("radar"), "radar")
                              for t, w in rows))
        for w in ("Plain the same gradient with only the state lines", "Custom map tiles from an address of your own"):
            self.assertIn(w, words)

    def test_plain_text(self):
        for kw in ({}, {"own_keys": True}):
            lines = guide.guide_lines(80, True, [("Shift+left", "First frame")], **kw)
            self.assertTrue(all(len(text(ln)) <= 80 for ln in lines))


if __name__ == "__main__":
    unittest.main()
