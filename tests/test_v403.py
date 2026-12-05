"""4.0.3: the Hourly screen's Next 48 hours chart says how to read its rain columns. The
chance of precipitation has a 0 to 100% scale of its own at the right, in its color, a
tick at each step; the narrower, brighter columns (each hour's amount, the table's Amt)
are named in the key, drawn in proportion, and the wettest hours' amount is in a tag,
clear of the high and low; every tag stays inside the plot. In characters the rain
columns are two rows high with 100% at their top; in ASCII each row is named with its
range, and the rain row no longer carries the low temperature."""

import datetime as dt
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, gfx  # noqa: E402
from skydrop import charts as C  # noqa: E402
from skydrop import screens as SC  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402

from test_v310 import rows_of, view  # noqa: E402

UTC = dt.timezone.utc
H0 = int(dt.datetime(2026, 12, 2, 21, 0, tzinfo=UTC).timestamp())     # 3 PM in Dallas
W, H = 1152, 162                    # the chart in a 193 x 53 window, 9 x 18 pixel cells


def hours(n=48, temp=20.0, pop=0, rain=0.0, **kw):
    """n hours from H0; temp, pop and rain are a value or a function of the hour's index."""
    pick = (lambda v, i: v(i) if callable(v) else v)
    return [dict({"t": H0 + i * 3600, "temp": pick(temp, i), "feels": pick(temp, i), "pop": pick(pop, i),
                  "rain": pick(rain, i), "is_day": True, "src": "nws"}, **kw) for i in range(n)]


class Spy:
    """Records what the chart writes (gfx.draw_text), its tags (charts._tag, with the box each
    takes) and its rounded columns (ImageDraw.rounded_rectangle), while it draws: in this thread
    only, so a picture another test left drawing in the background isn't counted."""

    def __init__(self):
        self.texts, self.tags, self.rounded, self.lines = [], [], [], []

    def __enter__(self):
        self.real = (gfx.draw_text, C._tag, gfx.ImageDraw.ImageDraw.rounded_rectangle, C._line_mask)
        real_text, real_tag, real_round, real_mask = self.real
        me = threading.get_ident()

        def text(draw, xy, txt, fnt, fill, anchor="la", **kw):
            if threading.get_ident() == me:
                self.texts.append((txt, xy, fill, anchor))
            return real_text(draw, xy, txt, fnt, fill, anchor=anchor, **kw)

        def tag(d, xy, txt, *a, **kw):
            box = real_tag(d, xy, txt, *a, **kw)
            if kw.get("draw", True) and threading.get_ident() == me:
                self.tags.append((txt, box, kw.get("within")))
            return box

        def rounded(draw, xy, *a, **kw):
            if threading.get_ident() == me:
                self.rounded.append((tuple(xy), kw.get("fill")))
            return real_round(draw, xy, *a, **kw)

        def mask(size, pts, width):                 # the temperature line
            if threading.get_ident() == me:
                self.lines += list(pts)
            return real_mask(size, pts, width)
        gfx.draw_text, C._tag, gfx.ImageDraw.ImageDraw.rounded_rectangle, C._line_mask = text, tag, rounded, mask
        return self

    def __exit__(self, *exc):
        gfx.draw_text, C._tag, gfx.ImageDraw.ImageDraw.rounded_rectangle, C._line_mask = self.real

    def scale(self):
        return [(t, xy, fill) for t, xy, fill, anchor in self.texts if anchor == "lm"]

    def key(self):                                  # the names in the key, along the top
        return [t for t, xy, _fill, anchor in self.texts if anchor == "lt" and xy[1] <= 4 * 3]

    def amount_tags(self):
        return [(t, box) for t, box, _w in self.tags if t.endswith("/hr")]


