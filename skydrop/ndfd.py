"""NWS forecast maps: the National Digital Forecast Database (NDFD) at digital.weather.gov.

The database is the forecast every NWS office keeps on a 2.5 km grid: the numbers its point
forecasts, the 7-day and the hourly forecasts are made from. digital.weather.gov's map service
(WMS) draws any of its elements, at any of its times, as a picture in the colors of NWS's own
map viewer, and the viewer's color tables turn those colors back into the numbers. So skydrop
reads the pictures back, draws them in its own colors and reads any spot of them. No key, no
account.

Each region is a grid of its own (the lower 48, Alaska, Hawaii, Puerto Rico, Guam), picked by
where the map is. This module fetches and decodes; maps.py draws."""

import calendar
import io
import json
import re
import time
import urllib.parse

from . import gfx
from . import sources as S
from .net import ApiError
from .util import num

# What can be mapped: (key, NDFD element, chip label, title, kind). The kind says how its
# values are kept and drawn: temp (°F), pop / sky / rh (%), qpf / snow / ice (inches),
# wind (knots), and the categorical wx (weather), wwa (hazards) and cat (the SPC outlook).
ELEMENTS = [
    ("high", "maxt", "High", "High temperature", "temp"),
    ("low", "mint", "Low", "Low temperature", "temp"),
    ("temp", "t", "Hourly", "Temperature", "temp"),
    ("feels", "apparentt", "Feels", "Feels like", "temp"),
    ("dewpoint", "td", "Dew pt", "Dew point", "temp"),
    ("chance", "pop12", "Chance", "Chance of precipitation", "pop"),
    ("amount", "qpf", "Amount", "Precipitation", "qpf"),
    ("snow", "snowamt", "Snow", "Snowfall", "snow"),
    ("ice", "iceaccum", "Ice", "Ice accumulation", "ice"),
    ("weather", "wx", "Weather", "Weather", "wx"),
    ("clouds", "sky", "Clouds", "Sky cover", "sky"),
    ("wind", "windspd", "Speed", "Wind", "wind"),
    ("gusts", "windgust", "Gusts", "Wind gusts", "wind"),
    ("humidity", "rh", "Humidity", "Humidity", "rh"),
    ("hazards", "wwa", "Hazards", "Watches, warnings and advisories", "wwa"),
    ("severe", "convoutlook", "Severe", "Severe storm outlook", "cat"),
]
ELEMENT = {e[0]: e for e in ELEMENTS}
# the Map card's rows: a caption and its chips (the order m and M step through)
GROUPS = [("Temp", ("high", "low", "temp", "feels")),
          ("Precip", ("chance", "amount", "snow", "ice")),
          ("Sky", ("weather", "clouds")), ("Wind", ("wind", "gusts")),
          ("Moisture", ("dewpoint", "humidity")), ("Alerts", ("hazards", "severe"))]
ORDER = [key for _g, keys in GROUPS for key in keys]
CATEGORICAL = ("wx", "wwa", "cat")
AMOUNTS = ("qpf", "snow", "ice")

# The grids: (key, name, [(south, west, north, east)], the whole grid's center and miles across).
REGIONS = [
    ("conus", "the lower 48", [(20.0, -130.0, 52.0, -60.0)], (38.6, -96.0), 3100),
    ("alaska", "Alaska", [(50.0, -180.0, 72.0, -128.0), (50.0, 170.0, 56.0, 180.0)], (61.0, -152.0), 1800),
    ("hawaii", "Hawaii", [(18.0, -161.5, 23.0, -154.0)], (20.6, -157.3), 420),
    ("puertori", "Puerto Rico", [(17.0, -68.5, 19.0, -64.0)], (18.2, -66.2), 250),
    ("guam", "Guam", [(12.0, 143.5, 16.5, 147.0)], (14.2, 145.2), 260),
]
REGION = {r[0]: r for r in REGIONS}
# these grids' colors (and the map service's SEASON) follow the season; the others' never change
SEASONED = ("conus", "alaska")

META_TTL = 7 * 86400       # the elements and their color tables: they hardly ever change
TIMES_TTL = 20 * 60        # the times each element has (the database is updated through the hour)
MAP_TTL = 30 * 60          # a map picture


def region_at(lat, lon):
    """The grid a place is on (None: none of them)."""
    if lat is None or lon is None:
        return None
    for key, _name, boxes, _c, _span in REGIONS:
        for s, w, n, e in boxes:
            if s <= lat <= n and w <= lon <= e:
                return key
    return None


def season(region, when=None):
    """(name, number) of the season NWS's viewer colors the region's maps for: the name for its
    color tables, the number for the map service's SEASON (None: the grid has no seasons)."""
    if region not in SEASONED:
        return "winter", None
    m = time.gmtime(when if when is not None else time.time()).tm_mon
    if m in (12, 1, 2):
        return "winter", -1
    if m in (6, 7, 8):
        return "summer", 1
    return ("spring" if m in (3, 4, 5) else "fall"), 0


