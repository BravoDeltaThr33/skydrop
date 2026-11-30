"""4.0.1: the Radar tab's switches as they were before 4.0.0 (a green ■, no lines round
them), its buttons as blocks of their own with a thin outline drawn under their text where
the terminal shows kitty pictures there (ui.control's chip styles, theme.OUTLINED,
gfx.outline_picture, canvas.Outlines, Caps.under_text, the window's pictures below 0, the
test terminal's), the Now screen's humidity line as wide as before 4.0.0's hairline, and the
moved picture's edge filled when the map for it was ready while it was drawn
(RadarManager.preview)."""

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

from PIL import Image  # noqa: E402

from skydrop import VERSION, charts, gfx, radarcards, screens2, term, ui, window  # noqa: E402
from skydrop import radar as RD  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.canvas import Canvas, ImageRegistry, Outlines, Renderer  # noqa: E402
from skydrop.text import card  # noqa: E402

from test_v400 import FakeApp, toolbox, text_of  # noqa: E402

CHIPS = ("chipsel", "chipopt", "chipact", "chipna")


class Out:
    """A terminal the renderer writes to: what it was sent, and what it can do."""

    def __init__(self, family="ghostty"):
        self.writes = []
        self.caps = term.Caps()
        self.caps.kitty = True
        self.caps.kitty_z = True
        self.caps.truecolor = True
        self.caps.family = family
        self.caps.under_text = family in term.UNDER_TEXT

    def write(self, s):
        self.writes.append(s)

    def flush(self):
        pass

    def take(self):
        out, self.writes = "".join(self.writes), []
        return out


def kitty(out, action):
    """The kitty commands of one action in what was sent: [{key: value}]."""
    found = []
    for body in re.findall(r"\x1b_G([^;\x1b]*)", out):
        keys = dict(item.split("=", 1) for item in body.split(",") if "=" in item)
        if keys.get("a") == action:
            found.append(keys)
    return found


