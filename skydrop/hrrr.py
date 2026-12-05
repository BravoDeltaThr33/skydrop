"""Future radar from NOAA's High-Resolution Rapid Refresh (HRRR): the model's simulated radar
(composite reflectivity) and the kind of precipitation it makes at the ground, every hour of
every run, from NOAA Open Data on AWS. No key, no account.

The HRRR runs every hour on a 3 km grid over the lower 48: the runs at 00, 06, 12 and 18 UTC
reach 48 hours ahead, the others 18. Each run's hour is one file of about 160 MB; its index
(.idx) says where each field starts, so only the two parts the Scenarios screen draws are
downloaded: the simulated radar (REFC, about 0.7 MB) and the four precipitation-type flags
(CSNOW, CICEP, CFRZR, CRAIN, a few dozen KB), each with one ranged request.

Each hour is kept as one byte a grid point (a code: no echo, else the type and the strength
in 2 dBZ steps), on the disk for two days, so the next start finds what it fetched before."""

import calendar
import os
import re
import threading
import time
import urllib.parse
import zlib

from . import gfx, grib2
from . import sources as S
from .net import ApiError
from .paths import CACHE_DIR

# the HRRR's CONUS grid (checked against every field read: another grid is an error)
GRID = grib2.LambertGrid(1799, 1059, 21.138123, 237.280472, 262.5, 38.5, 38.5, 3000.0, 3000.0, 0x40, 6371229.0)
LONG_HOURS = 48             # the runs at 00, 06, 12 and 18 UTC reach this far
SHORT_HOURS = 18            # the others this far
CACHE = os.path.join(CACHE_DIR, "hrrr")
KEEP_S = 2 * 86400          # an hour's field stays on the disk this long (no scenario uses older runs)
LIST_TTL = 180              # a run still coming in is looked at again after this long
MAGIC = b"SKH1"
# Without numpy an hour decodes in plain Python (about 0.6 s), which holds the interpreter: one
# at a time, so the screen keeps its share while hours come in behind it.
_PLAIN_DECODE = threading.Lock()

# precipitation types: the class of a grid point (0: an echo with no type at the ground, echo
# aloft or too light to reach it). The flags' bits: rain 1, snow 2, sleet 4, freezing rain 8;
# more than one flag is a wintry mix.
CLASSES = ("echo", "rain", "snow", "sleet", "ice", "mix")
CLASS_NAMES = {"echo": "Echo aloft", "rain": "Rain", "snow": "Snow", "sleet": "Sleet", "ice": "Freezing rain",
               "mix": "Wintry mix"}
TYPE_FIELDS = (("CRAIN", 1), ("CSNOW", 2), ("CICEP", 4), ("CFRZR", 8))
# (discipline, category, number) of each flag -> its bit: WMO's numbers (33 to 36, what the
# HRRR's files carry now) and NCEP's older local ones (192 to 195)
TYPE_BITS = {(0, 1, 33): 1, (0, 1, 36): 2, (0, 1, 35): 4, (0, 1, 34): 8,
             (0, 1, 192): 1, (0, 1, 195): 2, (0, 1, 194): 4, (0, 1, 193): 8}
REFC_IDS = ((0, 16, 196), (0, 16, 5))     # composite reflectivity: NCEP's number, and WMO's
BUCKETS = 40                # the strength in 2 dBZ steps from 0 dBZ (the last holds 78 and up)
WET_DBZ = 20.0              # rain (or snow, or ice) that counts: light rain and up
STORM_DBZ = 40.0            # a thunderstorm's core


def _class_of_bits(bits):
    if not bits:
        return 0
    if bits in (1, 2, 4, 8):
        return {1: 1, 2: 2, 4: 3, 8: 4}[bits]
    return 5


# bits (0..15) -> class * BUCKETS, for the code
BITS_LUT = [_class_of_bits(b) * BUCKETS for b in range(16)] + [0] * 240


