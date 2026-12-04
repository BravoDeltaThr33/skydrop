"""4.1.1: the bars of the Maps screen's At home card (Temperatures at home, Highs at home and
the rest) stand apart: where the terminal draws pictures each bar is a picture of its own
(charts.bar_image), solid in its value's color and outlined in a darker shade of it, with a
strip of the card above and below; in characters each bar is a seven-eighths block (▇), a
little short of its row, so a thin gap runs between the bars; in ASCII they stay #.

Offline, with test_v410's made-up forecast."""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION  # noqa: E402
from skydrop import charts as C  # noqa: E402
from skydrop import mapscreen as MS  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.canvas import to_ascii  # noqa: E402
from skydrop.theme import blend  # noqa: E402

from test_v410 import HOME, drawn, make_view, read, text, utc_day  # noqa: E402

BG = (17, 34, 102)
GOLD = (250, 210, 90)


def home_card(v, times, values, width=40, sel=0):
    """The At home card's rows for made-up values at made-up times."""
    v.maps.point = lambda el, region, vt, lat, lon, home=False: (values[vt], 0)
    ctx = {"element": "temp", "region": "conus", "times": times, "sel": sel, "meta": None, "res": None}
    c = MS._Cards(v, width)
    MS.home_rows(v, c, v.maps_state, ctx, HOME[0], HOME[1], 10)
    return c.out


def hours(n):
    t0 = utc_day(1)
    return [(t0 + k * 3600, None) for k in range(n)]


# ---------------------------------------------------------------------------- the release
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 1, 1))

    def test_changelog_notes_readme_and_installers(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.1.1", log)
        entry = log.split("## 4.1.1", 1)[1].split("\n## ", 1)[0]
        for words in ("Maps", "outlined", "Temperatures at", "Tilix"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)
        self.assertIn(f"`skydrop-{VERSION}-windows.exe`", read("README.md"))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))


# ---------------------------------------------------------------------------- the picture
class TestBarPicture(unittest.TestCase):
    def test_solid_outlined_with_the_card_above_and_below(self):
        img = C.bar_image(0.5, GOLD, 140, 22, BG)
        self.assertEqual(img.size, (140, 22))
        line = blend(GOLD, (0, 0, 0), 0.5)
        # 22 pixels tall: a strip of 2 above and below, a 1-pixel outline
        for y in (0, 1, 20, 21):
            self.assertEqual(img.getpixel((10, y)), BG, y)
        self.assertEqual(img.getpixel((10, 2)), line)               # the top edge
        self.assertEqual(img.getpixel((10, 19)), line)              # the foot
        self.assertEqual(img.getpixel((0, 10)), line)               # the left end
        self.assertEqual(img.getpixel((69, 10)), line)              # the right end: half of 140
        self.assertEqual(img.getpixel((70, 10)), BG)
        self.assertEqual(img.getpixel((35, 10)), GOLD)              # solid inside

    def test_long_as_its_value(self):
        def length(frac, w=200):
            img = C.bar_image(frac, GOLD, w, 20, BG)
            return sum(1 for x in range(w) if img.getpixel((x, 10)) != BG)
        self.assertEqual(length(1.0), 200)
        self.assertEqual(length(0.25), 50)
        self.assertEqual(length(2.0), 200)                          # never past its room
        self.assertEqual(length(0.0), 5)                            # the least: an outline round a pixel
        self.assertEqual(length(-1.0), 5)

    def test_thicker_lines_on_bigger_cells(self):
        img = C.bar_image(1.0, GOLD, 100, 40, BG)               # 40 pixels: strips of 4, lines of 2
        line = blend(GOLD, (0, 0, 0), 0.5)
        col = [img.getpixel((50, y)) for y in range(40)]
        self.assertEqual(col[:4], [BG] * 4)
        self.assertEqual(col[4:7], [line, line, GOLD])
        self.assertEqual(col[33:36], [GOLD, line, line])
        self.assertEqual(col[36:], [BG] * 4)

    def test_tiny_cells_still_draw(self):
        img = C.bar_image(0.5, GOLD, 30, 4, BG)
        self.assertEqual(img.size, (30, 4))
        self.assertNotEqual(img.getpixel((2, 0)), BG)               # no room for strips: the whole row

    def test_bars_in_rows_under_each_other_never_touch(self):
        for h in (16, 18, 20, 22, 24, 28, 36):
            col = [C.bar_image(1.0, GOLD, 60, h, BG).getpixel((30, y)) for y in range(h)]
            over = next(y for y in range(h) if col[y] != BG)
            under = next(y for y in range(h) if col[h - 1 - y] != BG)
            self.assertGreaterEqual(over, 1, h)                     # the card's own color above
            self.assertGreaterEqual(under, 1, h)                    # and below
            self.assertGreaterEqual(over + under, 2 if h < 17 else 4, h)


