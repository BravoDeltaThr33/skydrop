"""4.0.4: every chart, map and panel says how to read it. Series on a scale of their own
show that scale (the Now chart's humidity at its right), lines without a scale beside
them name themselves (the Air charts' category lines, the 12-hour line, the horizon),
every value keeps its tag (the Stations chart's low, its pressure) and its unit (the radar
map's temperatures), rows say what they are (10-Day's ASCII high and low, the hour-by-hour
columns, Precip for the chance of rain or snow), and what doesn't fit moves or shortens
instead of being cut off (the outlook, the almanac's comparisons, the comfort and
HeatRisk). The moon's names follow the true phases, the month and the records keep to
their own dates, and the stations' sky and weather codes read as words."""

import datetime as dt
import math
import os
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, gfx, ui  # noqa: E402
from skydrop import charts as C  # noqa: E402
from skydrop import columns as CO  # noqa: E402
from skydrop import model as MO  # noqa: E402
from skydrop import screens as SC  # noqa: E402
from skydrop import screens2 as SC2  # noqa: E402
from skydrop import statemap as SM  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop import wxmath as WX  # noqa: E402
from skydrop.crt import METER  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.tzfile import load as load_zone  # noqa: E402

from test_v310 import rows_of, view  # noqa: E402

UTC = dt.timezone.utc
CHICAGO = load_zone("America/Chicago")


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def joined(lines):
    return "\n".join(rows_of(lines))


class Texts:
    """Records what a picture writes (gfx.draw_text) while it draws, in this thread only (a
    picture another test left drawing in the background isn't counted)."""

    def __enter__(self):
        self.real = gfx.draw_text
        self.texts = []
        me = threading.get_ident()

        def spy(draw, xy, text, fnt, fill, anchor="la", **kw):
            if threading.get_ident() == me:
                self.texts.append((text, xy, fill, anchor))
            return self.real(draw, xy, text, fnt, fill, anchor=anchor, **kw)
        gfx.draw_text = spy
        return self

    def __exit__(self, *exc):
        gfx.draw_text = self.real

    def words(self):
        return [t for t, _xy, _f, _a in self.texts]


class Blocks(unittest.TestCase):
    """Text charts in block characters (not ASCII), as a Unicode terminal draws them."""

    def setUp(self):
        self.saved = dict(METER)
        METER.update({"blocks": True, "ascii": False, "style": "led"})

    def tearDown(self):
        METER.clear()
        METER.update(self.saved)