def utc_text(t):
    return time.strftime("%Y-%m-%dT%H:%M", time.gmtime(t))


def parse_utc(text):
    try:
        return float(calendar.timegm(time.strptime(str(text).strip()[:16], "%Y-%m-%dT%H:%M")))
    except (ValueError, TypeError):
        return None


def headers(cfg):
    """NWS asks apps to say who they are: the User-Agent set for NWS in Settings, else
    skydrop's generic one (an NWS API key is for api.weather.gov and stays there)."""
    ua = (cfg.get("nws_user_agent") or "").strip()
    return {"User-Agent": ua} if ua else {}


def _png(raw):
    """A map picture, or the map service's own words for what went wrong."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    text = raw[:4000].decode("utf-8", "replace")
    m = re.search(r"<ServiceException[^>]*>(.*?)</ServiceException>", text, re.S)
    msg = " ".join(re.sub(r"<[^>]+>", " ", m.group(1) if m else text).split())
    # MapServer's own function name and "WMS server error." say nothing to a reader
    msg = re.sub(r"^ms\w+\(\):\s*(WMS server error\.?\s*)?", "", msg).strip() or msg
    msg = msg[:160]
    raise ApiError(0, f"the map service answered: {msg}" if msg else "the map service sent no picture")


def _json(raw):
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise ApiError(0, "the forecast map viewer's answer wasn't JSON")


class Source:
    """The database's pages and pictures, fetched through skydrop's HTTP cache (each by its
    address: what the database lists, and its color tables, kept on disk a week)."""

    def __init__(self, http):
        self.http = http

    def base(self, cfg):
        return S.url(cfg, "ndfd")

    def meta(self, cfg):
        """{element: {title, regions, period, round, names}} from the viewer's element list
        (names: color -> name, for the categorical elements)."""
        j = self.http.fetch(f"{self.base(cfg)}/scripts/get_griddata.php?gridtype=ndfd", headers(cfg),
                            ttl=META_TTL, disk_ttl=META_TTL, parse=_json)
        out = {}
        for e in (j.get("elements") or []) if isinstance(j, dict) else []:
            if not isinstance(e, dict) or not e.get("element"):
                continue
            names = {}
            cmap = e.get("colormap")
            if isinstance(cmap, dict):
                for k, name in cmap.items():
                    rgb = _rgb(k)
                    if rgb is not None and name:
                        names[rgb] = str(name)
            out[str(e["element"])] = {"title": str(e.get("longelname") or ""), "regions": str(e.get("regions") or ""),
                                      "period": str(e.get("vtdesc") or ""), "round": num(e.get("round")) or 0,
                                      "names": names}
        if not out:
            raise ApiError(0, "the forecast map viewer listed no elements")
        return out

    def table(self, cfg, element, region):
        """{(r, g, b): value} that turns a map's colors back into the forecast's numbers (names,
        for a categorical element)."""
        meta = self.meta(cfg)
        info = meta.get(element) or {}
        if info.get("names"):
            return dict(info["names"])
        name, _n = season(region)
        rows = self.http.fetch(f"{self.base(cfg)}/scripts/get_colortable.php?&element={element}&region={region}"
                               f"&season={name}", headers(cfg), ttl=META_TTL, disk_ttl=META_TTL, parse=_json)
        out = {}
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, (list, tuple)) or len(row) < 4:
                continue
            v, rgb = num(row[0]), _rgb(" ".join(str(x) for x in row[1:4]))
            if v is not None and rgb is not None:
                out.setdefault(rgb, v)
        if not out:
            raise ApiError(0, f"no color table for {element}")
        return out

    def times(self, cfg, element, region):
        """[(valid time, issued)] (epoch seconds) the database has for the element now."""
        rows = self.http.fetch(f"{self.base(cfg)}/scripts/get_multivt.php?&grid=ndfd&elmt={element}&region={region}",
                               headers(cfg), ttl=TIMES_TTL, disk_ttl=6 * 3600, parse=_json)
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            vt, it = parse_utc(row[0]), parse_utc(row[1])
            if vt is not None:
                out.append((vt, it))
        return sorted(set(out))

    def map_url(self, cfg, layer, region, vt, box, w, h):
        """The map service's picture of `layer` (an element, or element.windbarbs) over a Web
        Mercator box (west, south, east, north in meters), w x h pixels, at valid time vt."""
        q = [("SERVICE", "WMS"), ("VERSION", "1.3.0"), ("REQUEST", "GetMap"), ("LAYERS", f"ndfd.{region}.{layer}"),
             ("STYLES", ""), ("CRS", "EPSG:3857"), ("BBOX", "%.1f,%.1f,%.1f,%.1f" % tuple(box)),
             ("WIDTH", str(int(w))), ("HEIGHT", str(int(h))), ("FORMAT", "image/png"), ("TRANSPARENT", "TRUE")]
        if vt:
            q.append(("VTIT", utc_text(vt)))
        _name, number = season(region)
        if number is not None:
            q.append(("SEASON", str(number)))
        return f"{self.base(cfg)}/ndfd/wms?" + urllib.parse.urlencode(q)

    def picture(self, cfg, url):
        """A map picture (RGBA)."""
        raw = self.http.fetch(url, headers(cfg), ttl=MAP_TTL, parse=_png, keep=False)
        try:
            img = gfx.Image.open(io.BytesIO(raw))
            img.load()
            return img.convert("RGBA")
        except (OSError, ValueError) as e:
            raise ApiError(0, f"couldn't read the map picture: {e}")


def _rgb(text):
    parts = str(text).split()
    if len(parts) != 3:
        return None
    try:
        rgb = tuple(int(float(p)) for p in parts)
    except ValueError:
        return None
    return rgb if all(0 <= c <= 255 for c in rgb) else None


# ----------------------------------------------------------------------------
# values <-> code bytes, so a map can be smoothed and colored through a lookup table
# ----------------------------------------------------------------------------

def to_code(kind, v):
    """A value as a code byte (0: none). Amounts are finest where they're smallest."""
    if v is None:
        return 0
    if kind == "temp":
        return max(1, min(255, int(round(v)) + 80))           # -79 to 175 °F
    if kind in ("pop", "sky", "rh"):
        return max(0, min(100, int(round(v)))) + 1
    if kind == "qpf":                                          # 0.01 in to 1 in, 0.02 to 3, 0.1 on
        if v <= 1.0:
            return max(0, int(round(v * 100)))
        if v <= 3.0:
            return 100 + int(round((v - 1.0) * 50))
        return min(255, 200 + int(round((v - 3.0) * 10)))
    if kind == "snow":                                         # 0.1 in to 10 in, then 0.5 in
        if v <= 10.0:
            return max(0, int(round(v * 10)))
        return min(255, 100 + int(round((v - 10.0) * 2)))
    if kind == "ice":                                          # 0.01 in
        return max(0, min(255, int(round(v * 100))))
    if kind == "wind":                                         # knots
        return max(0, min(255, int(round(v))))
    return max(0, min(255, int(v)))


