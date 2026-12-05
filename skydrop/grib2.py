"""GRIB2, the format NOAA's weather models come in: enough of it to read the High-Resolution
Rapid Refresh's maps (hrrr.py) with no library but Python's own.

A GRIB2 message holds one field on one grid. This reads its grid (Lambert conformal, the
HRRR's; template 3.30), what the field is (sections 1 and 4) and its numbers, packed the
three ways NCEP packs them: simple packing (5.0), complex packing (5.2) and complex packing
with spatial differencing (5.3, every HRRR field), with or without a bitmap (section 6).
JPEG 2000 and PNG packing (5.40, 5.41) aren't read; such a message raises GribError.

numpy, where it's installed, unpacks the numbers about five times faster (and mostly
outside Python's lock, so the screen keeps moving while a map is decoded); without it
the same numbers come out of plain Python, in small steps."""

import itertools
import math
import struct
from array import array

try:
    import numpy as _np
except Exception:  # numpy is optional: it makes decoding faster, nothing more
    _np = None

USE_NUMPY = _np is not None     # tests switch it off to check the plain way
CHUNK = 1 << 16                 # plain Python works in pieces this big, so other threads get turns
EARTH = {0: 6367470.0, 6: 6371229.0, 8: 6371200.0}   # the shapes of the earth that are spheres


class GribError(ValueError):
    """Not GRIB2, cut off, or packed in a way this module doesn't read."""


def numpy_in_use():
    return USE_NUMPY and _np is not None


def _u(buf, at, size):
    return int.from_bytes(buf[at:at + size], "big")


def _signed(v, bits):
    """GRIB2's signed integers: the top bit is the sign, the rest the size."""
    top = 1 << (bits - 1)
    return -(v & (top - 1)) if v & top else v


def messages(buf):
    """The GRIB2 messages in a run of bytes (an HRRR file, or the part of it asked for)."""
    buf = bytes(buf)
    pos = buf.find(b"GRIB")
    while 0 <= pos and pos + 16 <= len(buf):
        msg = Message(buf, pos)
        yield msg
        pos = buf.find(b"GRIB", pos + msg.length)


# ----------------------------------------------------------------------------
# the grid
# ----------------------------------------------------------------------------

class LambertGrid:
    """A Lambert conformal grid (template 3.30) on a sphere: where a place falls on it.

    Places are given as (col, row) in the grid's picture with north up (row 0 the northern
    edge) and west on the left, both counted from the corner of its first cell: the grid
    point (col, row) is the middle of the cell [col, col + 1) x [row, row + 1), so a place
    on it reads col + 0.5, row + 0.5 (as a picture's coordinates are drawn)."""

    def __init__(self, nx, ny, la1, lo1, lov, latin1, latin2, dx, dy, scan=0x40, radius=6371229.0, south_pole=False):
        if south_pole:
            raise GribError("Lambert grids around the south pole aren't read")
        if scan & 0x30:
            raise GribError(f"this grid's scanning mode ({scan}) isn't read")
        self.nx, self.ny = int(nx), int(ny)
        self.la1, self.lo1, self.lov = float(la1), _lon180(lo1), _lon180(lov)
        self.latin1, self.latin2 = float(latin1), float(latin2)
        self.dx, self.dy = float(dx), float(dy)
        self.scan, self.radius = int(scan), float(radius)
        p1, p2 = math.radians(self.latin1), math.radians(self.latin2)
        if abs(p1 - p2) < 1e-10:
            n = math.sin(p1)
        else:
            n = math.log(math.cos(p1) / math.cos(p2)) / math.log(math.tan(math.pi / 4 + p2 / 2) /
                                                                 math.tan(math.pi / 4 + p1 / 2))
        self.n = n
        self.F = math.cos(p1) * math.tan(math.pi / 4 + p1 / 2) ** n / n
        self.x1, self.y1 = self._xy(self.la1, self.lo1)
        # the first point's cell in the north-up picture
        self.col0 = (self.nx - 1) if scan & 0x80 else 0
        self.row0 = (self.ny - 1) if scan & 0x40 else 0

    def key(self):
        return (self.nx, self.ny, round(self.la1, 6), round(self.lo1, 6), round(self.lov, 6), round(self.latin1, 6),
                round(self.latin2, 6), self.dx, self.dy, self.scan, self.radius)

    def _xy(self, lat, lon):
        rho = self.radius * self.F / math.tan(math.pi / 4 + math.radians(max(-89.9, min(89.9, lat))) / 2) ** self.n
        d = (lon - self.lov + 180.0) % 360.0 - 180.0
        theta = self.n * math.radians(d)
        return rho * math.sin(theta), -rho * math.cos(theta)

    def colrow(self, lat, lon):
        """(col, row) of a place, as the middle of its cell reads (see the class)."""
        x, y = self._xy(lat, lon)
        return self.col0 + (x - self.x1) / self.dx + 0.5, self.row0 - (y - self.y1) / self.dy + 0.5

    def latlon(self, col, row):
        """The place at (col, row) of the north-up picture (the inverse of colrow)."""
        x = self.x1 + (col - 0.5 - self.col0) * self.dx
        y = self.y1 + (self.row0 - (row - 0.5)) * self.dy
        rho = math.hypot(x, y)
        theta = math.atan2(x, -y)
        lat = math.degrees(2 * math.atan((self.radius * self.F / max(rho, 1e-9)) ** (1 / self.n)) - math.pi / 2)
        lon = _lon180(self.lov + math.degrees(theta / self.n))
        return lat, lon

    def km(self):
        """The cells' size (km)."""
        return (self.dx + self.dy) / 2000.0


