"""4.2.0: the Scenarios screen (F), future radar from NOAA's High-Resolution Rapid Refresh
(HRRR) model. Its hours come from NOAA Open Data on AWS (hrrr.Source: a run's listing, each
hour's .idx and two ranged reads of the hour's file), are read by skydrop's own GRIB2 reader
(grib2: simple and complex packing, with spatial differencing, numpy or plain Python) and kept
as one byte a grid point (hrrr.decode). The last several runs are the scenarios (scenarios.Plan),
told as an outlook for home (outlook, headline), drawn as maps (ScenariosManager) and shown on
the screen with its time strip, key, toolbox, keys and mouse (scenscreen); Settings > Scenarios,
--scenarios, --screen F, --speak scenarios and the connection check.

Everything here is offline: a real piece of an HRRR file (the precipitation types of the run of
2026-12-04 18Z, hour 6) read back exactly as ECMWF's ecCodes reads it, GRIB2 written here in
every packing the reader reads, a made-up bucket answering as NOAA's does, and made-up runs."""

import calendar
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from PIL import Image  # noqa: E402

from skydrop import VERSION, canvas, cli, grib2, hrrr, scripts  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import mapscreen as MS  # noqa: E402
from skydrop import scenarios as SC  # noqa: E402
from skydrop import scenscreen as SS  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop import theme as T  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.net import ApiError  # noqa: E402
from skydrop.term import (KEY_DOWN, KEY_END, KEY_ESC, KEY_HOME, KEY_LEFT, KEY_RIGHT, KEY_SLEFT,  # noqa: E402
                          KEY_SRIGHT, KEY_UP, Mouse)
from skydrop.text import seglen  # noqa: E402
from skydrop.tzfile import load as load_zone  # noqa: E402

from test_v310 import Pictures  # noqa: E402

CHICAGO = load_zone("America/Chicago")
HOME = (32.78, -96.80)                       # Dallas
TOWNS = [("Fort Worth", 32.75, -97.33, 900), ("Denton", 33.21, -97.13, 800), ("Tyler", 32.35, -95.30, 700),
         ("Waco", 31.55, -97.15, 600), ("Sherman", 33.64, -96.61, 500), ("Corsicana", 32.10, -96.47, 400)]
FIXTURE = os.path.join(ROOT, "tests", "data", "hrrr-ptype-f06.grib2")
# the fixture's three messages (93 to 95 of the hour's file: snow, sleet and freezing rain), as
# ecCodes 2.50 reads them: the grid points flagged and a hash of the flags, north up
PTYPE = [((0, 1, 36), 57895, "d7f34726a0f9c8e089acee5b9caeb28fa191d892d0b07a196f3882ab28ccfeb5"),
         ((0, 1, 35), 482, "bea250f93549f235d49b3fd5b2ffce0a564580a6501693cf7331fe3b9b7c9008"),
         ((0, 1, 34), 2462, "e0622226f0c235495423c2ae6d14df3592812aff064ed2d4449497fccccb8ffb")]
# grid points (col, row of the north-up picture) and where ecCodes puts them
CORNERS = [((0, 1058), (21.138123, -122.719528)), ((1798, 1058), (21.140547, -72.289718)),
           ((0, 0), (47.838623, -134.09548)), ((1798, 0), (47.842195, -60.917193)),
           ((900, 558), (37.714886, -97.471811))]


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def read_bytes(*p):
    with open(os.path.join(ROOT, *p), "rb") as fh:
        return fh.read()


def text(line):
    return "".join(t for t, _s in line)


def utc(y, mo, d, h, mi=0):
    return calendar.timegm((y, mo, d, h, mi, 0))


class DayFmt(Fmt):
    """Fmt with a set day for 'today' (the words for a time name its day when it's another)."""

    def __init__(self, day, *a):
        super().__init__(*a)
        self.day = day

    def today(self):
        return self.day


SATURDAY = dt.date(2026, 12, 5)


def F_sat():
    return DayFmt(SATURDAY, "imperial", CHICAGO)


# ---------------------------------------------------------------------------- GRIB2, written here
def sm(v, nbytes):
    """GRIB2's signed numbers: the top bit the sign, the rest the size."""
    top = 1 << (nbytes * 8 - 1)
    assert abs(v) < top
    return ((top | -v) if v < 0 else v).to_bytes(nbytes, "big")


def u(v, n):
    return int(v).to_bytes(n, "big")


def section(num, body):
    return u(5 + len(body), 4) + bytes([num]) + body


def bitstring(pairs):
    """[(number, width)] as one run of bits (a string of 0s and 1s)."""
    return "".join(format(v, "0%db" % w) for v, w in pairs if w)


def packed(bits):
    bits += "0" * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, "big") if bits else b""


def need(x):
    return int(x).bit_length()


def grid_section(nx, ny, scan=0x40, template=30, shape=6, la1=21.138123, lo1=237.280472, lov=262.5, latin=38.5,
                 dx=3000.0):
    body = bytes([0]) + u(nx * ny, 4) + bytes([0, 0]) + u(template, 2)
    body += bytes([shape, 0]) + u(0, 4) + bytes([0]) + u(0, 4) + bytes([0]) + u(0, 4)
    body += u(nx, 4) + u(ny, 4) + sm(round(la1 * 1e6), 4) + u(round(lo1 * 1e6), 4) + bytes([8])
    body += sm(round(latin * 1e6), 4) + u(round(lov * 1e6), 4) + u(round(dx * 1e3), 4) + u(round(dx * 1e3), 4)
    body += bytes([0, scan]) + sm(round(latin * 1e6), 4) + sm(round(latin * 1e6), 4) + sm(-90000000, 4) + u(0, 4)
    return section(3, body)


def message(ids, drs, data, nx, ny, scan=0x40, bitmap=None, template=30, edition=2, hours=6, bitmap_flag=None):
    """A whole message: ids (discipline, category, number), sections 5 and 7 as given."""
    disc, cat, num = ids
    ident = section(1, u(7, 2) + u(0, 2) + bytes([2, 1, 1]) + u(2026, 2) + bytes([12, 4, 18, 0, 0, 0, 1]))
    prod = section(4, u(0, 2) + u(0, 2) + bytes([cat, num, 2, 0, 83]) + u(0, 2) + bytes([0, 1]) + u(hours, 4) +
                   bytes([10, 0]) + u(0, 4) + bytes([255, 0]) + u(0, 4))
    if bitmap is None:
        bms = section(6, bytes([255 if bitmap_flag is None else bitmap_flag]))
    else:
        bms = section(6, bytes([0]) + packed("".join("1" if b else "0" for b in bitmap)))
    body = ident + grid_section(nx, ny, scan, template) + prod + drs + bms + section(7, data) + b"7777"
    return b"GRIB" + b"\0\0" + bytes([disc, edition]) + u(16 + len(body), 8) + body


def simple(ints, nbits, R=0.0, E=0, D=0, template=0):
    """(section 5, the numbers) packed simply (5.0)."""
    drs = section(5, u(len(ints), 4) + u(template, 2) + struct.pack(">f", R) + sm(E, 2) + sm(D, 2) +
                  bytes([nbits, 0]))
    return drs, packed(bitstring((v, nbits) for v in ints))


LENGTHS = (5, 9, 3, 12, 7, 4)


def complex_(ints, order=None, miss=0, R=0.0, E=0, D=0, lengths=LENGTHS):
    """(section 5, section 7's data) in complex packing (5.2), or with spatial differencing of
    order 1 or 2 (5.3); None is a missing value (miss=1: missing-value management)."""
    n = len(ints)
    present = [v for v in ints if v is not None]
    extra = []
    if order == 1:
        d = [present[i] - present[i - 1] for i in range(1, len(present))]
        lo = min(d)
        stream = [0] + [x - lo for x in d]
        extra = [present[0], lo]
    elif order == 2:
        d = [present[i] - 2 * present[i - 1] + present[i - 2] for i in range(2, len(present))]
        lo = min(d)
        stream = [0, 0] + [x - lo for x in d]
        extra = [present[0], present[1], lo]
    else:
        stream = list(present)
    it = iter(stream)
    vals = [None if v is None else next(it) for v in ints]
    groups, i, k = [], 0, 0
    while i < n:                       # groups of the lengths given, round and round
        ln = min(lengths[k % len(lengths)], n - i)
        groups.append(vals[i:i + ln])
        i += ln
        k += 1
    refs, widths, body = [], [], []
    for g in groups:
        got = [v for v in g if v is not None]
        if not got:
            refs.append(None)            # every value missing: the group's reference says so
            widths.append(0)
            body.append([])
            continue
        lo, hi = min(got), max(got)
        w = need(hi - lo + 1) if miss and (hi > lo or len(got) < len(g)) else need(hi - lo)
        refs.append(lo)
        widths.append(w)
        body.append([((1 << w) - 1 if v is None else v - lo, w) for v in g])
    top = max([r for r in refs if r is not None] or [0])
    nbits = need(top + 1) if miss else need(top)
    refs = [(1 << nbits) - 1 if r is None else r for r in refs]
    lens = [len(g) for g in groups]
    refw = min(widths)
    bitsw = need(max(widths) - refw)
    refl = min(lens[:-1]) if len(lens) > 1 else lens[0]
    scaled = [x - refl for x in lens[:-1]] + [0]
    bitsl = need(max(scaled))
    nbytes, head = 0, b""
    if order:
        nbytes = max(1, (max(need(abs(x)) for x in extra) + 1 + 7) // 8)
        head = b"".join(sm(x, nbytes) for x in extra)
    data = head + packed(bitstring((r, nbits) for r in refs)) + packed(bitstring((w - refw, bitsw) for w in widths)) + \
        packed(bitstring((s, bitsl) for s in scaled)) + packed(bitstring(p for g in body for p in g))
    drs = u(n, 4) + u(3 if order else 2, 2) + struct.pack(">f", R) + sm(E, 2) + sm(D, 2) + bytes([nbits, 0])
    drs += bytes([1, miss]) + u(0, 4) + u(0, 4) + u(len(groups), 4) + bytes([refw, bitsw]) + u(refl, 4) + \
        bytes([1]) + u(lens[-1], 4) + bytes([bitsl])
    if order:
        drs += bytes([order, nbytes])
    return section(5, drs), data


def field_ints(n, seed=7, lo=0):
    """A made-up field: smooth, with noise, so differencing has something to do."""
    rng = random.Random(seed)
    return [max(lo, int(60 + 40 * math.sin(i / 11.0) + 25 * math.cos(i / 37.0) + rng.randint(-4, 4)))
            for i in range(n)]


class GribCase(unittest.TestCase):
    def setUp(self):
        self._saved = (grib2.USE_NUMPY, grib2.CHUNK)

    def tearDown(self):
        grib2.USE_NUMPY, grib2.CHUNK = self._saved

    def ways(self):
        return [True, False] if grib2._np is not None else [False]

    def both(self, buf, fn=None):
        """The first message's values (or fn(message)), read with numpy and in plain Python
        (they must agree)."""
        out = []
        for use in self.ways():
            grib2.USE_NUMPY = use
            m = next(grib2.messages(buf))
            got = fn(m) if fn else m.values()
            out.append([None if x is None else float(x) for x in got] if fn is None else got)
        for o in out[1:]:
            self.assertEqual(o, out[0])
        return out[0]


# ---------------------------------------------------------------------------- the release
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 2, 0))

    def test_changelog_notes_readme(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.2.0", log)
        entry = log.split("## 4.2.0", 1)[1].split("\n## ", 1)[0]
        for words in ("Scenarios", "`F`", "HRRR", "Settings > Scenarios", "--scenarios", "--screen F", "simulated"):
            self.assertIn(words, entry)
        notes = read("release", "release-notes.md")
        self.assertIn(f"skydrop-{VERSION}-linux.tar.gz", notes)
        self.assertIn("Scenarios", notes)
        readme = read("README.md")
        for words in ("| F | Scenarios |", "## Future radar", "--scenarios", "1-9, 0, M, F", "numpy"):
            self.assertIn(words, readme)

    def test_installers_add_numpy(self):
        sh = read("install.sh")
        self.assertIn(f'VERSION="{VERSION}"', sh)
        self.assertIn("numpy", sh)
        raw = read_bytes("install.ps1")
        ps = raw.decode("ascii")                                    # plain ASCII for PowerShell 5.1
        self.assertIn(f'$Version = "{VERSION}"', ps)
        self.assertIn("numpy", ps)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))       # Windows line endings
        reqs = read("tools", "exe-requirements.txt")
        self.assertRegex(reqs, r"(?m)^numpy==[\d.]+ --hash=sha256:[0-9a-f]{64}$")
        self.assertIn("python3-numpy", read("tools", "build_release.py"))
        self.assertIn("numpy", read("tools", "build_exe.py"))
        self.assertIn("numpy", read(".github", "workflows", "ci.yml"))

    def test_the_fixture_is_from_noaa_and_small(self):
        raw = read_bytes("tests", "data", "hrrr-ptype-f06.grib2")
        self.assertLess(len(raw), 64 * 1024)
        self.assertTrue(raw.startswith(b"GRIB"))


