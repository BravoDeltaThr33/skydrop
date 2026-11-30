"""4.0.2: the Stations screen's Last 24 hours chart covers the whole day: every report of
it is fetched (store.observations: 500 an answer, more answers while one is full; it was
150, about 12 hours at a station that reports every five minutes), the hour bars run
from 24 hours ago to now (screens2.last_day, to the next ten-minute mark) instead of
clock hours, the times sit where they fall (ui.span_labels), the line under the chart
keeps its parts apart, and the Now screen's own station gets the whole day too."""

import datetime as dt
import os
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, ui  # noqa: E402
from skydrop import screens2 as SC2  # noqa: E402
from skydrop import store as ST  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.crt import METER  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.net import ApiError  # noqa: E402

from test_v310 import Pictures, rows_of, view  # noqa: E402

UTC = dt.timezone.utc
# 2026-11-30 10:39:57 UTC: the moment of a picture of the old chart (4:39 AM in Dallas)
NOW = dt.datetime(2026, 11, 30, 10, 39, 57, tzinfo=UTC).timestamp()


def iso(t):
    return dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def feature(t, temp=10.0):
    return {"properties": {"timestamp": iso(t), "temperature": {"value": temp, "unitCode": "wmoUnit:degC"}}}


def reports(now, every=300, count=300, first=60):
    """Rows as build_history makes them, newest first: one every `every` seconds."""
    return [{"t": now - first - k * every, "temp": 5 + (k % 40) / 4, "wind": 3 + k % 7, "wind_deg": 180,
             "press": 1015 + k / 100, "desc": ""} for k in range(count)]


class FakeGet:
    """http.get_json: answers from a function of the query, and keeps every address asked."""

    def __init__(self, answer):
        self.answer = answer
        self.urls = []
        self.lock = threading.Lock()

    def __call__(self, url, headers=None, **kw):
        with self.lock:
            self.urls.append(url)
        import urllib.parse
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        return self.answer(url, q)


def query(url):
    import urllib.parse
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