def _lon180(lon):
    return (float(lon) + 180.0) % 360.0 - 180.0


# ----------------------------------------------------------------------------
# a message
# ----------------------------------------------------------------------------

class Message:
    """One GRIB2 message in buf at pos: what it is, its grid, and (codes, levels) its numbers."""

    def __init__(self, buf, pos=0):
        if len(buf) < pos + 16 or bytes(buf[pos:pos + 4]) != b"GRIB":
            raise GribError("not a GRIB message")
        if buf[pos + 7] != 2:
            raise GribError(f"GRIB edition {buf[pos + 7]} (only GRIB2 is read)")
        self.discipline = buf[pos + 6]
        self.length = _u(buf, pos + 8, 8)
        end = pos + self.length
        if end > len(buf) or bytes(buf[end - 4:end]) != b"7777":
            raise GribError("the message is cut off")
        self.sec = {}
        p = pos + 16
        while p < end - 4:
            ln, num = _u(buf, p, 4), buf[p + 4]
            if ln < 5 or p + ln > end - 4 or num not in range(1, 8):
                raise GribError("a damaged section")
            if num in self.sec and num >= 3:
                break                    # a second field in the same message: the first is read
            self.sec[num] = bytes(buf[p:p + ln])
            p += ln
        for num in (1, 3, 4, 5, 7):
            if num not in self.sec:
                raise GribError(f"section {num} is missing")
        s1 = self.sec[1]
        self.ref_time = (_u(s1, 12, 2), s1[14], s1[15], s1[16], s1[17], s1[18])
        s4 = self.sec[4]
        self.product = _u(s4, 7, 2)
        self.category, self.number = s4[9], s4[10]
        s5 = self.sec[5]
        self.npts = _u(s5, 5, 4)                  # numbers packed (the bitmap's ones, if it has one)
        self.points = _u(self.sec[3], 6, 4)       # points on the grid
        self.packing = _u(s5, 9, 2)
        self._grid = None

    # -- what it is ------------------------------------------------------------------
    def forecast_hours(self):
        """The forecast's hour (product templates 4.0 and 4.8), or None."""
        s4 = self.sec[4]
        if self.product not in (0, 8) or len(s4) < 22:
            return None
        unit, t = s4[17], _u(s4, 18, 4)
        return {0: t / 60.0, 1: float(t), 2: t * 24.0, 10: t * 3.0, 11: t * 6.0, 12: t * 12.0,
                13: t / 3600.0}.get(unit)

    @property
    def grid(self):
        if self._grid is None:
            self._grid = self._read_grid()
        return self._grid

    def _read_grid(self):
        s3 = self.sec[3]
        if s3[5] != 0:
            raise GribError("the grid isn't given in the message")
        tmpl = _u(s3, 12, 2)
        if tmpl != 30:
            raise GribError(f"grid template 3.{tmpl} isn't read (only Lambert conformal, 3.30)")
        shape = s3[14]
        if shape == 1:
            radius = _u(s3, 16, 4) / 10.0 ** s3[15] if s3[15] < 20 else 6371229.0
        elif shape in EARTH:
            radius = EARTH[shape]
        else:
            raise GribError(f"the earth's shape {shape} isn't read (only spheres)")
        nx, ny = _u(s3, 30, 4), _u(s3, 34, 4)
        la1, lo1 = _signed(_u(s3, 38, 4), 32) / 1e6, _u(s3, 42, 4) / 1e6
        lad, lov = _signed(_u(s3, 47, 4), 32) / 1e6, _u(s3, 51, 4) / 1e6
        dx, dy = _u(s3, 55, 4) / 1e3, _u(s3, 59, 4) / 1e3
        south = bool(s3[63] & 0x80)
        scan = s3[64]
        latin1, latin2 = _signed(_u(s3, 65, 4), 32) / 1e6, _signed(_u(s3, 69, 4), 32) / 1e6
        del lad                           # where dx and dy are true: Latin 1 and 2 already set the cone
        if nx * ny != self.points:
            raise GribError("the grid's size and its number of points don't agree")
        return LambertGrid(nx, ny, la1, lo1, lov, latin1, latin2, dx, dy, scan, radius, south)

    # -- the numbers -----------------------------------------------------------------
    def scale(self):
        """(R, E, D): a packed number X is (R + X * 2**E) / 10**D."""
        s5 = self.sec[5]
        R = struct.unpack(">f", s5[11:15])[0]
        return R, _signed(_u(s5, 15, 2), 16), _signed(_u(s5, 17, 2), 16)

    def value(self, x):
        R, E, D = self.scale()
        return (R + x * 2.0 ** E) / 10.0 ** D

    def codes(self):
        """The packed numbers, one a grid point in the message's own order (numpy array or
        array('q')), and the points the bitmap leaves out (None, or a list of True/False).
        Missing numbers (missing-value management, or off the bitmap) are -1."""
        data = self.sec[7][5:]
        bm = self._bitmap()
        if bm is not None and _bitcount(bm, self.points) != self.npts:
            raise GribError("the bitmap and the numbers don't agree")
        if bm is None and self.npts != self.points:
            raise GribError("the grid and the numbers don't agree")
        if self.packing == 0:
            vals = _simple(self.sec[5], data, self.npts)
        elif self.packing in (2, 3):
            vals = _complex(self.sec[5], data, self.npts, self.packing == 3)
        else:
            raise GribError(f"data template 5.{self.packing} isn't read (simple and complex packing are)")
        return self._spread(vals)

    def _bitmap(self):
        s6 = self.sec.get(6)
        if s6 is None or s6[5] == 255:
            return None
        if s6[5] != 0:
            raise GribError("a bitmap from another message isn't read")
        return s6[6:]

    def _spread(self, vals):
        """The packed numbers laid out on the whole grid (-1 off the bitmap)."""
        bm = self._bitmap()
        if bm is None:
            return vals
        if _use_np(vals):
            on = _np.unpackbits(_np.frombuffer(bm, _np.uint8))[:self.points].astype(bool)
            out = _np.full(self.points, -1, _np.int64)
            out[on] = vals
            return out
        out = array("q", itertools.repeat(-1, self.points))
        it = iter(vals)
        k = 0
        for byte in bm:
            for b in range(7, -1, -1):
                if k >= self.points:
                    break
                if byte >> b & 1:
                    out[k] = next(it)
                k += 1
        return out

    def levels(self, fn, nodata=0):
        """The field as bytes, one a grid point, north-up and west to east (the grid's
        picture, nx x ny): fn(value) -> 0..255 for each value (nodata where it's missing).
        fn is asked once for each different packed number, not once a point."""
        codes = self.codes()
        R, E, D = self.scale()
        k, d = 2.0 ** E, 10.0 ** D
        grid = self.grid

        def level(x):
            return nodata if x < 0 else max(0, min(255, int(fn((R + x * k) / d))))
        if _use_np(codes):
            lo, hi = (max(-1, int(codes.min())), int(codes.max())) if codes.size else (0, 0)
            _span_ok(lo, hi)
            table = _np.array([level(x) for x in range(lo, hi + 1)], _np.uint8)
            out = table[codes - lo].reshape(grid.ny, grid.nx)
            if grid.scan & 0x40:
                out = out[::-1]
            if grid.scan & 0x80:
                out = out[:, ::-1]
            return _np.ascontiguousarray(out).tobytes()
        lo = hi = 0
        for i in range(0, len(codes), CHUNK):
            part = codes[i:i + CHUNK]
            lo, hi = (min(part), max(part)) if not i else (min(lo, min(part)), max(hi, max(part)))
        lo = max(-1, lo)
        _span_ok(lo, hi)
        get = bytes(level(x) for x in range(lo, hi + 1)).__getitem__
        out = bytearray(len(codes))
        for i in range(0, len(codes), CHUNK):
            part = codes[i:i + CHUNK]
            out[i:i + CHUNK] = bytes(map(get, map((-lo).__add__, part) if lo else part))
        nx, ny = grid.nx, grid.ny
        if not grid.scan & 0xC0:
            return bytes(out)
        rows = [out[r * nx:(r + 1) * nx] for r in range(ny)]
        if grid.scan & 0x80:
            rows = [r[::-1] for r in rows]
        if grid.scan & 0x40:
            rows.reverse()
        return b"".join(rows)

    def values(self):
        """Every grid point's value as a float (None where missing), in the message's order:
        for checks; the screens use levels()."""
        R, E, D = self.scale()
        k, d = 2.0 ** E, 10.0 ** D
        return [None if x < 0 else (R + x * k) / d for x in self.codes()]