def from_code(kind, b):
    """A code byte's value (None for no value)."""
    if kind == "temp":
        return float(b - 80) if b else None
    if kind in ("pop", "sky", "rh"):
        return float(b - 1) if b else None
    if kind == "qpf":
        return b / 100.0 if b <= 100 else 1.0 + (b - 100) / 50.0 if b <= 200 else 3.0 + (b - 200) / 10.0
    if kind == "snow":
        return b / 10.0 if b <= 100 else 10.0 + (b - 100) / 2.0
    if kind == "ice":
        return b / 100.0
    return float(b)


# ----------------------------------------------------------------------------
# a map picture read back
# ----------------------------------------------------------------------------

class Field:
    """One element at one time over a map, read back from the map service's picture: the
    value at any pixel (exact: each color looked up in the viewer's table), and code bytes
    for drawing (see to_code), with a mask of where there's data.

    Amounts (rain, snow, ice) have a faint gray where the forecast is none: a zero, not a gap."""

    def __init__(self, kind, img, table):
        self.kind = kind
        self.size = img.size
        rgb = img.convert("RGB")
        alpha = img.getchannel("A")
        colors = rgb.getcolors(max(1, self.size[0] * self.size[1])) or []
        self.values = {}           # color -> value (or name)
        self.names = {}            # code -> name (categorical)
        if table:
            tmin, tmax = _extremes(table)
        else:
            tmin = tmax = None
        code_of = {}
        for _n, c in colors:
            v = table.get(c) if table else None
            if v is None and table:
                v = _nearest(table, c)
            if v is None:
                continue
            self.values[c] = v
            if isinstance(v, str):
                k = next((k for k, name in self.names.items() if name == v), None)
                if k is None:
                    k = len(self.names) + 1
                    self.names[k] = v
                code_of[c] = k
            else:
                code_of[c] = to_code(kind, v)
        self.tmin, self.tmax = tmin, tmax
        self.codes = codes_image(rgb, colors, code_of)
        self.mask = alpha.point([0] * 41 + [255] * 215)
        self.zero = alpha.point([0] + [255] * 40 + [0] * 215) if kind in AMOUNTS else None
        self.rgb = rgb
        self.range = self._range()

    def _range(self):
        """The values on the map (where there's data), for the key under it."""
        if self.names or not self.values or self.kind in CATEGORICAL:
            return None
        lo = hi = None
        hist = gfx.ImageChops.multiply(self.codes, self.mask).histogram()
        used = [b for b in range(1, 256) if hist[b]]
        if self.kind in AMOUNTS and self.zero is not None and self.zero.getbbox() is not None:
            lo = 0.0
        if used:
            lo = from_code(self.kind, used[0]) if lo is None else lo
            hi = from_code(self.kind, used[-1])
        return (lo, hi) if lo is not None and hi is not None else None

    def crop(self, box):
        """The part of the field in box (left, top, right, bottom pixels): its range and its
        categories are the ones in that part."""
        out = Field.__new__(Field)
        out.kind, out.values, out.tmin, out.tmax = self.kind, self.values, self.tmin, self.tmax
        out.codes, out.mask, out.rgb = self.codes.crop(box), self.mask.crop(box), self.rgb.crop(box)
        out.zero = self.zero.crop(box) if self.zero is not None else None
        out.size = out.codes.size
        if self.names:
            hist = out.codes.histogram(out.mask)
            out.names = {k: name for k, name in self.names.items() if k < 256 and hist[k]}
        else:
            out.names = {}
        out.range = out._range()
        return out

    def at(self, px, py):
        """The value at a pixel: a number, a name, 0.0 for an amount of none, or None."""
        x, y = int(px), int(py)
        if not (0 <= x < self.size[0] and 0 <= y < self.size[1]):
            return None
        if not self.mask.getpixel((x, y)):
            return 0.0 if self.zero is not None and self.zero.getpixel((x, y)) else None
        return self.values.get(self.rgb.getpixel((x, y)))

    def clamped(self, v):
        """-1 or 1 when v is the end of the viewer's color scale (the forecast may be past it)."""
        if not isinstance(v, (int, float)) or self.tmin is None:
            return 0
        if v <= self.tmin and self.kind not in AMOUNTS + ("pop", "sky", "rh", "wind"):
            return -1
        if v >= self.tmax and self.kind not in ("pop", "sky", "rh"):
            return 1
        return 0

    def nbytes(self):
        w, h = self.size
        return w * h * (5 if self.zero is None else 6)