# ---------------------------------------------------------------------------- version
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 0, 4))

    def test_changelog_notes_and_readme(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.0.4", log)
        entry = log.split("## 4.0.4", 1)[1].split("\n## ", 1)[0]
        for words in ("humidity", "Stations", "Precip", "moon", "Warnings map", "OpenWeather 1-5", "12h",
                      "horizon"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)
        readme = read("README.md")
        self.assertIn("humidity on its own 0 to 100% scale at the right", readme)
        self.assertNotIn("rain chance and amount", readme)


# ---------------------------------------------------------------------------- Now: humidity's scale
class TestHumidityScale(Blocks):
    HUMS = [40, 45, 50, 60, 70, 80, 85, 90, 91, 92, 93, 95]

    def model(self):
        h0 = int(time.time()) // 3600 * 3600
        temps = [24, 23, 22, 21, 20, 19, 18, 18, 17, 17, 16, 16]
        return {"hourly": [{"t": h0 + i * 3600, "temp": t, "hum": h, "pop": 0, "nws_desc": "Cloudy"}
                           for i, (t, h) in enumerate(zip(temps, self.HUMS))]}

    def test_text_chart_has_the_scale_at_the_right(self):
        lines = SC.next_hours(self.model(), Fmt("imperial"), 120)
        rows = rows_of(lines)
        top = next(r for r in rows if "100%" in r)
        foot = next(r for r in rows if r.rstrip().endswith("├0%"))
        self.assertTrue(top.rstrip().endswith("├100%"), top)
        self.assertTrue(foot.rstrip().endswith("├0%"), foot)
        self.assertLess(rows.index(top), rows.index(foot))
        # each mark in the humidity's color there: violet for dry air, red for humid
        spans = [s for ln in lines if any("├" in t for t, _s in ln) for t, s in ln if t.strip() in ("100%", "0%")]
        self.assertEqual(spans[0], T.HUMIDITY_STYLES[-1])
        self.assertEqual(spans[-1], T.HUMIDITY_STYLES[0])
        # the plot gave the scale its room: the chart keeps to its width, the scale its own
        self.assertTrue(all(len(r.rstrip()) <= 120 for r in rows), max(len(r.rstrip()) for r in rows))
        rule = top.rstrip().index("├")
        self.assertEqual(rule, foot.rstrip().index("├"))
        self.assertTrue(all(ch in " " for r in rows if "├" not in r and "Humidity" not in r and "Precip" not in r
                            for ch in r[rule + 1:]), rows)

    def test_no_humidity_no_scale(self):
        m = self.model()
        for r in m["hourly"]:
            r["hum"] = None
        rows = rows_of(SC.next_hours(m, Fmt("imperial"), 120))
        self.assertFalse(any("100%" in r for r in rows))

    def test_ascii(self):
        METER["ascii"] = True
        rows = rows_of(SC.next_hours(self.model(), Fmt("imperial"), 120))
        self.assertTrue(any(r.rstrip().endswith("+100%") for r in rows), rows)

    def test_picture_draws_its_own_scale(self):
        F = Fmt("imperial")
        v = view(F)
        SC.next_hours(self.model(), F, 120, v=v)
        slot = next(k for k in v.images.asked if k.startswith("areaNext"))
        cols, rows, build = v.images.asked[slot]
        with Texts() as spy:
            img = build("pixels", cols * 9, rows * 18)
        self.assertEqual(img.size, (cols * 9, rows * 18))
        marks = [(t, xy) for t, xy, _f, anchor in spy.texts if anchor == "lm" and t.endswith("%")]
        self.assertEqual([t for t, _xy in marks], ["0%", "50%", "100%"])
        self.assertTrue(all(xy[0] > (cols - SC.HUMIDITY_SCALE_W) * 9 for _t, xy in marks), marks)
        ys = [xy[1] for _t, xy in marks]
        self.assertEqual(ys, sorted(ys, reverse=True))              # 0% at the foot, 100% at the top
        # the temperatures' tags stay over the plot, left of the scale
        tags = [xy for t, xy, _f, anchor in spy.texts if t.endswith("°")]
        self.assertTrue(tags)
        self.assertTrue(all(x < (cols - SC.HUMIDITY_SCALE_W) * 9 for x, _y in tags), tags)

    def test_every_theme(self):
        for name in ("weatherstar", "midnight", "retro8s", "star4000", "magnetic"):
            th = T.Theme(name)
            for style in T.HUMIDITY_STYLES:
                fg = th.spec(style)[0]
                self.assertGreaterEqual(T.contrast(fg, th.rgb("card_bg")), 3.0, (name, style))


# ---------------------------------------------------------------------------- Stations: every tag
class TestStationTags(unittest.TestCase):
    def hist(self, now):
        return [{"t": now - k * 1200, "temp": 10 + 5 * math.sin(k / 9), "wind": 3 + k % 5,
                 "press": 1015 + 4 * math.sin(k / 15)} for k in range(72)]

    def test_the_low_gets_its_tag_in_the_picture(self):
        F = Fmt("imperial")
        now = time.time()
        v = view(F)
        lines = SC2.last_day_charts(self.hist(now), F, 60, now, v, "KXYZ")
        cols, rows, build = v.images.asked["sthistTemp"]
        with Texts() as spy:
            build("pixels", cols * 9, rows * 18)
        temps = [F.tv(r["temp"]) for r in self.hist(now)]
        low = f"{min(temps):.0f}°"
        self.assertIn(low, spy.words())                             # under the picture's top: drawn in it
        text = joined(lines)
        self.assertIn(f"{max(temps):.0f}°", text)                   # the high still over it

    def test_pressure_has_its_high_and_low(self):
        F = Fmt("imperial")
        now = time.time()
        text = joined(SC2.last_day_charts(self.hist(now), F, 60, now))
        presses = [r["press"] for r in self.hist(now)]
        self.assertIn(F.press(max(presses)), text)
        F2 = Fmt("metric")
        text = joined(SC2.last_day_charts(self.hist(now), F2, 60, now))
        self.assertIn(F2.press(max(presses)), text)

    def test_tags_stay_whole_in_the_picture(self):
        with Texts() as spy:
            C.columns_image([5, 9, 3], 0, 10, [(200, 100, 50)] * 3, 90, 60, (10, 20, 90), cols=10, rows=3,
                            tops=[(0, "1015.2", (200, 100, 50)), (2, "1009.8", (200, 100, 50))])
        img = gfx.Image.new("RGB", (90, 60))
        d = gfx.ImageDraw.Draw(img)
        for text, (x, _y), _f, _a in spy.texts:
            half = gfx.text_width(d, text, gfx.font(60 / 3 * 0.62, bold=True)) / 2
            self.assertGreaterEqual(x - half, 0, text)
            self.assertLessEqual(x + half, 90, text)


# ---------------------------------------------------------------------------- 10-Day ASCII rows
class TestTenDayAscii(unittest.TestCase):
    def test_rows_named_with_their_ranges(self):
        F = Fmt("imperial", UTC)
        rows = [{"date": dt.date(2026, 12, 3) + dt.timedelta(days=i), "hi": 20 - i, "lo": 5 + i % 3}
                for i in range(10)]
        out = rows_of(C.daily_text(rows, F, 80, 8, ascii_only=True))
        self.assertTrue(out[0].startswith("high "), out)
        self.assertTrue(out[1].startswith("low  "), out)
        his = [F.tv(r["hi"]) for r in rows]
        los = [F.tv(r["lo"]) for r in rows]
        self.assertTrue(out[0].endswith(f" {min(his):.0f}-{max(his):.0f}°"), out[0])
        self.assertTrue(out[1].endswith(f" {min(los):.0f}-{max(los):.0f}°"), out[1])
        self.assertLessEqual(max(len(r) for r in out), 80)


# ---------------------------------------------------------------------------- unlabeled lines
class TestGuideLabels(Blocks):
    def test_text_bars_name_their_lines_without_a_scale(self):
        lines = CO.bar_chart([30, 40, 45, 20, 10, 60], 30, 6, lo=0, hi=100, style="value",
                             guides=[(50, "faint", "50")])
        rows = rows_of(lines)
        r = next(r for r in rows if "50" in r)
        self.assertIn("┄", r)
        spans = [s for ln in lines for t, s in ln if t == "50"]
        self.assertEqual(spans, ["dim"])

    def test_no_text_where_a_bar_covers_both_ends(self):
        rows = rows_of(CO.bar_chart([90] * 6, 30, 6, lo=0, hi=100, style="value", guides=[(50, "faint", "50")]))
        self.assertFalse(any("50" in r for r in rows))

    def test_air_charts_without_a_scale(self):
        F = Fmt("imperial", UTC)
        now = time.time()
        series = [(now - (23 - i) * 3600, 30 + i) for i in range(24)]
        rows = rows_of(SC.aqi_chart(series, F, 50, now, axis=False))
        self.assertTrue(any(r.lstrip().startswith("50") for r in rows), rows)
        with_axis = rows_of(SC.aqi_chart(series, F, 70, now, axis=True))
        self.assertTrue(any("50┤" in r or "50 ┤" in r for r in with_axis), with_axis)

    def test_picture_names_its_lines(self):
        with Texts() as spy:
            C.columns_image([20, 30, 40, 30], 0, 100, [(0, 200, 0)] * 4, 120, 60, (10, 20, 90), cols=12, rows=4,
                            guides=[(50, (90, 90, 90), "50"), (75, (90, 90, 90))])
        self.assertEqual(spy.words(), ["50"])                       # only the one given a text
        with Texts() as spy:
            C.columns_image([90] * 4, 0, 100, [(0, 200, 0)] * 4, 120, 60, (10, 20, 90), cols=12, rows=4,
                            guides=[(50, (90, 90, 90), "50")])
        self.assertEqual(spy.words(), [])                           # the columns cover it at both ends

    def test_daylight_names_twelve_hours(self):
        pts = [(doy, 36000 + 15000 * math.sin((doy - 80) / 365 * 2 * math.pi)) for doy in range(1, 366, 4)]
        with Texts() as spy:
            C.daylight_image(pts, 336, 30000, 52000, 300, 72, (10, 20, 90), theme=T.Theme())
        self.assertIn("12h", spy.words())

    def test_sun_path_names_the_horizon(self):
        day0 = int(dt.datetime(2026, 12, 2, 6, 0, tzinfo=UTC).timestamp())
        pts = [(day0 + k * 900, WX.sun_altitude(day0 + k * 900, 32.78, -96.80)) for k in range(97)]
        with Texts() as spy:
            C.sun_path_image(pts, day0 + 40000, Fmt("imperial", UTC), 340, 144, (10, 20, 90), theme=T.Theme())
        self.assertIn("horizon", spy.words())


# ---------------------------------------------------------------------------- the Sky screen
class TestSky(unittest.TestCase):
    def model(self, days):
        return {"loc": {"lat": 32.78, "lon": -96.80, "name": "Dallas, TX"}, "errors": {},
                "almanac": {"name": "Dallas Area", "normal_hi": 17.0, "normal_lo": 6.0, "since": "1913-10-15",
                            "station": {"since": "1939-08-01"}, "days": days}}

    def render(self, days, gmode="kitty"):
        F = Fmt("imperial", CHICAGO)
        v = view(F, pixels=gmode == "kitty", gmode=gmode)
        out = SC.render_sky(self.model(days), v, 193, 53)
        return F, joined(out["lines"]), joined(out.get("side") or [])

    def test_this_month_keeps_to_this_month(self):
        F = Fmt("imperial", CHICAGO)
        today = F.today()
        first = today.replace(day=1)
        days = [{"date": first - dt.timedelta(days=1), "hi": 30.0, "lo": 8.0, "nhi": 17.0},
                {"date": first, "hi": 22.0, "lo": 9.0, "nhi": 17.0}]
        if today.day > 1:                       # (on the 1st there's nothing of this month but today)
            _F, main, _side = self.render(days)
            self.assertIn(f"So far only {first:%b} 1: high {F.t(22.0)}", main)
            self.assertNotIn(F.t(30.0), main.split("This month", 1)[1])

    def test_records_since_their_own_start(self):
        _F, main, _side = self.render([])
        self.assertIn("records since 1913", main)

    def test_record_precip_set_in_its_year(self):
        F = Fmt("imperial", CHICAGO)
        m = self.model([])
        m["almanac"].update(rec_hi=31.0, rec_hi_year=2012, rec_precip=40.0, rec_precip_year=1913)
        main = joined(SC.render_sky(m, view(F), 193, 53)["lines"])
        row = main.split("Record precip", 1)[1].split("\n")[0]
        self.assertIn(f"{F.precip(40.0)}  set in 1913", row)
        self.assertNotIn("rainfall", main)

    def test_sun_path_height_in_every_mode(self):
        for gmode in ("kitty", "blocks"):
            _F, _main, side = self.render([], gmode)
            self.assertRegex(side, r"highest \d+° at \d+:\d\d [AP]M", gmode)

    def test_day_and_night_ascii_key_matches(self):
        s = WX.sun_day(dt.date(2026, 12, 2), 32.78, -96.80, CHICAGO)
        segs, _start, _step = SC.day_bar(s, dt.date(2026, 12, 2), CHICAGO, 96, True, 32.78, -96.80)
        bar = "".join(t for t, _s in segs)
        self.assertEqual(set(bar), set("#=-:."))
        self.assertTrue(bar.startswith(".") and bar.endswith("."))  # night at midnight, dotted as its key
        self.assertNotIn(" ", bar)


# ---------------------------------------------------------------------------- the moon
class TestMoon(unittest.TestCase):
    KNOWN = [("New", "2026-02-17 12:01"), ("Full", "2026-03-03 11:38"), ("New", "2026-08-12 17:37"),
             ("Full", "2026-08-28 04:18")]           # the times of 2026's eclipses (UTC)

    def test_phases_to_the_minute(self):
        t0 = dt.datetime(2026, 1, 1, tzinfo=UTC).timestamp()
        got = WX.moon_phases(t0, t0 + 366 * 86400)
        for name, when in self.KNOWN:
            want = dt.datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=UTC).timestamp()
            near = min((abs(t - want), n) for n, t in got if n == name)
            self.assertLess(near[0], 5 * 60, (name, when))
        names = [n for n, _t in got]
        self.assertEqual(names[:4], ["Full", "Last", "New", "First"])   # January 2026 starts after a new moon
        self.assertTrue(all(b - a < 9 * 86400 for (_n, a), (_m, b) in zip(got, got[1:])))

    def test_a_phase_names_its_own_day_only(self):
        # the new moon of December 8, 2026 at 6:52 PM in Dallas (00:52 UTC on the 9th)
        names = {d: WX.moon_day_name(dt.date(2026, 12, d), CHICAGO) for d in range(1, 11)}
        self.assertEqual(names[1], "Last quarter")
        self.assertEqual(names[2], "Waning crescent")
        self.assertEqual(names[7], "Waning crescent")
        self.assertEqual(names[8], "New moon")
        self.assertEqual(names[9], "Waxing crescent")
        self.assertEqual(WX.moon_day_name(dt.date(2026, 12, 9), UTC), "New moon")     # in UTC it's the 9th

    def test_next_phases_agree_with_the_days(self):
        now = dt.datetime(2026, 12, 2, 18, 0, tzinfo=UTC).timestamp()
        for name, t in WX.next_moon_phases(now, 4):
            day = dt.datetime.fromtimestamp(t, CHICAGO).date()
            want = {"New": "New moon", "First": "First quarter", "Full": "Full moon", "Last": "Last quarter"}[name]
            self.assertEqual(WX.moon_day_name(day, CHICAGO), want, day)
        age, illum, name = WX.moon_info(now, CHICAGO)
        self.assertEqual(name, "Waning crescent")
        self.assertTrue(22 < age < 25 and 0.2 < illum < 0.5, (age, illum))

    def test_week_ahead_and_moon_card_agree(self):
        F = Fmt("imperial", CHICAGO)
        v = view(F)
        out = SC.render_sky({"loc": {"lat": 32.78, "lon": -96.80}, "errors": {}}, v, 193, 53)
        text = joined(out["lines"])
        today = F.today()
        phase = text.split("Phase", 1)[1].split("│")[0].strip()
        self.assertEqual(phase, WX.moon_day_name(today, CHICAGO))
        week = text.split("Week ahead", 1)[1]
        today_row = next(r for r in week.split("\n") if "Today" in r)
        self.assertIn(phase, today_row)

    def test_moon_card_gives_the_times(self):
        F = Fmt("imperial", CHICAGO)
        out = SC.render_sky({"loc": {"lat": 32.78, "lon": -96.80}, "errors": {}}, view(F), 193, 53)
        text = joined(out["lines"])
        self.assertNotIn("approximate", text)
        for name, t in WX.next_moon_phases(time.time(), 4):
            label = f"{name} {'moon' if name in ('New', 'Full') else 'quarter'}"
            row = text.split(label, 1)[1].split("\n")[0]
            self.assertIn(f"{F.local(t).day}, {F.time(t)}", row)
        for width in (110, 80, 60, 44, 36):       # the time where it fits, never cut short
            text = joined(SC.render_sky({"loc": {"lat": 32.78, "lon": -96.80}, "errors": {}}, view(F), width, 53)["lines"])
            for name, t in WX.next_moon_phases(time.time(), 4):
                label = f"{name} {'moon' if name in ('New', 'Full') else 'quarter'}"
                if label not in text:
                    continue
                value = text.split(label, 1)[1].split("\n")[0].replace("│", " ").replace("|", " ").strip()
                day = f"{F.local(t):%a %b} {F.local(t).day}"
                self.assertIn(value, (day, f"{day}, {F.time(t)}"), width)


