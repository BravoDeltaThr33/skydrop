"""4.3.0: a key for every row of the toolbox on the Scenarios, Maps and Radar screens, shown
after each row's caption (and after each switch and button), and I, the card on the data and
technology behind each of those screens' pictures (techinfo).

Scenarios: g G the outlook's lines, w W the Show row, e E the runs, a the view. Maps: T P S W H A
the Map card's rows, a the view, d the roads. Radar: [ ] ; ' : " # the loop, PgUp PgDn the
archive a day, g the auto radar, T the tracks, % the opacity, B the background back, ! the next
alert in view, f and * the placefiles and data cards, and v through 2 stacked panes; the WASD
layout's own keys for them. The help puts the screen's own keys first.

Everything here is offline: the made-up runs of test_v420 and the made-up NDFD of test_v410."""

import os
import re
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, guide, ndfd, screens2, techinfo, ui  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import maps as MP  # noqa: E402
from skydrop import mapscreen as MS  # noqa: E402
from skydrop import radarapp as RA  # noqa: E402
from skydrop import scenarios as SC  # noqa: E402
from skydrop import scenscreen as SS  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop.term import KEY_ESC, KEY_NPAGE, KEY_PPAGE  # noqa: E402

import test_v400 as R4  # noqa: E402
import test_v410 as M4  # noqa: E402
import test_v420 as S4  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def text(line):
    return "".join(t for t, _s in line)


class Infos:
    """open_info as the app has it: the card asked for is noted."""

    def open_info(self, screen):
        self.infos = getattr(self, "infos", []) + [screen]


class ScenApp(Infos, S4.FakeApp):
    pass


class MapsApp(Infos, M4.FakeApp):
    pass


class RadarApp(Infos, R4.FakeApp):
    pass


def ready_scen():
    """The Scenarios screen with every hour in and its outlook read."""
    a = ScenApp()
    a.draw()
    S4.idle(a.scen)
    a.draw()
    return a