def _extremes(table):
    nums = [v for v in table.values() if isinstance(v, (int, float))]
    return (min(nums), max(nums)) if nums else (None, None)


def _nearest(table, c, limit=300):
    """The value of the table's color nearest c (antialiased edges, a rounding), or None."""
    best, bd = None, limit + 1
    for t, v in table.items():
        d = (t[0] - c[0]) ** 2 + (t[1] - c[1]) ** 2 + (t[2] - c[2]) ** 2
        if d < bd:
            best, bd = v, d
    return best if bd <= limit else None


def codes_image(rgb, colors, code_of):
    """The picture as code bytes ('L'): each color's code. Pillow's adaptive palette keeps
    every color exactly when there are 256 or fewer, so a picture with more is done in parts
    of fewer, split by its red (then green) values."""
    w, h = rgb.size
    if len(colors) <= 256:
        return _codes_part(rgb, code_of)
    out = gfx.Image.new("L", (w, h), 0)
    _split(rgb, [c for _n, c in colors], code_of, out, 0)
    return out


def _codes_part(img, code_of):
    q = img.quantize(colors=256, method=0)
    pal = q.getpalette() or []
    lut = [0] * 256
    for i in range(min(256, len(pal) // 3)):
        lut[i] = code_of.get(tuple(pal[i * 3:i * 3 + 3]), 0)
    return gfx.Image.frombytes("L", q.size, q.tobytes()).point(lut)


def _split(rgb, cols, code_of, out, band, within=None):
    """Code the pixels whose colors are in `cols` (rgb's band-th channel picks the parts;
    within: only the pixels of this mask)."""
    by = {}
    for c in cols:
        by.setdefault(c[band], []).append(c)
    groups, cur, n = [], [], 0
    for v in sorted(by):
        k = len(by[v])
        if cur and n + k > 255:
            groups.append(cur)
            cur, n = [], 0
        cur.append(v)
        n += k
    if cur:
        groups.append(cur)
    chan = rgb.getchannel(band)
    for vals in groups:
        want = set(vals)
        mask = chan.point([255 if i in want else 0 for i in range(256)])
        if within is not None:
            mask = gfx.ImageChops.multiply(mask, within)
        part = [c for v in vals for c in by[v]]
        if len(part) > 255 and band < 2:
            _split(rgb, part, code_of, out, band + 1, mask)
            continue
        # outside this part: one color that's in it (so the part has at most 256 colors)
        filler = gfx.Image.new("RGB", rgb.size, part[0])
        codes = _codes_part(gfx.Image.composite(rgb, filler, mask), code_of)
        out.paste(codes, (0, 0), mask)