# ---------------------------------------------------------------------------- the card
class TestAtHomeCard(unittest.TestCase):
    def test_pictures_where_the_terminal_draws_them(self):
        v = make_view()
        times = hours(5)
        values = {t: 50.0 + 5 * k for k, (t, _i) in enumerate(times)}
        out = home_card(v, times, values)
        slots = []
        for ln in out:
            pics = [(t, s) for t, s in ln if isinstance(s, tuple) and s and s[0] == "@img"]
            self.assertEqual(len(pics), 1, text(ln))
            slots.append(pics[0][1][1])
            self.assertNotIn("█", text(ln))
            self.assertNotIn("▇", text(ln))
        self.assertEqual(len(set(slots)), 5)                        # a picture for each row
        cols, rows, build = v.images.asked[slots[-1]]
        self.assertEqual(rows, 1)
        img = build("pixels", cols * 10, 22)
        self.assertEqual(img.size, (cols * 10, 22))
        card = tuple(v.theme.rgb("card_bg"))
        self.assertEqual(img.getpixel((5, 0)), card)                # the card above the bar
        self.assertNotEqual(img.getpixel((5, 11)), card)
        self.assertIsNone(build("blocks", cols, 1))
        # the warmest hour's bar reaches the end of its room, the coolest stays short
        first = v.images.asked[slots[0]][2]("pixels", cols * 10, 22)
        lit = lambda im: sum(1 for x in range(im.size[0]) if im.getpixel((x, 11)) != card)   # noqa: E731
        self.assertEqual(lit(img), cols * 10)
        self.assertLess(lit(first), lit(img) / 2)

    def test_characters_leave_a_gap_between_rows(self):
        for gmode in ("sextants", "halves"):
            v = make_view(gmode)
            times = hours(4)
            values = {t: 60.0 + 3 * k for k, (t, _i) in enumerate(times)}
            out = home_card(v, times, values)
            for ln in out:
                s = text(ln)
                self.assertIn("▇", s, gmode)
                self.assertNotIn("█", s, gmode)
                self.assertFalse(any(isinstance(st, tuple) and st and st[0] == "@img" for _t, st in ln))

    def test_ascii_keeps_hashes(self):
        v = make_view("ascii", ascii_only=True)
        times = hours(3)
        out = home_card(v, times, {t: 70.0 + k for k, (t, _i) in enumerate(times)})
        for ln in out:
            s = text(ln)
            self.assertIn("#", s)
            self.assertNotIn("▇", s)
            self.assertTrue(all(to_ascii(ch) != "?" for ch in s if ord(ch) >= 128), s)   # drawn plain

    def test_rows_keep_their_width(self):
        for gmode in ("kitty", "sextants"):
            for width in (30, 40, 46):
                v = make_view(gmode)
                times = hours(6)
                out = home_card(v, times, {t: 40.0 + 7 * k for k, (t, _i) in enumerate(times)}, width=width)
                for ln in out:
                    self.assertLessEqual(len(text(ln)), width - 1, (gmode, width))

    def test_no_bar_without_a_number(self):
        v = make_view()
        times = hours(3)
        out = home_card(v, times, {times[0][0]: None, times[1][0]: 61.0, times[2][0]: 62.0})
        self.assertFalse(any(isinstance(s, tuple) and s and s[0] == "@img" for _t, s in out[0]))
        self.assertTrue(any(isinstance(s, tuple) and s and s[0] == "@img" for _t, s in out[1]))

    def test_every_theme_on_the_screen(self):
        for name in T.THEMES:
            v = make_view(theme=name)
            out = drawn(v, 120, 40)
            side = out.get("side") or []
            rows = [ln for ln in side if "°" in text(ln) and any(isinstance(s, tuple) and s and s[0] == "@img"
                                                                 for _t, s in ln)]
            self.assertGreaterEqual(len(rows), 4, name)
            for ln in rows:                                         # inside the card: the card's fill round it
                pic = next(s for _t, s in ln if isinstance(s, tuple) and s and s[0] == "@img")
                self.assertEqual(pic[3], ("onpanel", "text"), name)


if __name__ == "__main__":
    unittest.main()