# ---------------------------------------------------------------------------- maps
class TestMaps(unittest.TestCase):
    def test_radar_temperatures_have_degrees(self):
        from skydrop import radar as R
        v = R.View.__new__(R.View)
        v.imperial = True
        self.assertEqual(v.temp_text(20.0), "68°")
        v.imperial = False
        self.assertEqual(v.temp_text(20.0), "20°")

    def raw_map(self):
        from test_v313 import raw_map
        return raw_map()

    def test_home_named_on_the_warnings_map(self):
        smap = SM.parse(self.raw_map())
        smap["places"] = [("Waco", 31.55, -97.15), ("Temple", 31.1, -97.35)]
        with Texts() as spy:
            SM.map_image(smap, {}, 400, 300, (10, 20, 90), cols=40, rows=15, home=(31.5, -97.5), head=2,
                         home_name="Waco")
        words = spy.words()
        self.assertEqual(words.count("Waco"), 1)                    # home's name, not the city's again
        self.assertIn("Temple", words)
        self.assertEqual(SC.home_label({"name": "Dallas, TX"}), "Dallas")
        self.assertEqual(SC.home_label({"name": "32.780, -96.800"}), "Here")

    def test_home_in_the_key_in_words(self):
        from test_v313 import view as alerts_view
        smap = SM.parse(self.raw_map())
        m = {"alerts": [], "errors": {}, "alerts_at": time.time(),
             "loc": {"lat": 31.5, "lon": -97.5, "zip": "75201", "name": "Waco, TX"},
             "state_map": smap, "state_alerts": [], "sbw": [], "watches": [], "lsrs": [], "outlooks": []}
        out = SC.render_alerts(m, alerts_view(False), 190, 50)
        self.assertIn("■ Waco", joined(out["lines"]))