# ---------------------------------------------------------------------------- GRIB2: a real HRRR piece
class TestRealHRRR(GribCase):
    def test_reads_as_eccodes_does(self):
        raw = read_bytes("tests", "data", "hrrr-ptype-f06.grib2")
        for use in self.ways():
            grib2.USE_NUMPY = use
            msgs = list(grib2.messages(raw))
            self.assertEqual(len(msgs), 3)
            for m, (ids, ones, digest) in zip(msgs, PTYPE):
                self.assertEqual((m.discipline, m.category, m.number), ids)
                self.assertEqual(m.packing, 3)                              # complex, spatial differencing
                self.assertEqual(m.forecast_hours(), 6.0)
                self.assertEqual(m.ref_time, (2026, 12, 4, 18, 0, 0))
                self.assertEqual(m.grid.key(), hrrr.GRID.key())
                lv = m.levels(lambda v: 1 if v >= 0.5 else 0)
                self.assertEqual(len(lv), hrrr.GRID.nx * hrrr.GRID.ny)
                self.assertEqual(sum(lv), ones, (use, ids))
                self.assertEqual(hashlib.sha256(lv).hexdigest(), digest, (use, ids))

    def test_the_grid_puts_points_where_eccodes_does(self):
        g = hrrr.GRID
        for (col, row), (lat, lon) in CORNERS:
            got = g.latlon(col + 0.5, row + 0.5)
            self.assertAlmostEqual(got[0], lat, places=4)
            self.assertAlmostEqual(got[1], lon, places=4)
            c, r = g.colrow(lat, lon)
            self.assertAlmostEqual(c, col + 0.5, places=2)
            self.assertAlmostEqual(r, row + 0.5, places=2)
        self.assertAlmostEqual(g.km(), 3.0)

    def test_types_over_a_radar_field(self):
        """The real flags over an echo everywhere: each spot's class as its flags say."""
        raw = read_bytes("tests", "data", "hrrr-ptype-f06.grib2")
        nx, ny = hrrr.GRID.nx, hrrr.GRID.ny
        drs, data = simple([], 0, R=30.0)
        drs = section(5, u(nx * ny, 4) + drs[9:])                      # a constant 30 dBZ, every point
        refc = message((0, 16, 196), drs, data, nx, ny)
        codes = hrrr.decode(refc, raw)
        self.assertEqual(codes.size, (nx, ny))
        flags = [m.levels(lambda v: 1 if v >= 0.5 else 0) for m in grib2.messages(raw)]
        want = {}
        for s, i, f in zip(*flags):
            bits = 2 * s + 4 * i + 8 * f
            want[bits] = want.get(bits, 0) + 1
        hist = codes.histogram()
        b = hrrr.bucket_of(30.0)
        got = {cls: hist[1 + cls * hrrr.BUCKETS + b] for cls in range(len(hrrr.CLASSES))}
        self.assertEqual(got[2], want.get(2, 0))                     # snow
        self.assertEqual(got[3], want.get(4, 0))                     # sleet
        self.assertEqual(got[4], want.get(8, 0))                     # freezing rain
        self.assertEqual(got[5], sum(v for k, v in want.items() if k not in (0, 2, 4, 8)))   # mixed
        self.assertEqual(got[0], want.get(0, 0))                     # no type: aloft
        self.assertEqual(sum(got.values()), nx * ny)


# ---------------------------------------------------------------------------- GRIB2: every packing
class TestGribWritten(GribCase):
    NX, NY = 23, 17

    def check(self, ints, drs, data, R=0.0, E=0, D=0, bitmap=None):
        n = self.NX * self.NY
        buf = message((0, 16, 196), drs, data, self.NX, self.NY, bitmap=bitmap)
        got = self.both(buf)
        want = [None if x is None else (R + x * 2.0 ** E) / 10.0 ** D for x in ints]
        if bitmap is not None:
            it = iter(want)
            want = [next(it) if b else None for b in bitmap]
        self.assertEqual(len(got), n)
        self.assertEqual(got, want)

    def test_simple_packing(self):
        n = self.NX * self.NY
        ints = field_ints(n)
        self.check(ints, *simple(ints, 8, R=-10.0), R=-10.0)
        ints13 = [x * 37 for x in ints]
        self.check(ints13, *simple(ints13, 13, R=2.5, E=-4, D=1), R=2.5, E=-4, D=1)

    def test_a_constant_field_has_no_numbers(self):
        n = self.NX * self.NY
        drs, data = simple([0] * n, 0, R=7.0)
        self.assertEqual(data, b"")
        self.check([0] * n, drs, data, R=7.0)

    def test_complex_packing(self):
        ints = field_ints(self.NX * self.NY)
        self.check(ints, *complex_(ints, R=-10.0, E=-4), R=-10.0, E=-4)

    def test_spatial_differencing_first_order(self):
        ints = field_ints(self.NX * self.NY, seed=3)
        self.check(ints, *complex_(ints, order=1, R=-10.0, E=-4), R=-10.0, E=-4)

    def test_spatial_differencing_second_order(self):
        ints = field_ints(self.NX * self.NY, seed=5)
        self.check(ints, *complex_(ints, order=2, R=-10.0, E=-4), R=-10.0, E=-4)
        falling = [5000 - 3 * i for i in range(self.NX * self.NY)]       # negative first differences
        self.check(falling, *complex_(falling, order=2, D=2), D=2)

    def test_missing_values(self):
        n = self.NX * self.NY
        ints = field_ints(n, seed=11)
        rng = random.Random(1)
        holes = [None if rng.random() < 0.15 else x for x in ints]
        for k in range(40, 52):                                        # a whole group missing too
            holes[k] = None
        self.check(holes, *complex_(holes, miss=1, R=-10.0, E=-4), R=-10.0, E=-4)
        self.check(holes, *complex_(holes, order=2, miss=1, R=-10.0, E=-4), R=-10.0, E=-4)
        self.check(holes, *complex_(holes, order=1, miss=1), R=0.0)

    def test_bitmap(self):
        n = self.NX * self.NY
        rng = random.Random(9)
        bitmap = [rng.random() < 0.6 for _ in range(n)]
        ints = field_ints(sum(bitmap), seed=2)
        self.check(ints, *simple(ints, 9, R=-10.0), R=-10.0, bitmap=bitmap)
        self.check(ints, *complex_(ints, order=2, R=-10.0, E=-4), R=-10.0, E=-4, bitmap=bitmap)

    def test_plain_python_in_small_pieces(self):
        """Plain Python works through a field in pieces (so the screen gets turns): the same
        numbers whatever the pieces' size."""
        n = self.NX * self.NY
        ints = field_ints(n, seed=21)
        holes = [None if i % 13 == 0 else x for i, x in enumerate(ints)]
        bufs = [message((0, 16, 196), *simple(ints, 8), self.NX, self.NY),
                message((0, 16, 196), *complex_(ints, order=2), self.NX, self.NY),
                message((0, 16, 196), *complex_(holes, order=2, miss=1), self.NX, self.NY)]
        grib2.USE_NUMPY = False
        whole = [next(grib2.messages(b)).values() for b in bufs]
        levels = [next(grib2.messages(b)).levels(lambda v: int(v) % 256) for b in bufs]
        grib2.CHUNK = 7
        self.assertEqual([next(grib2.messages(b)).values() for b in bufs], whole)
        self.assertEqual([next(grib2.messages(b)).levels(lambda v: int(v) % 256) for b in bufs], levels)

    def test_rows_are_laid_north_up(self):
        nx, ny = 4, 3
        ints = list(range(12))                                         # the message's own order
        for scan, rows in ((0x00, [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]]),
                           (0x40, [[8, 9, 10, 11], [4, 5, 6, 7], [0, 1, 2, 3]]),
                           (0x80, [[3, 2, 1, 0], [7, 6, 5, 4], [11, 10, 9, 8]]),
                           (0xC0, [[11, 10, 9, 8], [7, 6, 5, 4], [3, 2, 1, 0]])):
            buf = message((0, 16, 196), *simple(ints, 4), nx, ny, scan=scan)
            asked = []

            def fn(v):
                asked.append(v)
                return int(v)
            got = self.both(buf, lambda m: list(m.levels(fn)))
            self.assertEqual(got, [x for r in rows for x in r], scan)
            self.assertEqual(sorted(set(asked)), [float(x) for x in range(12)])   # once a number, not a point
            self.assertEqual(len(asked), 12 * len(self.ways()))

    def test_what_isnt_read_says_so(self):
        nx, ny = self.NX, self.NY
        ints = field_ints(nx * ny)
        good = message((0, 16, 196), *simple(ints, 8), nx, ny)
        with self.assertRaises(grib2.GribError):
            grib2.Message(good[:-10])                                  # cut off
        with self.assertRaises(grib2.GribError):
            grib2.Message(b"GRIB" + b"\0\0\0\1" + good[8:])            # GRIB edition 1
        with self.assertRaises(grib2.GribError):
            grib2.Message(b"BUFR" + good[4:])
        drs, data = simple(ints, 8, template=40)                       # JPEG 2000
        with self.assertRaises(grib2.GribError):
            next(grib2.messages(message((0, 16, 196), drs, data, nx, ny))).codes()
        with self.assertRaises(grib2.GribError):                       # a latitude-longitude grid
            next(grib2.messages(message((0, 16, 196), *simple(ints, 8), nx, ny, template=0))).grid
        with self.assertRaises(grib2.GribError):                       # rows boustrophedon
            next(grib2.messages(message((0, 16, 196), *simple(ints, 8), nx, ny, scan=0x10))).grid
        with self.assertRaises(grib2.GribError):                       # a bitmap from elsewhere
            next(grib2.messages(message((0, 16, 196), *simple(ints, 8), nx, ny, bitmap_flag=254))).codes()
        drs, data = simple(ints, 8)
        with self.assertRaises(grib2.GribError):                       # the numbers cut short
            next(grib2.messages(message((0, 16, 196), drs, data[:-20], nx, ny))).codes()
        drs, data = complex_(ints, order=2)
        bad = drs[:42] + u(99, 4) + drs[46:]                           # the last group too long
        with self.assertRaises(grib2.GribError):
            next(grib2.messages(message((0, 16, 196), bad, data, nx, ny))).codes()
        self.assertEqual(list(grib2.messages(b"nothing here")), [])

    def test_two_messages_side_by_side(self):
        nx, ny = self.NX, self.NY
        a = message((0, 1, 36), *simple([1] * (nx * ny), 1), nx, ny)
        b = message((0, 1, 34), *simple([0] * (nx * ny), 1), nx, ny)
        got = [(m.category, m.number) for m in grib2.messages(b"junk" + a + b + b"tail")]
        self.assertEqual(got, [(1, 36), (1, 34)])


# ---------------------------------------------------------------------------- an HRRR hour, made up
PLACES = {"rain": (32.78, -96.80, 30, 1), "storms": (35.47, -97.52, 50, 1), "snow": (39.74, -104.99, 26, 2),
          "sleet": (39.10, -94.58, 28, 4), "ice": (36.16, -86.78, 24, 8), "mix": (41.88, -87.63, 22, 1 | 2),
          "aloft": (33.75, -84.39, 30, 0)}
CLASS_FOR = {"rain": 1, "storms": 1, "snow": 2, "sleet": 3, "ice": 4, "mix": 5, "aloft": 0}
_MADE = {}


def pack01(buf):
    return packed(bytes(buf).translate(bytes.maketrans(b"\x00\x01", b"01")).decode("ascii"))


def made_up_file():
    """(an hour's file, its .idx): the simulated radar at PLACES and the four type flags, on
    the HRRR's grid, laid out as NOAA's files are (other fields between them)."""
    if "file" in _MADE:
        return _MADE["file"]
    g = hrrr.GRID
    nx, ny = g.nx, g.ny
    n = nx * ny
    refc = bytearray(n)                       # 0 is -10 dBZ: no echo
    flags = {bit: bytearray(n) for bit in (1, 2, 4, 8)}
    for lat, lon, dbz, bits in PLACES.values():
        c, r = g.colrow(lat, lon)
        ci, ri = int(c), int(r)
        for rr in range(ri - 8, ri + 9):
            j = ny - 1 - rr                   # the file's rows run south to north
            a, b = j * nx + ci - 8, j * nx + ci + 9
            refc[a:b] = bytes([dbz + 10]) * (b - a)
            for bit in flags:
                if bits & bit:
                    flags[bit][a:b] = b"\x01" * (b - a)
    drs = section(5, u(n, 4) + u(0, 2) + struct.pack(">f", -10.0) + sm(0, 2) + sm(0, 2) + bytes([8, 0]))
    parts = [("REFC", "entire atmosphere", message((0, 16, 196), drs, bytes(refc), nx, ny)),
             ("RETOP", "cloud top", b"another field" * 50)]
    one = section(5, u(n, 4) + u(0, 2) + struct.pack(">f", 0.0) + sm(0, 2) + sm(0, 2) + bytes([1, 0]))
    for name, num, bit in (("CSNOW", 36, 2), ("CICEP", 35, 4), ("CFRZR", 34, 8), ("CRAIN", 33, 1)):
        parts.append((name, "surface", message((0, 1, num), one, pack01(flags[bit]), nx, ny)))
    parts.append(("SFCR", "surface", b"the rest of the file" * 40))
    blob, idx, pos = b"", [], 0
    for k, (name, level, raw) in enumerate(parts, 1):
        idx.append(f"{k}:{pos}:d=2026120418:{name}:{level}:6 hour fcst:")
        blob += raw
        pos += len(raw)
    _MADE["file"] = (blob, "\n".join(idx) + "\n")
    return _MADE["file"]


