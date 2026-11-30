"""NEXRAD Level 2: a radar's full-resolution base data, decoded in pure Python.

A Level 2 volume holds every elevation cut of one volume scan with the base
moments at full resolution: reflectivity (REF), radial velocity (VEL),
spectrum width (SW), the dual-polarization moments (ZDR, PHI, RHO) and the
clutter filter power removed (CFP).  The format is NEXRAD ICD 2620010 (the
Archive II interface): Message 31 radials since 2008, Message 1 before that.

Sources (both free, no key):
  * unidata-nexrad-level2 on AWS: every volume since the 1990s, keys like
    2026/11/29/KFWS/KFWS20261129_133042_V06.  A volume lands a few minutes
    after its scan ends.
  * unidata-nexrad-level2-chunks on AWS: the volume in progress, in pieces a
    few seconds old, keys like KFWS/71/20261129-133042-001-S.  The pieces of
    one volume, joined in order, make the same file as the archive's copy.

A decoded sweep looks like a nexrad.Level3 product (radials of 8-bit levels
with a value table), so drawing, hover readouts and colour tables work the
same way for both.
"""

import array
import bz2
import calendar
import gzip
import math
import re
import struct
import sys
import time

from . import nexrad

ARCHIVE = "https://unidata-nexrad-level2.s3.amazonaws.com"
CHUNKS = "https://unidata-nexrad-level2-chunks.s3.amazonaws.com"


class L2Error(ValueError):
    pass


# moment -> (name, short name, colour table)
MOMENTS = {
    "REF": ("Reflectivity", "REF", "ref"),
    "VEL": ("Velocity", "VEL", "vel"),
    "SW": ("Spectrum width", "SW", "sw"),
    "ZDR": ("Differential reflectivity", "ZDR", "zdr"),
    "PHI": ("Differential phase", "PHI", "phi"),
    "RHO": ("Correlation coefficient", "RHO", "cc"),
    "CFP": ("Clutter filter power removed", "CFP", "cfp"),
}
MOMENT_ORDER = list(MOMENTS)

# 16-bit moments are re-quantized to 8 bits over this range (physical units)
# so colour tables and the level-based drawing work as for 8-bit data.
RANGE16 = {"ZDR": (-8.0, 12.0), "PHI": (0.0, 360.0), "RHO": (0.2, 1.05), "REF": (-32.0, 95.0),
           "VEL": (-100.0, 100.0), "SW": (0.0, 30.0), "CFP": (-20.0, 100.0)}

CFP_LABELS = {2: "clutter filter not applied", 3: "point clutter filter applied",
              4: "dual-pol only filter applied", 5: "reserved", 6: "reserved", 7: "reserved"}

_CTM = 12                                     # channel terminal manager bytes before each message
_FRAME = 2432                                 # fixed message frame (all but Message 31)
_MSG_HDR = struct.Struct(">HBBHHIHH")         # size (halfwords), channel, type, seq, date, ms, segments, segment
_M31 = struct.Struct(">4sIHHfBBHBBBBfBBH")    # Message 31 radial header (32 bytes)
_MOMENT = struct.Struct(">HhhhhBBff")         # data moment block from byte 8: gates, first, spacing, ...
_VOL = struct.Struct(">ffhH")                 # volume block from byte 8: lat, lon, height, feedhorn height
_M1 = struct.Struct(">IHhHHHHHHHHHHHHfHHHHH")  # Message 1 (legacy) radial header, first 46 bytes
_M5 = struct.Struct(">HHHHHBB")               # Message 5 (scan strategy) header
_M5_CUT = 46                                  # bytes per elevation cut in Message 5
_KEY_RE = re.compile(r"<Key>([^<]+)</Key>")
_ARCH_RE = re.compile(r"/([A-Z0-9]{4})(\d{8})_(\d{6})(?:_V\d\d)?(?:\.gz)?$")
_CHUNK_RE = re.compile(r"/(\d+)/(\d{8})-(\d{6})-(\d{3})-([SIE])$")
assert _M31.size == 32 and _MOMENT.size == 20 and _M1.size == 46