# ---------------------------------------------------------------------------- version
class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 0, 2))

    def test_changelog_and_notes(self):
        def read(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
                return fh.read()
        log = read("CHANGELOG.md")
        self.assertIn("## 4.0.2", log)
        entry = log.split("## 4.0.2", 1)[1].split("\n## ", 1)[0]
        for words in ("Stations", "Last 24 hours", "all 24 hours", "150 reports", "Now screen", "high and low"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn("**Stations**", notes)
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)


# ---------------------------------------------------------------------------- the whole day fetched
class TestObservations(unittest.TestCase):
    URL = "https://api.weather.gov/stations/KXYZ/observations"

    def test_one_answer_when_it_isnt_full(self):
        since = NOW - 24 * 3600
        get = FakeGet(lambda url, q: {"type": "FeatureCollection",
                                      "features": [feature(NOW - k * 300) for k in range(288)]})
        j = ST.observations(get, self.URL, since, {}, 600)
        self.assertEqual(len(get.urls), 1)
        q = query(get.urls[0])
        self.assertEqual(q["limit"], "500")                                 # NWS's most (was 150)
        self.assertEqual(q["start"], dt.datetime.fromtimestamp(since, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertNotIn("end", q)
        self.assertEqual(len(j["features"]), 288)
        self.assertEqual(j["type"], "FeatureCollection")

    def test_more_answers_while_one_is_full(self):
        """A station reporting every minute: 1,440 a day, three answers of 500 and one short."""
        since = NOW - 24 * 3600
        times = [NOW - k * 60 for k in range(24 * 60 + 30)]               # back past `since`

        def answer(url, q):
            end = q.get("end")
            newer = [t for t in times if t >= since and (end is None or iso(t) <= end)]
            return {"features": [feature(t) for t in newer[:500]]}
        get = FakeGet(answer)
        j = ST.observations(get, self.URL, since, {}, 600)
        got = [f["properties"]["timestamp"] for f in j["features"]]
        self.assertEqual(len(got), len(set(got)))                             # no report twice
        self.assertEqual(len(got), sum(1 for t in times if t >= since))       # every one of the day
        self.assertEqual(got, sorted(got, reverse=True))                      # newest first
        self.assertEqual(len(get.urls), 3)
        for url in get.urls[1:]:
            q = query(url)
            self.assertIn("end", q)                                           # before the last answer's oldest
            self.assertEqual(q["limit"], "500")

    def test_stops_at_the_page_limit(self):
        n = [0]

        def answer(url, q):
            n[0] += 1
            base = NOW - (n[0] - 1) * 500 * 10
            return {"features": [feature(base - k * 10) for k in range(500)]}
        get = FakeGet(answer)
        j = ST.observations(get, self.URL, NOW - 10 * 86400, {}, 600, pages=2)
        self.assertEqual(len(get.urls), 2)
        self.assertEqual(len(j["features"]), 1000)

    def test_a_later_answer_that_fails_keeps_the_first(self):
        def answer(url, q):
            if "end" in q:
                raise ApiError(503, "busy")
            return {"features": [feature(NOW - k * 60) for k in range(500)]}
        j = ST.observations(FakeGet(answer), self.URL, NOW - 86400, {}, 600)
        self.assertEqual(len(j["features"]), 500)

    def test_the_first_answer_failing_is_the_failure(self):
        def answer(url, q):
            raise ApiError(500, "down")
        with self.assertRaises(ApiError):
            ST.observations(FakeGet(answer), self.URL, NOW - 86400, {}, 600)

    def test_odd_answers_dont_crash(self):
        self.assertIsNone(ST.observations(FakeGet(lambda u, q: None), self.URL, NOW - 86400, {}, 600))
        j = ST.observations(FakeGet(lambda u, q: {"features": None}), self.URL, NOW - 86400, {}, 600)
        self.assertEqual(j["features"], [])
        odd = [{"properties": {"timestamp": "soon"}}, "x", {"properties": None}] + \
              [feature(NOW - k * 60) for k in range(497)]
        j = ST.observations(FakeGet(lambda u, q: {"features": odd}), self.URL, NOW - 86400, {}, 600)
        self.assertEqual(len(j["features"]), 499)                             # the string is left out

    def test_the_stations_screen_asks_for_the_whole_day(self):
        cfg = dict(DEFAULTS)
        store = ST.DataStore(cfg, persist=False)
        get = FakeGet(lambda url, q: {"features": []})
        store.http = types.SimpleNamespace(get_json=get)
        store.request_history("KXYZ")
        for _ in range(250):
            if "KXYZ" not in store.history_busy:
                break
            time.sleep(0.02)
        self.assertEqual(len(get.urls), 1)
        self.assertIn("/stations/KXYZ/observations?", get.urls[0])
        q = query(get.urls[0])
        self.assertEqual(q["limit"], "500")
        start = dt.datetime.strptime(q["start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
        hour = int(time.time()) // 3600 * 3600
        self.assertIn(start, (hour - 24 * 3600, hour - 23 * 3600))         # the hour may turn meanwhile
        self.assertEqual(store.get("hist:KXYZ"), {"features": []})

    def test_the_now_screens_station_too(self):
        """The 24-hour high and low and rain: a hundred reports was eight hours at a
        station that reports every five minutes."""
        cfg = dict(DEFAULTS, nws_station="KXYZ")
        store = ST.DataStore(cfg, persist=False)

        def answer(url, q):
            if url.endswith("/stations/KXYZ"):
                return {"properties": {"name": "Somewhere"}}
            return {"features": []}
        get = FakeGet(answer)
        store.http = types.SimpleNamespace(get_json=get)
        store._nws_obs(cfg, "https://api.weather.gov", {}, {}, {}, False)
        hist = [u for u in get.urls if "/observations?" in u]
        self.assertEqual(len(hist), 1)
        q = query(hist[0])
        self.assertEqual(q["limit"], "500")
        start = dt.datetime.strptime(q["start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
        self.assertLessEqual(start, time.time() - 26 * 3600)


# ---------------------------------------------------------------------------- the window
class TestLastDay(unittest.TestCase):
    def test_to_the_next_ten_minute_mark(self):
        start, end = SC2.last_day(NOW)
        self.assertEqual(dt.datetime.fromtimestamp(end, UTC), dt.datetime(2026, 11, 30, 10, 40, tzinfo=UTC))
        self.assertEqual(end - start, 86400)
        on_mark = dt.datetime(2026, 11, 30, 10, 40, tzinfo=UTC).timestamp()
        self.assertEqual(SC2.last_day(on_mark)[1], on_mark + 600)          # a report at that second counts
        self.assertGreater(SC2.last_day(NOW + 3)[1], NOW + 3)

    def test_steady_between_marks(self):
        self.assertEqual(SC2.last_day(NOW - 500), SC2.last_day(NOW))


class Charts(unittest.TestCase):
    def setUp(self):
        self.saved = dict(METER)
        METER.update({"blocks": True, "ascii": False, "style": "led"})
        self.F = Fmt("imperial", UTC)
        self.seen = []
        self.real = SC2.bar_chart

        def keep(values, *a, **kw):
            self.seen.append((kw.get("title"), list(values)))
            return self.real(values, *a, **kw)
        SC2.bar_chart = keep

    def tearDown(self):
        SC2.bar_chart = self.real
        METER.clear()
        METER.update(self.saved)

    def values(self, title):
        return next(v for t, v in self.seen if t == title)


class TestBars(Charts):
    def test_a_day_of_five_minute_reports_fills_every_hour(self):
        lines = SC2.last_day_charts(reports(NOW, 300, 300), self.F, 62, NOW)
        self.assertTrue(lines)
        for title in ("Temp", "Wind", "Press"):
            vals = self.values(title)
            self.assertEqual(len(vals), 24, title)
            self.assertTrue(all(x is not None for x in vals), (title, vals))

    def test_twelve_hours_of_reports_leave_the_morning_empty(self):
        """What 150 reports of a five-minute station gave: the hours without any stay empty."""
        SC2.last_day_charts(reports(NOW, 300, 150), self.F, 62, NOW)
        vals = self.values("Temp")
        self.assertEqual(len(vals), 24)
        empty = [i for i, x in enumerate(vals) if x is None]
        self.assertEqual(empty, list(range(len(empty))))                    # all at the start, in a row
        self.assertIn(len(empty), (11, 12))
        self.assertIsNotNone(vals[-1])

    def test_the_last_bar_is_the_last_hour(self):
        """Two minutes after the hour, the clock hour has no reports yet; the last hour has."""
        now = dt.datetime(2026, 11, 30, 10, 2, tzinfo=UTC).timestamp()
        hist = reports(now, 300, 300, first=300)                            # the newest is five minutes old
        SC2.last_day_charts(hist, self.F, 62, now)
        self.assertIsNotNone(self.values("Temp")[-1])

    def test_each_report_in_its_hour(self):
        start, end = SC2.last_day(NOW)
        hist = [{"t": t, "temp": temp, "wind": None, "press": None}
                for t, temp in ((start, 0.0), (start + 3599, 10.0), (start + 3600, 20.0), (end - 1, 30.0),
                                (start - 1, 99.0), (end, 99.0))]
        SC2.last_day_charts(hist, self.F, 62, NOW)
        vals = self.values("Temp")
        F = self.F
        self.assertEqual(vals[0], F.tv(5.0))                                # the first hour's mean
        self.assertEqual(vals[1], F.tv(20.0))
        self.assertEqual(vals[-1], F.tv(30.0))
        self.assertTrue(all(x is None for x in vals[2:-1]))
        self.assertNotIn(F.tv(99.0), vals)                                  # outside the 24 hours

    def test_steady_redraws(self):
        hist = reports(NOW, 300, 300)
        SC2.last_day_charts(hist, self.F, 62, NOW - 400)
        first = self.values("Temp")
        self.seen.clear()
        SC2.last_day_charts(hist, self.F, 62, NOW)
        self.assertEqual(self.values("Temp"), first)

    def test_pictures_span_the_day(self):
        v = view(self.F)
        lines = SC2.last_day_charts(reports(NOW, 300, 300), self.F, 62, NOW, v, "KXYZ")
        cols, rows, builder = v.images.asked["sthistTemp"]
        self.assertEqual(cols, 24 * 2)
        img = builder("pixels", cols * 9, rows * 18)
        self.assertEqual(img.size, (cols * 9, rows * 18))
        imgs = {s[1] for ln in lines for _t, s in ln if isinstance(s, tuple) and s[0] == "@img"}
        self.assertEqual(imgs, {"sthistTemp", "sthistWind", "sthistPress"})

    def test_no_reports_no_chart(self):
        self.assertEqual(SC2.last_day_charts([], self.F, 62, NOW), [])
        old = [{"t": NOW - 30 * 3600 - k * 300, "temp": 5.0, "wind": 1.0, "press": 1010.0} for k in range(50)]
        self.assertEqual(SC2.last_day_charts(old, self.F, 62, NOW), [])


class TestTimes(Charts):
    def test_round_hours_where_they_fall(self):
        start, end = SC2.last_day(NOW)                                      # 10:40 yesterday to 10:40 UTC
        labels = ui.span_labels(start, end, self.F, 2)
        self.assertEqual(labels[-1], (45, "Now"))                           # ends where the line does
        hours = labels[:-1]
        self.assertEqual([t for _c, t in hours], ["12p", "3p", "6p", "9p", "12a", "3a", "6a"])
        for c, t in hours:                                                  # centered on its hour
            at = next(x for x in range(start - start % 3600 + 3600, end, 3600) if self.F.hour_short(x) == t)
            self.assertLessEqual(abs(c + len(t) / 2 - (at - start) / 3600 * 2), 1.0, t)

    def test_evenly_spaced_and_apart(self):
        start, end = SC2.last_day(NOW)
        for per_hour in (1, 2, 3, 4, 6):
            labels = ui.span_labels(start, end, self.F, per_hour)
            middles = [c + len(t) / 2 for c, t in labels[:-1]]
            gaps = {round(b - a) for a, b in zip(middles, middles[1:])}
            self.assertLessEqual(max(gaps) - min(gaps), 1, (per_hour, labels))
            for (c1, t1), (c2, _t2) in zip(labels, labels[1:]):
                self.assertGreater(c2, c1 + len(t1), (per_hour, labels))   # a cell between them at least
            self.assertGreaterEqual(labels[0][0], 0)
            self.assertEqual(labels[-1], (24 * per_hour - 3, "Now"))

    def test_long_names_where_there_is_room(self):
        start, end = SC2.last_day(NOW)
        texts = [t for _c, t in ui.span_labels(start, end, self.F, 4)]
        self.assertIn("6 PM", texts)

    def test_in_the_home_time_zone(self):
        chicago = dt.timezone(dt.timedelta(hours=-6))
        F = Fmt("imperial", chicago)
        start, end = SC2.last_day(NOW)                                      # 4:40 AM yesterday to 4:40 AM
        texts = [t for _c, t in ui.span_labels(start, end, F, 2)]
        self.assertEqual(texts, ["6a", "9a", "12p", "3p", "6p", "9p", "12a", "Now"])

    def test_a_half_hour_zone_labels_its_own_round_hours(self):
        F = Fmt("imperial", dt.timezone(dt.timedelta(hours=5, minutes=30)))
        start, end = SC2.last_day(NOW)
        for c, t in ui.span_labels(start, end, F, 2)[:-1]:
            at = next(x for x in range(start, end, 60) if F.local(x).minute == 0 and F.hour_short(x) == t)
            self.assertEqual(F.local(at).hour % 3, 0)
            self.assertLessEqual(abs(c + len(t) / 2 - (at - start) / 3600 * 2), 1.0, t)

    def test_under_the_last_chart(self):
        rows = rows_of(SC2.last_day_charts(reports(NOW, 300, 300), self.F, 62, NOW))
        axis = next(i for i, r in enumerate(rows) if "─" * 40 in r)
        times = rows[axis + 1]
        self.assertTrue(times.rstrip().endswith("Now"))
        self.assertEqual(len(times.rstrip()), len(rows[axis].rstrip()))      # Now ends with the line
        self.assertIn("12p", times)
        self.assertEqual(sum(1 for r in rows if r.rstrip().endswith("Now")), 1)

    def test_the_line_under_keeps_its_parts_apart(self):
        rows = rows_of(SC2.last_day_charts(reports(NOW, 300, 300), self.F, 62, NOW))
        last = rows[-1]
        self.assertIn(" · wind up to ", last)
        self.assertIn(" · pressure ", last)


class TestDetail(unittest.TestCase):
    def test_the_count_is_the_reports_in_the_chart(self):
        F = Fmt("imperial", UTC)
        now = time.time()
        start, end = SC2.last_day(now)
        hist = reports(now, 300, 400)                                       # 33 hours of them
        inside = sum(1 for r in hist if start <= r["t"] < end)
        s = {"id": "KXYZ", "name": "Somewhere", "net_long": "ASOS", "dist": 1.0, "bearing": 90, "has_met": True,
             "obs": {"t": now - 60, "temp": 10.0}, "src": "NWS"}
        v = types.SimpleNamespace(fmt=F, ascii=False, radar=None, gmode="blocks", theme=None,
                                  images=Pictures(False), sel={}, meter_look=lambda: "led", store=None)
        saved = dict(METER)
        METER.update({"blocks": True, "ascii": False, "style": "led"})
        try:
            rows = rows_of(SC2.station_detail(s, {"_hist": {"KXYZ": hist}}, v, 62))
        finally:
            METER.clear()
            METER.update(saved)
        self.assertTrue(any(f"{inside} reports" in r for r in rows), [r for r in rows if "reports" in r])
        self.assertGreaterEqual(inside, 286)                                # not the 400 of 33 hours


if __name__ == "__main__":
    unittest.main()