# ---------------------------------------------------------------------------- names and headers
class TestNames(unittest.TestCase):
    def test_precip_not_rain(self):
        for cols in (SC.HOURLY_COLS, SC.DAILY_COLS):
            pop = next(c for c in cols if c[0] == "pop")
            self.assertEqual(pop[1], "Precip")
        F = Fmt("imperial", UTC)
        rows = [{"t": time.time() + i * 3600, "temp": 20, "pop": 40 if i == 5 else 0} for i in range(24)]
        text = joined(SC.hourly_highlights(rows, F, 60))
        self.assertIn("Precip chance", text)
        self.assertNotIn("Rain chance", text)
        t0 = int(time.time()) // 3600 * 3600
        rows = [{"t": t0 + i * 3600, "temp": 20, "pop": 0, "wind": 2, "is_day": True} for i in range(6)]
        text = joined(SC.best_outside({}, rows, F, 100))
        self.assertIn("precip chance under 25%", text)
        self.assertNotIn("rain chance", text)

    def test_road_sensor_networks(self):
        for net in ("RWIS", "ZZDOT", "Zz-Dot"):            # any state's DOT network
            self.assertEqual(MO.network_label(net), ("DOT", "Road weather sensor (DOT)"), net)
        self.assertFalse([k for k, _s, _l in MO.NETWORK_LABEL if k.endswith("DOT") and k not in ("DOT", "RDOT")])

    def test_metar_codes_in_words(self):
        self.assertEqual(MO.metar_weather("-RA BR"), "light rain; mist")
        self.assertEqual(MO.metar_weather("+TSRA"), "thunderstorm with heavy rain")
        self.assertEqual(MO.metar_weather("VCSH"), "showers in the vicinity")
        self.assertEqual(MO.metar_weather("FZDZ"), "freezing drizzle")
        self.assertEqual(MO.metar_weather("-SHSN"), "light snow showers")
        self.assertEqual(MO.metar_weather("XYZ"), "XYZ")            # what it can't read stays
        self.assertEqual(MO.sky_words(["FEW", "FEW"]), "A few clouds")
        self.assertEqual(MO.sky_words(["SCT", "OVC"]), "Overcast")
        self.assertEqual(MO.sky_words(["CLR"]), "Clear")
        o = MO._iem_obs({"skyc1": "FEW", "skyc2": "BKN", "wxcodes": "-RA", "tmpf": 60})
        self.assertEqual((o["desc"], o["sky"], o["wx"]), ("Light rain", "Mostly cloudy", "light rain"))
        self.assertEqual(SC2.sky_weather(o), "Mostly cloudy; light rain")
        o = MO._iem_obs({"skyc1": "CLR", "tmpf": 60})
        self.assertEqual((o["desc"], SC2.sky_weather(o)), ("Clear", "Clear"))

    def test_openweather_column_says_its_scale(self):
        F = Fmt("imperial", UTC)
        v = view(F)
        air = {"us": 42, "dominant": "PM2.5", "rows": [
            {"pol": "PM2.5", "name": "Fine particles", "conc": 9.9, "conv": 9.9, "unit": "ug/m3", "aqi": 42,
             "owm": 1}], "extra": []}
        out = SC.render_air({"air": air, "air_om": {}, "errors": {}}, v, 193, 53)
        self.assertIn("OpenWeather 1-5", joined(out["lines"]))

    def test_local8s_bars_start_at_zero(self):
        from skydrop import local8s as L8

        class App:
            fmt = Fmt("imperial", UTC)
            ascii = False
            theme = T.Theme()
        now = int(time.time()) // 3600 * 3600
        rows = rows_of(L8._color_bars(App(), [(now + i * 3600, 20 + i) for i in range(24)], 48, 3, 100,
                                      lambda a: "good", 80))
        self.assertTrue(rows[0].strip().startswith("100"), rows)
        self.assertTrue(rows[2].strip().startswith("0"), rows)