class FakeBucket:
    """NOAA's HRRR bucket on AWS as hrrr.Source asks it, offline: each run's listing (the hours
    in `ready`, with the next one's file out before its index), each hour's .idx, and parts of
    the made-up hour's file (as asked with Range, unless `whole`)."""

    def __init__(self, ready=None, whole=False):
        self.file, self.idx = made_up_file()
        self.ready = ready or {}
        self.whole = whole
        self.asked = []
        self.lock = threading.Lock()

    def fetch(self, url, headers=None, ttl=0, min_age=0, keep=True, sniff=True, **kw):
        with self.lock:
            self.asked.append((url, dict(headers or {})))
        parts = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        if q.get("list-type") == "2":
            m = re.fullmatch(r"hrrr\.(\d{8})/conus/hrrr\.t(\d\d)z\.wrfsfcf", q["prefix"])
            cycle = calendar.timegm(time.strptime(m.group(1) + m.group(2), "%Y%m%d%H"))
            hours = sorted(self.ready.get(cycle, ()))
            keys = []
            for f in hours:
                stem = f"hrrr.{m.group(1)}/conus/hrrr.t{m.group(2)}z.wrfsfcf{f:02d}.grib2"
                keys += [stem, stem + ".idx"]
            if hours:
                keys.append(f"hrrr.{m.group(1)}/conus/hrrr.t{m.group(2)}z.wrfsfcf{hours[-1] + 1:02d}.grib2")
            items = "".join(f"<Contents><Key>{k}</Key><Size>1</Size></Contents>" for k in keys)
            return ('<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/'
                    f'2006-03-01/"><Name>noaa-hrrr-bdp-pds</Name>{items}</ListBucketResult>').encode()
        if parts.path.endswith(".grib2.idx"):
            return self.idx.encode()
        if parts.path.endswith(".grib2"):
            rng = (headers or {}).get("Range")
            if rng is None or self.whole:
                return self.file
            a, b = rng.split("=", 1)[1].split("-")
            return self.file[int(a):(int(b) + 1) if b else None]
        raise ApiError(404, "not found")


def config(**over):
    c = json.loads(json.dumps(DEFAULTS))
    c["sources"] = {s.id: {"enabled": False} for s in S.SOURCES}
    c["sources"]["hrrr"] = {"enabled": True}
    c.update(over)
    return c


class CacheCase(unittest.TestCase):
    """Each test with an empty disk cache of its own."""

    def setUp(self):
        self._cache = hrrr.CACHE
        hrrr.CACHE = tempfile.mkdtemp(prefix="sd-hrrr-")

    def tearDown(self):
        hrrr.CACHE = self._cache