def bucket_of(dbz):
    """The 2 dBZ step a strength falls in (None: under 0 dBZ, no echo)."""
    if dbz is None or dbz < 0:
        return None
    return min(BUCKETS - 1, int(dbz // 2))


def code_of(dbz, cls=0):
    b = bucket_of(dbz)
    return 0 if b is None else 1 + cls * BUCKETS + b


def dbz_of(code):
    """A code's strength (the middle of its step), or None (no echo)."""
    if not code:
        return None
    return ((code - 1) % BUCKETS) * 2 + 1.0


def class_of(code):
    """A code's precipitation type (index into CLASSES), or None (no echo)."""
    if not code:
        return None
    return min(len(CLASSES) - 1, (code - 1) // BUCKETS)


# code -> 255 where the strength is at least so much (WET_DBZ, STORM_DBZ), else 0
def at_least_lut(dbz):
    return [255 if c and dbz_of(c) >= dbz else 0 for c in range(256)]


def utc_hour(t):
    """An epoch time to the whole UTC hour it falls in."""
    return int(t // 3600) * 3600


def run_hours(cycle):
    return LONG_HOURS if time.gmtime(cycle).tm_hour % 6 == 0 else SHORT_HOURS


def cycle_text(cycle):
    return time.strftime("%Y%m%d%H", time.gmtime(cycle))


def in_grid(lat, lon, margin=0):
    """True when a place is on the HRRR's grid (margin: cells it must be in from the edge)."""
    if lat is None or lon is None:
        return False
    try:
        c, r = GRID.colrow(float(lat), float(lon))
    except (ValueError, OverflowError, ZeroDivisionError):
        return False
    return margin <= c <= GRID.nx - margin and margin <= r <= GRID.ny - margin


class Run:
    """One run of the model: its start (the cycle, epoch seconds), how far it reaches and the
    hours of it that are out (each has its file and its index)."""

    __slots__ = ("cycle", "hours", "ready", "listed_at")

    def __init__(self, cycle, ready=(), listed_at=0.0):
        self.cycle = int(cycle)
        self.hours = run_hours(self.cycle)
        self.ready = frozenset(int(f) for f in ready if 0 <= int(f) <= self.hours)
        self.listed_at = float(listed_at)

    def complete(self):
        return len(self.ready) > self.hours

    def hour_of(self, vt):
        """The forecast hour that's valid at vt (None: the run doesn't reach it)."""
        f = (int(vt) - self.cycle) / 3600.0
        if f != int(f) or not 0 <= f <= self.hours:
            return None
        return int(f)

    def has(self, vt):
        f = self.hour_of(vt)
        return f is not None and f in self.ready

    def last_valid(self):
        return self.cycle + max(self.ready) * 3600 if self.ready else None

    def __repr__(self):
        return f"Run({cycle_text(self.cycle)}, {len(self.ready)}/{self.hours + 1})"


# ----------------------------------------------------------------------------
# the index
# ----------------------------------------------------------------------------

def parse_idx(text):
    """An .idx file: [(number, start byte, variable, level)] in the file's order."""
    out = []
    for line in str(text).splitlines():
        parts = line.split(":")
        if len(parts) < 5:
            continue
        try:
            out.append((int(parts[0]), int(parts[1]), parts[3], parts[4]))
        except ValueError:
            continue
    return out


def ranges(entries):
    """(REFC's (start, end), the type flags' (start, end) or None) from an index; ends inclusive,
    None for the end of the file. Raises ApiError when REFC isn't listed."""
    def extent(i):
        nxt = entries[i + 1][1] - 1 if i + 1 < len(entries) else None
        return entries[i][1], nxt
    refc = next((extent(i) for i, e in enumerate(entries) if e[2] == "REFC" and "entire atmosphere" in e[3]), None)
    if refc is None:
        raise ApiError(0, "the HRRR file's index has no simulated radar (REFC)")
    found = [extent(i) for i, e in enumerate(entries) if e[2] in dict(TYPE_FIELDS) and e[3] == "surface"]
    types = None
    if len(found) == len(TYPE_FIELDS) and all(b is not None for _a, b in found):
        a, b = min(x[0] for x in found), max(x[1] for x in found)
        if b - a < 4 * 1024 * 1024:          # side by side, as they always are
            types = (a, b)
    return refc, types


# ----------------------------------------------------------------------------
# decoding: the field as one code a grid point
# ----------------------------------------------------------------------------

def _refc_level(v):
    b = bucket_of(v)
    return 0 if b is None else 1 + b


def decode(refc_raw, types_raw=None):
    """The codes ('L' picture, GRID's size, north up) from the GRIB2 bytes of REFC and of the
    four type flags (None: echoes have no type)."""
    if not gfx.HAVE_PIL:
        raise ApiError(0, "future radar needs Pillow (the installer adds it)")
    try:
        msgs = list(grib2.messages(refc_raw))
        refc = next((m for m in msgs if (m.discipline, m.category, m.number) in REFC_IDS), None)
        if refc is None:
            raise grib2.GribError("no simulated radar (REFC) in it")
        if refc.grid.key() != GRID.key():
            raise grib2.GribError("the model's grid isn't the one expected")
        size = (GRID.nx, GRID.ny)
        strength = gfx.Image.frombytes("L", size, refc.levels(_refc_level))
        bits = None
        if types_raw:
            for m in grib2.messages(types_raw):
                bit = TYPE_BITS.get((m.discipline, m.category, m.number))
                if bit is None or m.grid.key() != GRID.key():
                    continue
                flag = gfx.Image.frombytes("L", size, m.levels(lambda v, b=bit: b if v >= 0.5 else 0))
                bits = flag if bits is None else gfx.ImageChops.add(bits, flag)
    except grib2.GribError as e:
        raise ApiError(0, f"couldn't read the HRRR field: {e}")
    if bits is None:
        return strength
    echo = strength.point([0] + [255] * 255)
    cls = gfx.ImageChops.darker(bits.point(BITS_LUT), echo)
    return gfx.ImageChops.add(cls, strength)


def pack(codes):
    raw = codes.tobytes()
    return MAGIC + codes.size[0].to_bytes(2, "big") + codes.size[1].to_bytes(2, "big") + zlib.compress(raw, 1)


def unpack(blob):
    if not blob or blob[:4] != MAGIC or len(blob) < 8:
        raise ValueError("not a kept HRRR field")
    w, h = int.from_bytes(blob[4:6], "big"), int.from_bytes(blob[6:8], "big")
    raw = zlib.decompress(blob[8:])
    if (w, h) != (GRID.nx, GRID.ny) or len(raw) != w * h:
        raise ValueError("a kept HRRR field of another size")
    return gfx.Image.frombytes("L", (w, h), raw)


# ----------------------------------------------------------------------------
# what a field says about a place
# ----------------------------------------------------------------------------

def near_box(lat, lon, radius_mi):
    """The square of grid cells counted as 'near' a place: (c0, r0, c1, r1), as large as the
    circle radius_mi around it (so a chance near a place reads the same on the map and in the
    words), or None off the grid."""
    if not in_grid(lat, lon):
        return None
    c, r = GRID.colrow(lat, lon)
    half = max(0.5, radius_mi * 1609.344 / GRID.dx * 0.886)
    c0, r0 = int(round(c - half)), int(round(r - half))
    c1, r1 = int(round(c + half)), int(round(r + half))
    return max(0, c0), max(0, r0), min(GRID.nx, max(c0 + 1, c1)), min(GRID.ny, max(r0 + 1, r1))


def stats(codes, box, point=None):
    """What a field brings near a place: {max: strongest dBZ (None: no echo), wet and storm:
    how much of the square has rain (WET_DBZ) and storms (STORM_DBZ), cls: the most common type
    where it's wet (else where there's any echo), here: (dBZ, class) at the place itself}."""
    if box is None:
        return None
    c0, r0, c1, r1 = box
    cells = codes.crop((c0, r0, c1, r1)).tobytes()
    n = max(1, len(cells))
    best = None
    wet = storm = 0
    counts = [0] * len(CLASSES)
    wet_counts = [0] * len(CLASSES)
    for code in cells:
        if not code:
            continue
        d = dbz_of(code)
        k = class_of(code)
        counts[k] += 1
        if best is None or d > best:
            best = d
        if d >= WET_DBZ:
            wet += 1
            wet_counts[k] += 1
            if d >= STORM_DBZ:
                storm += 1
    pick = wet_counts if wet else counts
    cls = max(range(len(CLASSES)), key=lambda k: (pick[k], k == 1)) if any(pick) else None
    here = None
    if point is not None:
        c, r = GRID.colrow(*point)
        ci, ri = int(c), int(r)
        if 0 <= ci < GRID.nx and 0 <= ri < GRID.ny:
            code = codes.getpixel((ci, ri))
            here = (dbz_of(code), class_of(code))
    return {"max": best, "wet": wet / float(n), "storm": storm / float(n), "cls": cls, "here": here}


def kind_of(st):
    """What a field brings near a place, in one word: storms, rain, snow, sleet, ice, mix or
    dry (None: unknown)."""
    if st is None:
        return None
    if st.get("max") is None or st["max"] < WET_DBZ:
        return "dry"
    cls = CLASSES[st["cls"]] if st.get("cls") is not None else "rain"
    if cls in ("echo", "rain"):
        return "storms" if st["max"] >= STORM_DBZ else "rain"
    return cls


# ----------------------------------------------------------------------------
# the source: listings, indexes and fields, through skydrop's HTTP (kept connections)
# ----------------------------------------------------------------------------

_KEY_RE = re.compile(r"<Key>[^<]*wrfsfcf(\d\d)\.grib2(\.idx)?</Key>")


class Source:
    def __init__(self, http):
        self.http = http
        self.lock = threading.Lock()
        self.idx_cache = {}          # (cycle, f) -> index entries (an hour's index never changes)
        self.bytes_in = 0

    def base(self, cfg):
        return S.url(cfg, "hrrr")

    def run_url(self, cfg, cycle):
        ymd, hh = time.strftime("%Y%m%d", time.gmtime(cycle)), time.gmtime(cycle).tm_hour
        prefix = f"hrrr.{ymd}/conus/hrrr.t{hh:02d}z.wrfsfcf"
        return f"{self.base(cfg)}/?list-type=2&max-keys=500&prefix={urllib.parse.quote(prefix, safe='/.')}"

    def file_url(self, cfg, cycle, f):
        ymd, hh = time.strftime("%Y%m%d", time.gmtime(cycle)), time.gmtime(cycle).tm_hour
        return f"{self.base(cfg)}/hrrr.{ymd}/conus/hrrr.t{hh:02d}z.wrfsfcf{int(f):02d}.grib2"

    def _get(self, url, headers=None):
        return self.http.fetch(url, headers, ttl=0, min_age=0, keep=False, sniff=False)

    def list_run(self, cfg, cycle):
        """The run starting at cycle: which of its hours are out (a Run)."""
        if not S.enabled(cfg, "hrrr"):
            raise ApiError(0, "the HRRR model is turned off in Settings (Data sources)")
        text = self._get(self.run_url(cfg, cycle)).decode("utf-8", "replace")
        if "<ListBucketResult" not in text:
            raise ApiError(0, "the HRRR bucket's listing didn't come back as expected")
        files, idx = set(), set()
        for f, is_idx in _KEY_RE.findall(text):
            (idx if is_idx else files).add(int(f))
        return Run(cycle, files & idx, time.time())

    def index(self, cfg, cycle, f):
        key = (cycle, f)
        with self.lock:
            hit = self.idx_cache.get(key)
        if hit is not None:
            return hit
        entries = parse_idx(self._get(self.file_url(cfg, cycle, f) + ".idx").decode("utf-8", "replace"))
        if not entries:
            raise ApiError(0, "the HRRR file's index is empty")
        with self.lock:
            self.idx_cache[key] = entries
            if len(self.idx_cache) > 600:
                for k in list(self.idx_cache)[:200]:
                    del self.idx_cache[k]
        return entries

    def _range(self, cfg, cycle, f, start, end):
        rng = f"bytes={start}-" + ("" if end is None else str(end))
        raw = self._get(self.file_url(cfg, cycle, f), {"Range": rng})
        if end is not None and len(raw) > end - start + 1 + 64:
            raise ApiError(0, "the HRRR server sent the whole file instead of the part asked for")
        with self.lock:
            self.bytes_in += len(raw)
        return raw

    def field(self, cfg, cycle, f):
        """An hour of a run as codes (see decode), downloaded now (a worker thread)."""
        if not S.enabled(cfg, "hrrr"):
            raise ApiError(0, "the HRRR model is turned off in Settings (Data sources)")
        refc, types = ranges(self.index(cfg, cycle, f))
        refc_raw = self._range(cfg, cycle, f, *refc)
        types_raw = None
        if types is not None:
            try:
                types_raw = self._range(cfg, cycle, f, *types)
            except ApiError:
                types_raw = None             # drawn without its types rather than not at all
        if grib2.numpy_in_use():
            return decode(refc_raw, types_raw)
        with _PLAIN_DECODE:
            return decode(refc_raw, types_raw)


# ----------------------------------------------------------------------------
# the disk
# ----------------------------------------------------------------------------

def disk_path(cycle, f):
    return os.path.join(CACHE, f"{cycle_text(cycle)}f{int(f):02d}.bin")


def disk_load(cycle, f):
    try:
        with open(disk_path(cycle, f), "rb") as fh:
            return unpack(fh.read())
    except (OSError, ValueError, zlib.error):
        return None


def disk_has(cycle, f):
    return os.path.exists(disk_path(cycle, f))


def disk_save(cycle, f, codes):
    """Keep an hour's codes on the disk (False: it can't be written)."""
    path = disk_path(cycle, f)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.part"
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(pack(codes))
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def disk_prune(now=None):
    """Delete the fields of runs older than KEEP_S (and half-written ones)."""
    now = time.time() if now is None else now
    try:
        names = os.listdir(CACHE)
    except OSError:
        return 0
    gone = 0
    for name in names:
        path = os.path.join(CACHE, name)
        m = re.match(r"(\d{10})f\d\d\.bin$", name)
        old = False
        if m:
            try:
                cyc = calendar.timegm(time.strptime(m.group(1), "%Y%m%d%H"))
            except ValueError:
                cyc = 0
            old = now - cyc > KEEP_S
        elif name.endswith(".part"):
            try:
                old = now - os.path.getmtime(path) > 3600
            except OSError:
                old = False
        if old:
            try:
                os.remove(path)
                gone += 1
            except OSError:
                pass
    return gone