# ---------------------------------------------------------------------------- what doesn't fit
class TestNarrow(unittest.TestCase):
    def outlooks(self):
        return {"outlooks": [
            {"day": 2, "kind": "Severe storms", "category": "CATEGORICAL", "threshold": "TSTM", "level": 0,
             "word": "General thunderstorms", "style": "label", "type": "C"},
            {"day": 2, "kind": "Excessive rain", "category": "CATEGORICAL", "threshold": "MRGL", "level": 1,
             "word": "Marginal", "style": "good", "type": "E"},
            {"day": 3, "kind": "Severe storms", "category": "CATEGORICAL", "threshold": "ENH", "level": 3,
             "word": "Enhanced", "style": "accent", "type": "C"},
            {"day": 4, "kind": "Severe storms", "category": "ANY SEVERE", "threshold": "0.15", "level": None,
             "word": "15% chance of any severe", "style": "accent", "type": "C"}]}

    def test_outlook_shortens_instead_of_cutting(self):
        F = Fmt("imperial", UTC)
        wide = rows_of(ui.outlook_panel(self.outlooks(), F, 60))
        self.assertTrue(any("General thunderstorms" in r for r in wide))
        self.assertTrue(any("15% chance of any severe" in r for r in wide))
        for width in (44, 35, 30):
            rows = rows_of(ui.outlook_panel(self.outlooks(), F, width))
            body = "\n".join(rows[1:])
            for words in ("thunderstorms", "Enhanced (3/5)", "15% any severe"):   # whole, if shorter
                self.assertIn(words, body.replace("Thunderstorms", "thunderstorms"), (width, rows))
            self.assertTrue(all(len(r) <= width for r in rows), rows)
        narrow = "\n".join(rows_of(ui.outlook_panel(self.outlooks(), F, 35)))
        self.assertIn("Storms", narrow)
        self.assertIn("Rain", narrow)

    def almanac(self):
        return {"almanac": {"name": "Dallas Area", "normal_hi": 17.0, "normal_lo": 6.0, "mtd_precip": 0.0,
                            "mtd_normal": 5.1, "ytd_precip": 708.0, "ytd_normal": 896.4}}

    def test_almanac_comparison_moves_under_its_amount(self):
        F = Fmt("imperial", UTC)
        wide = rows_of(ui.almanac_panel(self.almanac(), F, 50))
        self.assertTrue(any("0.00 in  (−0.20 vs normal)" in r for r in wide), wide)
        narrow = rows_of(ui.almanac_panel(self.almanac(), F, 35))
        self.assertTrue(all(len(r) <= 35 for r in narrow), narrow)
        k = next(i for i, r in enumerate(narrow) if "Month precip" in r)
        self.assertNotIn("vs normal", narrow[k])
        self.assertIn("(−0.20 vs normal)", narrow[k + 1])
        self.assertIn("(−7.42 vs normal)", "\n".join(narrow))

    def test_now_splits_comfort_and_heatrisk(self):
        F = Fmt("imperial", UTC)
        now = time.time()
        now_ = {"t": now, "temp": 23.0, "feels": 23.0, "dew": 14.0, "desc": "Mostly clear", "kind": "clear",
                "is_day": True}
        m = {"current": dict(now_, src="Open-Meteo"), "obs": {}, "station": {}, "now": now_,
             "daily": [{"date": F.today(), "hi": 24.0, "lo": 17.0, "pop": 30, "heatrisk": 0}],
             "loc": {"lat": 32.78, "lon": -96.8}, "errors": {}}
        for W, want_split in ((193, False), (110, True)):
            out = SC.render_now(m, view(F), W, 40)
            rows = rows_of(out["lines"])
            comfort = next((r for r in rows if "dew point" in r and "│" in r), "")
            self.assertTrue(comfort, W)
            if want_split:
                self.assertNotIn("HeatRisk", comfort)
                self.assertTrue(any("HeatRisk" in r for r in rows), W)
            self.assertFalse(any(r.rstrip("│ ").endswith(" H") for r in rows), W)


if __name__ == "__main__":
    unittest.main()