# ---------------------------------------------------------------------------- the release
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 3, 0))

    def test_changelog_readme_help_and_settings(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.3.0", log)
        for words in ("`g` `G`", "`w` `W`", "`e` `E`", "`T` `P` `S` `W` `H` `A`", "`[` `]`", "PgUp PgDn",
                      "the data and technology"):
            self.assertIn(words, log)
        readme = read("README.md")
        for words in ("`g` `G` an outlook line", "`w` `W` the Show row", "`e` `E` a run",
                      "`T` `P` `S` `W` `H` `A` step the Temp", "`[` `]` its length", "`I` the data and technology",
                      "shows its key after its caption"):
            self.assertIn(words, readme)
        helps = " ".join(a + " " + b for a, b in AP.HELP)
        for words in ("w W the Show row", "e E a run", "g G an outlook line", "T P S W H A", "[ ] its length",
                      "PgUp PgDn a day", "I the data and technology", "! next alert in view"):
            self.assertIn(words, helps)
        texts = {f[1]: f[-1] for f in ST.FIELDS if f[0] == "fld"}
        self.assertIn("T P S W H A", texts["maps_element"])
        self.assertIn("a steps through", texts["maps_span"])
        self.assertIn("w steps through the Show row", texts["scen_view"])
        self.assertIn("a steps through", texts["scen_span"])

    def test_the_keys_read_on_every_theme(self):
        from skydrop import theme as T
        for name in T.THEMES:
            th = T.Theme(name)
            fg, bg = th.spec("keyhint")[:2]
            for back in (bg, th.pal["card_bg"]):
                self.assertGreaterEqual(T.contrast(fg, back), 3.0, name)

    def test_the_help_lines_fit_a_small_window(self):
        self.assertTrue(all(len(what) <= 100 for _k, what in AP.HELP))


# ---------------------------------------------------------------------------- Scenarios
class TestScenarioKeys(S4.CacheCase):
    def test_outlook_lines(self):
        a = ready_scen()
        st = a.scen_state
        groups = a.scen.outlook(st["_plan"])["groups"]
        self.assertGreater(len(groups), 1)
        a.scen_key("g")                                                  # the first line
        self.assertEqual((st["what"], st["run"], st["vt"]), ("run", groups[0]["rep"], groups[0]["rep_first"]))
        a.scen_key("g")                                                  # the next
        self.assertEqual(st["run"], groups[1]["rep"])
        a.scen_key("G")                                                  # and back
        self.assertEqual(st["run"], groups[0]["rep"])
        a.scen_key("G")                                                  # round to the last
        self.assertEqual(st["run"], groups[-1]["rep"])
        self.assertTrue(any(f.startswith(f"Outlook {len(groups)} of {len(groups)}") for f in a.flashes))

    def test_the_show_row(self):
        a = ready_scen()
        st = a.scen_state
        views = [k for k, _n in SC.VIEWS]
        self.assertEqual(st["what"], views[0])
        a.scen_key("w")
        self.assertEqual(st["what"], views[1])
        for _ in range(len(views) - 1):
            a.scen_key("w")
        self.assertEqual(st["what"], views[0])                           # round again, never into the runs
        a.scen_key("W")
        self.assertEqual(st["what"], views[-1])
        a.scen_action("run:%d" % st["_plan"].runs[1])
        a.scen_key("w")                                                  # from a run: the row's first
        self.assertEqual((st["what"], st["run"]), (views[0], None))

    def test_the_runs(self):
        a = ready_scen()
        st = a.scen_state
        runs = st["_plan"].runs
        a.scen_key("e")
        self.assertEqual((st["what"], st["run"]), ("run", runs[0]))      # the newest first
        a.scen_key("e")
        self.assertEqual(st["run"], runs[1])
        a.scen_key("E")
        a.scen_key("E")
        self.assertEqual(st["run"], runs[-1])                            # round the other way
        a.scen_action("view:chance")
        a.scen_key("E")
        self.assertEqual(st["run"], runs[-1])

    def test_the_view(self):
        a = ready_scen()
        st = a.scen_state
        st["span"], st["lat"], st["lon"] = SC.LOCAL, None, None
        a.scen_key("a")
        self.assertEqual((st["span"], st["lat"]), (SC.REGION, None))
        a.scen_key("a")
        self.assertEqual((st["span"], (st["lat"], st["lon"])), (SC.COUNTRY, SC.COUNTRY_CENTER))
        a.scen_key("a")
        self.assertEqual((st["span"], st["lat"]), (SC.LOCAL, None))
        st["span"] = 900                                                 # none of the three: Local
        a.scen_key("a")
        self.assertEqual(st["span"], SC.LOCAL)

    def test_info_and_the_keys_still_there(self):
        a = ready_scen()
        self.assertTrue(a.scen_key("I"))
        self.assertEqual(a.infos, ["scenarios"])
        a.scen_action("info")
        self.assertEqual(a.infos, ["scenarios", "scenarios"])
        for k in ("t", "o", "i", "n", "d", "c", "+", "-", "v", "V"):
            self.assertTrue(a.scen_key(k), k)
        self.assertFalse(a.scen_key("x"))
        self.assertFalse(a.scen_key("A"))

    def test_the_toolbox_shows_its_keys(self):
        a = ready_scen()
        for W, H in ((193, 53), (110, 40)):
            words = S4.side_words(a.draw(W, H))
            for pat in (r"Outlook .*\bg\b", r"Scenario\s+↑ ↓", r"Show\s+w\b", r"Runs\s+e\b", r"Colors\s+t\b",
                        r"At home .*← →", r"Area\s+\+ −", r"View\s+a\b", r"Center\s+c\b", r"Counties o\b",
                        r"Roads i\b", r"Towns n\b", r"Home ring d\b", r"Info…\s+I\b"):
                self.assertRegex(words, pat, (W, H))

    def test_plain_text_keys(self):
        a = ScenApp(gmode="ascii")
        a.draw()
        words = S4.side_words(a.draw(110, 40))
        self.assertRegex(words, r"up/down")
        self.assertRegex(words, r"left/right")
        self.assertRegex(words, r"Area\s+\+ -")
        self.assertRegex(words, r"\[x\] Counties o")
        # arrows would read as ^ v < > in plain text, keys of their own: the keys are words there
        self.assertFalse(set("↑↓←→−") & set(words), words)


# ---------------------------------------------------------------------------- Maps
class TestMapKeys(unittest.TestCase):
    def test_each_row_has_its_key(self):
        self.assertEqual(sorted(MS.GROUP_KEYS.values()), sorted(g for g, _k in ndfd.GROUPS))
        taken = set(MS.LAYER_KEYS) | {"m", "M", "c", "a", "I", "+", "-", " "}
        self.assertFalse(taken & set(MS.GROUP_KEYS))

    def test_a_row_key_steps_along_its_row(self):
        a = MapsApp()
        a.draw()
        temp = dict(ndfd.GROUPS)["Temp"]
        a.maps_state["element"] = "chance"
        a.maps_key("T")
        self.assertEqual(a.maps_state["element"], temp[0])               # the row's first
        a.maps_key("T")
        self.assertEqual(a.maps_state["element"], temp[1])               # then along it
        a.maps_key("P")
        self.assertEqual(a.maps_state["element"], "chance")              # the Precip row's last shown
        a.maps_key("P")
        self.assertEqual(a.maps_state["element"], "amount")
        a.maps_key("T")
        self.assertEqual(a.maps_state["element"], temp[1])               # back to the Temp row's last
        for _ in range(len(temp) - 1):
            a.maps_key("T")
        self.assertEqual(a.maps_state["element"], temp[0])               # round the row
        for key, group in MS.GROUP_KEYS.items():
            a.maps_key(key)
            self.assertIn(a.maps_state["element"], dict(ndfd.GROUPS)[group], key)

    def test_the_view_roads_and_info(self):
        a = MapsApp()
        a.draw()
        st = a.maps_state
        st["span"], st["lat"], st["lon"] = MP.LOCAL, None, None
        a.maps_key("a")
        self.assertEqual((st["span"], st["lat"]), (MP.REGION, None))
        a.maps_key("a")
        self.assertEqual(st["span"], ndfd.REGION["conus"][4])
        self.assertEqual((st["lat"], st["lon"]), ndfd.REGION["conus"][3])
        a.maps_key("a")
        self.assertEqual((st["span"], st["lat"]), (MP.LOCAL, None))
        before = a.cfg["maps_roads"]
        a.maps_key("d")
        self.assertNotEqual(a.cfg["maps_roads"], before)
        self.assertTrue(a.maps_key("I"))
        self.assertEqual(a.infos, ["maps"])

    def test_the_toolbox_shows_its_keys(self):
        a = MapsApp()
        for W, H in ((193, 53), (110, 40)):
            words = M4.side_text(a.draw(W, H))
            flat = re.sub(r"\s+", " ", " ".join(t.strip().strip("│|").strip() for t in words))
            for pat in (r"Map\s+m M", r"Temp\s+T\b", r"Precip\s+P\b", r"Sky\s+S\b", r"Wind\s+W\b",
                        r"Moisture\s+H\b", r"Alerts\s+A\b", r"View\s+a\b", r"Center\s+c\b", r"Roads d\b",
                        r"Values n\b", r"Info…\s+I\b"):
                self.assertRegex(flat, pat, (W, H))


# ---------------------------------------------------------------------------- Radar
class TestRadarKeys(unittest.TestCase):
    def test_no_key_does_two_things(self):
        for layout in (2, 3):
            keys = [k for row in RA.RADAR_ACTIONS for k in row[layout]]
            dup = sorted({k for k in keys if keys.count(k) > 1})
            self.assertEqual(dup, [], layout)

    def test_the_new_keys(self):
        km = RadarApp().radar_keymap()
        for k, action in (("[", "loop:-"), ("]", "loop:+"), (";", "speed:-"), ("'", "speed:+"), (":", "delay:-"),
                          ('"', "delay:+"), ("#", "frames:cycle"), (KEY_PPAGE, "archive:-1d"),
                          (KEY_NPAGE, "archive:+1d"), ("g", "site:auto"), ("T", "tracks:cycle"),
                          ("%", "opacity:cycle"), ("b", "basemap:next"), ("B", "basemap:prev"), ("!", "alert:next"),
                          ("f", "card:placefiles"), ("*", "card:data"), ("I", "info"), ("i", "guide")):
            self.assertEqual(km.get(k), action, k)
        wasd = RadarApp(radar_keys="wasd").radar_keymap()
        for k, action in ((",", "loop:-"), (".", "loop:+"), ("b", "site:auto"), ("z", "basemap:next"),
                          ("B", "basemap:prev"), ("\\", "alert:next"), ("!", "card:alerts"), ("I", "info")):
            self.assertEqual(wasd.get(k), action, k)

    def test_keys_of_your_own_for_the_rest(self):
        names = [RA.key_name(k) for k in (KEY_PPAGE, KEY_NPAGE)]
        self.assertEqual(names, ["PgUp", "PgDn"])
        self.assertEqual([RA._key_from_name(n) for n in names], [KEY_PPAGE, KEY_NPAGE])
        app = RadarApp(radar_keymap={"archive:now": "N", "card:markers": "F9"})
        km = app.radar_keymap()
        self.assertEqual(km["N"], "archive:now")
        self.assertEqual(km[RA.KEY_F[9]], "card:markers")
        for action in ("archive:-10m", "archive:+10m", "archive:now", "archive:set", "card:markers"):
            self.assertIn(action, RA.ACTION_NAMES)

    def test_panes_go_through_two_stacked(self):
        a = RadarApp()
        seen = []
        for _ in range(4):
            a.radar_action("panes:cycle")
            seen.append((a.radar_state["panes"], a.cfg.get("radar_pane_stack")))
        self.assertEqual(seen, [(2, "off"), (2, "on"), (4, "on"), (1, "on")])

    def test_opacity_and_frames_go_round(self):
        a = RadarApp(radar_opacity=100, radar_frames=20)
        seen = []
        for _ in range(8):
            a.radar_key("%")
            seen.append(a.cfg["radar_opacity"])
        self.assertEqual(seen, [90, 80, 70, 60, 50, 40, 30, 100])
        seen = []
        for _ in range(6):
            a.radar_key("#")
            seen.append(a.cfg["radar_frames"])
        self.assertEqual(seen, [30, 40, 60, 10, 15, 20])
        a.cfg["radar_frames"] = 12
        a.radar_key("#")
        self.assertEqual(a.cfg["radar_frames"], 15)

    def test_the_loop_keys(self):
        a = RadarApp(radar_loop_min=30, radar_loop_speed=5, radar_loop_delay=2500)
        a.radar_key("]")
        a.radar_key(";")
        a.radar_key('"')
        self.assertEqual((a.cfg["radar_loop_min"], a.cfg["radar_loop_speed"], a.cfg["radar_loop_delay"]),
                         (45, 3, 3000))
        a.radar_key("[")
        self.assertEqual(a.cfg["radar_loop_min"], 30)

    def test_the_background_back_and_forth(self):
        a = RadarApp(radar_basemap="classic", radar_map_url="")
        a.radar_key("b")
        self.assertEqual(a.cfg["radar_basemap"], "imagery")              # one pane: the setting itself
        a.radar_key("B")
        a.radar_key("B")
        self.assertEqual(a.cfg["radar_basemap"], "osm")                  # no address: no background of your own
        a.radar_key("b")
        self.assertEqual(a.cfg["radar_basemap"], "classic")
        a.radar_state.update(panes=2, pane=1)
        a.radar_key("b")                                                 # the second pane's own
        self.assertEqual(ui.pane_value(a, 1, "basemap"), "imagery")
        self.assertEqual((a.cfg["radar_basemap"], ui.pane_value(a, 0, "basemap")), ("classic", "classic"))
        self.assertIn("Pane 2 background", a.flashes[-1])
        a.radar_action("pbase:next")                                     # the Style row does the same
        self.assertEqual(ui.pane_value(a, 1, "basemap"), "topo")
        b = RadarApp(radar_basemap="osm", radar_map_url="https://tiles.example/{z}/{x}/{y}.png")
        b.radar_key("b")
        self.assertEqual(b.cfg["radar_basemap"], "custom")

    def test_tracks(self):
        a = RadarApp()
        st = a.radar_state
        st.update(cells=False, past=True, fcst=True)
        seen = []
        for _ in range(3):
            a.radar_key("T")
            seen.append((st["past"], st["fcst"]))
        self.assertEqual(seen, [(True, False), (False, True), (True, True)])
        self.assertTrue(st["cells"])                                     # the tracks come on to show it

    def test_next_alert_in_view(self):
        a = RadarApp()
        st = a.radar_state
        a.radar_key("!")
        self.assertEqual(a.flashes[-1], "No alerts in view")
        st["_alert_gos"] = [("go:33.1000,-97.2000", "Tornado Warning, 20 mi NW"),
                            ("go:32.5000,-96.4000", "Severe Thunderstorm Warning, covers you")]
        a.radar_key("!")
        self.assertEqual((st["lat"], st["lon"]), (33.1, -97.2))
        self.assertTrue(a.flashes[-1].startswith("Alert 1 of 2: Tornado Warning"))
        a.radar_key("!")
        self.assertEqual((st["lat"], st["lon"]), (32.5, -96.4))
        a.radar_key("!")
        self.assertEqual((st["lat"], st["lon"]), (33.1, -97.2))          # round again

    def test_a_day_in_the_archive(self):
        a = RadarApp()
        st = a.radar_state
        a.radar_key(KEY_NPAGE)                                           # live: nothing later than now
        self.assertFalse(st.get("archive"))
        a.radar_key(KEY_PPAGE)
        self.assertTrue(st["archive"])
        t = st["atime"]
        self.assertAlmostEqual(t, time.time() - 86400, delta=5)
        a.radar_key(KEY_PPAGE)
        self.assertEqual(st["atime"], t - 86400)
        a.radar_key(KEY_NPAGE)
        self.assertEqual(st["atime"], t)

    def test_cards_info_and_auto(self):
        a = RadarApp()
        opened = []
        a.open_card = lambda name, *x, **kw: opened.append(name)
        a.radar_key("I")
        self.assertEqual(a.infos, ["radar"])
        a.radar_key("i")
        self.assertEqual((a.guide, a.guide_kind), (0, "radar"))
        a.radar_key("g")
        self.assertTrue(a.radar_state.get("auto") or any("Auto" in f for f in a.flashes))

    def test_the_toolbox_shows_its_keys(self):
        for layout, length, auto, style in (("skydrop", "[ ]", "Auto g", "b"), ("wasd", ", .", "Auto b", "z")):
            a = RadarApp(radar_keys=layout)
            lines, _hits = screens2.toolbox(a, a.model, None, 44, R4.LOC, compact=False)
            side, _where = ui.cardify(lines, 46, False)
            flat = "\n".join(R4.text_of(ln) for ln in side)
            for pat in (r"Length\s+" + re.escape(length), r"Speed\s+; '", r'Pause\s+: "', r"Frames\s+#",
                        r"Style\s+" + style + r"\b", r"Opacity\s+%", r"Panes\s+v\b", r"Info…\s+I\b", r"Guide\s+i\b",
                        r"Forecast T\b", re.escape(auto), r"Placefiles…\s+f\b", r"Data…\s+\*"):
                self.assertRegex(flat, pat, layout)

    def test_the_archive_rows_show_their_keys(self):
        a = RadarApp()
        a.radar_state.update(archive=True, atime=time.time() - 86400)
        lines, _hits = screens2.toolbox(a, a.model, None, 44, R4.LOC, compact=False)
        side, _where = ui.cardify(lines, 46, False)
        flat = "\n".join(R4.text_of(ln) for ln in side)
        self.assertRegex(flat, r"−1d\s+PgUp")
        self.assertRegex(flat, r"\+1d\s+PgDn")
        self.assertRegex(flat, r"When\s+\{ \}")


class TestNarrowToolbox(unittest.TestCase):
    """Windows under about 168 columns have no caption column: the keys mustn't cost lines."""

    def radar(self, **st):
        a = RadarApp()
        a.radar_state.update(st)
        lines, _hits = screens2.toolbox(a, a.model, None, 32, R4.LOC, compact=True)
        side, _where = ui.cardify(lines, 34, False)
        return [R4.text_of(ln) for ln in side]

    def test_radar(self):
        rows = self.radar(playing=True)
        flat = "\n".join(rows)
        self.assertRegex(flat, r"Source m\s+Site\s+Mosaic")                 # one line
        self.assertRegex(flat, r"Elevation\s+degrees\s+e\b")                 # the tilt key in the title
        self.assertNotRegex(flat, r"Tilt")
        at = next(i for i, r in enumerate(rows) if "Play Spc" in r)          # its key would push ▶| on alone:
        self.assertEqual(rows[at].strip("│ ").strip(), "Play Spc")             # the caption on a line of its own
        self.assertIn("|◀", rows[at + 1])
        self.assertIn("▶|", rows[at + 1])
        switches = [r for r in rows if r.count("■") + r.count("□") == 2]
        self.assertGreaterEqual(len(switches), 5)                             # two columns of switches
        self.assertTrue(any("■ Tracks a" in r and "■ Past T" in r for r in rows))

    def test_maps_and_scenarios(self):
        out = M4.side_text(MapsApp().draw(110, 40))
        self.assertTrue(any("Values n" in r and "Isotherms i" in r for r in out))
        at = next(i for i, r in enumerate(out) if "Moisture H" in r)
        self.assertIn("Dew pt", out[at] + out[at + 1])
        self.assertIn("Humidity", out[at] + out[at + 1])
        a = ready_scen()
        words = [S4.text(ln) for ln in a.draw(110, 40)["side"]]
        self.assertTrue(any(re.search(r"Show w W\s+Latest", r) for r in words), words)

    def test_caption_alone(self):
        chips = [(lab, "opt", "x") for lab in ("Alpha", "Bravo", "Charlie")]
        self.assertFalse(ui.caption_alone("Pick", "k", chips, 40))            # it all fits
        self.assertFalse(ui.caption_alone("Pick", "", chips, 20))             # no key
        width = len(ui.buttons([("Pick", "lbl", None)] + chips, 99)[0][0]) and \
            sum(len(t) for t, _s in ui.buttons([("Pick", "lbl", None)] + chips, 99)[0][0])
        self.assertTrue(ui.caption_alone("Pick", "k", chips, width))          # only the key would wrap it
        self.assertEqual(text(ui.caption_line("Pick", "k")), "  Pick k")


# ---------------------------------------------------------------------------- the info card
def blank(screen):
    """An app with nothing on its screen yet."""
    return types.SimpleNamespace(gmode="blocks", images=types.SimpleNamespace(art="sextants"), color_mode="truecolor",
                                 term=None, fmt=None, radar_state={}, maps_state={}, scen_state={}, layout={},
                                 last_radar=None)


class TestInfoCard(unittest.TestCase):
    def test_every_screen_has_one(self):
        for screen in ("radar", "maps", "scenarios"):
            secs = techinfo.info_sections(blank(screen), screen)
            heads = [h for h, _rows in secs]
            self.assertEqual(heads[0], "On screen now")
            self.assertEqual(heads[-1], "Pictures in this terminal")
            self.assertGreaterEqual(len(heads), 4, screen)
            self.assertTrue(all(rows for _h, rows in secs), screen)
            self.assertIn(screen, techinfo.TITLES)

    def test_what_each_says(self):
        words = {s: " ".join(h + " " + " ".join(t + " " + w for t, w in rows)
                             for h, rows in techinfo.info_sections(blank(s), s))
                 for s in ("radar", "maps", "scenarios")}
        for w in ("Level 3", "ICD 2620001", "Level 2", "Archive II", "unidata-nexrad-level3", "MRMS", "TIGERweb",
                  "Web Mercator", "mesh transform"):
            self.assertIn(w, words["radar"])
        for w in ("NDFD", "digital.weather.gov", "WMS", "color tables", "Isotherms"):
            self.assertIn(w, words["maps"])
        for w in ("HRRR", "noaa-hrrr-bdp-pds", "GRIB2", "range requests", "REFC", "numpy", "Time-lagged"):
            self.assertIn(w, words["scenarios"])
        for s, w in words.items():
            self.assertIn("block characters: Unicode sextants, 2 by 3 pixels a cell, 24-bit color", w, s)

    def test_what_is_on_screen_now(self):
        a = ready_scen()
        rows = dict(techinfo.scenarios_now(a))
        self.assertIn("Runs", rows)
        self.assertRegex(rows["File"], r"^hrrr\.\d{8}/conus/hrrr\.t\d\dz\.wrfsfcf\d\d\.grib2")
        m = MapsApp()
        m.draw()
        rows = dict(techinfo.maps_now(m))
        nd = ndfd.ELEMENT[m.maps_state["element"]][1]
        self.assertIn(f"ndfd.conus.{nd}", rows["Map"])
        self.assertIn("Valid", rows)
        self.assertEqual(techinfo.radar_now(blank("radar")), [("", "Nothing is drawn yet.")])

    def test_a_broken_screen_still_opens_the_card(self):
        broken = blank("maps")
        broken.maps_state = {"element": "high", "_times": [(1.0, 2.0)], "_sel": 0}
        broken.fmt = types.SimpleNamespace(dtime=lambda t: 1 / 0)
        secs = techinfo.info_sections(broken, "maps")
        self.assertEqual(secs[0][0], "On screen now")

    def test_lines_fit_and_plain_text_is_ascii(self):
        for screen in ("radar", "maps", "scenarios"):
            for width in (46, 80, 108):
                lines = techinfo.info_lines(blank(screen), screen, width)
                self.assertTrue(all(len(text(ln)) <= width for ln in lines), (screen, width))
                plain = techinfo.info_lines(blank(screen), screen, width, ascii_only=True)
                bad = {ch for ln in plain for ch in text(ln) if ord(ch) > 127}
                self.assertEqual(bad, set(), (screen, width))

    def test_the_card_over_the_screen(self):
        class Canvas:
            def __init__(self):
                self.rows = {}

            def put(self, y, x, segs, maxw=None):
                self.rows[y] = self.rows.get(y, "") + text(segs)

        ns = blank("maps")
        ns.ascii, ns.guide, ns.guide_kind = False, 0, "info:maps"
        cv = Canvas()
        AP.App.draw_guide(ns, cv, 40, 110)
        flat = "\n".join(cv.rows[y] for y in sorted(cv.rows))
        self.assertIn("MAPS: DATA AND TECHNOLOGY", flat)
        self.assertIn("I or Esc closes", flat)
        self.assertIn("ON SCREEN NOW", flat)
        ns.guide_kind = "radar"
        ns.guide_keys = lambda: []
        cv = Canvas()
        AP.App.draw_guide(ns, cv, 40, 110)
        self.assertIn("RADAR GUIDE", "\n".join(cv.rows.values()))

    def test_the_keys_that_close_it(self):
        for k in ("I", "i", KEY_ESC, "q"):
            ns = types.SimpleNamespace(guide=0, term=types.SimpleNamespace(size=lambda: (110, 40)))
            AP.App.guide_key(ns, k)
            self.assertIsNone(ns.guide, k)

    def test_the_radar_guide_tells_of_it(self):
        flat = "\n".join(text(ln) for ln in guide.guide_lines(100, False, []))
        self.assertIn("data and technology card", flat)
        self.assertIn("Row keys", flat)


# ---------------------------------------------------------------------------- the help and the app
def app_for_keys(screen, speaking=False):
    """Just enough of the app for _on_event's way to a screen's keys."""
    a = AP.App.__new__(AP.App)
    a.idx = AP.SCREEN_IDX[screen]
    a.local8s, a.prompt, a.card, a.guide, a.help, a.alarm = None, None, None, None, False, None
    a.guide_kind = "radar"
    a.settings = types.SimpleNamespace(capturing=False, card=None, crt_key=lambda k: False)
    a.renderer = types.SimpleNamespace(crt=types.SimpleNamespace(on=False))
    skips = []
    a.speech = types.SimpleNamespace(active=speaking, skip=skips.append, stop=lambda: None)
    a.skips = skips
    a.cfg = R4.config()
    a.radar_state = {"span": 120, "lat": None, "lon": None, "panes": 1, "pane": 0}
    a.flashes = []
    a.flash = lambda msg, secs=3.5: a.flashes.append(msg)
    a.save_cfg = lambda *keys: None
    a.model, a.radar = {"loc": dict(R4.LOC)}, None
    a.term = types.SimpleNamespace(size=lambda: (110, 40))
    return a


class TestHelpAndApp(unittest.TestCase):
    def test_reading_aloud_keeps_its_sentence_keys(self):
        a = app_for_keys("radar", speaking=True)
        a.cfg["radar_loop_min"] = 30
        self.assertTrue(a._on_event("]"))
        self.assertEqual(a.skips, [1])                                   # the next sentence
        self.assertEqual(a.cfg["radar_loop_min"], 30)                    # the loop waits
        b = app_for_keys("radar")
        b.cfg["radar_loop_min"] = 30
        b._on_event("]")
        self.assertEqual(b.cfg["radar_loop_min"], 45)
        self.assertEqual(b.skips, [])

    def test_info_opens_on_each_screen(self):
        for screen in ("radar", "maps", "scenarios"):
            a = app_for_keys(screen)
            a.maps_state, a.scen_state = MS.new_state(a.cfg), SS.new_state(a.cfg)
            a.maps, a.scen = None, None
            self.assertTrue(a._on_event("I"), screen)
            self.assertEqual((a.guide, a.guide_kind), (0, "info:" + screen))
            self.assertTrue(a._on_event("I"))
            self.assertIsNone(a.guide)

    def test_the_help_shows_this_screens_keys_first(self):
        rows = list(AP.HELP)
        for screen, group in (("radar", "Radar"), ("maps", "Maps"), ("scenarios", "Scenarios")):
            for W, H in ((110, 40), (193, 53), (80, 24)):
                body, bw = AP.help_body(rows, screen, W, H, "Drawing: kitty graphics")
                if W >= 110:                       # smaller, it scrolls (4.3.1)
                    self.assertLessEqual(len(body), H - 5)
                lines = [text(r) for r in body]
                self.assertTrue(all(len(ln) <= bw - 4 for ln in lines), (screen, W, H))
                starts = [i for i, ln in enumerate(lines) if ln.startswith(group)]
                self.assertTrue(starts, (screen, W, H))
                others = [i for i, ln in enumerate(lines) for g in ("Radar", "Maps", "Scenarios")
                          if g != group and ln.startswith(g)]
                self.assertTrue(all(starts[0] < i for i in others), (screen, W, H))
                if W >= 110:                                             # the screen's keys all there
                    need = " ".join(w for k, w in self.group_rows(rows, group))
                    got = re.sub(r"\s+", " ", " ".join(ln[18:].strip() for ln in lines))
                    for word in ("I the data and technology", "↑ ↓"):
                        if word in need:
                            self.assertIn(word, got, (screen, W, H))
        body, _bw = AP.help_body(rows, "radar", 193, 80, "")
        self.assertNotIn("Other screens' keys", " ".join(text(r) for r in body))

    @staticmethod
    def group_rows(rows, group):
        out, inside = [], False
        for k, w in rows:
            if k:
                inside = k == group
            if inside:
                out.append((k, w))
        return out


if __name__ == "__main__":
    unittest.main()