def _span_ok(lo, hi):
    if hi - lo > 1 << 22:
        raise GribError("the numbers spread too wide to be tabulated")


def _use_np(vals):
    return _np is not None and isinstance(vals, _np.ndarray)


def _bitcount(bm, n):
    full, rest = divmod(n, 8)
    count = sum(bin(b).count("1") for b in bm[:full])
    if rest:
        count += bin(bm[full] >> (8 - rest)).count("1")
    return count


# ----------------------------------------------------------------------------
# unpacking
# ----------------------------------------------------------------------------

def _simple(s5, data, n):
    """Simple packing (5.0): n numbers of nbits each."""
    nbits = s5[19]
    if nbits == 0:
        return _np.zeros(n, _np.int64) if numpy_in_use() else array("q", itertools.repeat(0, n))
    if len(data) * 8 < nbits * n:
        raise GribError("the numbers are cut off")
    if numpy_in_use():
        return _np_fixed(_np.frombuffer(data, _np.uint8), 0, nbits, n)
    out = array("q")
    for i in range(0, n, CHUNK):
        out.extend(_py_fixed(data, i * nbits, nbits, min(CHUNK, n - i)))
    return out


def _complex(s5, data, n, spatial):
    """Complex packing (5.2) and complex packing with spatial differencing (5.3)."""
    if len(s5) < (49 if spatial else 47):
        raise GribError("section 5 is too short")
    p = {"nbits": s5[19], "miss": s5[22], "ng": _u(s5, 31, 4), "refw": s5[35], "bitsw": s5[36],
         "refl": _u(s5, 37, 4), "incl": s5[41], "lastl": _u(s5, 42, 4), "bitsl": s5[46],
         "order": s5[47] if spatial else 0, "nbytes": s5[48] if spatial else 0,
         "miss1": _u(s5, 23, 4), "miss2": _u(s5, 27, 4)}
    if p["order"] not in (0, 1, 2):
        raise GribError(f"spatial differencing of order {p['order']} isn't read")
    if p["miss"] not in (0, 1, 2):
        raise GribError(f"missing-value management {p['miss']} isn't read")
    pos = 0
    extra = []
    if p["order"]:
        nb = p["nbytes"]
        if not nb:
            raise GribError("spatial differencing without its first values")
        for _k in range(p["order"] + 1):
            extra.append(_signed(_u(data, pos // 8, nb), nb * 8))
            pos += nb * 8
    if numpy_in_use():
        return _complex_np(p, data, n, pos, extra)
    return _complex_py(p, data, n, pos, extra)


def _groups_need(p, n):
    if p["ng"] == 0:
        if n:
            raise GribError("no groups for the numbers")


def _np_fixed(raw, pos, width, count):
    """count unsigned numbers of width bits from bit pos of a uint8 array."""
    if count <= 0:
        return _np.zeros(0, _np.int64)
    if width == 0:
        return _np.zeros(count, _np.int64)
    end = pos + width * count
    bits = _np.unpackbits(raw[pos // 8:(end + 7) // 8])[pos % 8:pos % 8 + width * count]
    if bits.size < width * count:
        raise GribError("the numbers are cut off")
    weights = _np.left_shift(_np.int64(1), _np.arange(width - 1, -1, -1, dtype=_np.int64))
    return bits.reshape(count, width).astype(_np.int64) @ weights


def _complex_np(p, data, n, pos, extra):
    raw = _np.frombuffer(data, _np.uint8)
    ng = p["ng"]
    _groups_need(p, n)
    refs = _np_fixed(raw, pos, p["nbits"], ng)
    pos = (pos + p["nbits"] * ng + 7) & ~7
    widths = _np_fixed(raw, pos, p["bitsw"], ng) + p["refw"]
    pos = (pos + p["bitsw"] * ng + 7) & ~7
    lens = p["refl"] + p["incl"] * _np_fixed(raw, pos, p["bitsl"], ng)
    pos = (pos + p["bitsl"] * ng + 7) & ~7
    if ng:
        lens[-1] = p["lastl"]
    if int(lens.sum()) != n:
        raise GribError("the groups don't hold the number of points the message has")
    if int((widths * lens).sum()) + pos > len(data) * 8:
        raise GribError("the numbers are cut off")
    if int(widths.max(initial=0)) > 31:
        raise GribError("groups wider than 31 bits aren't read")
    gw = _np.repeat(widths, lens)
    vals = _np.repeat(refs, lens)
    nz = _np.flatnonzero(gw)
    packed = None
    if nz.size:
        cum = _np.cumsum(gw)
        off = pos + cum[nz] - gw[nz]
        w = gw[nz]
        pad = _np.concatenate((raw, _np.zeros(8, _np.uint8))).astype(_np.uint64)
        byte = off >> 3
        # five bytes from each number's first: room for 31 bits at any bit offset
        word = _np.zeros(off.size, _np.uint64)
        for k in range(5):
            word = (word << _np.uint64(8)) | pad[byte + k]
        shift = (_np.int64(40) - (off & 7) - w).astype(_np.uint64)
        packed = ((word >> shift) & ((_np.uint64(1) << w.astype(_np.uint64)) - _np.uint64(1))).astype(_np.int64)
    miss = p["miss"]
    missing = None
    if miss:
        # a group's reference (width 0) or a number of all ones (twos-less-one too, for 2) is missing
        m1 = (1 << p["nbits"]) - 1
        gref_miss = (refs == m1) if miss >= 1 else _np.zeros(ng, bool)
        if miss == 2:
            gref_miss |= refs == m1 - 1
        missing = _np.repeat(gref_miss & (widths == 0), lens)
        if packed is not None:
            ones = (_np.left_shift(_np.int64(1), w) - 1)
            pm = packed == ones
            if miss == 2:
                pm |= packed == ones - 1
            mz = _np.zeros(n, bool)
            mz[nz] = pm
            missing |= mz
    if packed is not None:
        vals[nz] += packed
    order = p["order"]
    if missing is not None and missing.any():
        keep = ~missing
        sub = vals[keep]
        sub = _undiff_np(sub, order, extra)
        out = _np.full(n, -1, _np.int64)
        out[keep] = sub
        return out
    return _undiff_np(vals, order, extra)


def _undiff_np(vals, order, extra):
    if order == 2 and vals.size >= 2:
        ival1, ival2, minsd = extra
        vals = vals.copy()
        vals[0], vals[1] = ival1, ival2 - ival1
        vals[2:] += minsd
        _np.cumsum(vals[1:], out=vals[1:])
        _np.cumsum(vals, out=vals)
    elif order == 1 and vals.size >= 1:
        ival1, minsd = extra
        vals = vals.copy()
        vals[0] = ival1
        vals[1:] += minsd
        _np.cumsum(vals, out=vals)
    return vals


def _py_fixed(data, bitpos, width, count):
    """count unsigned numbers of width bits from bit `bitpos` of bytes (plain Python)."""
    if count <= 0:
        return []
    if width == 0:
        return [0] * count
    total = width * count
    b0, b1 = bitpos >> 3, (bitpos + total + 7) >> 3
    if b1 > len(data):
        raise GribError("the numbers are cut off")
    s = bin(int.from_bytes(data[b0:b1], "big") | (1 << ((b1 - b0) * 8)))[3:]
    off = bitpos & 7
    s = s[off:off + total]
    return [int(s[k:k + width], 2) for k in range(0, total, width)]


def _complex_py(p, data, n, pos, extra):
    ng = p["ng"]
    _groups_need(p, n)
    refs = _py_fixed(data, pos, p["nbits"], ng)
    pos = (pos + p["nbits"] * ng + 7) & ~7
    widths = [w + p["refw"] for w in _py_fixed(data, pos, p["bitsw"], ng)]
    pos = (pos + p["bitsw"] * ng + 7) & ~7
    lens = [p["refl"] + p["incl"] * x for x in _py_fixed(data, pos, p["bitsl"], ng)]
    pos = (pos + p["bitsl"] * ng + 7) & ~7
    if ng:
        lens[-1] = p["lastl"]
    if sum(lens) != n:
        raise GribError("the groups don't hold the number of points the message has")
    if sum(w * L for w, L in zip(widths, lens)) + pos > len(data) * 8:
        raise GribError("the numbers are cut off")
    miss = p["miss"]
    m1 = (1 << p["nbits"]) - 1
    vals = array("q")
    ext = vals.extend
    rep = itertools.repeat
    missing = [] if miss else None
    # the numbers as one string of bits, read a group at a time
    b0 = pos >> 3
    bits = bin(int.from_bytes(data[b0:], "big") | (1 << ((len(data) - b0) * 8)))[3:] if b0 < len(data) else ""
    q = pos & 7
    for g in range(ng):
        w, L, r = widths[g], lens[g], refs[g]
        if not w:
            if miss and (r == m1 or (miss == 2 and r == m1 - 1)):
                missing.extend(range(len(vals), len(vals) + L))
                ext(rep(0, L))
            else:
                ext(rep(r, L))
            continue
        span = w * L
        chunk = bits[q:q + span]
        q += span
        got = [int(chunk[k:k + w], 2) for k in range(0, span, w)]
        if miss:
            ones = (1 << w) - 1
            base = len(vals)
            missing.extend(base + k for k, x in enumerate(got) if x == ones or (miss == 2 and x == ones - 1))
        ext(map(r.__add__, got) if r else got)
    order = p["order"]
    if missing:
        gone = set(missing)
        keep = array("q", (x for k, x in enumerate(vals) if k not in gone))
        keep = _undiff_py(keep, order, extra)
        out = array("q", itertools.repeat(-1, n))
        it = iter(keep)
        for k in range(n):
            if k not in gone:
                out[k] = next(it)
        return out
    return _undiff_py(vals, order, extra)


def _undiff_py(vals, order, extra):
    """Spatial differencing undone: running sums, a piece at a time."""
    n = len(vals)
    if order == 2 and n >= 2:
        ival1, ival2, minsd = extra
        out = array("q", (ival1, ival2))
        s, f = ival2 - ival1, ival2
        for i in range(2, n, CHUNK):
            part = vals[i:i + CHUNK]
            if minsd:
                part = map(minsd.__add__, part)
            ss = list(itertools.accumulate(part, initial=s))
            s = ss[-1]
            ff = list(itertools.accumulate(ss[1:], initial=f))
            f = ff[-1]
            out.extend(ff[1:])
        return out
    if order == 1 and n >= 1:
        ival1, minsd = extra
        out = array("q", (ival1,))
        f = ival1
        for i in range(1, n, CHUNK):
            part = vals[i:i + CHUNK]
            if minsd:
                part = map(minsd.__add__, part)
            ff = list(itertools.accumulate(part, initial=f))
            f = ff[-1]
            out.extend(ff[1:])
        return out
    return vals