def _epoch(date, ms):
    """NEXRAD modified Julian date (1 = 1970-01-01) and milliseconds after midnight -> epoch."""
    return (int(date) - 1) * 86400 + int(ms) / 1000.0


class Cut:
    """One elevation cut of a volume."""

    __slots__ = ("elnum", "angle", "measured", "moments", "t0", "t1", "nrad", "complete", "azres", "nyquist")
    # moments: moment -> number of gates (the surveillance cut's reflectivity reaches farther)

    def __init__(self, elnum):
        self.elnum = elnum
        self.angle = None          # the scan strategy's angle (degrees)
        self.measured = []         # measured elevation of a few radials
        self.moments = {}
        self.t0 = self.t1 = None
        self.nrad = 0
        self.complete = False
        self.azres = 1.0
        self.nyquist = None

    def elevation(self):
        if self.angle is not None:
            return self.angle
        m = sorted(self.measured)
        return round(m[len(m) // 2], 1) if m else 0.0


class Volume:
    """One decoded Level 2 volume.

    want: the moments whose radials to keep (the rest are only indexed), so a
    storm volume of 20 MB doesn't become hundreds of MB in memory."""

    def __init__(self, data, want=("REF",), name=""):
        self.name = name
        self.site = ""
        self.vol_num = None
        self.start = None
        self.vcp = None
        self.lat = self.lon = None
        self.height_m = None
        self.cuts = {}             # elevation number -> Cut
        self.legacy = False        # Message 1 data (before 2008)
        self._want = set(want or ())
        self._rad = {}             # (elnum, moment) -> [(az, width, first_m, spacing_m, wordsize, scale, offset, raw)]
        self._vcp_angles = []      # scan strategy angles by cut, from Message 5
        self._partial = b""
        self._parse(data)

    # -- reading -------------------------------------------------------------------
    def _parse(self, data):
        if data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except (OSError, EOFError, ValueError) as e:
                raise L2Error(f"bad gzip data: {e}")
        if len(data) < 24 or not (data[:4] == b"AR2V" or data[:8] == b"ARCHIVE2"):
            raise L2Error("not a NEXRAD Level 2 file")
        ext = data[9:12]
        if ext.isdigit():
            self.vol_num = int(ext)
        date, ms = struct.unpack_from(">II", data, 12)
        if date:
            self.start = _epoch(date, ms)
        site = data[20:24].decode("latin-1", "replace").strip()
        if re.fullmatch(r"[A-Z0-9]{4}", site):
            self.site = site
        pos = 24
        if pos + 8 <= len(data) and data[pos + 4:pos + 6] == b"BZ":
            # LDM records: a signed 4-byte size (negative on the last one), then bz2 data
            while pos + 4 <= len(data):
                n, = struct.unpack_from(">i", data, pos)
                pos += 4
                n = abs(n)
                if n == 0:
                    break
                chunk = data[pos:pos + n]
                pos += n
                if chunk[:2] == b"BZ":
                    try:
                        chunk = bz2.decompress(chunk)
                    except (OSError, EOFError, ValueError):
                        if self.cuts:
                            break           # a damaged tail: keep what came before it
                        raise L2Error("bad compressed record")
                self._messages(chunk)
        else:
            self._messages(data[pos:])
        if not self.cuts:
            raise L2Error("no radials in the file")
        typical = nominal_angles(self.vcp)
        for el, cut in self.cuts.items():
            if 0 < el <= len(self._vcp_angles):
                cut.angle = self._vcp_angles[el - 1]
            elif typical and cut.measured:
                # no scan strategy message (older files): snap to the strategy's usual angles
                m = cut.elevation()
                near = min(typical, key=lambda a: abs(a - m))
                if abs(near - m) <= 0.35:
                    cut.angle = near
        # the last cut of a file that ends mid-scan isn't complete; earlier ones are
        last = max(self.cuts)
        for el, cut in self.cuts.items():
            if el != last and cut.nrad >= 300:
                cut.complete = True

    def _messages(self, buf):
        if self._partial:
            buf = self._partial + buf
            self._partial = b""
        i, n = 0, len(buf)
        while i + _CTM + 16 <= n:
            size_hw, _chan, mtype, _seq, _date, _ms, _segs, _seg = _MSG_HDR.unpack_from(buf, i + _CTM)
            if mtype == 31:
                end = i + _CTM + size_hw * 2
                if size_hw < 8 or end > n:
                    if end > n and size_hw >= 8:
                        self._partial = bytes(buf[i:])
                    break
                self._m31(buf, i + _CTM + 16, end)
                i = end
                continue
            if i + _FRAME > n and mtype in (1, 5):
                self._partial = bytes(buf[i:])
                break
            if mtype == 1:
                self._m1(buf, i + _CTM + 16)
            elif mtype == 5:
                self._m5(buf, i + _CTM + 16)
            i += _FRAME

    def _cut(self, elnum, t, status, az_width):
        cut = self.cuts.get(elnum)
        if cut is None:
            cut = self.cuts[elnum] = Cut(elnum)
            cut.t0 = t
            cut.azres = az_width
        cut.t1 = t
        cut.nrad += 1
        if status in (2, 4):
            cut.complete = True
        return cut

    def _m31(self, b, q, end):
        (rid, ms, date, _azn, az, _comp, _sp, _rlen, azres, status, elnum, _sector, elev, _blank, _idx,
         nblk) = _M31.unpack_from(b, q)
        if not self.site:
            site = rid.decode("latin-1", "replace").strip()
            if re.fullmatch(r"[A-Z0-9]{4}", site):
                self.site = site
        width = 0.5 if azres == 1 else 1.0
        cut = self._cut(elnum, _epoch(date, ms), status, width)
        if cut.nrad % 60 == 1:
            cut.measured.append(elev)
        nblk = min(nblk, 12)
        ptrs = struct.unpack_from(f">{nblk}I", b, q + 32)
        for p in ptrs:
            at = q + p
            if p < 32 or at + 28 > end:
                continue
            kind = b[at:at + 1]
            name = b[at + 1:at + 4]
            if kind == b"D":
                mom = name.decode("latin-1", "replace").strip()
                ng, first, spacing, _thr, _snr, _flags, wsz, scale, offset = _MOMENT.unpack_from(b, at + 8)
                if ng > cut.moments.get(mom, -1):
                    cut.moments[mom] = ng
                if mom not in self._want:
                    continue
                nbytes = ng * (2 if wsz == 16 else 1)
                raw = bytes(b[at + 28:at + 28 + nbytes])
                self._rad.setdefault((elnum, mom), []).append(
                    (az, width, first, spacing, wsz, scale, offset, raw))
            elif name == b"VOL" and self.lat is None and at + 16 <= end:
                lat, lon, height, feed = _VOL.unpack_from(b, at + 8)
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    self.lat, self.lon, self.height_m = lat, lon, height + feed
                if at + 42 <= end:
                    vcp, = struct.unpack_from(">H", b, at + 40)
                    self.vcp = vcp or self.vcp
            elif name == b"RAD" and cut.nyquist is None and at + 18 <= end:
                nyq, = struct.unpack_from(">h", b, at + 16)
                cut.nyquist = nyq / 100.0

    def _m1(self, b, q):
        """Message 1: the pre-2008 radial with reflectivity, velocity and spectrum width."""
        if q + 100 > len(b):
            return
        (ms, date, _unamb, az_c, _azn, status, el_c, elnum, sur_first, dop_first, sur_step, dop_step,
         sur_n, dop_n, _sector, _cal, ref_p, vel_p, sw_p, dop_res, vcp) = _M1.unpack_from(b, q)
        self.legacy = True
        if vcp and not self.vcp:
            self.vcp = vcp
        if self.start is None and date:
            self.start = _epoch(date, ms)
        az = az_c * 180.0 / 32768.0
        elev = el_c * 180.0 / 32768.0
        cut = self._cut(elnum, _epoch(date, ms), status, 1.0)
        if cut.nrad % 60 == 1:
            cut.measured.append(elev)
        nyq, = struct.unpack_from(">h", b, q + 60)
        if nyq and cut.nyquist is None:
            cut.nyquist = nyq / 100.0
        if dop_first > 32767:
            dop_first -= 65536
        if sur_first > 32767:
            sur_first -= 65536
        vel_scale = 1.0 if dop_res == 4 else 2.0
        for mom, ptr, n, first, step, scale, offset in (
                ("REF", ref_p, sur_n, sur_first, sur_step, 2.0, 66.0),
                ("VEL", vel_p, dop_n, dop_first, dop_step, vel_scale, 129.0),
                ("SW", sw_p, dop_n, dop_first, dop_step, 2.0, 129.0)):
            if not ptr or not n:
                continue
            if n > cut.moments.get(mom, -1):
                cut.moments[mom] = n
            if mom in self._want:
                raw = bytes(b[q + ptr:q + ptr + n])
                self._rad.setdefault((elnum, mom), []).append(
                    (az, 1.0, first + step / 2.0, step, 8, scale, offset, raw))

    def _m5(self, b, q):
        """Message 5: the volume coverage pattern, with each cut's elevation angle."""
        if q + 22 > len(b):
            return
        _size, _ptype, number, ncuts, _cmg, _res, _pw = _M5.unpack_from(b, q)
        if number and not self.vcp:
            self.vcp = number
        angles = []
        for k in range(min(ncuts, 32)):
            at = q + 22 + k * _M5_CUT
            if at + 2 > len(b):
                break
            code, = struct.unpack_from(">H", b, at)
            angles.append(round(code * 360.0 / 65536.0, 1))
        if angles:
            self._vcp_angles = angles

    # -- choosing a sweep ----------------------------------------------------------
    def angles(self, moment):
        """Elevation angles (sorted) that have this moment in a complete cut."""
        out = set()
        for cut in self.cuts.values():
            if moment in cut.moments and (cut.complete or cut.nrad >= 300):
                out.add(round(cut.elevation(), 1))
        return sorted(out)

    def pick(self, moment, angle, complete=True):
        """The newest cut with this moment at (or nearest to) an angle, or None."""
        best = None
        for cut in self.cuts.values():
            if moment not in cut.moments or (complete and not cut.complete):
                continue
            d = abs(cut.elevation() - angle)
            if d > 0.35:
                continue
            key = (round(d, 1), -cut.moments.get(moment, 0), -(cut.t1 or 0))
            if best is None or key < best[0]:
                best = (key, cut)
        return best[1] if best else None

    def sweep(self, moment, elnum):
        """A Level3-style product for one moment of one cut."""
        rads = self._rad.get((elnum, moment))
        if not rads:
            raise L2Error(f"no {moment} in elevation {elnum}")
        return Sweep(self, self.cuts[elnum], moment, rads)

    def summary(self):
        mode = nexrad.VCP_MODE.get(self.vcp) or ("precip" if self.vcp and self.vcp // 10 != 3 else "clear air")
        return {"site": self.site, "vcp": self.vcp, "mode": mode, "time": self.start, "vol_num": self.vol_num,
                "cuts": len(self.cuts), "legacy": self.legacy}


def _lut8(moment, scale, offset):
    vals = [None] * 256
    labels = {0: "below threshold", 1: "range folded"}
    lo = 8 if moment == "CFP" else 2
    if scale:
        for i in range(lo, 256):
            vals[i] = (i - offset) / scale
    if moment == "CFP":
        labels.update(CFP_LABELS)
    return vals, labels


_lut16_cache = {}


def _lut16(moment, scale, offset):
    """16-bit level -> 8-bit level, and the 8-bit value table."""
    key = (moment, scale, offset)
    hit = _lut16_cache.get(key)
    if hit is not None:
        return hit
    lo, hi = RANGE16.get(moment, (-100.0, 100.0))
    step = (hi - lo) / 253.0
    vals = [None] * 256
    for q in range(2, 256):
        vals[q] = lo + (q - 2) * step
    table = bytearray(65536)
    table[1] = 1
    if scale:
        for raw in range(2, 65536):
            v = (raw - offset) / scale
            q = int(round((v - lo) / step)) + 2
            table[raw] = 2 if q < 2 else 255 if q > 255 else q
    hit = (table, vals, {0: "below threshold", 1: "range folded"})
    if len(_lut16_cache) > 16:
        _lut16_cache.clear()
    _lut16_cache[key] = hit
    return hit


class Sweep(nexrad.Level3):
    """One moment of one elevation cut, shaped like a Level 3 product."""

    def __init__(self, vol, cut, moment, rads):     # noqa: no Level3.__init__ (nothing to parse)
        self._reset(f"{vol.site} {moment} {cut.elevation():.1f}")
        self.level2 = True
        self.moment = moment
        self.code = "L2"
        self.lat, self.lon = vol.lat, vol.lon
        self.height_ft = (vol.height_m or 0) * 3.28084
        self.vcp, self.op_mode = vol.vcp, None
        self.vol_num, self.el_num = vol.vol_num, cut.elnum
        self.vol_start = vol.start
        self.vol_time = cut.t0
        self.gen_time = cut.t1
        self.elevation = cut.elevation()
        self.nyquist = cut.nyquist
        self.thresholds, self.params = [], []
        _az, _w, first, spacing, wsz, scale, offset, _raw = rads[0]
        spacing = spacing or 250
        self.bin_km = spacing / 1000.0
        self.first_bin = first / float(spacing) - 0.5
        if wsz == 16:
            table, vals, labels = _lut16(moment, scale, offset)
        else:
            vals, labels = _lut8(moment, scale, offset)
            table = None
        self.values, self.labels = vals, labels
        self.rf_level = 1
        out = []
        nb = 0
        swap = sys.byteorder == "little"
        for az, width, _f, _s, wz, _sc, _of, raw in rads:
            if wz == 16:
                a = array.array("H")
                a.frombytes(raw[:len(raw) // 2 * 2])
                if swap:
                    a.byteswap()
                row = bytes(map(table.__getitem__, a))
            else:
                row = raw
            nb = max(nb, len(row))
            out.append(((az - width / 2.0) % 360.0, width, row))
        out.sort(key=lambda r: r[0])
        self.radials = out
        self.nbins = nb

    def summary(self):
        s = nexrad.Level3.summary(self)
        s.update({"level2": True, "moment": self.moment, "vol_num": self.vol_num, "el_num": self.el_num,
                  "vol_start": self.vol_start, "nyquist": self.nyquist})
        return s


def decode(data, want=("REF",), name=""):
    return Volume(data, want, name)


def is_level2(data):
    head = data[:12]
    if head[:2] == b"\x1f\x8b":
        try:
            head = gzip.GzipFile(fileobj=__import__("io").BytesIO(data[:4096])).read(12)
        except (OSError, EOFError):
            return False
    return head[:4] == b"AR2V" or head[:8] == b"ARCHIVE2"


# ----------------------------------------------------------------------------
# listings
# ----------------------------------------------------------------------------

def key_time(key):
    """Archive key (…/KFWS20261129_133042_V06) or chunk key (…-S) -> scan start (epoch)."""
    m = _ARCH_RE.search(key)
    if m:
        d, t = m.group(2), m.group(3)
    else:
        m = _CHUNK_RE.search("/" + key.split("/", 1)[-1]) or _CHUNK_RE.search(key)
        if not m:
            return None
        d, t = m.group(2), m.group(3)
    try:
        return calendar.timegm((int(d[:4]), int(d[4:6]), int(d[6:8]), int(t[:2]), int(t[2:4]), int(t[4:6]), 0, 0, 0))
    except (ValueError, OverflowError):
        return None


def list_volumes(http, base, site, since, until=None, ttl=60):
    """[(start, url)] of archived volumes from `since` to `until` (epoch), oldest first."""
    until = until or time.time()
    days = []
    t = since - 86400 if since % 86400 < 900 else since
    while t <= until + 60:
        d = time.gmtime(t)[:3]
        if d not in days:
            days.append(d)
        t += 86400
    if time.gmtime(until)[:3] not in days:
        days.append(time.gmtime(until)[:3])
    out = {}
    today = time.gmtime()[:3]
    for y, mo, d in days:
        prefix = f"{y:04d}/{mo:02d}/{d:02d}/{site}/"
        token = None
        for _page in range(4):
            url = f"{base}/?list-type=2&prefix={prefix}"
            if token:
                import urllib.parse
                url += "&continuation-token=" + urllib.parse.quote(token, safe="")
            text = http.get_text(url, ttl=ttl if (y, mo, d) == today else 6 * 3600,
                                 disk_ttl=0 if (y, mo, d) == today else 7 * 86400)
            for k in _KEY_RE.findall(text):
                if k.endswith("_MDM") or k.endswith(".tar"):
                    continue
                st = key_time(k)
                if st and since - 1 <= st <= until:
                    out[st] = f"{base}/{k}"
            m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", text)
            if not m or "<IsTruncated>true</IsTruncated>" not in text:
                break
            token = m.group(1)
    return sorted(out.items())


def newest_chunk_volumes(http, base, site, ttl=20, n=2):
    """Volume numbers in the real-time feed, newest first (up to n).

    The feed numbers volumes 1 to 999 and keeps about two days of them, so the
    kept numbers form one run around the circle; the newest is the run's end."""
    text = http.get_text(f"{base}/?list-type=2&prefix={site}/&delimiter=/", ttl=ttl, min_age=10)
    nums = sorted({int(x) for x in re.findall(rf"<Prefix>{site}/(\d+)/</Prefix>", text)})
    if not nums:
        return []
    have = set(nums)
    ends = [k for k in nums if (k % 999) + 1 not in have]
    if not ends:
        return nums[::-1][:n]
    newest = ends[0]
    out = []
    k = newest
    while len(out) < n and k in have:
        out.append(k)
        k = 999 if k == 1 else k - 1
    return out


def chunk_keys(http, base, site, vol, ttl=10):
    """[(seq, key)] of one real-time volume's pieces, in order, and whether it's finished."""
    text = http.get_text(f"{base}/?list-type=2&prefix={site}/{vol}/", ttl=ttl, min_age=5)
    keys = []
    done = False
    for k in _KEY_RE.findall(text):
        m = _CHUNK_RE.search(k)
        if not m:
            continue
        keys.append((int(m.group(4)), k))
        if m.group(5) == "E":
            done = True
    keys.sort()
    return keys, done


def chunk_start(keys):
    """A real-time volume's scan start (epoch) from its piece names."""
    return key_time(keys[0][1]) if keys else None


def nominal_angles(vcp):
    """Typical elevation angles of common scan strategies (for labels before data arrives)."""
    return {12: [0.5, 0.9, 1.3, 1.8, 2.4, 3.1, 4.0, 5.1, 6.4, 8.0, 10.0, 12.5, 15.6, 19.5],
            212: [0.5, 0.9, 1.3, 1.8, 2.4, 3.1, 4.0, 5.1, 6.4, 8.0, 10.0, 12.5, 15.6, 19.5],
            215: [0.5, 0.9, 1.3, 1.8, 2.4, 3.1, 4.0, 5.1, 6.4, 8.0, 10.0, 12.0, 14.0, 16.7, 19.5],
            35: [0.5, 0.9, 1.3, 1.8, 2.4, 3.1, 4.0, 5.1, 6.4],
            31: [0.5, 1.5, 2.5, 3.5, 4.5],
            32: [0.5, 1.5, 2.5, 3.5, 4.5]}.get(vcp, [])


def distance_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * nexrad.EARTH_KM * math.asin(min(1.0, math.sqrt(a)))