def draw(rows, F=None, w=W, h=H, theme=None):
    theme = theme or T.Theme()
    with Spy() as spy:
        img = C.hourly_chart(rows, F or Fmt("imperial", UTC), w, h, theme.rgb("card_bg"), theme=theme)
    return img, spy


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---------------------------------------------------------------------------- version
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 0, 3))

    def test_changelog_and_notes(self):
        def read(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
                return fh.read()
        log = read("CHANGELOG.md")
        self.assertIn("## 4.0.3", log)
        entry = log.split("## 4.0.3", 1)[1].split("\n## ", 1)[0]
        for words in ("Hourly", "Next 48 hours", "0 to 100%", "Precip amount", "in/hr", "100%", "0-100%"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn("**Hourly**", notes)
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)
        readme = read("README.md")
        self.assertIn("0 to 100% scale at the right", readme)


# ---------------------------------------------------------------------------- the chance's own scale
class TestPercentScale(unittest.TestCase):
    def test_zero_to_a_hundred_at_the_right_in_the_rain_color(self):
        theme = T.Theme()
        _img, spy = draw(hours(pop=40), theme=theme)
        scale = spy.scale()
        self.assertEqual([t for t, _xy, _f in scale], ["0%", "25%", "50%", "75%", "100%"])
        pop = C.Ink(theme, theme.rgb("card_bg")).pop
        for _t, (x, _y), fill in scale:
            self.assertEqual(tuple(fill[:3]), pop)
            self.assertGreater(x, W * 3 * 0.9)                      # at the right, past the plot
        ys = [y for _t, (_x, y), _f in scale]
        self.assertEqual(ys, sorted(ys, reverse=True))              # 0% at the foot, 100% at the top
        steps = {round(a - b) for a, b in zip(ys, ys[1:])}
        self.assertLessEqual(max(steps) - min(steps), 3)            # evenly spaced (whole pixels)

    def test_the_temperatures_keep_the_left(self):
        _img, spy = draw(hours(temp=lambda i: 10 + i / 4, pop=60))
        left = [t for t, _xy, _f, anchor in spy.texts if anchor == "rm"]
        self.assertTrue(left)
        self.assertTrue(all(t.endswith("°") for t in left), left)  # (test_v311 reads these as degrees)

    def test_a_tiny_chart_marks_every_fifty(self):
        _img, spy = draw(hours(pop=40), w=600, h=30)
        self.assertEqual([t for t, _xy, _f in spy.scale()], ["0%", "50%", "100%"])

    def test_every_theme_and_metric(self):
        for name in ("weatherstar", "midnight", "retro8s", "star4000", "magnetic"):
            theme = T.Theme(name)
            for units in ("imperial", "metric"):
                img, spy = draw(hours(pop=lambda i: i * 2, rain=lambda i: i / 20), Fmt(units, UTC), theme=theme)
                self.assertEqual(img.size, (W, H))
                self.assertEqual(len(spy.scale()), 5, (name, units))

    def test_a_column_reaches_its_percent(self):
        # every hour 75%, the temperature level: the column's top sits at the 75% tick
        theme = T.Theme()
        img, spy = draw(hours(pop=75), theme=theme)
        y75 = dict((t, xy) for t, xy, _f in spy.scale())["75%"][1] / 3
        bg = theme.rgb("card_bg")
        x = W // 3

        def far(c):
            return sum(abs(a - b) for a, b in zip(c, bg))
        below = [far(img.getpixel((x, round(y75) + k))) for k in (3, 5, 8)]
        above = [far(img.getpixel((x, round(y75) - k))) for k in (3, 5)]
        self.assertTrue(all(v > 40 for v in below), (below, above))
        self.assertTrue(all(v < 25 for v in above), (below, above))


# ---------------------------------------------------------------------------- the amounts
class TestAmounts(unittest.TestCase):
    def test_the_key_names_the_amount_when_there_is_some(self):
        _img, spy = draw(hours(pop=60, rain=lambda i: 1.0 if 10 <= i < 16 else 0))
        self.assertEqual(spy.key(), ["Temperature", "Feels like", "Precip chance", "Precip amount"])
        _img, spy = draw(hours(pop=60, rain=0))
        self.assertEqual(spy.key(), ["Temperature", "Feels like", "Precip chance"])
        self.assertEqual(spy.amount_tags(), [])

    def test_the_wettest_hours_amount_in_a_tag_over_them(self):
        rain = lambda i: 2.0 if 20 <= i < 26 else 1.0 if 8 <= i < 14 else 0     # noqa: E731
        F = Fmt("imperial", UTC)
        _img, spy = draw(hours(pop=80, rain=rain), F)
        tags = spy.amount_tags()
        self.assertEqual([t for t, _b in tags], ["0.08 in/hr"])
        self.assertEqual(F.precip(2.0, False), "0.08")              # as the table's Amt column has it
        box = tags[0][1]
        middle = (box[0] + box[2]) / 2 / 3
        left, right = W * 0.03, W * 0.97                          # roughly the plot
        colw = (right - left) / 48
        self.assertLess(abs(middle - (left + 23 * colw)), colw * 2.5)   # over hours 20 to 25
        _img, spy = draw(hours(pop=80, rain=rain), Fmt("metric", UTC))
        self.assertEqual([t for t, _b in spy.amount_tags()], ["2.0 mm/hr"])

    def test_snow_counts_as_the_table_counts_it(self):
        rows = hours(pop=90, rain=0.0)
        for r in rows[30:36]:
            r["snow"] = 5.0
        _img, spy = draw(rows, Fmt("metric", UTC))
        self.assertEqual([t for t, _b in spy.amount_tags()], ["5.0 mm/hr"])

    def test_a_trace_draws_a_column_but_no_tag(self):
        _img, spy = draw(hours(pop=30, rain=lambda i: 0.06 if i < 10 else 0))
        self.assertEqual(spy.amount_tags(), [])                     # it would read 0.00 in/hr
        self.assertIn("Precip amount", spy.key())

    def amount_cores(self, rows):
        theme = T.Theme()
        ink = C.Ink(theme, theme.rgb("card_bg"))
        _img, spy = draw(rows, theme=theme)
        return [(xy[3] - xy[1]) / 3 for xy, fill in spy.rounded if fill == ink.amount + (205,)
                and xy[1] > 30 * 3]                                 # (the key's sample is at the top)

    def test_columns_in_proportion(self):
        cores = self.amount_cores(hours(pop=90, rain=lambda i: 2.0 if i < 6 else 1.0 if i < 12 else 0))
        self.assertEqual(len(cores), 12)
        self.assertAlmostEqual(cores[6] / cores[0], 0.5, delta=0.02)
        # below a tenth of an inch an hour the wettest isn't the full height
        full = self.amount_cores(hours(pop=90, rain=lambda i: 2.5 if i < 6 else 0))[0]
        self.assertAlmostEqual(cores[0] / full, 2.0 / 2.5, delta=0.02)
        # a wetter hour is that height, the rest in proportion to it
        wet = self.amount_cores(hours(pop=90, rain=lambda i: 10.0 if i < 6 else 5.0 if i < 12 else 0))
        self.assertAlmostEqual(wet[0], full, delta=0.5)
        self.assertAlmostEqual(wet[6] / wet[0], 0.5, delta=0.02)

    def test_the_least_still_shows(self):
        cores = self.amount_cores(hours(pop=40, rain=lambda i: 0.06 if i < 3 else 0))
        self.assertEqual(len(cores), 3)
        self.assertTrue(all(c >= 2.9 for c in cores), cores)


# ---------------------------------------------------------------------------- tags inside, apart
class TestTags(unittest.TestCase):
    def over_the_wettest(self, box, first=20, last=25):
        middle = (box[0] + box[2]) / 2 / 3
        left, right = W * 0.03, W * 0.97                          # roughly the plot
        colw = (right - left) / 48
        return left + first * colw - colw <= middle <= left + (last + 1) * colw + colw

    def test_the_amount_tag_keeps_clear_of_the_low(self):
        # a steady temperature puts the low halfway up, and its tag right where the wettest
        # hours' would be: the amount's goes over the line instead, still over its hours
        temp = lambda i: 9.8 if i == 22 else 10.0                        # noqa: E731
        rain = lambda i: 6.0 if 20 <= i < 26 else 0                      # noqa: E731
        _img, spy = draw(hours(temp=temp, pop=90, rain=rain))
        low = [b for t, b, _w in spy.tags if t.endswith("°")]
        amt = spy.amount_tags()
        self.assertTrue(low and amt)
        for b in low:
            self.assertFalse(overlap(b, amt[0][1]), (b, amt))
        self.assertTrue(self.over_the_wettest(amt[0][1]), amt)

    def test_the_amount_tag_keeps_off_the_line(self):
        # the cold, wet hours put the line right where the tag would be: it goes just over it
        temp = lambda i: 4.0 if 20 <= i < 26 else 12.0 + (i % 5)        # noqa: E731
        rain = lambda i: 0.4 if 20 <= i < 26 else 0                      # noqa: E731
        _img, spy = draw(hours(temp=temp, pop=90, rain=rain))
        (_t, box), = spy.amount_tags()
        self.assertTrue(self.over_the_wettest(box), box)
        on = [(x, y) for x, y in spy.lines if box[0] <= x <= box[2] and box[1] - 4 <= y <= box[3] + 4]
        self.assertEqual(on, [])
        flat = [y for x, y in spy.lines if box[0] <= x <= box[2]]
        self.assertLess(box[3], min(flat))                          # over the line, not under it

    def test_a_tag_on_its_own_stays_just_over_its_columns(self):
        rain = lambda i: 2.0 if 20 <= i < 26 else 0                      # noqa: E731
        theme = T.Theme()
        ink = C.Ink(theme, theme.rgb("card_bg"))
        _img, spy = draw(hours(temp=10.0, pop=90, rain=rain), theme=theme)   # the line halfway up
        (_t, box), = spy.amount_tags()
        tops = [xy[1] for xy, fill in spy.rounded if fill == ink.amount + (205,) and xy[1] > 30 * 3]
        self.assertAlmostEqual(box[3], min(tops) - 2 * 3, delta=1)  # its foot a hair over the columns
        self.assertTrue(self.over_the_wettest(box), box)

    def test_every_tag_inside_the_plot(self):
        # the high at the last hour, the low at the first, a new day near the end
        h0 = int(dt.datetime(2026, 12, 2, 2, 0, tzinfo=UTC).timestamp())
        rows = [dict(r, t=h0 + i * 3600) for i, r in enumerate(hours(temp=lambda i: i / 2, pop=50, rain=1.0))]
        _img, spy = draw(rows)
        self.assertGreaterEqual(len(spy.tags), 4)                  # the high, the low, two days, the amount
        for t, box, within in spy.tags:
            self.assertIsNotNone(within, t)
            self.assertGreaterEqual(box[0], within[0] - 0.01, t)
            self.assertLessEqual(box[2], within[1] + 0.01, t)
        right_edge = max(within[1] for _t, _b, within in spy.tags)
        x_scale = min(xy[0] for _t, xy, _f in spy.scale())
        self.assertLess(right_edge, x_scale)                        # the scale's labels are past the tags


# ---------------------------------------------------------------------------- in characters
class TestText(unittest.TestCase):
    def test_rain_rows_in_eighths(self):
        top, bottom = C.rain_rows([100, 50, 25, 0, None, 1, 75], 7, 2)
        self.assertEqual(top, "█     ▄")
        self.assertEqual(bottom, "██▄  ▁█")
        self.assertEqual(C.rain_rows([100, 50, 0], 3, 1), ["█▄ "])

    def F(self):
        return Fmt("imperial", UTC)

    def test_two_rows_with_their_scale_when_there_is_room(self):
        rows = hours(temp=lambda i: 10 + (i % 12), pop=lambda i: (i * 7) % 101)
        for height in (6, 7, 8, 9):
            lines = rows_of(C.hourly_text(rows, self.F(), 102, height))
            self.assertEqual(len(lines), height)
            self.assertTrue(lines[-3].startswith("100% "), lines)
            self.assertTrue(lines[-2].startswith("rain "), lines)
            self.assertIn("12a", lines[-1].replace("Thu", "12a"))
        for height in (4, 5):
            lines = rows_of(C.hourly_text(rows, self.F(), 102, height))
            self.assertEqual(len(lines), height)
            self.assertTrue(lines[-2].startswith("rain "), lines)
            self.assertNotIn("100%", "".join(lines))

    def test_ascii_names_each_row_with_its_range(self):
        temp = lambda i: 10 + (i % 12)                                   # noqa: E731  (50 to 70 F)
        lines = rows_of(C.hourly_text(hours(temp=temp, pop=lambda i: i * 2), self.F(), 102, 8, True))
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("temp ") and lines[0].endswith(" 50-70°"), lines[0])
        self.assertTrue(lines[1].startswith("rain ") and lines[1].endswith(" 0-100%"), lines[1])
        self.assertNotIn("°", lines[1])                             # it carried the low temperature
        self.assertTrue(any(h in lines[2] for h in ("6a", "6p", "12p")), lines[2])
        self.assertTrue(all(len(ln) <= 102 for ln in lines))

    def test_the_screen_in_blocks_and_ascii(self):
        rows = hours(temp=lambda i: 10 + (i % 12), pop=lambda i: (i * 7) % 101, rain=0.5)
        m = {"hourly": rows, "updated": H0}
        for ascii_only, want in ((False, "100% "), (True, " 0-100%")):
            v = view(self.F(), pixels=False, gmode="ascii" if ascii_only else "blocks")
            v.ascii = ascii_only
            out = SC.render_hourly(m, v, 193, 53)
            text = "\n".join(rows_of(out["lines"]))
            self.assertIn(want, text)


if __name__ == "__main__":
    unittest.main()