class TestCodes(unittest.TestCase):
    def test_a_code_holds_the_type_and_the_strength(self):
        for cls in range(len(hrrr.CLASSES)):
            for dbz in (0, 5, 19.9, 20, 39, 40, 55, 77, 90):
                code = hrrr.code_of(dbz, cls)
                self.assertTrue(0 < code < 256)
                self.assertEqual(hrrr.class_of(code), cls)
                self.assertLessEqual(abs(hrrr.dbz_of(code) - min(dbz, 79)), 1.0)
        self.assertEqual(hrrr.code_of(-5), 0)
        self.assertIsNone(hrrr.dbz_of(0))
        self.assertIsNone(hrrr.class_of(0))

    def test_the_flags_make_the_class(self):
        lut = hrrr.BITS_LUT
        self.assertEqual([lut[b] // hrrr.BUCKETS for b in (0, 1, 2, 4, 8, 3, 6, 9, 15)], [0, 1, 2, 3, 4, 5, 5, 5, 5])
        self.assertEqual(hrrr.TYPE_BITS[(0, 1, 33)], 1)                # WMO's numbers, as the files have them
        self.assertEqual(hrrr.TYPE_BITS[(0, 1, 195)], 2)               # and NCEP's older ones

    def test_at_least(self):
        lut = hrrr.at_least_lut(hrrr.WET_DBZ)
        self.assertEqual(lut[hrrr.code_of(25, 1)], 255)
        self.assertEqual(lut[hrrr.code_of(15, 1)], 0)
        self.assertEqual(lut[0], 0)

    def test_runs(self):
        six = utc(2026, 12, 5, 6)
        long_run = hrrr.Run(six, range(0, 60))
        self.assertEqual(long_run.hours, 48)
        self.assertEqual(len(long_run.ready), 49)                       # 0 to 48, the rest ignored
        self.assertTrue(long_run.complete())
        short = hrrr.Run(six + 3600, (0, 1, 2))
        self.assertEqual(short.hours, 18)
        self.assertFalse(short.complete())
        self.assertEqual(short.hour_of(six + 3 * 3600), 2)
        self.assertIsNone(short.hour_of(six + 3 * 3600 + 60))         # not on the hour
        self.assertIsNone(short.hour_of(six))                         # before it started
        self.assertTrue(short.has(six + 3 * 3600))
        self.assertFalse(short.has(six + 5 * 3600))                   # not out yet
        self.assertEqual(short.last_valid(), six + 3 * 3600)
        self.assertEqual(hrrr.cycle_text(six), "2026120506")
        self.assertEqual(hrrr.utc_hour(six + 3599), six)

    def test_the_grid_covers_the_lower_48(self):
        for place in (HOME, (47.61, -122.33), (25.76, -80.19), (44.98, -93.27), (40.71, -74.01)):
            self.assertTrue(hrrr.in_grid(*place), place)
        for place in ((21.31, -157.86), (61.22, -149.90), (51.5, -0.1), (18.47, -66.11), (None, None)):
            self.assertFalse(hrrr.in_grid(*place), place)


class TestIndex(unittest.TestCase):
    REAL = ("1:0:d=2026120418:REFC:entire atmosphere:6 hour fcst:\n"
            "2:720830:d=2026120418:RETOP:cloud top:6 hour fcst:\n"
            "92:64165321:d=2026120418:FROZR:surface:5-6 hour acc fcst:\n"
            "93:64240894:d=2026120418:CSNOW:surface:6 hour fcst:\n"
            "94:64262665:d=2026120418:CICEP:surface:6 hour fcst:\n"
            "95:64264177:d=2026120418:CFRZR:surface:6 hour fcst:\n"
            "96:64268286:d=2026120418:CRAIN:surface:6 hour fcst:\n"
            "97:64351198:d=2026120418:SFCR:surface:6 hour fcst:\n")

    def test_the_two_parts_read(self):
        entries = hrrr.parse_idx(self.REAL + "junk line\n")
        self.assertEqual(len(entries), 8)
        refc, types = hrrr.ranges(entries)
        self.assertEqual(refc, (0, 720829))
        self.assertEqual(types, (64240894, 64351197))                   # the four flags, side by side

    def test_no_radar_no_hour(self):
        with self.assertRaises(ApiError):
            hrrr.ranges(hrrr.parse_idx(self.REAL.replace("REFC", "REFD")))

    def test_flags_missing_or_last(self):
        less = "".join(ln + "\n" for ln in self.REAL.splitlines() if "CICEP" not in ln)
        self.assertIsNone(hrrr.ranges(hrrr.parse_idx(less))[1])        # drawn without types
        last = "".join(ln + "\n" for ln in self.REAL.splitlines() if "SFCR" not in ln)
        self.assertIsNone(hrrr.ranges(hrrr.parse_idx(last))[1])        # the end isn't known


class TestDecode(CacheCase):
    def test_every_type_where_it_was_put(self):
        blob, idx = made_up_file()
        refc, types = hrrr.ranges(hrrr.parse_idx(idx))
        codes = hrrr.decode(blob[refc[0]:refc[1] + 1], blob[types[0]:types[1] + 1])
        self.assertEqual(codes.mode, "L")
        self.assertEqual(codes.size, (hrrr.GRID.nx, hrrr.GRID.ny))
        for name, (lat, lon, dbz, _bits) in PLACES.items():
            c, r = hrrr.GRID.colrow(lat, lon)
            code = codes.getpixel((int(c), int(r)))
            self.assertEqual(code, hrrr.code_of(dbz, CLASS_FOR[name]), name)
        self.assertEqual(codes.getpixel((5, 5)), 0)                    # no echo
        bare = hrrr.decode(blob[refc[0]:refc[1] + 1])                  # without the flags: no types
        c, r = hrrr.GRID.colrow(*PLACES["snow"][:2])
        self.assertEqual(hrrr.class_of(bare.getpixel((int(c), int(r)))), 0)

    def test_what_a_place_gets(self):
        blob, idx = made_up_file()
        refc, types = hrrr.ranges(hrrr.parse_idx(idx))
        codes = hrrr.decode(blob[refc[0]:refc[1] + 1], blob[types[0]:types[1] + 1])
        kinds = {}
        for name, (lat, lon, dbz, _bits) in PLACES.items():
            st = hrrr.stats(codes, hrrr.near_box(lat, lon, 10), (lat, lon))
            self.assertEqual(st["wet"], 1.0 if dbz >= 20 else 0.0, name)
            self.assertEqual(st["here"][0], hrrr.dbz_of(hrrr.code_of(dbz)), name)
            kinds[name] = hrrr.kind_of(st)
        self.assertEqual(kinds, {"rain": "rain", "storms": "storms", "snow": "snow", "sleet": "sleet", "ice": "ice",
                                 "mix": "mix", "aloft": "rain"})
        far = hrrr.stats(codes, hrrr.near_box(44.98, -93.27, 10), (44.98, -93.27))
        self.assertEqual((far["max"], far["wet"], hrrr.kind_of(far)), (None, 0.0, "dry"))
        self.assertIsNone(hrrr.kind_of(None))
        self.assertIsNone(hrrr.near_box(21.31, -157.86, 10))

    def test_near_is_as_big_as_the_circle(self):
        c0, r0, c1, r1 = hrrr.near_box(HOME[0], HOME[1], 10)
        area = (c1 - c0) * (r1 - r0) * hrrr.GRID.km() ** 2
        circle = math.pi * (10 * 1.609344) ** 2
        self.assertLess(abs(area - circle) / circle, 0.25)

    def test_another_grid_or_no_radar_is_an_error(self):
        drs, data = simple([0] * 391, 8)
        with self.assertRaises(ApiError):
            hrrr.decode(message((0, 16, 196), drs, data, 23, 17))
        with self.assertRaises(ApiError):
            hrrr.decode(message((0, 1, 36), drs, data, 23, 17))

    def test_kept_small_on_the_disk(self):
        blob, idx = made_up_file()
        refc, _types = hrrr.ranges(hrrr.parse_idx(idx))
        codes = hrrr.decode(blob[refc[0]:refc[1] + 1])
        raw = hrrr.pack(codes)
        self.assertLess(len(raw), 200 * 1024)
        self.assertEqual(hrrr.unpack(raw).tobytes(), codes.tobytes())
        for bad in (b"", b"nope", raw[:4] + (10).to_bytes(2, "big") + raw[6:]):
            with self.assertRaises(Exception):
                hrrr.unpack(bad)
        cyc = hrrr.utc_hour(time.time()) - 3600
        self.assertFalse(hrrr.disk_has(cyc, 3))
        self.assertIsNone(hrrr.disk_load(cyc, 3))
        self.assertTrue(hrrr.disk_save(cyc, 3, codes))
        self.assertTrue(hrrr.disk_has(cyc, 3))
        self.assertEqual(hrrr.disk_load(cyc, 3).tobytes(), codes.tobytes())

    def test_old_runs_leave_the_disk(self):
        codes = Image.new("L", (hrrr.GRID.nx, hrrr.GRID.ny), 0)
        now = utc(2026, 12, 5, 12)
        for cyc in (now - 3600, now - 47 * 3600, now - 49 * 3600, now - 5 * 86400):
            hrrr.disk_save(cyc, 0, codes)
        stale = os.path.join(hrrr.CACHE, "x.part")
        fresh = os.path.join(hrrr.CACHE, "y.part")
        for p in (stale, fresh):
            with open(p, "wb") as fh:
                fh.write(b"half")
        os.utime(stale, (now - 7200, now - 7200))
        os.utime(fresh, (now - 60, now - 60))
        self.assertEqual(hrrr.disk_prune(now), 3)
        self.assertEqual(sorted(os.listdir(hrrr.CACHE)),
                         sorted([os.path.basename(hrrr.disk_path(now - 3600, 0)),
                                 os.path.basename(hrrr.disk_path(now - 47 * 3600, 0)), "y.part"]))


class TestSource(CacheCase):
    CYCLE = utc(2026, 12, 5, 14)

    def test_addresses(self):
        src = hrrr.Source(FakeBucket())
        cfg = config()
        self.assertEqual(src.run_url(cfg, self.CYCLE),
                         "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/?list-type=2&max-keys=500"
                         "&prefix=hrrr.20261205/conus/hrrr.t14z.wrfsfcf")
        self.assertEqual(src.file_url(cfg, self.CYCLE, 7),
                         "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.20261205/conus/hrrr.t14z.wrfsfcf07.grib2")

    def test_a_runs_hours_are_those_with_an_index(self):
        bucket = FakeBucket({self.CYCLE: range(0, 6)})
        run = hrrr.Source(bucket).list_run(config(), self.CYCLE)
        self.assertEqual(run.cycle, self.CYCLE)
        self.assertEqual(sorted(run.ready), [0, 1, 2, 3, 4, 5])          # hour 6's file is out, its index isn't
        self.assertEqual(run.hours, 18)
        self.assertEqual(hrrr.Source(bucket).list_run(config(), self.CYCLE - 3600).ready, frozenset())

    def test_an_hour_is_two_ranged_reads(self):
        bucket = FakeBucket({self.CYCLE: range(0, 6)})
        src = hrrr.Source(bucket)
        codes = src.field(config(), self.CYCLE, 3)
        c, r = hrrr.GRID.colrow(*HOME)
        self.assertEqual(codes.getpixel((int(c), int(r))), hrrr.code_of(30, 1))
        blob, idx = made_up_file()
        refc, types = hrrr.ranges(hrrr.parse_idx(idx))
        gets = [(url, h) for url, h in bucket.asked]
        self.assertEqual(gets[0][0], src.file_url(config(), self.CYCLE, 3) + ".idx")
        self.assertEqual([h.get("Range") for _u, h in gets[1:]],
                         [f"bytes={refc[0]}-{refc[1]}", f"bytes={types[0]}-{types[1]}"])
        self.assertEqual(src.bytes_in, refc[1] - refc[0] + 1 + types[1] - types[0] + 1)
        self.assertLess(src.bytes_in, 3 * 1024 * 1024)
        # nothing but the range: no key, no address, no name
        self.assertTrue(all(set(h) <= {"Range"} for _u, h in gets))
        src.field(config(), self.CYCLE, 3)
        self.assertEqual(sum(1 for url, _h in bucket.asked if url.endswith(".idx")), 1)   # the index is kept

    def test_the_whole_file_is_refused(self):
        src = hrrr.Source(FakeBucket({self.CYCLE: range(0, 6)}, whole=True))
        with self.assertRaises(ApiError) as cm:
            src.field(config(), self.CYCLE, 3)
        self.assertIn("whole file", str(cm.exception))

    def test_turned_off(self):
        cfg = config()
        cfg["sources"]["hrrr"] = {"enabled": False}
        src = hrrr.Source(FakeBucket({self.CYCLE: range(0, 6)}))
        for call in (lambda: src.list_run(cfg, self.CYCLE), lambda: src.field(cfg, self.CYCLE, 1)):
            with self.assertRaises(ApiError) as cm:
                call()
            self.assertIn("turned off", str(cm.exception))

    def test_an_odd_listing(self):
        class Odd(FakeBucket):
            def fetch(self, url, headers=None, **kw):
                return b"<html>busy</html>"
        with self.assertRaises(ApiError):
            hrrr.Source(Odd()).list_run(config(), self.CYCLE)


# ---------------------------------------------------------------------------- the scenarios
def run_set(now, stalled=None):
    """The runs out at `now` (15:10Z): every hour's back to 08Z (18 hours each) and the long
    ones of 12Z, 06Z and 00Z (48 hours)."""
    top = hrrr.utc_hour(now) - 3600
    runs = []
    for k in range(0, 16):
        cyc = top - k * 3600
        hours = hrrr.run_hours(cyc)
        if k <= 6 or hours == 48:
            ready = range(0, hours + 1)
            if stalled and cyc in stalled:
                ready = range(0, stalled[cyc] + 1)
            runs.append(hrrr.Run(cyc, ready))
    return runs


NOW = utc(2026, 12, 5, 15, 10)              # 9:10 AM in Dallas, Saturday
H = 3600


def hour(h):
    """Hours from 00Z, December 5th (24 is 00Z on the 6th)."""
    return utc(2026, 12, 5, 0) + h * H


def stat(kind):
    if kind == "dry":
        return {"max": None, "wet": 0.0, "storm": 0.0, "cls": None, "here": None}
    if kind == "storms":
        return {"max": 47.0, "wet": 0.7, "storm": 0.2, "cls": 1, "here": (47.0, 1)}
    cls = {"rain": 1, "snow": 2, "sleet": 3, "ice": 4, "mix": 5}[kind]
    return {"max": 31.0, "wet": 0.6, "storm": 0.0, "cls": cls, "here": (31.0, cls)}


# what each run (by its start, UTC) brings home in the outlook's hours: (kind, from, to)
STORY = {14: ("rain", 18, 21), 13: ("rain", 19, 22), 12: ("storms", 18, 20), 11: ("dry", None, None),
         10: ("rain", 17, 18), 9: ("rain", 24, 26)}


def story_stats(plan):
    out = {}
    for vt in plan.window():
        for cyc, f in plan.members[vt]:
            kind, a, b = STORY.get(time.gmtime(cyc).tm_hour, ("dry", None, None))
            wet = a is not None and hour(a) <= vt <= hour(b)
            out[(cyc, f)] = stat(kind if wet else "dry")
    return out


class TestPlan(unittest.TestCase):
    def test_each_hour_from_the_newest_runs(self):
        plan = SC.Plan(run_set(NOW), NOW, 6)
        self.assertEqual(plan.start, hour(15))
        self.assertEqual(plan.hours[0], hour(15))
        self.assertEqual(plan.hours[-1], hour(60))                     # 12Z's 48 hours: Monday 12Z
        self.assertEqual(plan.hours, list(range(hour(15), hour(60) + 1, H)))
        self.assertEqual(plan.members[hour(15)], [(hour(14), 1), (hour(13), 2), (hour(12), 3), (hour(11), 4),
                                                  (hour(10), 5), (hour(9), 6)])
        # past where the hourly runs reach, the long ones
        self.assertEqual([c for c, _f in plan.members[hour(40)]], [hour(12), hour(6), hour(0)])
        self.assertEqual(plan.latest, hour(14))
        self.assertEqual(plan.runs, sorted(plan.runs, reverse=True))
        keys = plan.keys()
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(plan.window(), plan.hours[:12])

    def test_fewer_runs_and_stalled_ones(self):
        three = SC.Plan(run_set(NOW), NOW, 3)
        self.assertTrue(all(len(m) <= 3 for m in three.members.values()))
        stalled = SC.Plan(run_set(NOW, {hour(14): 4}), NOW, 6)       # 14Z has hours 0 to 4 out
        self.assertEqual(stalled.members[hour(18)][0], (hour(14), 4))
        self.assertEqual(stalled.members[hour(19)][0], (hour(13), 6))  # its hour 5 isn't out
        self.assertEqual(SC.Plan([], NOW).hours, [])
        self.assertEqual(SC.Plan([hrrr.Run(hour(14), ())], NOW).hours, [])

    def test_nearest_hour(self):
        plan = SC.Plan(run_set(NOW), NOW, 6)
        self.assertEqual(plan.index_of(None), 0)
        self.assertEqual(plan.index_of(hour(17) + 1000), 2)
        self.assertEqual(plan.index_of(hour(99)), len(plan.hours) - 1)
        self.assertIsNone(SC.Plan([], NOW).index_of(hour(16)))

    def test_runs_worth_listing(self):
        got = SC.wanted_cycles(hour(14), 6)
        self.assertEqual(got[:9], [hour(14) - k * H for k in range(9)])
        for cyc in (hour(12), hour(6), hour(0), hour(-6), hour(-12), hour(-18), hour(-24), hour(-30)):
            self.assertIn(cyc, got)
        self.assertGreaterEqual(min(got), hour(14) - 48 * H)


class TestOutlook(unittest.TestCase):
    def setUp(self):
        self.plan = SC.Plan(run_set(NOW), NOW, 6)
        self.stats = story_stats(self.plan)
        self.F = F_sat()

    def test_grouped_by_what_and_when(self):
        o = SC.outlook(self.plan, self.stats)
        self.assertEqual((o["n"], o["known"], o["need"]), (6, 72, 72))
        self.assertEqual(o["window"], (hour(15), hour(26)))
        got = [(g["kind"], [time.gmtime(c).tm_hour for c in g["runs"]], g["first"], g["last"]) for g in o["groups"]]
        self.assertEqual(got, [("rain", [14, 13, 10], hour(17), hour(19)), ("storms", [12], hour(18), hour(18)),
                               ("rain", [9], hour(24), hour(24)), ("dry", [11], None, None)])
        self.assertEqual(o["groups"][0]["rep"], hour(14))             # the newest run of the group
        self.assertIsNone(o["later"])

    def test_the_headline(self):
        o = SC.outlook(self.plan, self.stats)
        title, style, words = SS.headline(o, self.F, "Dallas")
        self.assertEqual(title, "Rain possible")
        self.assertEqual(style, "p_rain2")
        self.assertEqual(words, "3 of 6 runs bring rain to Dallas, starting between 11 AM and 1 PM. 1 brings storms, "
                                "starting around 12 PM. 1 more brings rain or worse at other times. 1 stays dry.")
        dry = SC.outlook(self.plan, {k: stat("dry") for k in self.stats})
        self.assertEqual(SS.headline(dry, self.F, "Dallas"),
                         ("Dry", "good", "None of the 6 runs bring rain to Dallas in the next 12 hours."))
        self.assertEqual(SS.headline({"n": 0}, self.F, "Dallas")[0], "Reading the runs…")

    def test_rain_already_falling_starts_now(self):
        stats = {k: stat("rain") for k in self.stats}
        o = SC.outlook(self.plan, stats)
        title, _s, words = SS.headline(o, self.F, "Dallas")
        self.assertEqual(title, "Rain likely")
        self.assertEqual(words, "6 of 6 runs bring rain to Dallas, starting now.")

    def test_best_and_worst_follow_one_run(self):
        for vt in self.plan.window():
            worst = SC.pick(self.plan, self.stats, "worst", vt)
            best = SC.pick(self.plan, self.stats, "best", vt)
            self.assertEqual(worst[0], hour(12), vt)                    # the run with storms
            self.assertEqual(best[0], hour(11), vt)                     # the dry one
            self.assertEqual(SC.pick(self.plan, self.stats, "latest", vt), self.plan.members[vt][0])
        self.assertEqual(SC.pick(self.plan, {}, "worst", hour(15)), self.plan.members[hour(15)][0])
        self.assertIsNone(SC.pick(self.plan, self.stats, "latest", hour(99)))

    def test_hour_rows(self):
        rows = SC.hour_rows(self.plan, self.stats)
        self.assertEqual(len(rows), len(self.plan.hours))
        vt, mem, known, wet, storm, kinds = rows[3]                     # 18Z
        self.assertEqual((vt, mem, known, wet, storm), (hour(18), 6, 6, 3, 1))     # 14Z, 12Z (storms), 10Z
        self.assertEqual(kinds, {"rain": 2, "storms": 1, "dry": 3})
        self.assertEqual(SS.hour_words(rows[3]), ("3/6 rain", "p_rain2"))
        self.assertEqual(SS.hour_words(rows[0]), ("0/6 dry", "dim"))
        self.assertEqual(rows[-1][2], 0)                                # not read yet
        self.assertEqual(SS.hour_words(rows[-1]), ("…", "dim"))
        self.assertEqual(SS.hour_words((0, 6, 6, 2, 1, {"storms": 1, "rain": 1})), ("2/6 storms", "p_storm"))
        self.assertEqual(SS.row_kind((0, 6, 6, 2, 1, {"storms": 1, "rain": 1})), "storms")
        self.assertEqual(SS.row_kind(rows[0]), "dry")

    def test_later(self):
        stats = dict(self.stats)
        vt = hour(30)                                                  # 06Z Sunday: midnight in Dallas
        for k in self.plan.members[vt][:2]:
            stats[k] = stat("rain")
        for k in self.plan.members[vt][2:]:
            stats[k] = stat("dry")
        o = SC.outlook(self.plan, stats)
        n = len(self.plan.members[vt])
        self.assertEqual(o["later"], (vt, 2, 0, n))
        self.assertEqual(SS.later_text(o, self.F), f"Later: rain in 2 of {n} runs Sunday overnight.")
        o["later"] = (vt, 0, 0, n)
        self.assertEqual(SS.later_text(o, self.F), "Later: dry in every run that reaches it.")


class TestWords(unittest.TestCase):
    def setUp(self):
        self.F = F_sat()

    def test_when_it_starts(self):
        F = self.F
        cst = 6 * H                                                    # CST is six hours behind UTC
        self.assertEqual(SS.span_words(F, hour(22) + cst, hour(22) + cst), "around 10 PM")
        self.assertEqual(SS.span_words(F, hour(16) + cst, hour(19) + cst), "between 4 and 7 PM")
        self.assertEqual(SS.span_words(F, hour(10) + cst, hour(13) + cst), "between 10 AM and 1 PM")
        self.assertEqual(SS.span_words(F, hour(28) + cst, hour(30) + cst), "Sunday between 4 and 6 AM")
        self.assertEqual(SS.span_words(F, hour(23) + cst, hour(26) + cst), "between 11 PM and 2 AM Sunday")
        self.assertEqual(SS.span_words(F, None, None), "")
        self.assertEqual(SS.span_short(F, hour(22) + cst, None), "~10 PM")
        self.assertEqual(SS.span_short(F, hour(16) + cst, hour(19) + cst), "4-7 PM")
        self.assertEqual(SS.span_short(F, hour(28) + cst, hour(30) + cst), "Sun 4-6 AM")
        self.assertEqual(SS.span_short(F, hour(23) + cst, hour(26) + cst), "11 PM-Sun 2 AM")

    def test_titles_say_its_simulated(self):
        F = self.F
        keys = [(hour(14), 1)]
        self.assertEqual(SS.titles(F, "latest", None, keys, hour(15), now=NOW),
                         ("9 AM · now", "Latest run · 8 AM", "Simulated radar · HRRR model"))
        self.assertEqual(SS.titles(F, "chance", None, keys * 6, hour(18), now=NOW)[:2],
                         ("12 PM · in 3 hours", "Chance of rain · 6 runs"))
        self.assertEqual(SS.titles(F, "storms", None, keys, hour(16), now=NOW)[:2],
                         ("10 AM · in 1 hour", "Chance of storms · 1 run"))
        self.assertEqual(SS.titles(F, "worst", None, [(hour(12), 3)], hour(15), now=NOW)[1],
                         "Worst case · run of 6 AM")
        self.assertEqual(SS.titles(F, "run", hour(13), [(hour(13), 2)], hour(15), now=NOW)[1], "Run of 7 AM")
        self.assertEqual(SS.titles(F, "run", hour(13), [], hour(40), now=NOW)[0], "Sunday 10 AM · in 25 hours")

    def test_small_words(self):
        self.assertEqual([SS.likely_word(x) for x in (0.9, 0.5, 0.2)], ["likely", "possible", "unlikely"])
        self.assertEqual(SS.day_part(self.F, hour(20)), "this afternoon")
        self.assertEqual(SS.day_part(self.F, hour(34)), "Sunday overnight")
        self.assertEqual(SS.day_part(self.F, hour(40)), "Sunday morning")
        self.assertEqual(SS.ahead_text(hour(15), now=NOW), "now")
        self.assertEqual(SS.run_chip(self.F, hour(14)), "8a")
        self.assertEqual(SS.run_chip(self.F, hour(2)), "Fri 8p")


# ---------------------------------------------------------------------------- colors and characters
class TestColors(unittest.TestCase):
    def test_precipitation_in_skydrops_colors_in_every_theme(self):
        for name in T.THEMES:
            pal = T.Theme(name).pal
            lut = SC.type_lut(pal)

            def rgb(dbz, cls):
                return tuple(lut[hrrr.code_of(dbz, cls)][:3])
            self.assertEqual(rgb(10, 1), tuple(pal["p_rain1"]), name)          # light rain
            self.assertEqual(rgb(36, 2), tuple(pal["p_snow3"]), name)          # snow, heavy
            self.assertEqual(rgb(30, 3), tuple(pal["p_sleet"]), name)
            self.assertEqual(rgb(30, 4), tuple(pal["p_ice"]), name)
            self.assertEqual(rgb(30, 5), tuple(pal["p_mix"]), name)
            storm = rgb(44, 1)

            def far(a, b):
                return sum((x - y) ** 2 for x, y in zip(a, b))
            self.assertLess(far(storm, pal["p_storm"]), far(storm, pal["p_rain3"]), name)   # storms gold
            self.assertEqual(lut[hrrr.code_of(3, 1)][3], 0)                   # under 5 dBZ: not drawn
            self.assertLess(lut[hrrr.code_of(30, 0)][3], lut[hrrr.code_of(30, 1)][3])     # aloft is faint
            self.assertEqual(SC.type_lut(pal, 20)[hrrr.code_of(15, 1)][3], 0)
            ch = SC.chance_lut("chance", pal)
            self.assertEqual(ch[0][3], 0)
            self.assertEqual(ch[int(255 * 0.05)][3], 0)                        # under 10%: nothing
            self.assertGreater(ch[255][3], 200)

    def test_styles_read_on_every_theme(self):
        for name in T.THEMES:
            th = T.Theme(name)
            for style in set(SC.KIND_STYLES.values()) | {"good", "warn", "label", "accent"}:
                fg = th.spec(style)[0]
                self.assertGreaterEqual(T.contrast(fg, th.pal["card_bg"]), 3.0, f"{name}:{style}")
                self.assertGreaterEqual(T.contrast(fg, th.pal["bg"]), 3.0, f"{name}:{style}")

    def test_keys(self):
        pal = T.Theme().pal
        kinds = SC.legend("type", "latest", pal)
        self.assertEqual([k for k, _c in kinds], ["Light rain", "Rain", "Heavy", "Storms", "Snow", "Sleet",
                                                  "Freezing rain", "Mix", "Aloft"])
        self.assertEqual(len(SC.legend_chars("latest")), len(kinds))
        chance = SC.legend("type", "chance", pal)
        self.assertEqual([k for k, _c in chance], ["10%", "30%", "50%", "70%", "90%"])
        self.assertEqual(SC.legend_chars("storms"), ["1", "3", "5", "7", "9"])


class TestCharacters(unittest.TestCase):
    def char(self, dbz, cls, **kw):
        return SC.cell_char(SC._PACK[hrrr.code_of(dbz, cls)], **kw)

    def test_what_falls_as_a_character(self):
        self.assertIsNone(self.char(10, 1))                             # drizzle: its color shows it
        self.assertEqual(self.char(17, 1), "-")
        self.assertEqual(self.char(30, 1), "o")
        self.assertEqual(self.char(36, 1), "O")
        self.assertEqual(self.char(45, 1), "@")
        self.assertEqual(self.char(20, 2), "*")
        self.assertEqual(self.char(20, 3), "%")
        self.assertEqual(self.char(20, 4), "~")
        self.assertEqual(self.char(20, 5), "&")
        self.assertEqual(self.char(30, 0), "'")
        self.assertIsNone(self.char(18, 0))                             # faint aloft: blank
        self.assertIsNone(self.char(17, 1, min_dbz=30))
        self.assertIsNone(SC.cell_char(0))
        self.assertEqual(SC.cell_char(255, chance=True), "9")
        self.assertEqual(SC.cell_char(128, chance=True), "5")
        self.assertIsNone(SC.cell_char(20, chance=True))                # under 10%

    def test_a_cell_shows_the_strongest_under_it(self):
        img = Image.new("L", (hrrr.GRID.nx, hrrr.GRID.ny), 0)
        c, r = hrrr.GRID.colrow(*HOME)
        img.paste(hrrr.code_of(30, 1), (int(c) - 20, int(r) - 20, int(c) + 21, int(r) + 21))
        img.paste(hrrr.code_of(48, 1), (int(c) - 1, int(r) - 1, int(c) + 2, int(r) + 2))   # a storm 9 km across
        view = SC.ScenSpec("latest", 0, (), HOME[0], HOME[1], 240, 60, 24, 2.0, "ascii").view()
        cells = SC.ascii_cells(view, img)
        px = cells.load()
        chars = {SC.cell_char(px[x, y]) for x in range(60) for y in range(24)}
        self.assertIn("@", chars)                                        # though a cell is 6 km by 13
        self.assertIn("o", chars)
        self.assertEqual(SC.cell_char(px[0, 0]), None)


class TestChance(unittest.TestCase):
    def fields(self):
        g = hrrr.GRID
        c, r = g.colrow(*HOME)
        box = (int(c) - 30, int(r) - 30, int(c) + 31, int(r) + 31)
        rain, storm, dry = (Image.new("L", (g.nx, g.ny), 0) for _ in range(3))
        rain.paste(hrrr.code_of(30, 1), box)
        storm.paste(hrrr.code_of(48, 1), box)
        return [rain, dry, storm]

    def test_share_of_runs(self):
        fields = self.fields()
        c, r = hrrr.GRID.colrow(*HOME)
        wet = SC.chance_map(fields, hrrr.WET_DBZ, 10)
        storms = SC.chance_map(fields, hrrr.STORM_DBZ, 10)
        self.assertEqual(wet.getpixel((int(c), int(r))), 170)            # 2 of 3
        self.assertEqual(storms.getpixel((int(c), int(r))), 85)          # 1 of 3
        self.assertEqual(wet.getpixel((10, 10)), 0)
        self.assertEqual(SC.chance_at(fields, hrrr.WET_DBZ, HOME[0], HOME[1], 10), (2, 3))
        self.assertEqual(SC.chance_at(fields, hrrr.STORM_DBZ, HOME[0], HOME[1], 10), (1, 3))
        self.assertIsNone(SC.chance_map([], 20, 10))

    def test_near_reaches_out_as_far_as_the_radius(self):
        g = hrrr.GRID
        one = Image.new("L", (g.nx, g.ny), 0)
        c, r = (int(v) for v in g.colrow(*HOME))
        one.putpixel((c, r), hrrr.code_of(30, 1))
        m = SC.dilate(one.point(hrrr.at_least_lut(20)), 5)
        self.assertEqual(m.getpixel((c + 5, r)), 255)
        self.assertEqual(m.getpixel((c, r - 5)), 255)
        self.assertEqual(m.getpixel((c + 7, r)), 0)


# ---------------------------------------------------------------------------- the manager
def blob_field(items):
    """A made-up hour's codes: [(lat, lon, half (cells), code)] squares, later ones on top."""
    img = Image.new("L", (hrrr.GRID.nx, hrrr.GRID.ny), 0)
    for lat, lon, half, code in items:
        c, r = hrrr.GRID.colrow(lat, lon)
        img.paste(code, (int(c - half), int(r - half), int(c + half) + 1, int(r + half) + 1))
    return img


SNOWY = (39.74, -104.99, 10, hrrr.code_of(26, 2))                     # always snowing in Denver
KINDS = {"dry": [SNOWY], "rain": [SNOWY, HOME + (25, hrrr.code_of(30, 1))],
         "storms": [SNOWY, HOME + (25, hrrr.code_of(30, 1)), HOME + (6, hrrr.code_of(48, 1))]}
_FIELDS = {}


def kind_field(kind):
    if kind not in _FIELDS:
        _FIELDS[kind] = blob_field(KINDS[kind])
    return _FIELDS[kind]


class FakeSource:
    """hrrr.Source offline: `runs` runs started each hour before the plan's first hour, each
    with hours 0 to 9 out. Run 1 (the newest) brings storms home from two hours in, run 2 rain
    from three, run 3 stays dry and run 4 brings rain from one hour in."""

    def __init__(self, runs=4, hours=10, start=None):
        self.start = start if start is not None else hrrr.utc_hour(time.time() + 1800)
        self.cycles = [self.start - k * H for k in range(1, runs + 1)]
        self.hours = hours
        self.calls, self.listed = [], []
        self.lock = threading.Lock()
        self.gate = None
        self.fail = set()
        self.bytes_in = 0

    def list_run(self, cfg, cycle):
        if not S.enabled(cfg, "hrrr"):
            raise ApiError(0, "the HRRR model is turned off in Settings (Data sources)")
        with self.lock:
            self.listed.append(cycle)
        return hrrr.Run(cycle, range(self.hours) if cycle in self.cycles else (), time.time())

    def kind(self, cycle, f):
        k = (self.start - cycle) // H
        d = (cycle + f * H - self.start) // H
        return {1: "storms" if d >= 2 else "dry", 2: "rain" if d >= 3 else "dry",
                4: "rain" if d >= 1 else "dry"}.get(k, "dry")

    def field(self, cfg, cycle, f):
        with self.lock:
            self.calls.append((cycle, f))
        gate = self.gate
        if gate is not None:
            gate(cycle, f)
        if (cycle, f) in self.fail:
            raise ApiError(0, "a made-up failure")
        return kind_field(self.kind(cycle, f))


class FakeStore:
    def __init__(self, cfg):
        self.http, self.cfg = None, cfg
        self.cfg_lock = threading.Lock()
        self.persisted = 0

    def cfg_copy(self):
        return dict(self.cfg)

    def persist(self):
        self.persisted += 1


class FakeRadar:
    """Only the place names the Scenarios screen asks the Radar screen's map for."""

    def _places(self, view, cfg):
        return list(TOWNS)


class Pics(Pictures):
    """Pictures as a terminal shows them: @img rows where it draws pixels, else the builder's
    text (block art or plain text), as canvas.ImageRegistry does."""

    def __init__(self, pixels=True, sextants=False, ascii_only=False):
        super().__init__(pixels)
        self.sextants, self.ascii = sextants, ascii_only
        self.current = {}

    def block(self, slot, key, cols, rows, builder, bg="text", back=None):
        self.asked[slot] = (cols, rows, builder)
        if self.pixels:
            return [[(" " * cols, ("@img", slot, r, bg))] for r in range(rows)]
        return builder("ascii" if self.ascii else "blocks", cols, rows)

    def begin_frame(self):
        pass


def model(lat=HOME[0], lon=HOME[1], name="Dallas, TX"):
    return {"loc": {"lat": lat, "lon": lon, "name": name}, "tz": CHICAGO}


def make_view(gmode="kitty", theme="weatherstar", src=None, radar=True, cell=(4, 8), **cfg):
    c = config(**cfg)
    store = FakeStore(c)
    mg = SC.ScenariosManager(store, FakeRadar() if radar else None)
    mg.src = src or FakeSource()
    ascii_only = gmode == "ascii"
    return types.SimpleNamespace(cfg=c, fmt=Fmt("imperial", CHICAGO), ascii=ascii_only, theme=T.Theme(theme),
                                 images=Pics(gmode == "kitty", sextants=gmode == "sextants", ascii_only=ascii_only),
                                 scen=mg, scen_state=SS.new_state(c), cell=cell,
                                 gmode="blocks" if gmode in ("sextants", "halves") else gmode, store=store)


def idle(mg, limit=60.0):
    t0 = time.time()
    while mg.busy() and time.time() - t0 < limit:
        time.sleep(0.02)


def drawn(v, W=110, H=34, m=None):
    """The Scenarios screen once its map has been drawn (its downloads run in the background):
    the picture of what the screen asks for, not one standing in for it while it's drawn."""
    m = m or model()
    out = None
    for _ in range(40):
        out = SS.render_scenarios(m, v, W, H)
        res = v.scen_state.get("_res")
        if res is not None and res.spec.key() == v.scen.wanted:
            return out
        idle(v.scen)
    return out


def settle(a, W=110, H=34, rounds=6):
    """Draw again while the manager has news, as the app does each time it's woken: a picture
    drawn ahead of time is asked for again once its hours are in."""
    for _ in range(rounds):
        before = a.scen.version
        a.once(W, H)
        idle(a.scen)
        if a.scen.version == before:
            break


def side_text(out):
    return [text(ln) for ln in out.get("side") or []]


def side_words(out):
    """The toolbox's words, its cards' edges taken off and wrapped lines joined."""
    rows = [t.strip().strip("│|").strip() for t in side_text(out)]
    return re.sub(r"\s+", " ", " ".join(rows))


class TestManager(CacheCase):
    def manager(self, **kw):
        v = make_view(**kw)
        mg = v.scen
        mg.list_now(v.cfg)
        return v, mg, mg.plan(v.cfg)

    def spec(self, v, plan, vt, what="latest", keys=None, look="pixels", w=320, h=240, layers=(), **kw):
        keys = keys if keys is not None else ([plan.members[vt][0]] if what not in SC.CHANCE_DBZ
                                             else plan.members[vt])
        return SC.ScenSpec(what, vt, keys, HOME[0], HOME[1], 240, w, h, 1.0, look, layers=layers, theme=v.theme,
                           home=HOME, home_name="Dallas", radius=10, cols=w if look != "pixels" else 0,
                           rows=h if look != "pixels" else 0, **kw)

    def test_the_runs_listed(self):
        v, mg, plan = self.manager()
        src = mg.src
        self.assertEqual(mg.newest, src.cycles[0])
        self.assertEqual(sorted(mg.runs), sorted(c for c in SC.wanted_cycles(src.cycles[0], 6)
                                                if c in mg.runs))
        self.assertEqual(plan.runs, src.cycles)
        self.assertEqual(plan.hours[0], src.start)
        self.assertEqual(len(plan.hours), 9)
        empty = make_view(src=FakeSource(runs=0)).scen
        with self.assertRaises(ApiError) as cm:
            empty.list_now(config())
        self.assertIn("no HRRR run", str(cm.exception))

    def test_a_scenario_drawn_over_the_map(self):
        v, mg, plan = self.manager()
        vt = plan.hours[4]
        spec = self.spec(v, plan, vt, layers=("towns", "ring"))
        res = mg.build(spec, v.cfg, patient=True)
        self.assertEqual(res.img.size, (320, 240))
        self.assertFalse(res.empty)
        hx, hy = res.view.to_px(*HOME)
        self.assertEqual(res.home[:2], (hx, hy))
        self.assertTrue(res.labels)                                       # towns
        pal = v.theme.pal
        px = res.img.getpixel((int(hx) - 4, int(hy) + 4))               # inside the storm, under home
        self.assertLess(sum((a - b) ** 2 for a, b in zip(px, pal["p_storm"])),
                        sum((a - b) ** 2 for a, b in zip(px, pal["p_rain2"])))
        corner = res.img.getpixel((2, res.img.size[1] - 3))
        empty = mg.build(self.spec(v, plan, vt, keys=[]), v.cfg, patient=True)
        self.assertTrue(empty.empty)
        self.assertEqual(empty.img.getpixel((2, res.img.size[1] - 3)), corner)   # no rain out there
        self.assertNotEqual(empty.img.getpixel((int(hx) - 4, int(hy) + 4)), px)
        got = mg.read_at(res, *HOME)
        self.assertEqual((got["dbz"], got["cls"]), (hrrr.dbz_of(hrrr.code_of(48, 1)), 1))
        self.assertIsNone(mg.read_at(res, 21.31, -157.86))
        with mg.lock:
            mg.fields.clear()                                            # no longer kept decoded
        self.assertEqual(mg.read_at(res, *HOME)["cls"], 1)              # read from the disk again
        with mg.lock:
            mg.fields.clear()
        os.remove(hrrr.disk_path(*res.spec.keys[0]))
        self.assertIsNone(mg.read_at(res, *HOME))                       # not here: "…", never "no echo"

    def test_radar_colors(self):
        v, mg, plan = self.manager()
        vt = plan.hours[4]
        res = mg.build(self.spec(v, plan, vt, colors="radar"), v.cfg, patient=True)
        typed = mg.build(self.spec(v, plan, vt), v.cfg, patient=True)
        hx, hy = res.view.to_px(*HOME)
        self.assertNotEqual(res.img.getpixel((int(hx) - 4, int(hy) + 4)), typed.img.getpixel((int(hx) - 4, int(hy) + 4)))

    def test_chance_maps(self):
        v, mg, plan = self.manager()
        vt = plan.hours[4]                                               # runs 1, 2 and 4 bring rain
        res = mg.build(self.spec(v, plan, vt, "chance"), v.cfg, patient=True)
        self.assertIsNotNone(res.chance)
        got = mg.read_at(res, *HOME)
        n = len(plan.members[vt])
        self.assertAlmostEqual(got["chance"], 100.0 * 3 / n, delta=1.0)
        storms = mg.build(self.spec(v, plan, vt, "storms"), v.cfg, patient=True)
        self.assertAlmostEqual(mg.read_at(storms, *HOME)["chance"], 100.0 / n, delta=1.0)

    def test_plain_text_shows_what_falls(self):
        v, mg, plan = self.manager(gmode="ascii")
        vt = plan.hours[4]
        spec = SC.ScenSpec("latest", vt, [plan.members[vt][0]], HOME[0], HOME[1], 240, 60, 24, 2.0, "ascii",
                           theme=v.theme, home=HOME, home_name="", cols=60, rows=24)
        res = mg.build(spec, v.cfg, patient=True)
        self.assertIsNotNone(res.ascii_cells)
        rows = [text(ln) for ln in SC.text_lines(res, 60, 24)]
        self.assertEqual(len(rows), 24)
        middle = "".join(rows[8:16])
        self.assertIn("@", middle)
        self.assertIn("o", middle)
        self.assertTrue(all(ord(ch) < 128 for row in rows for ch in row))

    def test_home_numbers(self):
        v, mg, plan = self.manager()
        mg.set_home(HOME[0], HOME[1], 10)
        mg.touch()
        mg.preload(v.cfg, plan)
        idle(mg)
        done, total = mg.progress(plan)
        self.assertEqual(done, total)
        self.assertEqual(total, len(plan.keys()))
        stats = mg.stats_copy()
        src = mg.src
        for key in plan.keys():
            self.assertEqual(hrrr.kind_of(stats[key]), src.kind(*key), key)
        o = mg.outlook(plan)
        self.assertEqual(o["n"], 4)
        self.assertEqual([(g["kind"], len(g["runs"])) for g in o["groups"]], [("rain", 2), ("storms", 1), ("dry", 1)])
        self.assertIs(mg.outlook(plan), o)                               # kept until something changes
        mg.set_home(33.0, -97.0, 10)                                     # another place: worked out again
        self.assertEqual(mg.stats_copy() and len(mg.stats_copy()) <= len(mg.fields), True)

    def test_the_hour_on_screen_comes_first(self):
        v, mg, plan = self.manager()
        src = mg.src
        hold = threading.Event()
        started = threading.Event()

        def gate(cycle, f):
            if not started.is_set():
                started.set()
                hold.wait(5)
        src.gate = gate
        keys = plan.keys()
        with mock.patch.object(SC, "FIELD_WORKERS", 1):
            mg.touch()
            mg.want_many(keys[:6], 3)
            started.wait(5)
            mg.want(keys[-1], 0)                                         # the map on screen wants this one
            hold.set()
            idle(mg)
        self.assertEqual(src.calls[0], keys[0])
        self.assertEqual(src.calls[1], keys[-1])

    def test_work_ahead_waits_for_the_hour_on_screen(self):
        v, mg, plan = self.manager()
        src = mg.src
        keys = plan.keys()
        times = {}
        release = threading.Event()

        def gate(cycle, f):
            times[(cycle, f)] = time.time()
            if (cycle, f) == keys[0]:
                release.wait(5)
                times["done"] = time.time()
        src.gate = gate
        mg.touch()
        mg.want(keys[0], 0)
        time.sleep(0.1)
        mg.want(keys[1], 2)                                              # ahead of time: holds back
        time.sleep(0.4)
        release.set()
        idle(mg)
        self.assertGreaterEqual(times[keys[1]], times["done"])

    def test_drawn_ahead_only_once_its_hours_are_here(self):
        v, mg, plan = self.manager()
        vt = plan.hours[2]
        spec = self.spec(v, plan, vt)
        asked = []
        mg.want = lambda key, prio=0: asked.append((key, prio))
        v0 = mg.version
        mg.prefetch(spec)
        idle(mg)
        self.assertEqual(asked, [(spec.keys[0], 1)])                     # fetched soon, not drawn yet
        self.assertEqual(mg.version, v0)                                 # and no redraw asked for
        self.assertFalse(mg.ready(spec))
        self.assertIsNone(mg.failure(("build", spec.key(), True)))
        del mg.want
        mg.field_wait(spec.keys[0])
        mg.prefetch(spec)
        idle(mg)
        self.assertTrue(mg.ready(spec))

    def test_a_failed_hour(self):
        v, mg, plan = self.manager()
        vt = plan.hours[1]
        key = plan.members[vt][0]
        mg.src.fail.add(key)
        with self.assertRaises(ApiError):
            mg.field_wait(key, until=time.time() + 5)
        self.assertIn(key, mg.failed)
        mg.want(key, 0)                                                  # not asked again at once
        self.assertNotIn(key, mg.queued)
        mg.invalidate()
        self.assertEqual(mg.failed, {})
        idle(mg)

    def test_kept_in_memory_when_the_disk_cant(self):
        v, mg, plan = self.manager()
        key = plan.keys()[0]
        with mock.patch.object(hrrr, "disk_save", lambda *a: False):
            codes = mg.field_wait(key)
        self.assertFalse(mg.disk_ok)
        self.assertIn(key, mg.packed)
        mg.fields.clear()
        self.assertEqual(mg.field_now(key).tobytes(), codes.tobytes())
        self.assertFalse(hrrr.disk_has(*key))

    def test_from_the_disk_on_the_next_start(self):
        v, mg, plan = self.manager()
        key = plan.keys()[0]
        mg.field_wait(key)
        again = make_view(src=FakeSource(start=mg.src.start)).scen
        self.assertIsNotNone(again.field_now(key))
        self.assertEqual(again.src.calls, [])

    def test_the_preloads_order(self):
        v, mg, plan = self.manager()
        asked = []
        mg.want = lambda key, prio=0: asked.append((key, prio))
        mg.preload(v.cfg, plan, first=plan.hours[3], view="latest")
        firsts = [k for k, p in asked if p == 1]
        self.assertEqual(firsts, [plan.members[plan.hours[i]][0] for i in (3, 4, 2, 5)])
        self.assertEqual(asked[len(firsts)][1], 2)
        self.assertEqual({k for k, _p in asked}, set(plan.keys()))
        self.assertEqual(asked[-1][1], 3)
        asked.clear()
        mg.preload(v.cfg, plan, first=plan.hours[3], view="chance")
        self.assertEqual({k for k, p in asked if p == 1}, set(plan.members[plan.hours[3]]) |
                         set(plan.members[plan.hours[4]]) | set(plan.members[plan.hours[2]]) |
                         set(plan.members[plan.hours[5]]))

    def test_start_preload(self):
        v = make_view()
        mg = v.scen
        mg.start_preload(v.cfg, HOME, 10)
        t0 = time.time()
        time.sleep(0.05)
        while (mg.preloading or mg.busy()) and time.time() - t0 < 30:
            time.sleep(0.05)
        plan = mg.plan(v.cfg)
        self.assertEqual(mg.progress(plan), (len(plan.keys()), len(plan.keys())))

    def test_turned_off(self):
        v, mg, plan = self.manager()
        cfg = config()
        cfg["sources"]["hrrr"] = {"enabled": False}
        with self.assertRaises(ApiError):
            mg.build(self.spec(v, plan, plan.hours[0]), cfg)


# ---------------------------------------------------------------------------- the screen
class FakeApp(SS.ScenariosScreen):
    def __init__(self, src=None, **kw):
        v = make_view(src=src, **kw)
        self.v = v
        self.cfg, self.store, self.scen, self.scen_state = v.cfg, v.store, v.scen, v.scen_state
        self.model = model()
        self.local8s = None
        self.flashes, self.saved, self.adopted = [], [], []
        self.layout = {"body_top": 2, "side_x": 75}
        self.fscroll, self.idx = [0], 0
        self.settings = types.SimpleNamespace(adopt=lambda *keys: self.adopted.extend(keys))
        self.theme, self.fmt, self.images, self.cell, self.gmode, self.ascii = (v.theme, v.fmt, v.images, v.cell,
                                                                                v.gmode, v.ascii)

    def screen_name(self):
        return "scenarios"

    def flash(self, msg, secs=3.5):
        self.flashes.append(msg)

    def click_blink(self, y, x0, x1, card=None):     # the app's (4.4.0): the clicked button blinks
        self.blinked = (y, x0, x1)

    def save_cfg(self, *keys):
        self.saved += keys

    def draw(self, W=110, H=34):
        out = drawn(self, W, H, self.model)
        self.layout["map_rect"] = out.get("map_rect")
        self.layout["toolbar_hits"] = out.get("toolbar_hits")
        self.layout["side_x"] = W - out.get("side_w", 0)
        return out

    def once(self, W=110, H=34):
        out = SS.render_scenarios(self.model, self, W, H)
        self.layout["map_rect"] = out.get("map_rect")
        self.layout["toolbar_hits"] = out.get("toolbar_hits")
        self.layout["side_x"] = W - out.get("side_w", 0)
        return out


class TestScreen(CacheCase):
    def test_the_screen(self):
        a = FakeApp()
        out = a.draw()
        st = a.scen_state
        plan = st["_plan"]
        self.assertTrue(plan.hours)
        mw, mh = out["map_rect"][2:]
        self.assertEqual((mw, mh), (75, 32))
        lines = out["lines"]
        self.assertEqual(len(lines), mh + 2)
        self.assertTrue(all(isinstance(ln[0][1], tuple) and ln[0][1][0] == "@img" for ln in lines[:mh]))
        strip, key = text(lines[mh]), text(lines[mh + 1])
        self.assertIn("●", strip)
        self.assertIn(SS.when_title(a.fmt, plan.hours[0]), strip)
        for words in ("Light rain", "Storms", "Snow", "simulated"):
            self.assertIn(words, key)
        self.assertTrue(all(seglen(ln) <= mw for ln in lines))
        self.assertEqual(st["_res"].spec.title[2], "Simulated radar · HRRR model")
        side = side_words(out)
        for card in ("Outlook", "Scenario", "At home", "Area", "Layers", "Under the mouse", "Source"):
            self.assertIn(card, side)
        self.assertRegex(side, r"\d of \d runs bring")
        self.assertIn("NOAA High-Resolution Rapid Refresh (HRRR), 3 km", side)
        self.assertIn("simulated, not observed", side)
        self.assertTrue(all(seglen(ln) <= out["side_w"] for ln in out["side"]))

    def test_the_outlook_for_home(self):
        a = FakeApp()
        a.draw()
        idle(a.scen)
        out = a.draw()
        side = side_words(out)
        n = a.scen.outlook(a.scen_state["_plan"])["n"]
        self.assertIn(f"2 of {n} runs bring rain to Dallas", side)
        self.assertIn("1 brings storms", side)
        for words in ("Rain", "Storms", "Dry", "2 runs", "1 run"):
            self.assertIn(words, side)
        self.assertRegex(side, r"[1-4]/[1-4] (rain|storms)")              # At home, each hour

    def test_full_size_and_small(self):
        for W, H in ((193, 53), (110, 40), (80, 30)):
            a = FakeApp()
            out = a.draw(W, H)
            mw, mh = out["map_rect"][2:]
            self.assertEqual(len(out["lines"]), mh + 2 + out["map_rect"][1], (W, H))
            self.assertTrue(all(seglen(ln) <= mw for ln in out["lines"]), (W, H))
            if W < 90:
                self.assertNotIn("side", out)                               # the toolbox as a bar
                self.assertIn("Latest run", text(out["lines"][0]))
            else:
                self.assertEqual(mw + 1 + out["side_w"], W)

    def test_the_hour_fits_the_timeline(self):
        # every made-up run reaches two days out, whatever the time of day: the hourly runs
        # reach 18 hours, and at 2 hours in 6 none of the four runs is a long (00, 06, 12, 18 UTC) one
        with mock.patch.object(hrrr, "run_hours", lambda cycle: hrrr.LONG_HOURS):
            self._the_hour_fits_the_timeline()

    def _the_hour_fits_the_timeline(self):
        for W, H in ((193, 53), (120, 40), (110, 40), (100, 36), (92, 36), (80, 30)):
            a = FakeApp(src=FakeSource(hours=49))
            a.draw(W, H)
            st = a.scen_state
            vt = st["vt"] = st["_plan"].hours[-1]                     # two days out: the longest words
            for _ in range(2):
                a.once(W, H)
                idle(a.scen)
            out = a.once(W, H)
            y, mh = out["map_rect"][1], out["map_rect"][3]
            row, F = text(out["lines"][y + mh]), a.fmt
            self.assertTrue(SS.day_hour(F, vt) in row or SS.day_hour(F, vt, long=True) in row, (W, row))
            self.assertNotRegex(row, r"in \d+ h(o(u(r)?)?)?(?![a-z])", W)       # never cut off at the edge
            if W > 150:
                self.assertRegex(row, re.escape(SS.when_title(F, vt)) + r"  \d/\d [a-z]")
            elif W >= 110:
                self.assertRegex(row, re.escape(SS.day_hour(F, vt)) + r"( · in \d+ hours)?  \d/\d [a-z]")  # the runs' words first

    def test_block_art_and_plain_text(self):
        for gmode in ("sextants", "halves", "ascii"):
            a = FakeApp(gmode=gmode)
            out = a.draw(110, 40)
            mw, mh = out["map_rect"][2:]
            rows = [text(ln) for ln in out["lines"]]
            self.assertFalse(any(isinstance(s, tuple) and s and s[0] == "@img"
                                 for ln in out["lines"] for _t, s in ln), gmode)
            self.assertTrue(all(len(r) <= mw for r in rows), gmode)
            if gmode == "ascii":
                every = rows + side_text(out)
                odd = {ch for r in every for ch in r if ord(ch) >= 128 and canvas.to_ascii(ch) == "?"}
                self.assertEqual(odd, set())                              # plain text has a stand-in for each
                self.assertTrue(any(ch in "oO@" for r in rows[:mh] for ch in r))
                self.assertIn("simulated", rows[mh + 1])
                self.assertIn("o Rain", rows[mh + 1])
                self.assertNotIn("·", rows[mh + 1])

    def test_every_theme(self):
        for name in T.THEMES:
            a = FakeApp(theme=name)
            out = a.draw(110, 40)
            self.assertIsNotNone(a.scen_state["_res"], name)
            cols, rows, build = a.images.asked["scen"]
            img = build("pixels", cols * 4, rows * 8)
            self.assertEqual(img.size, (cols * 4, rows * 8))
            self.assertTrue(side_text(out))

    def test_outside_the_lower_48(self):
        a = FakeApp()
        a.model = model(21.31, -157.86, "Honolulu, HI")
        out = a.once()
        words = " ".join(text(ln) for ln in out["lines"])
        self.assertIn("Future radar covers the lower 48 states", words)
        self.assertIn("Honolulu", words)
        self.assertIn("off the model's grid", "\n".join(side_text(out)))
        printed = SS.print_scenarios(a.model, a, 100, a.scen_state)
        self.assertIn("lower 48", text(printed["lines"][0]))

    def test_no_runs_yet(self):
        a = FakeApp(src=FakeSource(runs=0))
        a.once()
        idle(a.scen)
        out = a.once()
        words = " ".join(text(ln) for ln in out["lines"])
        self.assertIn("Future radar: no HRRR run is out", words)

    def test_the_next_hour_is_drawn_ahead(self):
        a = FakeApp()
        a.draw()
        settle(a)
        a.scen_key(KEY_RIGHT)
        a.once()                                                         # no waiting: it's there
        st = a.scen_state
        self.assertEqual(st["_sel"], 1)
        self.assertIsNotNone(st["_res"])
        self.assertEqual(st["_res"].spec.vt, st["_plan"].hours[1])

    def test_the_scenarios_either_side_are_drawn_ahead(self):
        a = FakeApp()
        a.draw()
        settle(a)
        a.scen_key("v")                                                  # the chance of rain
        a.once()
        self.assertEqual(a.scen_state["_what"], "chance")
        self.assertIsNotNone(a.scen_state["_res"])

    def test_a_zoom_shows_the_old_map_while_the_new_one_is_drawn(self):
        a = FakeApp()
        a.draw()
        idle(a.scen)
        a.scen_key("+")
        out = a.once()
        mh = out["map_rect"][3]
        self.assertTrue(all(ln[0][1][0] == "@img" for ln in out["lines"][:mh]))   # a picture, never a blank
        idle(a.scen)
        a.once()
        self.assertEqual(a.scen_state["_res"].spec.span, 240)

    def test_keys(self):
        a = FakeApp()
        a.draw()
        st = a.scen_state
        hours = st["_plan"].hours
        a.scen_key(KEY_RIGHT)
        self.assertEqual(st["vt"], hours[1])
        a.scen_key(KEY_END)
        self.assertEqual(st["vt"], hours[-1])
        a.scen_key(KEY_HOME)
        self.assertEqual(st["vt"], hours[0])
        st["_sel"] = 0
        a.scen_key(KEY_SRIGHT)
        self.assertEqual(st["vt"], hours[6])
        a.scen_key(KEY_SLEFT)
        self.assertEqual(st["vt"], hours[0])
        a.scen_key(KEY_LEFT)
        self.assertEqual(st["vt"], hours[0])                              # no further back
        a.scen_key(" ")
        self.assertTrue(st["playing"])
        self.assertTrue(a.scen_key(KEY_ESC))
        self.assertFalse(st["playing"])
        self.assertFalse(a.scen_key("x"))

    def test_a_new_home_reads_every_hour_again(self):
        a = FakeApp()
        a.draw()
        settle(a)
        plan = a.scen_state["_plan"]
        with a.scen.lock:
            a.scen.fields.clear()                                       # every hour on the disk only
        a.model = model(32.75, -97.33, "Fort Worth, TX")
        settle(a)
        stats = a.scen.stats_copy()
        self.assertEqual([k for k in plan.keys() if k not in stats], [])   # each hour's numbers for the new home
        self.assertIn("Fort Worth", " ".join(text(ln) for ln in a.once()["side"]))

    def test_the_scenarios_in_order(self):
        a = FakeApp()
        a.draw()
        st = a.scen_state
        seen = [st["what"]]
        for _ in range(len(SC.VIEWS)):
            a.scen_key(KEY_DOWN)
            seen.append(st["what"])
        self.assertEqual(seen[:5], [k for k, _n in SC.VIEWS])
        self.assertEqual((seen[5], st["run"]), ("run", st["_plan"].runs[0]))       # then each run
        for _ in range(5):
            a.scen_key(KEY_UP)
        self.assertEqual((st["what"], st["run"]), ("latest", None))
        a.scen_key("V")
        self.assertEqual((st["what"], st["run"]), ("run", st["_plan"].runs[-1]))   # round the other way
        a.scen_action("view:worst")
        self.assertEqual(st["what"], "worst")
        a.scen_action("run:%d" % st["_plan"].runs[1])
        self.assertEqual((st["what"], st["run"]), ("run", st["_plan"].runs[1]))
        out = a.draw()
        self.assertIn("Run of", st["_res"].spec.title[1])
        self.assertTrue(out["side"])

    def test_a_run_that_doesnt_reach_the_hour(self):
        a = FakeApp()
        a.draw()
        st = a.scen_state
        plan = st["_plan"]
        st["what"], st["run"], st["vt"] = "run", plan.runs[-1], plan.hours[-1]
        out = a.once()
        mh = out["map_rect"][3]
        words = " ".join(text(ln).strip() for ln in out["lines"][:mh])
        self.assertIn(f"The {SS.run_text(a.fmt, plan.runs[-1])} doesn't reach", words)     # never an empty map
        self.assertIn("its last hour is", words)
        self.assertIn("this run ends", text(out["lines"][mh]))
        self.assertIsNone(st["_res"])

    def test_colors_zoom_center_and_layers(self):
        a = FakeApp()
        a.draw()
        st = a.scen_state
        a.scen_key("t")
        self.assertEqual(a.cfg["scen_colors"], "radar")
        self.assertIn("scen_colors", a.saved)
        a.scen_key("t")
        self.assertEqual(a.cfg["scen_colors"], "type")
        a.scen_key("+")
        self.assertEqual(st["span"], 240)
        a.scen_key("-")
        a.scen_key("-")
        self.assertEqual(st["span"], 900)
        st["lat"], st["lon"] = 34.0, -98.0
        a.scen_key("c")
        self.assertIsNone(st["lat"])
        for k, key, now in (("o", "scen_counties", "off"), ("i", "scen_roads", "on"), ("n", "scen_towns", "off"),
                            ("d", "scen_ring", "off")):
            a.scen_key(k)
            self.assertEqual(a.cfg[key], now, k)
        self.assertEqual(SC.layers_on(a.cfg), ("roads",))
        a.scen_action("view_area:all")
        self.assertEqual((st["span"], (st["lat"], st["lon"])), (SC.COUNTRY, SC.COUNTRY_CENTER))
        a.scen_action("view_area:local")
        self.assertEqual((st["span"], st["lat"]), (SC.LOCAL, None))

    def test_settings_keep_the_scenario_and_the_width(self):
        a = FakeApp()
        a.draw()
        a.scen_key("v")
        a.scen_key("+")
        a.persist_scen()
        self.assertEqual((a.cfg["scen_view"], a.cfg["scen_span"]), ("chance", 240))
        self.assertEqual(a.store.persisted, 1)
        self.assertEqual(sorted(a.adopted), ["scen_span", "scen_view"])
        a.scen_action("run:%d" % a.scen_state["_plan"].runs[0])
        a.persist_scen()
        self.assertEqual(a.cfg["scen_view"], "chance")                     # a run isn't kept
        self.assertEqual(a.store.persisted, 1)
        st = SS.new_state(a.cfg)
        self.assertEqual((st["what"], st["span"]), ("chance", 240))

    def test_an_outlook_line_shows_its_run(self):
        a = FakeApp()
        a.draw()
        idle(a.scen)
        a.draw()
        o = a.scen.outlook(a.scen_state["_plan"])
        a.scen_action("group:1")                                         # the storms
        st = a.scen_state
        g = o["groups"][1]
        self.assertEqual((st["what"], st["run"], st["vt"]), ("run", g["rep"], g["first"]))
        a.scen_action("group:9")                                         # no such line: nothing
        self.assertEqual(st["run"], g["rep"])

    def test_the_mouse(self):
        a = FakeApp()
        a.draw()
        st = a.scen_state
        st["vt"] = st["_plan"].hours[4]                                  # storms at home in the latest run
        a.draw()
        x, y, w, h = a.layout["map_rect"]
        top = a.layout["body_top"]
        a.scen_mouse(Mouse("move", 0, x + w // 2, top + y + h // 2))
        lat, lon = st["hover"]
        self.assertLess(abs(lat - HOME[0]) + abs(lon - HOME[1]), 0.3)
        out = a.draw()
        self.assertIn("dBZ Storms", side_words(out))                       # what's there, under the mouse
        a.scen_mouse(Mouse("wheel_up", 0, x + w // 2, top + y + h // 2))
        self.assertEqual(st["span"], 240)
        a.draw()
        a.scen_mouse(Mouse("press", 0, x + 10, top + y + 10))
        a.scen_mouse(Mouse("drag", 0, x + 20, top + y + 15))
        self.assertIsNotNone(st["lat"])
        moved = (st["lat"], st["lon"])
        self.assertLess(moved[1], HOME[1])                                # dragged east: the map looks west
        self.assertGreater(moved[0], HOME[0])
        a.scen_mouse(Mouse("release", 0, x + 20, top + y + 15))
        self.assertIsNone(st["drag"])
        a.draw()
        self.assertEqual((st["_res"].spec.lat, st["_res"].spec.lon), moved)
        a.scen_mouse(Mouse("press", 2, x + 5, top + y + 5))              # right click: centered there
        self.assertNotEqual((st["lat"], st["lon"]), moved)
        self.assertTrue(a.flashes)

    def test_clicks(self):
        a = FakeApp()
        out = a.draw()
        st = a.scen_state
        top = a.layout["body_top"]
        hit = next(h for h in out["toolbar_hits"] if h[3] == "t:3")
        a.scen_mouse(Mouse("press", 0, hit[1], top + hit[0]))
        self.assertEqual(st["vt"], st["_plan"].hours[3])
        play = next(h for h in out["toolbar_hits"] if h[3] == "time:play")
        a.scen_mouse(Mouse("press", 0, play[1], top + play[0]))
        self.assertTrue(st["playing"])
        st["playing"] = False
        # a card's title bar rolls it up
        row, x0, _x1, _a = next(h for h in st["_side_hits"] if h[3] == "fold:layers")
        a.scen_side_click(Mouse("press", 0, a.layout["side_x"] + x0, top + row))
        self.assertEqual(a.cfg["scen_rolled"], "layers")
        out = a.draw()
        self.assertNotIn("Counties", "\n".join(side_text(out)))
        row, x0, _x1, _a = next(h for h in st["_side_hits"] if h[3] == "view:storms")
        a.scen_side_click(Mouse("press", 0, a.layout["side_x"] + x0, top + row))
        self.assertEqual(st["what"], "storms")

    def test_playing(self):
        a = FakeApp()
        a.draw()
        idle(a.scen)
        st = a.scen_state
        self.assertIsNone(a.scen_next_at())
        a.scen_key(" ")
        due = a.scen_next_at()
        self.assertAlmostEqual(due, st["tick"] + SS.STEP_S, places=3)
        self.assertFalse(a.scen_animate(due - 0.1))
        self.assertTrue(a.scen_animate(due + 0.01))                       # the next hour was drawn ahead
        self.assertEqual(st["_sel"], 1)
        st["_sel"] = len(st["_plan"].hours) - 1
        self.assertAlmostEqual(a.scen_next_at(), st["tick"] + SS.END_HOLD_S, places=3)

    def test_printed(self):
        a = FakeApp(gmode="ascii")
        out = SS.render_scenarios(a.model, a, 100, 40, printing=True)
        rows = [text(ln) for ln in out["lines"]]
        every = "\n".join(rows)
        self.assertIn("Outlook for Dallas, the next 12 hours:", every)
        self.assertIn("Hour by hour at Dallas", every)
        self.assertIn("Simulated radar from NOAA's HRRR model", every)
        self.assertRegex(every, r"\d of \d runs bring")
        self.assertTrue(any("@" in r or "o" in r for r in rows[:30]))

    def test_read_aloud(self):
        a = FakeApp()
        self.assertEqual(SS.speech_lines(a.model, a), ["Future radar is still loading."])
        a.draw()
        idle(a.scen)
        a.draw()
        said = SS.speech_lines(a.model, a)
        self.assertTrue(said[0].startswith("Future radar, simulated by NOAA's HRRR model."))
        self.assertTrue(any(re.search(r"\d of \d runs", s) for s in said))
        self.assertTrue(said[-1].startswith("The map shows latest run for"))
        title, lines = scripts.SCRIPTS["scenarios"](a.model, a)
        self.assertEqual((title, lines), ("Future radar", said))


# ---------------------------------------------------------------------------- the app around it
class TestApp(unittest.TestCase):
    def test_tab_key_and_help(self):
        i = AP.SCREEN_IDX["scenarios"]
        self.assertEqual(AP.SCREENS[i][1], "Scenarios")
        self.assertIs(AP.SCREENS[i][3], SS.render_scenarios)
        self.assertEqual(AP.TAB_KEYS["scenarios"], "F")
        self.assertEqual(AP.KEY_SCREEN["F"], i)
        self.assertEqual(AP.screen_key(i), "F")
        self.assertEqual(AP.SCREENS[i - 1][0], "radar")                  # beside the radar
        helps = " ".join(a + " " + b for a, b in AP.HELP)
        self.assertIn("F the future radar", helps)
        self.assertTrue(any(a == "Scenarios" for a, _b in AP.HELP))
        self.assertTrue(issubclass(AP.App, SS.ScenariosScreen))

    def render_count(self, name, state_attr):
        """How often the screen is drawn again as a drag starts, moves and ends."""
        calls = []

        def counting(m, v, W, H):
            calls.append(1)
            return {"lines": []}
        idx = AP.SCREEN_IDX[name]
        saved = AP.SCREENS[idx]
        cfg = dict(DEFAULTS)
        ns = types.SimpleNamespace(idx=idx, store=types.SimpleNamespace(version=1), sel={}, gmode="kitty",
                                   fmt=types.SimpleNamespace(imp=True), theme=types.SimpleNamespace(name="weatherstar"),
                                   radar=None, radar_state={}, cfg=cfg, maps_state=MS.new_state(cfg), maps=None,
                                   scen_state=SS.new_state(cfg), scen=None, meter_look=lambda: "led", cache={},
                                   images=Pics(), model={}, settings=types.SimpleNamespace(version=0))
        st = getattr(ns, state_attr)
        out = []
        AP.SCREENS[idx] = saved[:3] + (counting,)
        try:
            with mock.patch.object(AP, "time", types.SimpleNamespace(time=lambda: 1000.0)):
                AP.App.render_screen(ns, 120, 40)
                AP.App.render_screen(ns, 120, 40)
                out.append(len(calls))                                   # 1: drawn once, then kept
                st["drag"] = (1, 2, None, 0.0, 0.0, False, 33.0, -97.0)
                AP.App.render_screen(ns, 120, 40)
                out.append(len(calls))                                   # 2: the drag starts
                st["lat"], st["lon"] = 33.5, -97.5
                AP.App.render_screen(ns, 120, 40)
                out.append(len(calls))                                   # 3: it moves
                st["drag"] = (1, 2, None, 0.0, 0.0, True, 33.0, -97.0)
                AP.App.render_screen(ns, 120, 40)
                out.append(len(calls))                                   # 3: nothing new to draw
                st["drag"] = None
                AP.App.render_screen(ns, 120, 40)
                out.append(len(calls))                                   # 4: let go: the map drawn for good
        finally:
            AP.SCREENS[idx] = saved
        return out

    def test_the_map_is_drawn_again_when_a_drag_ends(self):
        self.assertEqual(self.render_count("scenarios", "scen_state"), [1, 2, 3, 3, 4])
        self.assertEqual(self.render_count("maps", "maps_state"), [1, 2, 3, 3, 4])

    def test_preload_at_startup(self):
        started = []
        scen = types.SimpleNamespace(start_preload=lambda cfg, home, radius: started.append((home, radius)))

        def app(**cfg):
            c = dict(DEFAULTS)
            c.update(cfg)
            return types.SimpleNamespace(scen_preload_at=100.0, scen=scen, model=model(), cfg=c,
                                         store=types.SimpleNamespace(cfg_copy=lambda: dict(c)))
        a = app()
        AP.App.scen_preload_tick(a, 99.0)
        self.assertEqual((started, a.scen_preload_at), ([], 100.0))       # not yet
        AP.App.scen_preload_tick(a, 101.0)
        self.assertEqual(started, [((HOME[0], HOME[1]), 10.0)])
        self.assertIsNone(a.scen_preload_at)                              # once
        AP.App.scen_preload_tick(a, 102.0)
        self.assertEqual(len(started), 1)
        off = app(scen_preload="off")
        AP.App.scen_preload_tick(off, 101.0)
        self.assertEqual(len(started), 1)
        away = app()
        away.model = model(21.31, -157.86, "Honolulu, HI")
        AP.App.scen_preload_tick(away, 101.0)
        self.assertEqual(len(started), 1)                                 # off the model's grid
        waiting = app()
        waiting.model = {}
        AP.App.scen_preload_tick(waiting, 101.0)
        self.assertEqual(waiting.scen_preload_at, 100.0)                  # tried again once home is known


class TestSettingsAndCLI(unittest.TestCase):
    def test_every_option_has_a_place_in_settings(self):
        fields = {f[1]: f for f in ST.FIELDS if f[0] == "fld"}
        for key in DEFAULTS:
            if key.startswith("scen_"):
                self.assertIn(key, fields, key)
        self.assertIn(("sec", "Scenarios"), ST.FIELDS)
        self.assertIn("Scenarios", ST.SECTION_HELP)
        self.assertIn("200 MB", fields["scen_preload"][4])
        self.assertEqual(ST.parse_field(fields["scen_span"], "900"), (900, None))
        self.assertEqual(ST.parse_field(fields["scen_rolled"], "area, outlook"), ("outlook,area", None))
        val, err = ST.parse_field(fields["scen_rolled"], "outlook, radar")
        self.assertIsNone(val)
        self.assertIn("radar", err)
        self.assertEqual(ST.with_unit("scen_span", 450), "450 mi across")
        self.assertEqual(ST.with_unit("scen_radius", 10), "10 mi")
        self.assertEqual(ST.with_unit("scen_members", 6), "6 runs")
        self.assertEqual(ST.SCEN_KEYS, {"scen_view", "scen_span"})

    def test_how_many_runs_and_how_far(self):
        self.assertEqual(SC.members_of({"scen_members": 12}), 8)
        self.assertEqual(SC.members_of({"scen_members": "x"}), 6)
        self.assertEqual(SC.radius_of({"scen_radius": 1}), 3.0)
        self.assertEqual(SC.radius_of({}), 10.0)
        self.assertEqual(SS.colors_of({"scen_colors": "radar"}), "radar")
        self.assertEqual(SS.colors_of({"scen_colors": "x"}), "type")
        st = SS.new_state({"scen_view": "nonsense", "scen_span": 99999})
        self.assertEqual((st["what"], st["span"]), ("latest", SC.SPANS[-1]))

    def test_the_command_line(self):
        self.assertEqual(cli.screen_arg("F"), "F")
        self.assertEqual(cli.screen_arg("scenarios"), "F")
        self.assertEqual(cli.screen_arg("future"), "F")
        self.assertIn(("--scenarios", "scenarios"), [(a, b) for a, b, _h in cli.ONE_SHOT])
        self.assertIn("scenarios", scripts.SCRIPTS)
        view = types.SimpleNamespace(radar=None)
        with mock.patch.object(SC, "ScenariosManager", lambda store, radar: ("manager", radar)):
            cli.scen_view(view, dict(DEFAULTS), None)
        self.assertEqual(view.scen, ("manager", None))
        self.assertEqual(view.scen_state["what"], "latest")

    def test_the_source(self):
        src = S.SOURCE_BY_ID["hrrr"]
        self.assertEqual(src.url, "https://noaa-hrrr-bdp-pds.s3.amazonaws.com")
        self.assertTrue(S.enabled(dict(DEFAULTS), "hrrr"))
        self.assertIn("none", src.auth if hasattr(src, "auth") else "none")
        store_src = read("skydrop", "store.py")
        self.assertIn('probe("HRRR model (AWS)", "hrrr", hrrr_model)', store_src)

    def test_numpy_is_optional(self):
        self.assertIn("except Exception", read("skydrop", "grib2.py").split("import numpy as _np", 1)[1][:80])
        saved = grib2.USE_NUMPY
        try:
            grib2.USE_NUMPY = False
            self.assertFalse(grib2.numpy_in_use())
        finally:
            grib2.USE_NUMPY = saved


if __name__ == "__main__":
    unittest.main()