# ---------------------------------------------------------------------------- version
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 0, 1))

    def test_changelog_readme_and_notes(self):
        def read(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
                return fh.read()
        log = read("CHANGELOG.md")
        self.assertIn("## 4.0.1", log)
        entry = log.split("## 4.0.1", 1)[1].split("\n## ", 1)[0]
        for words in ("Switches", "green", "Buttons", "outline", "Tilix", "Humidity", "two pixels"):
            self.assertIn(words, entry)
        readme = read("README.md")
        self.assertNotIn("outlined in its lettering's color", readme)
        self.assertIn("In kitty, Ghostty and the\nWindows window each chip and key in it is a block of its own", readme)
        notes = read("release", "release-notes.md")
        self.assertNotIn("hairline", notes)
        self.assertIn("thin, smooth\n  outline", notes)


# ---------------------------------------------------------------------------- switches as before
class TestSwitches(unittest.TestCase):
    def test_a_check_box_and_a_name_the_box_green(self):
        self.assertEqual(ui.control("Smooth", "on"), [("■", "tgonmk"), (" Smooth", "tgon")])
        self.assertEqual(ui.control("Smooth", "off"), [("□", "tgoffmk"), (" Smooth", "tgoff")])
        self.assertEqual(ui.control("Smooth", "on", ascii_only=True), [("[x]", "tgonmk"), (" Smooth", "tgon")])
        self.assertEqual(ui.control("Smooth", "off", ascii_only=True), [("[ ]", "tgoffmk"), (" Smooth", "tgoff")])
        for name in T.THEMES:
            th = T.Theme(name)
            self.assertEqual(th.spec("tgonmk")[0], th.pal["good"], name)

    def test_no_lines_round_any_control(self):
        for kind in ("sel", "opt", "na", "act", "on", "off", "val", "lbl", "dis"):
            for asc in (False, True):
                for text, style in ui.control("REF", kind, asc):
                    self.assertNotIn("▏", text)
                    self.assertNotIn("▕", text)
                    for name in T.THEMES:
                        attrs, a16 = T.Theme(name).spec(style)[2], T.Theme(name).spec(style)[5]
                        self.assertFalse(set("uo") & set(attrs + a16), (kind, style, name))
        for gone in ("boxsel", "boxopt", "boxact", "boxna", "boxon", "boxoff"):
            self.assertNotIn(gone, T.STYLE_SPECS)

    def test_switches_in_columns_of_one_width(self):
        lay = ["Tracks", "Past", "Forecast", "Warnings", "Cities", "Temps", "Range", "Sites", "Markers", "Placefiles"]
        lines, hits = ui.buttons([(lab, "on" if k % 4 else "off", f"t:{lab}") for k, lab in enumerate(lay)], 43,
                                 grid=3)
        self.assertEqual(len(lines), 4)
        starts = sorted({x0 for _r, x0, _x1, _a in hits})
        self.assertEqual(len(starts), 3)
        self.assertEqual(starts[1] - starts[0], starts[2] - starts[1])       # one width for every column
        self.assertEqual(starts[1] - starts[0], len("■ Placefiles") + 2)

    def test_the_toolbox_switches(self):
        out, hits = toolbox(FakeApp())
        styles = {sty for ln in out for _t, sty in ln}
        self.assertTrue({"tgonmk", "tgon"} <= styles or {"tgoffmk", "tgoff"} <= styles)


# ---------------------------------------------------------------------------- buttons
class TestButtons(unittest.TestCase):
    def test_chips_padded_in_their_own_styles(self):
        want = {"sel": "chipsel", "opt": "chipopt", "na": "chipna", "act": "chipact", "dis": "chipna"}
        for kind, style in want.items():
            self.assertEqual(ui.control("REF", kind), [(" REF ", style)])
        self.assertEqual(set(T.OUTLINED), set(CHIPS))
        self.assertEqual(ui.control("90%", "val"), [("90%", "btnval")])
        self.assertEqual(ui.control("Speed", "lbl"), [("Speed", "btnlbl")])

    def test_they_look_as_the_chips_did(self):
        same = {"chipsel": "btnsel", "chipopt": "btnopt", "chipact": "btnact", "chipna": "btndis"}
        for name in T.THEMES:
            th = T.Theme(name)
            for new, old in same.items():
                self.assertEqual(th.spec(new), th.spec(old), (name, new))

    def test_the_toolbox_the_loop_keys_and_the_keys_card(self):
        app = FakeApp()
        out, hits = toolbox(app)
        chips = [(text_of(out[r])[x0:x1], {sty for t, sty in out[r]}) for r, x0, x1, a in hits
                 if not a.startswith("fold:") and a != "site:menu"]
        self.assertTrue(chips)
        line, keys = screens2.timeline_line(app, None, 120, 30)
        texts = [text_of(line)[x0:x1] for _r, x0, x1, _a in keys]
        self.assertEqual(texts, [" |◀ ", " ◀ ", " ▶ ", " ▶ ", " ▶| "])
        self.assertEqual({sty for _t, sty in line} & set(CHIPS), {"chipact"})
        app.radar_state["playing"] = True
        line, _keys = screens2.timeline_line(app, None, 120, 30)
        self.assertIn("chipsel", {sty for _t, sty in line})
        app.keys_of = lambda action: []
        row = radarcards.KeysCard(app).rows()[0]["cells"]
        self.assertEqual([(t, s) for t, s in row if s in CHIPS], [(" skydrop ", "chipsel"), (" WASD ", "chipopt")])


# ---------------------------------------------------------------------------- the outline picture
class TestOutlinePicture(unittest.TestCase):
    LINE, GAP = (120, 130, 200), (11, 22, 92)

    def test_a_rounded_line_inside_a_hair_of_background(self):
        img = gfx.outline_picture(50, 20, self.LINE, self.GAP, 1, 4)
        self.assertEqual((img.size, img.mode), ((50, 20), "RGBA"))
        px = img.load()
        for x in (10, 25, 40):
            self.assertEqual(px[x, 0], self.GAP + (255,))            # the hair of background, top and bottom
            self.assertEqual(px[x, 19], self.GAP + (255,))
            self.assertEqual(px[x, 1], self.LINE + (255,))           # the line inside it
            self.assertEqual(px[x, 18], self.LINE + (255,))
            self.assertEqual(px[x, 10][3], 0)                        # see-through inside
        for y in (6, 10, 14):
            self.assertEqual(px[0, y], self.GAP + (255,))
            self.assertEqual(px[1, y], self.LINE + (255,))
            self.assertEqual(px[48, y], self.LINE + (255,))
            self.assertEqual(px[49, y], self.GAP + (255,))
            self.assertEqual(px[2, y][3], 0)
        self.assertNotEqual(px[1, 1], self.LINE + (255,))            # its corners rounded
        self.assertEqual(px[1, 1][3], 255)                           # (the background round them)

    def test_wider_on_big_cells_and_none_too_small(self):
        img = gfx.outline_picture(80, 40, self.LINE, self.GAP, 2, 9)
        px = img.load()
        self.assertEqual([px[40, y][:3] for y in range(4)], [self.GAP, self.GAP, self.LINE, self.LINE])
        self.assertIsNone(gfx.outline_picture(5, 5, self.LINE, self.GAP, 1, 2))

    def test_without_a_known_background_the_hair_is_left_alone(self):
        img = gfx.outline_picture(50, 20, self.LINE, None, 1, 4)
        px = img.load()
        self.assertEqual(px[25, 0][3], 0)
        self.assertEqual(px[25, 1], self.LINE + (255,))


# ---------------------------------------------------------------------------- outlines on screen
class TestOutlines(unittest.TestCase):
    def chips_canvas(self, top=2):
        cv = Canvas(60, 12)
        lines, _hits = ui.buttons([(k, "sel" if k == "REF" else "opt", k) for k in ("REF", "VEL", "SRM", "SW")]
                                  + [("◀", "act", "a"), ("Smooth", "on", "s"), ("x", "na", "n")], 40)
        for i, ln in enumerate(lines):
            cv.put(top + i, 0, ln)
        return cv

    def test_each_button_found_switches_left_out(self):
        found = Outlines().find(self.chips_canvas())
        self.assertEqual([(y, x, n, st) for y, x, n, st, _b in found],
                         [(2, 2, 5, "chipsel"), (2, 8, 5, "chipopt"), (2, 14, 5, "chipopt"), (2, 20, 4, "chipopt"),
                          (2, 26, 3, "chipact"), (3, 2, 3, "chipna")])       # (it wraps)
        self.assertTrue(all(b == "text" for *_r, b in found))         # the background beside each
        inside = Canvas(30, 4)                                        # in a card: its panel styles
        for i, ln in enumerate(card("Product", [[("  ", "text"), (" REF ", "chipsel"), (" ", "text"),
                                                  (" VEL ", "chipopt")]], 30)):
            inside.put(i, 0, ln)
        found = Outlines().find(inside)
        self.assertEqual([(st, b) for _y, _x, _n, st, b in found],
                         [(("onpanel", "chipsel"), ("onpanel", "text")), (("onpanel", "chipopt"), ("onpanel", "text"))])

    def test_placed_under_the_text_once_each_and_moved_with_their_buttons(self):
        t = Out("ghostty")
        r = Renderer(t, T.Theme("midnight"), "truecolor", "kitty")
        self.assertIsNotNone(r.outlines)
        reg = ImageRegistry()
        r.present(self.chips_canvas(), reg, (10, 20))
        sent = t.take()
        sends, places = kitty(sent, "t"), kitty(sent, "p")
        self.assertEqual(len(places), 6)
        self.assertTrue(all(p["z"] == "-1" and p["r"] == "1" and p["C"] == "1" for p in places))
        self.assertEqual(sorted(int(p["c"]) for p in places), [3, 3, 4, 5, 5, 5])
        self.assertEqual(len(sends), 5)                       # VEL and SRM share a look: one picture
        self.assertTrue(all(600 <= int(s["i"]) < 900 for s in sends))
        r.present(self.chips_canvas(), reg, (10, 20))
        self.assertEqual(t.take(), "")                        # nothing changed: nothing sent
        r.present(self.chips_canvas(top=4), reg, (10, 20))   # moved two rows down
        sent = t.take()
        self.assertEqual((len(kitty(sent, "t")), len(kitty(sent, "p")), len(kitty(sent, "d"))), (0, 6, 6))
        r.present(Canvas(60, 12), reg, (10, 20))              # gone
        sent = t.take()
        self.assertEqual((len(kitty(sent, "p")), len(kitty(sent, "d"))), (0, 6))
        self.assertEqual((r.outlines.placed, r.outlines.uses), ({}, {}))
        r.present(self.chips_canvas(), reg, (10, 20))        # back: into the pictures held
        sent = t.take()
        self.assertEqual(len(kitty(sent, "p")), 6)
        self.assertTrue(all(600 <= int(s["i"]) < 606 for s in kitty(sent, "t")))

    def test_sent_again_after_the_screen_is_erased(self):
        t = Out("kitty")
        r = Renderer(t, T.Theme("weatherstar"), "truecolor", "kitty")
        reg = ImageRegistry()
        r.present(self.chips_canvas(), reg, (10, 20))
        t.take()
        r.invalidate()                                        # a full redraw drops every picture
        r.present(self.chips_canvas(), reg, (10, 20))
        sent = t.take()
        self.assertIn(gfx.KITTY_CLEAR_ALL, sent)
        self.assertEqual((len(kitty(sent, "t")), len(kitty(sent, "p"))), (5, 6))
        self.assertLess(sent.index(gfx.KITTY_CLEAR_ALL), sent.index("a=p"))

    def test_colors_from_the_theme(self):
        o = Outlines()
        for name in T.THEMES:
            th = T.Theme(name)
            line, gap = o.look(th, "chipopt", "text", True)
            self.assertEqual(line, T.blend(th.pal["chip"], th.pal["chip_text"], 0.45))
            self.assertEqual(gap, th.pal["bg"])
            line, _gap = o.look(th, "chipsel", "text", True)
            self.assertEqual(line, T.blend(th.pal["accent_bg"], th.pal["ink"], 0.45))
            line, gap = o.look(th, ("onpanel", "chipna"), ("onpanel", "text"), True)
            self.assertEqual((line, gap), (th.pal["faint"], th.pal["card_bg"]))
            o.colors.clear()
        th = T.Theme("midnight", "terminal", None)            # the terminal's own background, not known
        self.assertIsNone(o.look(th, "chipopt", "text", False)[1])

    def test_only_where_the_terminal_shows_them(self):
        for family in ("kitty", "ghostty", "window"):
            self.assertIsNotNone(Renderer(Out(family), T.Theme("midnight"), "truecolor", "kitty").outlines, family)
        for family in ("wezterm", "konsole", "vte", ""):
            self.assertIsNone(Renderer(Out(family), T.Theme("midnight"), "truecolor", "kitty").outlines, family)
        for mode in ("blocks", "sixel", "iterm", "ascii"):
            r = Renderer(Out("ghostty"), T.Theme("midnight"), "truecolor", mode)
            self.assertIsNone(r.outlines, mode)
        r = Renderer(Out("ghostty"), T.Theme("midnight"), "truecolor", "blocks")
        r.configure(graphics="kitty")
        self.assertIsNotNone(r.outlines)
        r.configure(graphics="blocks")
        self.assertIsNone(r.outlines)

    def test_only_in_truecolor(self):
        for mode, n in (("truecolor", 6), ("256", 0), ("16", 0)):
            t = Out("ghostty")
            r = Renderer(t, T.Theme("midnight"), mode, "kitty")
            r.present(self.chips_canvas(), ImageRegistry(), (10, 20))
            self.assertEqual(len(kitty(t.take(), "p")), n, mode)

    def test_a_problem_leaves_plain_chips(self):
        t = Out("ghostty")
        r = Renderer(t, T.Theme("midnight"), "truecolor", "kitty")
        reg = ImageRegistry()
        r.present(self.chips_canvas(), reg, (10, 20))
        t.take()

        def broken(*a, **k):
            raise ValueError("no")

        r.outlines.look = broken
        r.present(self.chips_canvas(top=3), reg, (10, 20))      # no crash: the outlines go
        self.assertIsNone(r.outlines)
        self.assertEqual(len(kitty(t.take(), "d")), 6)

    def test_none_under_the_tube(self):
        t = Out("ghostty")
        r = Renderer(t, T.Theme("midnight"), "truecolor", "kitty")
        reg = ImageRegistry()
        r.present(self.chips_canvas(), reg, (10, 20))
        t.take()
        out = []
        r.outlines.update(None, r.theme, (10, 20), out)        # what present() does with the CRT on
        self.assertEqual(len(kitty("".join(out), "d")), 6)

    def test_terminal_profiles(self):
        for fam, under in (("kitty", True), ("ghostty", True), ("window", True), ("wezterm", False),
                           ("vte", False), ("konsole", False), ("alacritty", False)):
            caps = term.Caps()
            caps.family = fam
            self.assertEqual(fam in term.UNDER_TEXT, under)
        self.assertTrue(window.window_caps((10, 20)).under_text)
        caps = term.Caps()
        term.apply_profile(caps, {"TERM": "xterm-ghostty", "TERM_PROGRAM": "ghostty"})
        self.assertTrue(caps.under_text)
        caps = term.Caps()
        term.apply_profile(caps, {"TERM": "xterm-256color", "VTE_VERSION": "7600"})
        self.assertFalse(caps.under_text)


# ---------------------------------------------------------------------------- the window
class TestWindowUnderText(unittest.TestCase):
    def setUp(self):
        from skydrop import paint, vt
        self.paint, self.vt = paint, vt

    def screen_with(self, z):
        p = self.paint.Painter("jetbrains", 12, 96)
        s = self.vt.Screen(6, 2, p.cell)
        cw, ch = p.cell
        s.feed("\x1b[48;2;0;0;160m\x1b[2J\x1b[H\x1b[38;2;255;255;255;1mWW")
        red = Image.new("RGBA", (2 * cw, ch), (255, 0, 0, 255))
        s.feed(gfx.kitty_transmit(650, red, None, True))
        s.feed("\x1b[1;1H" + gfx.kitty_place(650, 1, 2, 1, z))
        p.paint(s)
        return p, s

    def colors(self, p):
        cw, ch = p.cell
        img = p.snapshot()
        return {img.getpixel((x, y)) for x in range(2 * cw) for y in range(ch)}

    def test_below_0_under_the_letters(self):
        p, s = self.screen_with(-1)
        seen = self.colors(p)
        self.assertIn((255, 0, 0), seen)                      # over the background
        self.assertIn((255, 255, 255), seen)                  # the letters over it
        self.assertNotIn((0, 0, 160), seen)
        s.feed(gfx.kitty_delete_placement(650, 1))            # taken away: the background again
        p.paint(s)
        seen = self.colors(p)
        self.assertIn((0, 0, 160), seen)
        self.assertNotIn((255, 0, 0), seen)

    def test_above_0_over_them(self):
        p, _s = self.screen_with(1)
        self.assertEqual(self.colors(p), {(255, 0, 0)})


# ---------------------------------------------------------------------------- the test terminal
class TestHarness(unittest.TestCase):
    def test_the_screenshots_draw_them_under_the_text(self):
        from gfxharness import GfxTerm
        from harness import FONT
        if not os.path.exists(FONT):
            self.skipTest("the test terminal letters its pictures in DejaVu Sans Mono, as on Linux")
        t = GfxTerm(20, 4, "kitty", cell=(9, 18))
        self.assertTrue(t.caps.under_text)
        t.write("\x1b[48;2;0;0;160m\x1b[2J\x1b[H\x1b[38;2;255;255;255mWW")
        t.write(gfx.kitty_transmit(650, Image.new("RGBA", (18, 18), (255, 0, 0, 255)), None, True))
        t.write("\x1b[1;1H" + gfx.kitty_place(650, 1, 2, 1, -1))
        t.flush()
        self.assertEqual(len(t.under_pictures(9, 18)), 1)
        path = os.path.join(tempfile.mkdtemp(prefix="sd-shot-"), "s.png")
        img = t.snapshot(path)
        seen = {img.getpixel((x, y)) for x in range(18) for y in range(18)}
        self.assertIn((255, 0, 0), seen)
        self.assertIn((255, 255, 255), seen)
        self.assertNotIn((0, 0, 160), seen)
        self.assertNotEqual(img.getpixel((40, 9)), (255, 0, 0))   # not past the picture


# ---------------------------------------------------------------------------- the humidity line
class TestHumidityLine(unittest.TestCase):
    def test_as_wide_as_before_the_hairline(self):
        bg = (90, 90, 90)
        for cell_h in (20, 30):
            img = Image.new("RGB", (240, 100), bg)
            out = charts._line_over(img, [50.0] * 12, (0.0, 100.0), lambda v: (255, 40, 40), 12, 0, 240, 10, 90,
                                    cell_h, bg)
            for x in (5, 120, 200):
                touched = [y for y in range(100) if sum(abs(a - b) for a, b in zip(out.getpixel((x, y)), bg)) > 24]
                colored = [y for y in range(100) if out.getpixel((x, y))[0] > 160]
                self.assertEqual(len(colored), 2, (cell_h, x, colored))       # two pixels
                self.assertTrue(4 <= len(touched) <= 5, (cell_h, x, touched))  # and its darker edge
                self.assertTrue(all(abs(y - 50) <= 2 for y in touched))


# ---------------------------------------------------------------------------- the moved picture's edge
class TestPreviewFill(unittest.TestCase):
    def test_a_map_ready_before_the_moved_picture_is_kept_still_fills_it(self):
        from test_v319 import PieceServer
        for mode in ("pixels", "sextants"):
            m = RD.RadarManager(types.SimpleNamespace(http=PieceServer()))
            view = RD.View(32.8, -96.8, 120, 300, 200, mode=mode)
            lat, lon = view.from_px(view.w / 2 + 100, view.h / 2)
            moved = RD.View(lat, lon, 120, 300, 200, mode=mode)
            for v in (view, moved):
                m._basemap(v, {}, RD.Result(v), wait=20)
            old = RD.Result(view)
            old.frames = [(time.time(), Image.new("RGB", (view.w, view.h), (200, 0, 0)))]
            old.sig = "old"
            m.results[view.key()] = old
            want = m._want_standin

            def at_once(v):        # the map from pieces is done before preview() keeps its picture
                want(v)
                until = time.time() + 10
                while (m._standin is None or m._standin[0] != v.key() or m._standin_want is not None) \
                        and time.time() < until:
                    time.sleep(0.01)

            m._want_standin = at_once
            first = m.preview(moved)
            m._want_standin = want
            filled = m._compose_preview(moved, m._standin)
            self.assertEqual(first.sig, filled.sig, mode)          # filled at once
            self.assertIs(m.preview(moved), first, mode)          # and kept so
            self.assertFalse(first.unfilled, mode)


if __name__ == "__main__":
    unittest.main()
