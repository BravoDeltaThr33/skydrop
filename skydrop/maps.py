"""The Maps screen's pictures: NWS forecast maps (see ndfd.py) drawn in skydrop's colors over
the Radar screen's map lines, with the towns and their numbers, isotherms, wind barbs and
hazards. Each picture is built in the background (MapsManager) and shown once it's ready,
the way the radar's are.

Every look reads its numbers from the same place: the map service's picture read back at
two pixels a grid cell, so a town shows the same value in kitty pictures, in block art and in
plain text, and the same as the Under the mouse readout."""

import copy
import functools
import math
import threading
import time
import types
from collections import OrderedDict

from . import charts, gfx, ndfd
from . import radar as RM
from . import sources as S
from .config import on
from .errlog import LOG
from .net import ApiError
from .theme import blend, full_palette, humidity_rgb
from .util import dig, num, parse_valid_time
from .wxmath import conv_si, unit_name

SPANS = [60, 120, 240, 450, 900, 1800, 3100]   # miles across: + and - step through them
LOCAL, REGION = 120, 450                        # the Area card's Local and Region
WORKERS = 3                                     # downloads and drawings at once
RESULTS = 16                                    # finished pictures kept
FIELD_BYTES = 96 * 1024 * 1024                  # pictures read back, kept
LINES_WAIT_S = 0.8                              # a new map waits this long for its lines (from its start),
LINES_QUICK_S = 0.3                             # or this long when the lines at another zoom can stand in;
PLACES_WAIT_S = 2.5                             # the towns this long; it's drawn again when the rest come
PRINT_WAIT_S = 8.0                              # a map printed once (--maps) waits this long for all of it
FAR_SPAN = 900                                  # the lines of the zooms this wide and wider are fetched to
WARM_WORKERS = 4                                # the disk ahead of time, this many at once
GRID_KM = {"puertori": 1.25, "alaska": 3.0}     # the database's grid spacing (2.5 km elsewhere)
POINT_HALF_M = 15000.0                          # a point is read from a small map this far around it
FIELD_MARGIN = 1.04                             # the forecast is read a little wider than the map
FIELD_PAD = 0.3                                 # and fetched wider still, this much of the map each side,
FIELD_MAX = 2048                                # (pixels a side at most), so the next pan finds it here
FIELD_STEPS = 8                                 # forecast picture scales per doubling
BOX_GRID = 64                                   # their edges on a grid of this many pixels, fixed to the world
LINE_NAMES = {("Hydro", "1"): "water", ("tigerWMS_Current", "82"): "counties",
              ("Transportation", "0,1,2"): "roads", ("tigerWMS_Current", "80"): "states"}
# Home's temperatures and humidity come from NWS's gridpoint forecast (api.weather.gov), the one
# the Now, Hourly and 10-Day screens show: the national database the maps draw (what NWS's own
# point service gives for a town, too) can be a degree or two off it. Feels like stays the map's:
# the gridpoint one can leave the wind chill out.
GRID_PROPS = {"high": "maxTemperature", "low": "minTemperature", "temp": "temperature",
              "dewpoint": "dewpoint", "humidity": "relativeHumidity"}


def kind_of(element):
    return ndfd.ELEMENT[element][4]


# ----------------------------------------------------------------------------
# what a map shows
# ----------------------------------------------------------------------------

class MapSpec:
    """Everything a map's picture depends on. look: pixels (kitty, sixel, iTerm2), sextants or
    halves (block art) or ascii; w x h: the picture's size in its own pixels (yscale: how tall
    one is next to its width); fine: the size the map would be in pixels (cells times the cell
    size), which sets how finely the forecast is fetched for every look."""

    LAYERS = ("values", "isotherms", "counties", "roads", "barbs", "hazards")

    def __init__(self, element, region, vt, lat, lon, span, w, h, yscale=1.0, look="pixels", fine=None,
                 layers=(), theme=None, home=None, home_name="", imperial=True, title=(), cols=0, rows=0):
        self.element, self.region, self.vt = element, region, vt
        self.lat, self.lon, self.span = float(lat), float(lon), float(span)
        self.w, self.h, self.yscale, self.look = max(8, int(w)), max(6, int(h)), float(yscale), look
        self.fine = tuple(fine or (self.w, self.h))
        self.layers = tuple(sorted(x for x in layers if x in self.LAYERS))
        self.theme = theme
        self.pal = theme.pal if theme is not None else full_palette("weatherstar")
        self.home = tuple(home) if home else None
        self.home_name = home_name or ""
        self.imperial = bool(imperial)
        self.title = tuple(title)
        self.cols, self.rows = int(cols), int(rows)
        self.mapcolors = tuple(tuple(self.pal.get(r, (0, 0, 0))) for r in RM.MAP_ROLES)

    def has(self, layer):
        return layer in self.layers

    def key(self):
        th = (self.theme.name, self.theme.background, self.theme.light) if self.theme is not None else None
        return (self.element, self.region, self.vt, round(self.lat, 4), round(self.lon, 4), self.span, self.w,
                self.h, round(self.yscale, 3), self.look, self.fine, self.layers, th, self.mapcolors,
                (round(self.home[0], 4), round(self.home[1], 4)) if self.home else None, self.home_name,
                self.imperial, self.title, self.cols, self.rows)

    def look_key(self):
        """The same picture at another time or place: it can stand in while this one is drawn."""
        return (self.element, self.region, self.w, self.h, round(self.yscale, 3), self.look, self.layers,
                self.mapcolors, self.cols, self.rows)

    def view(self, w=None, h=None, yscale=None, mode=None):
        """The radar map's View for this map (its own size, or another)."""
        mode = mode or ("pixels" if self.look == "pixels" else "sextants" if self.look == "sextants" else
                        "blocks" if self.look == "halves" else "ascii")
        return RM.View(self.lat, self.lon, self.span, w or self.w, h or self.h, self.yscale if yscale is None else yscale,
                       mode, mapcolors=self.mapcolors, labels=True, stations=False, warnings=False, mini=True)

    def field_scale(self, view=None):
        """Meters (Web Mercator) a pixel of the forecast's picture: two pixels a grid cell, at
        most as fine as the map itself, rounded down to one of FIELD_STEPS scales a doubling, so
        a map moved a little north or south, or zoomed in, reads the same picture."""
        view = view or self.view()
        cells = self.span * FIELD_MARGIN * 1.609344 / GRID_KM.get(self.region, 2.5)
        w = max(64.0, min(float(self.fine[0]), cells * 2))
        mpp = (view.x1 - view.x0) * FIELD_MARGIN / w
        return 2.0 ** (math.floor(math.log2(mpp) * FIELD_STEPS) / FIELD_STEPS)

    def field_need(self, view=None):
        """Where the forecast is read (Web Mercator meters: west, south, east, north): the map and
        a little more all round, so the map's edges have the forecast too."""
        view = view or self.view()
        mx = (view.x1 - view.x0) * (FIELD_MARGIN - 1) / 2
        my = (view.y1 - view.y0) * (FIELD_MARGIN - 1) / 2
        return (view.x0 - mx, view.y0 - my, view.x1 + mx, view.y1 + my)

    def zoomed(self, span):
        """This map at another width, about the same center."""
        out = copy.copy(self)
        out.span = float(span)
        return out


def spans_for(region):
    """The widths + and - step through on a grid: up to the whole grid."""
    full = ndfd.REGION[region][4] if region in ndfd.REGION else SPANS[-1]
    return [s for s in SPANS if s < full * 0.9] + [full]


def field_box(need, mpp, pad=FIELD_PAD):
    """The forecast picture to fetch for a map that needs `need`: wider by `pad` of the map's
    size each side (less where that would make too big a picture), its edges on a grid fixed to
    the world (BOX_GRID pixels), so maps near each other ask for the same picture. (box, w, h)"""
    g = BOX_GRID * mpp
    ex, ey = need[2] - need[0], need[3] - need[1]
    half = RM.WORLD / 2
    for p in (pad, pad / 2, 0.0):
        x0 = max(-half, math.floor((need[0] - ex * p) / g) * g)
        y0 = max(-half, math.floor((need[1] - ey * p) / g) * g)
        x1 = min(half, math.ceil((need[2] + ex * p) / g) * g)
        y1 = min(half, math.ceil((need[3] + ey * p) / g) * g)
        w, h = max(1, int(round((x1 - x0) / mpp))), max(1, int(round((y1 - y0) / mpp)))
        if max(w, h) <= FIELD_MAX:
            break
    return (x0, y0, x1, y1), w, h


def box_view(x0, y0, x1, y1, w, h):
    """A View over exactly this box (Web Mercator meters), w x h pixels: a forecast picture's."""
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    lat, lon = RM.inv_merc(cx, cy)
    v = RM.View(lat, lon, 100.0, w, h, 1.0, "pixels", labels=True, stations=False, warnings=False, mini=True)
    v.cx, v.cy = cx, cy
    v.mpp, v.mpp_y = (x1 - x0) / float(w), (y1 - y0) / float(h)
    v.span_mi = (x1 - x0) * math.cos(math.radians(lat)) / 1609.344
    v.mi_per_px = v.span_mi / float(w)
    v._extents()
    return v


def cut(field, box, need):
    """The part of a forecast picture over `box` that covers `need` (and a few pixels more, for
    the smoothing), with its View: (Field, View)."""
    w, h = field.size
    mx, my = (box[2] - box[0]) / float(w), (box[3] - box[1]) / float(h)
    x0 = max(0, int(math.floor((need[0] - box[0]) / mx)) - 2)
    x1 = min(w, int(math.ceil((need[2] - box[0]) / mx)) + 2)
    y0 = max(0, int(math.floor((box[3] - need[3]) / my)) - 2)
    y1 = min(h, int(math.ceil((box[3] - need[1]) / my)) + 2)
    if x1 <= x0 or y1 <= y0:
        x0, y0, x1, y1 = 0, 0, w, h
    part = field if (x0, y0, x1, y1) == (0, 0, w, h) else field.crop((x0, y0, x1, y1))
    return part, box_view(box[0] + x0 * mx, box[3] - y1 * my, box[0] + x1 * mx, box[3] - y0 * my, x1 - x0, y1 - y0)


def covers(box, need):
    return box[0] <= need[0] and box[1] <= need[1] and box[2] >= need[2] and box[3] >= need[3]


class MapResult:
    def __init__(self, spec):
        self.spec = spec
        self.view = None        # the picture's View
        self.fview = None       # the forecast picture's View (where the numbers are read)
        self.field = None
        self.img = None         # RGB, the picture's size
        self.labels = []        # [(px, py, value text, name)] in the picture's pixels
        self.home = None        # (px, py, text)
        self.home_value = None
        self.issued = None
        self.notes = []
        self.built_at = time.time()
        self.places = []        # [(name, lat, lon)] named on the map or near it (Under the mouse)
        self.hazards = []       # the hazards outlined on it (the Hazards layer)
        self.hz = None          # (Field, its View): the hazards' own map, read under the mouse
        self.table = {}         # the color table the forecast was read back with
        self.lines_waiting = False
        self.sig = 0

    def value_at(self, lat, lon):
        if self.field is None or self.fview is None:
            return None
        return self.field.at(*self.fview.to_px(lat, lon))


# ----------------------------------------------------------------------------
# colors: the theme's own scales
# ----------------------------------------------------------------------------

def ink_pal(pal):
    """The colors for writing on a map: the theme's, or a dark theme's for the light one (the
    maps are dark in every theme, as the title bar is)."""
    return full_palette("weatherstar") if pal.get("light") else pal


def temp_rgb(pal, f):
    """A temperature (°F) in the theme's cold-to-hot colors."""
    return charts._temp_rgb((f - 32) * 5 / 9.0, charts.Ink(types.SimpleNamespace(pal=pal)))


def stops_for(kind, pal):
    """A kind's color scale: [(value, rgb, alpha)] (values in the database's units)."""
    bot = pal.get("map_bot", (16, 32, 104))
    if kind == "temp":
        return [(f, temp_rgb(pal, f), 255) for f in range(-40, 131, 5)]
    if kind == "pop":
        rain = pal["rain"]
        return [(0, bot, 0), (9, bot, 0), (10, blend(bot, rain, 0.30), 200), (30, blend(bot, rain, 0.5), 225),
                (50, blend(bot, rain, 0.7), 240), (70, blend(bot, rain, 0.85), 250), (100, rain, 255)]
    if kind == "qpf":
        return [(0.0, bot, 0), (0.005, bot, 0), (0.01, pal["p_rain1"], 170), (0.25, pal["p_rain2"], 235),
                (1.0, pal["p_rain3"], 250), (2.0, pal["p_storm"], 255), (4.0, pal["bad"], 255)]
    if kind == "snow":
        return [(0.0, bot, 0), (0.05, bot, 0), (0.1, pal["p_snow1"], 170), (2.0, pal["p_snow2"], 235),
                (6.0, pal["p_snow3"], 255), (12.0, pal["p_mix"], 255)]
    if kind == "ice":
        return [(0.0, bot, 0), (0.005, bot, 0), (0.01, pal["p_sleet"], 190), (0.25, pal["p_ice"], 255),
                (1.0, pal["p_ice"], 255)]
    if kind == "sky":
        cloud = blend(pal["snow"], (255, 255, 255), 0.2)
        return [(0, blend(bot, cloud, 0.04), 255), (25, blend(bot, cloud, 0.28), 255),
                (50, blend(bot, cloud, 0.5), 255), (75, blend(bot, cloud, 0.72), 255), (100, blend(bot, cloud, 0.9), 255)]
    if kind == "wind":       # knots
        return [(0, blend(bot, pal["label"], 0.15), 255), (9, blend(bot, pal["label"], 0.6), 255), (17, pal["good"], 255),
                (26, pal["warn"], 255), (39, pal["accent"], 255), (52, pal["bad"], 255)]
    if kind == "rh":
        return [(h, humidity_rgb(h), 255) for h in range(0, 101, 5)]
    return []


def interp(stops, x):
    """A value's (rgb, alpha) along a scale."""
    if x <= stops[0][0]:
        return stops[0][1], stops[0][2]
    for (x0, c0, a0), (x1, c1, a1) in zip(stops, stops[1:]):
        if x <= x1:
            t = (x - x0) / (x1 - x0) if x1 > x0 else 1.0
            return blend(c0, c1, t), int(a0 + (a1 - a0) * t)
    return stops[-1][1], stops[-1][2]


# NWS's weather categories as skydrop names them, and their colors: precipitation in the
# radar's (rain in greens, storms gold, snow white, ice magenta, a wintry mix violet)
WX_NAMES = {"Severe": "Severe storms", "Wintry Mix likely": "Wintry mix likely",
            "Wintry Mix chance": "Wintry mix chance", "Blowing": "Blowing dust or snow"}


def wx_name(name):
    return WX_NAMES.get(name, name)


def cat_name(kind, name):
    """A category as the map's key and readout say it."""
    if kind == "wx":
        return wx_name(name)
    if kind == "cat":
        return str(name).replace(" Severe", "")
    return str(name)


def wx_color(name, pal):
    n = (name or "").lower()
    chance = "chance" in n
    bot = pal.get("map_bot", (16, 32, 104))
    if "rain" in n:
        c = pal["p_rain1"] if chance else pal["p_rain2"]
    elif "snow" in n:
        c = pal["p_snow1"] if chance else pal["p_snow3"]
    elif "ice" in n:
        c = pal["p_sleet"] if chance else pal["p_ice"]
    elif "mix" in n:
        c = blend(pal["p_mix"], bot, 0.35) if chance else pal["p_mix"]
    elif "severe" in n:
        c = pal["p_storm"]
    elif "fog" in n:
        c = blend(pal["snow"], bot, 0.25)
    elif "haze" in n:
        c = blend(pal["title"], bot, 0.3)
    elif "smoke" in n:
        c = blend(pal["dim"], pal["snow"], 0.35)
    elif "blowing" in n:
        c = blend(pal["accent"], bot, 0.25)
    else:
        c = blend(pal["dim"], bot, 0.2)
    return c, (170 if chance else 235)


def category_color(kind, name, table, pal):
    """(rgb, alpha) of a category: weather in skydrop's colors, hazards and the outlook in NWS's."""
    if kind == "wx":
        return wx_color(name, pal)
    rgb = next((c for c, n in table.items() if n == name), (200, 200, 200))
    return rgb, 225


def lut(kind, pal, names=None, table=None):
    """256 RGBA colors: a code byte's color (see ndfd.to_code)."""
    out = [(0, 0, 0, 0)] * 256
    if kind in ndfd.CATEGORICAL:
        for k, name in (names or {}).items():
            c, a = category_color(kind, name, table or {}, pal)
            out[k] = tuple(c) + (a,)
        return out
    st = stops_for(kind, pal)
    for b in range(1 if kind == "temp" else 0, 256):
        v = ndfd.from_code(kind, b)
        if v is None:
            continue
        c, a = interp(st, v)
        out[b] = tuple(c) + (a,)
    return out


def colorize(codes, mask, table):
    """Code bytes ('L') through a 256-color table, as RGBA (clear outside the mask)."""
    chans = [codes.point([c[i] for c in table]) for i in range(4)]
    chans[3] = gfx.ImageChops.multiply(chans[3], mask)
    return gfx.Image.merge("RGBA", chans)


# ----------------------------------------------------------------------------
# values in words
# ----------------------------------------------------------------------------

def value_text(kind, v, imperial=True, clamp=0):
    """A value as the map writes it: 68°, 40%, .25, 3.5, 15 (no unit: the key says it)."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if kind == "temp":
        t = v if imperial else (v - 32) * 5 / 9.0
        txt = f"{int(round(t))}°"
        return ("≤" if clamp < 0 else "≥" if clamp > 0 else "") + txt
    if kind in ("pop", "sky", "rh"):
        return f"{v:.0f}%"
    if kind == "qpf":
        if v < 0.005:
            return "0"
        if not imperial:
            mm = v * 25.4
            return f"{mm:.1f}" if mm < 10 else f"{mm:.0f}"
        return f"{v:.2f}".lstrip("0") if v < 1 else f"{v:.2f}" if v < 10 else f"{v:.1f}"
    if kind == "snow":
        if v < 0.05:
            return "0"
        if not imperial:
            return f"{v * 2.54:.0f}" if v * 2.54 >= 1 else "<1"
        return f"{v:.1f}" if v < 10 else f"{v:.0f}"
    if kind == "ice":
        if v < 0.005:
            return "0"
        return f"{v:.2f}".lstrip("0") if imperial else f"{v * 25.4:.1f}"
    if kind == "wind":
        return f"{v * (1.15078 if imperial else 1.852):.0f}"
    return str(v)


def unit_text(kind, imperial=True):
    return {"temp": "°F" if imperial else "°C", "pop": "%", "sky": "%", "rh": "%",
            "qpf": "in" if imperial else "mm", "snow": "in" if imperial else "cm", "ice": "in" if imperial else "mm",
            "wind": "mph" if imperial else "km/h"}.get(kind, "")


def legend(kind, pal, names=None, table=None, rng=None, imperial=True):
    """The key under the map: [(label, rgb)] (temperatures every 10° across the map's own)."""
    if kind == "temp":
        if imperial:
            a, b = (10, 100) if rng is None else (int(math.floor(rng[0] / 10.0)) * 10, int(math.ceil(rng[1] / 10.0)) * 10)
            if b - a < 30:
                a, b = a - 10, b + 10
            step = 10 if b - a <= 120 else 20
            return [(f"{f}°", temp_rgb(pal, f)) for f in range(a, b + 1, step)]
        lo, hi = ((-10, 35) if rng is None else ((rng[0] - 32) * 5 / 9.0, (rng[1] - 32) * 5 / 9.0))
        a, b = int(math.floor(lo / 5.0)) * 5, int(math.ceil(hi / 5.0)) * 5
        if b - a < 15:
            a, b = a - 5, b + 5
        step = 5 if b - a <= 60 else 10
        return [(f"{c}°", temp_rgb(pal, c * 9 / 5.0 + 32)) for c in range(a, b + 1, step)]
    st = stops_for(kind, pal)
    if kind == "pop":
        return [(f"{p}%", interp(st, p)[0]) for p in (10, 30, 50, 70, 90)]
    if kind == "qpf":
        pts = ((".01", 0.01), (".10", 0.1), (".25", 0.25), (".50", 0.5), ("1", 1.0), ("2", 2.0), ("4", 4.0)) if imperial \
            else (("0.3", 0.01), ("2.5", 0.1), ("6", 0.25), ("13", 0.5), ("25", 1.0), ("50", 2.0), ("100", 4.0))
        return [(t, interp(st, v)[0]) for t, v in pts]
    if kind == "snow":
        pts = (("0.1", 0.1), ("1", 1), ("3", 3), ("6", 6), ("12", 12)) if imperial else \
            (("<1", 0.1), ("2.5", 1), ("8", 3), ("15", 6), ("30", 12))
        return [(t, interp(st, v)[0]) for t, v in pts]
    if kind == "ice":
        pts = ((".01", 0.01), (".10", 0.1), (".25", 0.25), (".50", 0.5)) if imperial else \
            (("0.3", 0.01), ("2.5", 0.1), ("6", 0.25), ("13", 0.5))
        return [(t, interp(st, v)[0]) for t, v in pts]
    if kind == "sky":
        return [(t, interp(st, v)[0]) for t, v in (("clear", 0), ("25%", 25), ("50%", 50), ("75%", 75),
                                                     ("cloudy", 100))]
    if kind == "wind":
        kts = (5, 10, 20, 30, 45)
        return [(f"{k * (1.15078 if imperial else 1.852):.0f}", interp(st, k)[0]) for k in kts]
    if kind == "rh":
        return [(f"{h}%", humidity_rgb(h)) for h in (10, 30, 50, 70, 90)]
    if kind in ndfd.CATEGORICAL:
        return [(cat_name(kind, n), category_color(kind, n, table or {}, pal)[0]) for n in (names or {}).values()]
    return []


# ----------------------------------------------------------------------------
# drawing
# ----------------------------------------------------------------------------

def tint(ink, rgb, strength=1.0):
    if strength != 1.0:
        ink = ink.point([int(v * strength) for v in range(256)])
    out = gfx.Image.new("RGBA", ink.size, tuple(rgb[:3]) + (0,))
    out.putalpha(ink)
    return out


def compose(view, field_img, inks, pal, counties=True, roads=False):
    """The map: its background and water, the forecast, then the lines: dark over the
    forecast's colors, the theme's own where the map shows through."""
    top, bot, c_water, c_county, c_road, c_state, _glow, _tint = view.mapcolors
    w, h = view.w, view.h
    grad = gfx.Image.new("RGBA", (1, h))
    grad.putdata([blend(top, bot, y / max(1, h - 1)) + (255,) for y in range(h)])
    img = grad.resize((w, h), gfx.NEAREST)
    if "water" in inks:
        img.alpha_composite(tint(inks["water"], c_water, 0.9))
    if counties and "counties" in inks:
        img.alpha_composite(tint(inks["counties"], c_county, 0.55))
    if roads and "roads" in inks:
        img.alpha_composite(tint(inks["roads"], c_road, 0.7))
    if "states" in inks:
        img.alpha_composite(tint(inks["states"], c_state, 1.0))
    if field_img is not None:
        img.alpha_composite(field_img)
        cover = field_img.getchannel("A")
        dark = blend(ink_pal(pal)["ink"], (0, 0, 0), 0.4)
        if counties and "counties" in inks:
            img.alpha_composite(tint(gfx.ImageChops.multiply(inks["counties"], cover), dark, 0.28))
        if roads and "roads" in inks:
            img.alpha_composite(tint(gfx.ImageChops.multiply(inks["roads"], cover), blend(c_road, (0, 0, 0), 0.3), 0.6))
        if "water" in inks:
            img.alpha_composite(tint(gfx.ImageChops.multiply(inks["water"], cover), blend(c_water, top, 0.3), 0.45))
        if "states" in inks:
            img.alpha_composite(tint(gfx.ImageChops.multiply(inks["states"], cover), dark, 0.85))
    return img


def iso_ink(pal):
    return blend(ink_pal(pal)["ink"], (0, 0, 0), 0.35)


_ERODE = [0] * 255 + [255]          # a box's mean is 255 only where all of it is (Min filter)
_DILATE = [0] + [255] * 255         # and above 0 where any of it is (Max filter)
_BAND = [max(0, 255 - abs(q - 128) * 2) for q in range(256)]     # an edge, softened, as a line
_HALF = [0] * 128 + [255] * 128


def open_close(m, k):
    """A 0/255 mask with its islands and holes smaller than k x k cleared away: Min then Max
    filters (k x k), then Max then Min. On a 0/255 mask a box blur's mean says the same as the
    Min and Max filters, pixel for pixel, at a small part of their cost."""
    r = k // 2

    def erode(im):
        return im.filter(gfx.ImageFilter.BoxBlur(r)).point(_ERODE)

    def dilate(im):
        return im.filter(gfx.ImageFilter.BoxBlur(r)).point(_DILATE)
    return erode(dilate(dilate(erode(m))))


@functools.lru_cache(maxsize=40)
def _held_lut(n, s):
    """For the 16-bit c * 256 + d: c the smoothed count (s for each region), d how much of the
    spot has a forecast (255: all of it). The regions holding the spot, rounded; 0 where less
    than a quarter of it has (too little for the count to be read: no line is drawn there)."""
    out = [0] * 65536
    for d in range(64, 256):
        den = 2 * d * s
        for c in range(256):
            out[(c << 8) + d] = min(n, (2 * c * 255 + d * s) // den)
    return out


def _held(smooth, cover, n, s):
    """How many of the n regions hold each spot ('L'): the smoothed count over the part of the
    spot that has a forecast (both smoothed alike), so the count doesn't fall off at the coast."""
    w, h = smooth.size
    try:
        both = bytearray(2 * w * h)
        both[0::2] = cover.tobytes()
        both[1::2] = smooth.tobytes()
        return gfx.Image.frombytes("I", (w, h), bytes(both), "raw", "I;16").point(_held_lut(n, s), "L")
    except (ValueError, TypeError, OSError):    # a Pillow without 16-bit tables: the count as it is
        return smooth.point([min(n, (2 * q + s) // (2 * s)) for q in range(256)])


def isotherms(codes, mask, step, pal, imperial=True, label=True, avoid=()):
    """Lines of equal temperature every `step` degrees (°F, or °C in metric): each the edge of the
    region at or above it, smoothed hard (the broad curves a forecaster draws, not the grid's
    steps), darker and wider than county lines, and numbered where they meet the map's edge,
    clear of the boxes in `avoid` (the towns' labels).

    The regions are cleaned up one by one on a quarter-size copy, where it costs little, then
    smoothed and drawn all at once: each holds the warmer ones (clearing islands and holes
    keeps that), so the count of regions over a spot says which lines it lies between, and the
    lines are where that count changes. A wide map with thirty lines on it takes no longer
    than a map with three. By the coast and the grid's edges the count is taken over the part
    of the spot that has a forecast, so the lines run on to the edge and none follows it."""
    w, h = codes.size
    ink = iso_ink(pal)
    out = gfx.Image.new("RGBA", (w, h), ink + (0,))
    filled = gfx.Image.composite(codes, codes.filter(gfx.ImageFilter.MaxFilter(3)), mask)
    lo, hi = filled.getextrema()
    # a quarter-size copy, where islands and holes a few miles across are cleared away; its
    # spots that are all forecast (the others are left out, as the sea is), cleared alike
    qs = (max(8, w // 4), max(8, h // 4))
    quarter = filled.resize(qs, gfx.BOX)
    qmask = mask.resize(qs, gfx.BOX).point(_ERODE)
    k = 9 if w >= 900 else 5
    r = max(4.0, w / 260.0)
    levels = range(-40, 131, step) if imperial else [c * 9 / 5.0 + 32 for c in range(-40, 56, step)]
    kept = []
    for t in levels:
        b = ndfd.to_code("temp", t)
        if not lo < b <= hi:
            continue
        m = open_close(gfx.ImageChops.multiply(quarter.point([255 if v >= b else 0 for v in range(256)]), qmask), k)
        if m.getextrema() in ((0, 0), (255, 255)):
            continue
        kept.append((t, m))
    if not kept:
        return out
    # each region adds `s` where it is: smoothed full size, over the part of a spot that has a
    # forecast, the sum rounds to how many regions hold the spot
    s = 255 // len(kept)
    count = gfx.Image.new("L", qs, 0)
    for _t, m in kept:
        count = gfx.ImageChops.add(count, m.point([0] * 255 + [s]))
    blur = gfx.ImageFilter.GaussianBlur(r)
    smooth = count.resize((w, h), gfx.BILINEAR).filter(blur)
    cover = open_close(qmask, k).resize((w, h), gfx.BILINEAR).filter(blur)
    held = _held(smooth, cover, len(kept), s)
    # drawn where the forecast covers most of the spot (not over islets and spits of land)
    drawn = gfx.ImageChops.multiply(mask, cover.point(_HALF))
    # every line toggles the count's oddness; one of two lines that meet toggles its halves'
    edges = None
    for lut in ([255 if n % 2 else 0 for n in range(256)], [255 if (n // 2) % 2 else 0 for n in range(256)]):
        band = held.point(lut).filter(gfx.ImageFilter.GaussianBlur(1.3)).point(_BAND)
        edges = band if edges is None else gfx.ImageChops.lighter(edges, band)
    out.putalpha(gfx.ImageChops.multiply(edges, drawn).point([int(q * 0.8) for q in range(256)]))
    if not label:
        return out
    d = gfx.ImageDraw.Draw(out)
    f = gfx.font(12 if w < 1400 else 14, bold=True)
    white = ink_pal(pal)["value"]
    taken = list(avoid)
    for i, (t, _m) in enumerate(kept):
        text = f"{int(round(t if imperial else (t - 32) * 5 / 9.0))}°"
        bb = d.textbbox((0, 0), text, font=f)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]

        def at(x, y):
            x0 = int(min(max(2, x - tw / 2 - 4), w - tw - 10))
            y0 = int(min(max(2, y - th / 2 - 3), h - th - 8))
            return (x0, y0, x0 + tw + 8, y0 + th + 6)
        spot = _edge_crossing(held, drawn, taken, at, level=i)
        if spot is None:
            continue
        x0, y0, x1, y1 = at(*spot)
        d.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=ink + (235,))
        d.text((x0 + 4 - bb[0], y0 + 3 - bb[1]), text, font=f, fill=tuple(white) + (255,))
        taken.append((x0 - 24, y0 - 8, x1 + 24, y1 + 8))      # the next number keeps a little way off
    return out


def _edge_crossing(crisp, mask, taken, box, level=None):
    """Where a smoothed region's edge meets the bottom, right or left edge of the map (in that
    order of preference), its label (box(x, y)) clear of the boxes in `taken`. level: crisp
    counts regions (isotherms), and the region is where the count is above it."""
    w, h = crisp.size

    def clear(p):
        b = box(*p)
        return all(b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3] for o in taken)

    def inside(line):
        return line if level is None else bytes(255 if v > level else 0 for v in line)
    for side in ("bottom", "right", "left"):
        if side == "bottom":
            y = h - 10
            row = inside(crisp.crop((0, y, w, y + 1)).tobytes())
            mrow = mask.crop((0, y, w, y + 1)).tobytes()
            pts = [(x, y) for x in range(40, w - 40) if row[x] != row[x - 1] and mrow[x]]
        else:
            x = w - 18 if side == "right" else 18
            col = inside(crisp.crop((x, 0, x + 1, h)).tobytes())
            mcol = mask.crop((x, 0, x + 1, h)).tobytes()
            pts = [(x, y) for y in range(140, h - 30) if col[y] != col[y - 1] and mcol[y]]
        pts = [p for p in pts if clear(p)]
        if pts:
            return pts[len(pts) // 2]
    return None


def outlines(codes, mask, rgb, width=2):
    """The edges of each area of a categorical map (the hazards), in its own colors."""
    hi = codes.filter(gfx.ImageFilter.MaxFilter(3))
    lo = codes.filter(gfx.ImageFilter.MinFilter(3))
    edge = gfx.ImageChops.difference(hi, lo).point([0] + [255] * 255)
    edge = gfx.ImageChops.lighter(edge, gfx.ImageChops.subtract(mask.filter(gfx.ImageFilter.MaxFilter(3)), mask))
    if width > 1:
        edge = edge.filter(gfx.ImageFilter.MaxFilter(3 if width < 4 else 5))
    color = gfx.Image.composite(rgb, rgb.filter(gfx.ImageFilter.MaxFilter(3)), mask)
    out = color.convert("RGBA")
    out.putalpha(edge)
    return out


def overlay_box(img, lines, pal, big=True):
    """A rounded box in the map's top left corner, like the Radar screen's time box."""
    ink = ink_pal(pal)
    d = gfx.ImageDraw.Draw(img, "RGBA")
    fonts = [gfx.font(19 if big else 14, bold=True), gfx.font(17 if big else 13, bold=True)]
    colors = [ink["value"], ink["title"]]
    pad = 10 if big else 7
    sizes = []
    for k, text in enumerate(lines):
        bb = d.textbbox((0, 0), text, font=fonts[min(k, 1)])
        sizes.append((bb[2] - bb[0], bb[3] - bb[1] + (8 if big else 5)))
    if not sizes:
        return None
    x = y = 10
    w = max(s[0] for s in sizes) + 2 * pad
    h = sum(s[1] for s in sizes) + 2 * pad - 4
    back = pal.get("map_top", (7, 14, 58))
    d.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=tuple(back) + (230,),
                        outline=tuple(blend(ink["value"], back, 0.35)) + (255,), width=2)
    yy = y + pad
    for k, text in enumerate(lines):
        gfx.draw_text(d, (x + pad, yy), text, fonts[min(k, 1)], tuple(colors[min(k, 1)]) + (255,))
        yy += sizes[k][1]
    return (x, y, x + w, y + h)


def label_boxes(big, right=False):
    """(box, home box) for labels as draw_labels draws them, measured in its fonts."""
    fs = 17 if big else 13
    fn = gfx.font(fs, bold=True)
    fv = gfx.font(int(fs * 1.35), bold=True)
    vh = fs * 1.35

    def box(px, py, name):
        if right:
            return (px - 6, py - fs * 0.75, px + 9 + fn.getlength(name), py + fs * 0.75)
        half = max(fn.getlength(name), fv.getlength("100°")) / 2 + 5
        return (px - half, py - vh - 4, px + half, py + fs + 5)

    def home_box(hx, hy, label):
        f = fv if big else fn
        return (hx - 10, hy - vh * 0.75, hx + 16 + f.getlength(label), hy + vh * 0.75)
    return box, home_box


def cell_boxes(xs, ys, right=False):
    """The same for labels written as text (xs, ys: a cell's size in the picture's pixels)."""
    def box(px, py, name):
        c, r = px / xs, py / ys
        if right:
            return ((c - 1) * xs, (r - 0.2) * ys, (c + len(name) + 2) * xs, (r + 1.0) * ys)
        half = max(len(name), 4) / 2 + 1
        return ((c - half) * xs, (r - 0.2) * ys, (c + half) * xs, (r + 2.1) * ys)

    def home_box(hx, hy, label):
        c, r = hx / xs, hy / ys
        return ((c - 1) * xs, (r - 0.2) * ys, (c + len(label) + 4) * xs, (r + 1.0) * ys)
    return box, home_box


def pick_places(places, view, limit, box, home=None, home_label="", home_box=None, reserved=()):
    """Places to name, biggest first, whose labels don't overlap: [(name, lat, lon, px, py)]."""
    out, boxes = [], list(reserved)
    if home is not None:
        hx, hy = view.to_px(*home)
        boxes.append(home_box(hx, hy, home_label) if home_box else box(hx, hy, home_label))
    seen = set()
    for name, la, lo, _area in places:
        if not name or name in seen:
            continue
        px, py = view.to_px(la, lo)
        b = box(px, py, name)
        if b[0] < 0 or b[2] > view.w or b[1] < 0 or b[3] > view.h:
            continue
        if any(not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]) for o in boxes):
            continue
        boxes.append(b)
        seen.add(name)
        out.append((name, la, lo, px, py))
        if len(out) >= limit:
            break
    return out


def draw_labels(img, view, labels, pal, big=True, home=None):
    """Names, with their numbers above them, into a picture; home's diamond and name."""
    ink = ink_pal(pal)
    d = gfx.ImageDraw.Draw(img)
    fs = 17 if big else 13
    fn = gfx.font(fs, bold=True)
    fv = gfx.font(int(fs * 1.35), bold=True)
    halo = blend(ink["ink"], (0, 0, 0), 0.5) + (255,)
    white = tuple(ink["value"]) + (255,)
    name_rgb = tuple(blend(ink["value"], ink["label"], 0.2)) + (255,)
    for px, py, txt, name in labels:
        if txt:
            gfx.draw_text(d, (px, py - 1), txt, fv, white, anchor="mb", stroke=3, stroke_fill=halo)
            gfx.draw_text(d, (px, py + 1), name, fn, name_rgb, anchor="mt", stroke=2, stroke_fill=halo)
        else:
            d.ellipse([px - 3, py - 3, px + 3, py + 3], fill=white, outline=halo)
            gfx.draw_text(d, (px + 7, py), name, fn, white, anchor="lm", stroke=2, stroke_fill=halo)
    if home is not None:
        hx, hy, text = home
        r = 7 if big else 5
        d.polygon([(hx, hy - r), (hx + r, hy), (hx, hy + r), (hx - r, hy)], fill=tuple(ink["accent"]) + (255,),
                  outline=halo)
        if text:
            gfx.draw_text(d, (hx + r + 6, hy), text, fv if big else fn, tuple(ink["title"]) + (255,), anchor="lm",
                          stroke=3, stroke_fill=halo)
    return img


def _stamp(grid, row, col, text, fg, bg=None, bold=True):
    """Text over block art: on the cells' own color darkened (or on bg)."""
    if not 0 <= row < len(grid):
        return
    line = grid[row]
    for k, ch in enumerate(text):
        c = col + k
        if 0 <= c < len(line):
            old = line[c][1]
            cb = bg
            if cb is None:
                cb = old[2] if isinstance(old, tuple) and old and old[0] == "rgb" and old[2] is not None else \
                    old[1] if isinstance(old, tuple) and old and old[0] == "rgb" else (11, 22, 92)
                cb = tuple(int(x * 0.55) for x in cb)
            line[c] = (ch, ("rgb", tuple(fg), tuple(cb), "b" if bold else ""))


def stamp_labels(grid, res, cols, rows, pal, ascii_only=False):
    """A map's names, numbers, home and title written over its block art (or text)."""
    ink = ink_pal(pal)
    view = res.view
    xdiv, ydiv = view.w / float(cols), view.h / float(rows)
    white, name_rgb = ink["value"], blend(ink["value"], ink["label"], 0.2)
    for px, py, txt, name in res.labels:
        r, c = int(py / ydiv), int(px / xdiv)
        if ascii_only:
            txt = txt.replace("≤", "<").replace("≥", ">")
        if txt:
            _stamp(grid, r, c - len(txt) // 2, txt, white)
            _stamp(grid, r + 1, c - len(name) // 2, name, name_rgb, bold=False)
        else:
            _stamp(grid, r, c, "*" if ascii_only else "•", white)
            _stamp(grid, r, c + 1, name, white)
    if res.home is not None:
        hx, hy, text = res.home
        r, c = int(hy / ydiv), int(hx / xdiv)
        _stamp(grid, r, c, "@" if ascii_only else "◆", ink["accent"])
        if text and ascii_only:
            text = text.replace("≤", "<").replace("≥", ">")
        if text:
            _stamp(grid, r, c + 2, text, ink["title"])
    back = res.spec.pal.get("map_top", (7, 14, 58))
    for k, text in enumerate(res.spec.title):
        if k + 1 < rows:
            _stamp(grid, k + 1, 2, f" {text} ", ink["value"] if k == 0 else ink["title"], bg=back)
    return grid


def text_lines(res, cols, rows, ascii_only=False):
    """A map as block art (sextants or half blocks) or plain text, its names written over it."""
    from . import ui
    img = res.img
    look = res.spec.look
    if look == "sextants":
        grid = ui._lines_to_grid(gfx.sextant_lines(img, cols, rows), cols)
    elif look == "halves":
        grid = ui._lines_to_grid(gfx.halfblock_lines(img, cols, rows), cols)
    else:
        grid = ascii_grid(res, cols, rows)
    return ui._grid_to_lines(stamp_labels(grid, res, cols, rows, res.spec.pal, ascii_only=look == "ascii"))


def ascii_grid(res, cols, rows):
    """Plain text: each cell the forecast's color, state lines ':' and county lines '.' on it."""
    img = res.img.resize((cols, rows), gfx.BOX)
    lines = getattr(res, "ascii_lines", None)
    px = img.load()
    lp = lines.resize((cols, rows), gfx.BOX).load() if lines is not None else None
    grid = []
    for y in range(rows):
        row = []
        for x in range(cols):
            rgb = px[x, y]
            fg = (16, 16, 28) if 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 150 else (235, 240, 255)
            ch = " "
            if lp is not None:
                s, c = lp[x, y][:2]
                ch = "#" if s > 90 else ":" if s > 30 else "." if c > 60 else " "
            row.append((ch, ("rgb", fg, tuple(rgb), "")))
        grid.append(row)
    return grid


# ----------------------------------------------------------------------------
# the manager: builds in the background, keeps what it built
# ----------------------------------------------------------------------------

class MapsManager:
    def __init__(self, store, radar):
        self.store = store
        self.http = store.http
        self.radar = radar
        self.src = ndfd.Source(self.http)
        self.lock = threading.Lock()
        self.results = OrderedDict()     # spec key -> MapResult
        self.latest = OrderedDict()      # look key -> the newest MapResult with that look
        self.fields = OrderedDict()      # map address -> Field
        self.field_bytes = 0
        self.boxes = OrderedDict()       # (layer, region, valid, scale) -> [(box, address)] fetched
        self.fetching = {}               # address -> Event while it's downloaded
        self.warmed = set()              # map pieces of the far zooms looked for already (_warm_far)
        self.warm_queue = []             # their addresses still to fetch
        self.warm_workers = 0
        self.times_cache = {}            # (element, region) -> (when, [(valid, issued)])
        self.points = OrderedDict()      # (element, region, valid, lat, lon) -> (when, value)
        self.failed = {}                 # job key -> (when, error)
        self.jobs = []                   # [(job key, fn)] waiting, most wanted first
        self.running = set()
        self.workers = 0
        self.wanted = None               # the spec key on screen: older builds still waiting are dropped
        self.notify = None
        self.version = 0
        self.error = ""
        self.meta = None
        self.grid_spans = {}             # (gridpoint property, its update time) -> [(start, end, value)]

    def cfg(self):
        return self.store.cfg_copy()

    # -- jobs -------------------------------------------------------------------------
    def _submit(self, key, fn, urgent=True):
        with self.lock:
            if key in self.running:
                return
            for i, (k, _f) in enumerate(self.jobs):
                if k == key:
                    if urgent and i:
                        self.jobs.insert(0, self.jobs.pop(i))
                    return
            if urgent:
                self.jobs.insert(0, (key, fn))
            else:
                self.jobs.append((key, fn))
            if self.workers < WORKERS:
                self.workers += 1
                threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while True:
            with self.lock:
                job = None
                while self.jobs:
                    key, fn = self.jobs.pop(0)
                    # a map that's no longer on screen (it moved on) isn't drawn; ahead-of-time
                    # ones (prefetch) are
                    if key[0] == "build" and key[1] != self.wanted and not key[2]:
                        continue
                    job = (key, fn)
                    break
                if job is None:
                    self.workers -= 1
                    return
                self.running.add(job[0])
            key, fn = job
            try:
                fn()
                with self.lock:
                    self.failed.pop(key, None)
            except RM._Superseded:   # the map moved on before this one was drawn
                pass
            except Exception as e:  # shown on the map and the status line, asked again later
                msg = str(e) if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
                with self.lock:
                    self.failed[key] = (time.time(), msg)
                if key[0] in ("build", "times"):
                    self.error = msg
                    LOG.report("maps", "Forecast maps", msg)
            finally:
                with self.lock:
                    self.running.discard(key)
                    self.version += 1
                self._ping()

    def _ping(self):
        fn = self.notify
        if fn is not None:
            try:
                fn()
            except Exception:  # the wake is a nicety
                pass

    def busy(self):
        with self.lock:
            return bool(self.jobs or self.running)

    def failure(self, key, retry_s=60):
        """The error of a job that failed lately (None: it may be tried)."""
        hit = self.failed.get(key)
        if hit is None or time.time() - hit[0] > retry_s:
            return None
        return hit[1]

    # -- what the database has ------------------------------------------------------------
    def times(self, element, region):
        """[(valid, issued)] the element has (None while they're fetched)."""
        nd = ndfd.ELEMENT[element][1]
        key = (nd, region)
        hit = self.times_cache.get(key)
        jkey = ("times", key)
        if (hit is None or time.time() - hit[0] > ndfd.TIMES_TTL) and self.failure(jkey) is None:
            def job():
                got = self.src.times(self.cfg(), nd, region)
                self.times_cache[key] = (time.time(), got)
            self._submit(jkey, job)
        return hit[1] if hit else None

    def available(self, region):
        """The elements this region's grid has (all of them until the list has come)."""
        meta = self.meta
        if meta is None:
            if self.failure(("meta",)) is None:
                def job():
                    self.meta = self.src.meta(self.cfg())
                self._submit(("meta",), job)
            return [e[0] for e in ndfd.ELEMENTS]
        out = []
        for key, nd, _c, _t, _k in ndfd.ELEMENTS:
            info = meta.get(nd)
            if info is None or (info.get("regions") and region not in info["regions"]):
                continue
            out.append(key)
        return out

    # -- a point --------------------------------------------------------------------------
    def grid_value(self, element, vt):
        """Home's forecast at the map's time from NWS's gridpoint data (GRID_PROPS), in the map's
        units: (value, 0), or None (another element, no data, no period holding vt)."""
        prop = GRID_PROPS.get(element)
        if prop is None or vt is None or self.store is None:
            return None
        j = self.store.get("nws_grid")
        layer = dig(j, "properties", prop)
        if not isinstance(layer, dict):
            return None
        key = (prop, dig(j, "properties", "updateTime"))
        spans = self.grid_spans.get(key)
        if spans is None:
            unit = unit_name(layer.get("uom"))
            spans = []
            for item in layer.get("values") or []:
                try:
                    t0, secs = parse_valid_time(item["validTime"])
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue
                v = num(item.get("value")) if isinstance(item, dict) else None
                if v is None:
                    continue
                if prop != "relativeHumidity":
                    v = conv_si(v, unit) * 9 / 5.0 + 32          # the map's temperatures are °F
                spans.append((t0, t0 + secs, v))
            if len(self.grid_spans) > 24:
                self.grid_spans.clear()
            self.grid_spans[key] = spans
        for t0, t1, v in spans:
            if t0 <= vt < t1:
                return (v, 0)
        return None

    def point(self, element, region, vt, lat, lon, home=False):
        """The forecast at a place, (value, clamp) (None while it's fetched): read from a small
        map around it, so it's what a big map shows there (clamp: see Field.clamped). home: the
        place is home, whose numbers come from NWS's gridpoint forecast where it has them."""
        if home:
            got = self.grid_value(element, vt)
            if got is not None:
                return got
        key = (element, region, vt, round(lat, 4), round(lon, 4))
        hit = self.points.get(key)
        jkey = ("point",) + key
        if (hit is None or time.time() - hit[0] > ndfd.MAP_TTL) and self.failure(jkey) is None:
            def job():
                got = self.point_now(self.cfg(), element, region, vt, lat, lon)
                with self.lock:
                    self.points[key] = (time.time(), got)
                    while len(self.points) > 600:
                        self.points.popitem(last=False)
            self._submit(jkey, job, urgent=False)
        return hit[1] if hit else None

    def has_point(self, element, region, vt, lat, lon):
        return (element, region, vt, round(lat, 4), round(lon, 4)) in self.points

    def point_now(self, cfg, element, region, vt, lat, lon):
        """(value, clamp) at a place, fetched now (a worker thread, or printing)."""
        nd, kind = ndfd.ELEMENT[element][1], kind_of(element)
        x, y = RM.merc(lat, lon)
        box = (x - POINT_HALF_M, y - POINT_HALF_M, x + POINT_HALF_M, y + POINT_HALF_M)
        table = self.src.table(cfg, nd, region)
        f = self._field(cfg, self.src.map_url(cfg, nd, region, vt, box, 17, 17), kind, table)
        v = f.at(8, 8)
        return v, f.clamped(v)

    # -- maps -----------------------------------------------------------------------------
    def get(self, spec, start=True):
        """The newest picture for this map, or one that can stand in for it (another time or place
        with its look, marked standin) while it's drawn; starts drawing it when it's missing or old.
        start=False: only look (the map is being dragged). The stand-in is the map last shown,
        not one drawn ahead of time (the next time step)."""
        key = spec.key()
        with self.lock:
            res = self.results.get(key)
            if res is not None:
                self.results.move_to_end(key)
                if start:
                    self._shown(spec, res)
            if start:
                self.wanted = key
            standin = self.latest.get(spec.look_key()) if res is None else None
        stale = res is None or time.time() - res.built_at > ndfd.MAP_TTL
        if start and stale and self.failure(("build", key, False)) is None:
            self._submit(("build", key, False), lambda: self._build_into(spec), urgent=True)
        return res if res is not None else standin

    def ready(self, spec):
        """Whether this map is drawn (and not old)."""
        res = self.results.get(spec.key())
        return res is not None and time.time() - res.built_at <= ndfd.MAP_TTL

    def prefetch(self, spec):
        """Draw a map ahead of time (the next time step), behind what's wanted now."""
        key = spec.key()
        if key in self.results or self.failure(("build", key, True)) is not None:
            return
        self._submit(("build", key, True), lambda: self._build_into(spec, ahead=True), urgent=False)

    def error_for(self, spec):
        return self.failure(("build", spec.key(), False))

    def _build_into(self, spec, ahead=False):
        """Draw a map and keep it. The map on screen is dropped as soon as the map moves on (a
        drag, the next notch of the wheel); once it's drawn, what the next move or zoom wants
        is fetched behind it."""
        key = spec.key()
        res = self.build(spec, self.cfg(), (lambda: False) if ahead else (lambda: self.wanted != key))
        LOG.resolve("maps")
        self.error = ""
        with self.lock:
            self.results[key] = res
            self.results.move_to_end(key)
            while len(self.results) > RESULTS:
                self.results.popitem(last=False)
            if not ahead:
                self._shown(spec, res)
        if not ahead:
            self._submit(("ahead", key), lambda: self.look_ahead(spec), urgent=False)

    def _shown(self, spec, res):
        """Keep the map on screen as the stand-in for the next one with its look (under the lock)."""
        lk = spec.look_key()
        self.latest[lk] = res
        self.latest.move_to_end(lk)
        while len(self.latest) > 8:
            self.latest.popitem(last=False)

    # -- the forecast's pictures ------------------------------------------------------------
    def _field(self, cfg, url, kind, table):
        """A map picture read back (Field), kept a while by its address. One asked for already
        (a map drawn ahead of time) is waited for, not fetched twice."""
        for _ in range(2):
            with self.lock:
                hit = self.fields.get(url)
                if hit is not None and time.time() - hit[0] < ndfd.MAP_TTL:
                    self.fields.move_to_end(url)
                    return hit[1]
                ev = self.fetching.get(url)
                if ev is None:
                    ev = self.fetching[url] = threading.Event()
                    break
            ev.wait(60)
        else:
            ev = None                    # still coming after a minute: fetched here as well
        try:
            f = ndfd.Field(kind, self.src.picture(cfg, url), table)
            with self.lock:
                old = self.fields.pop(url, None)
                if old is not None:
                    self.field_bytes -= old[1].nbytes()
                self.fields[url] = (time.time(), f)
                self.field_bytes += f.nbytes()
                while len(self.fields) > 1 and self.field_bytes > FIELD_BYTES:
                    _u, (_t, gone) = self.fields.popitem(last=False)
                    self.field_bytes -= gone.nbytes()
            return f
        finally:
            if ev is not None:
                with self.lock:
                    if self.fetching.get(url) is ev:
                        del self.fetching[url]
                ev.set()

    def _box_for(self, layer, region, vt, need, mpp):
        """(box, address) of a picture here that covers `need` at this scale, or None."""
        key = (layer, region, vt, round(math.log2(mpp) * FIELD_STEPS))
        now = time.time()
        with self.lock:
            for box, url in reversed(self.boxes.get(key, ())):
                hit = self.fields.get(url)
                if hit is not None and now - hit[0] < ndfd.MAP_TTL and covers(box, need):
                    return box, url
        return None

    def field_for(self, cfg, layer, region, vt, kind, table, need, mpp):
        """The forecast (`layer` at valid time vt) over the box `need`, at `mpp` meters a pixel:
        (Field, its View). Cut from a picture here that covers it (fetched for a map nearby, or
        zoomed out, at this scale), or from a new one fetched a good way wider than the map
        (field_box), so the next pan or zoom in finds it here."""
        got = self._box_for(layer, region, vt, need, mpp)
        if got is not None:
            box, url = got
            with self.lock:
                hit = self.fields.get(url)
            if hit is not None:
                return cut(hit[1], box, need)
        box, w, h = field_box(need, mpp)
        url = self.src.map_url(cfg, layer, region, vt, box, w, h)
        f = self._field(cfg, url, kind, table)
        key = (layer, region, vt, round(math.log2(mpp) * FIELD_STEPS))
        with self.lock:
            boxes = self.boxes.setdefault(key, [])
            if (box, url) not in boxes:
                boxes.append((box, url))
                del boxes[:-8]
            self.boxes.move_to_end(key)
            while len(self.boxes) > 64:
                self.boxes.popitem(last=False)
        return cut(f, box, need)

    def invalidate(self):
        """Fetch everything again (r refreshes)."""
        with self.lock:
            for res in self.results.values():
                res.built_at = 0.0
            self.times_cache = {k: (0.0, v) for k, (_t, v) in self.times_cache.items()}
            self.points = OrderedDict((k, (0.0, v)) for k, (_t, v) in self.points.items())
            self.fields.clear()
            self.field_bytes = 0
            self.boxes.clear()
            self.failed.clear()
            self.version += 1

    # -- the map's lines --------------------------------------------------------------------
    def _line_keys(self, view, cfg, spec):
        """The Radar screen's map lines this map shows ([(service, layers, dpi, ...)]), and the
        pieces under the view: (lines, q, px0, py0, pw, ph, ij, keys), or None (no lines)."""
        radar = self.radar
        if radar is None or not S.enabled(cfg, "tigerweb"):
            return None
        small = view.mode != "pixels"
        lines = [ln for ln in radar._map_lines(view, small)
                 if LINE_NAMES.get(ln[:2]) in ("water", "states") or
                 (LINE_NAMES.get(ln[:2]) == "counties" and spec.has("counties")) or
                 (LINE_NAMES.get(ln[:2]) == "roads" and spec.has("roads"))]
        q, px0, py0, pw, ph, ij = RM._pieces(view, 2 if small else 1)
        keys = [(svc, lay, dpi, q, i, j) for svc, lay, dpi, *_r in lines for i, j in ij]
        return lines, q, px0, py0, pw, ph, ij, keys

    def _want_lines(self, view, cfg, spec):
        """Start fetching the map's lines (what _lines stitches), or None (no lines)."""
        want = self._line_keys(view, cfg, spec)
        if want is not None:
            self.radar._want_pieces(cfg, want[-1], owner=("maps",) + view.kind())
        return want

    def _lines(self, view, want, t0, gone, patient=False):
        """{water, counties, roads, states: 'L' ink} under the view, and the pieces still coming.
        The lines get LINES_WAIT_S from the start of the drawing, LINES_QUICK_S when the same
        places drawn at another zoom can stand in for the pieces still coming (PRINT_WAIT_S:
        patient, a map printed once)."""
        if want is None:
            return {}, []
        lines, q, px0, py0, pw, ph, ij, keys = want
        radar = self.radar
        with radar.piece_lock:
            short = {k[:3] for k in keys if k not in radar.pieces}
            quick = all(any(s != q and abs(s - q) <= 3 * RM.SCALE_STEPS for s in radar.piece_scales.get(k0, ()))
                        for k0 in short)
        wait = PRINT_WAIT_S if patient else LINES_QUICK_S if quick else LINES_WAIT_S
        waiting = radar._await_pieces(keys, t0 + wait, gone)
        out = {}
        for svc, lay, dpi, *_r in lines:
            out[LINE_NAMES.get((svc, lay), lay)] = radar._stitch(view, (svc, lay, dpi), q, px0, py0, pw, ph, ij)
        return out, waiting

    def _redraw_when_done(self, key, res, keys, jobs):
        """Draw a map again once the parts it went without (line pieces, the towns) have come."""
        until = time.time() + 60
        if keys:
            self.radar._await_pieces(keys, until)
        for job in jobs:
            job.wait(max(0.0, until - time.time()))
        with self.lock:
            again = self.results.get(key) is res
            if again:
                res.built_at = 0.0
                self.version += 1
        if again:
            self._ping()

    # -- looking ahead ------------------------------------------------------------------------
    def look_ahead(self, spec):
        """What the next move or zoom will want, fetched behind the map on screen once it's
        drawn: the map's lines just around it and a zoom step either way, and the forecast
        for those zooms (a pan finds the forecast here already: it was fetched wider)."""
        key = spec.key()
        if self.wanted != key:
            return
        cfg = self.cfg()
        spans = spans_for(spec.region)
        i = min(range(len(spans)), key=lambda k: abs(spans[k] - spec.span))
        near = [spans[j] for j in (i - 1, i + 1) if 0 <= j < len(spans) and spans[j] != spec.span]
        view = spec.view()
        want = self._line_keys(view, cfg, spec)
        if want is not None:
            _lines, q, _x, _y, _w, _h, ij, _k = want
            i0, i1 = min(a for a, _b in ij), max(a for a, _b in ij)
            j0, j1 = min(b for _a, b in ij), max(b for _a, b in ij)
            ring = [(a, b) for a in range(i0 - 1, i1 + 2) for b in range(max(0, j0 - 1), j1 + 2)
                    if not (i0 <= a <= i1 and j0 <= b <= j1)]
            keys = [(svc, lay, dpi, q, a, b) for svc, lay, dpi, *_r in want[0] for a, b in ring]
            for span in near:
                other = self._line_keys(spec.zoomed(span).view(), cfg, spec)
                if other is not None:
                    keys += other[-1]
            self.radar._want_pieces(cfg, keys, urgent=False)
        el = ndfd.ELEMENT[spec.element]
        for span in near:
            if self.wanted != key:
                return
            z = spec.zoomed(span)
            zview = z.view()
            need, mpp = z.field_need(zview), z.field_scale(zview)
            if self._box_for(el[1], spec.region, spec.vt, need, mpp) is not None:
                continue
            try:
                self.field_for(cfg, el[1], spec.region, spec.vt, el[4], self.src.table(cfg, el[1], spec.region),
                               need, mpp)
            except ApiError:
                return
        if self.wanted == key:
            self._warm_far(spec, cfg)

    def _warm_far(self, spec, cfg):
        """The map's lines at the far zooms (FAR_SPAN miles and wider) around the map, downloaded
        to the disk in the background as the Radar screen's preload does, so zooming way out finds
        them there (each piece looked for once a session; ones on the disk aren't fetched). Off
        with the preload (Settings > Radar > Map > Preload)."""
        radar = self.radar
        if radar is None or not S.enabled(cfg, "tigerweb") or not on(cfg, "radar_preload"):
            return
        keys = []
        for span in spans_for(spec.region):
            if span >= FAR_SPAN and span != spec.span:
                want = self._line_keys(spec.zoomed(span).view(), cfg, spec)
                if want is not None:
                    keys += want[-1]
        with self.lock:
            keys = [k for k in keys if k not in self.warmed]
            if len(self.warmed) > 20000:
                self.warmed.clear()
            self.warmed.update(keys)
        with radar.piece_lock:
            keys = [k for k in keys if k not in radar.pieces and k not in radar.piece_busy]
        urls = [u for u in (radar._piece_url(cfg, k) for k in keys) if not radar.http.on_disk(u, RM.PIECE_DISK_S)]
        if not urls:
            return
        with self.lock:
            self.warm_queue.extend(urls)
            start = max(0, min(WARM_WORKERS - self.warm_workers, len(self.warm_queue)))
            self.warm_workers += start
        for _ in range(start):
            threading.Thread(target=self._warm_worker, daemon=True).start()

    def _warm_worker(self):
        while True:
            with self.lock:
                if not self.warm_queue:
                    self.warm_workers -= 1
                    return
                url = self.warm_queue.pop(0)
            until = time.time() + 30
            while self.drawing() and time.time() < until:
                time.sleep(0.2)            # the map on screen goes first
            try:
                self.radar.http.get_image(url, ttl=0, min_age=0, disk_ttl=RM.PIECE_DISK_S, keep=False)
            except ApiError:
                pass

    def drawing(self):
        """True while the map on screen is waiting to be drawn or being drawn."""
        with self.lock:
            want = ("build", self.wanted, False)
            return want in self.running or any(k == want for k, _f in self.jobs)

    # -- drawing --------------------------------------------------------------------------
    def build(self, spec, cfg, gone=None, patient=False):
        """Draw a map (on a worker thread). What it needs is asked for at once: the forecast, the
        map's lines, the towns, home's number, the hazards and the wind barbs. The lines get a
        moment (LINES_WAIT_S), the towns a little longer, and the map is drawn again when the
        rest has come. gone(): the map moved on, and this drawing is dropped (_Superseded).
        patient: a map printed once (--maps), which waits for all of it (PRINT_WAIT_S)."""
        gone = gone or (lambda: False)
        if not S.enabled(cfg, "ndfd"):
            raise ApiError(0, "NWS forecast maps are turned off in Settings (Data sources)")
        t0 = time.time()
        res = MapResult(spec)
        el = ndfd.ELEMENT[spec.element]
        nd, kind = el[1], el[4]
        pal = spec.pal
        view = spec.view()
        res.view = view
        need, mpp = spec.field_need(view), spec.field_scale(view)
        lines = self._want_lines(view, cfg, spec)
        places_job = RM._Job(self.radar._places, view, cfg) if self.radar is not None else None
        home_in = spec.home is not None and ndfd.region_at(*spec.home) == spec.region
        home_got = self.grid_value(spec.element, spec.vt) if home_in else None
        home_job = RM._Job(self.point_now, cfg, spec.element, spec.region, spec.vt, *spec.home) \
            if home_in and home_got is None else None
        hz_job = RM._Job(self._hazard_field, cfg, spec, need, mpp) \
            if spec.has("hazards") and kind != "wwa" and spec.look != "ascii" else None
        barb_job = RM._Job(self._barb_picture, cfg, spec, view) if spec.has("barbs") and spec.look == "pixels" else None
        # the forecast, read back at two pixels a grid cell
        table = self.src.table(cfg, nd, spec.region)
        field, fview = self.field_for(cfg, nd, spec.region, spec.vt, kind, table, need, mpp)
        res.field, res.fview, res.table = field, fview, table
        fw = fview.w
        if gone():
            raise RM._Superseded()
        inks, waiting = self._lines(view, lines, t0, gone, patient)
        if gone():
            raise RM._Superseded()
        # its codes, smoothed (a continuous field) and laid on the picture's pixels
        codes, mask = field.codes, field.mask
        smooth = kind not in ndfd.CATEGORICAL
        if smooth:
            r = 1.1 if fw < view.w else 0.8
            filled = codes.filter(gfx.ImageFilter.MaxFilter(3)) if kind == "temp" else codes
            codes = gfx.Image.composite(codes, filled, mask).filter(gfx.ImageFilter.GaussianBlur(r))
            mask = mask.filter(gfx.ImageFilter.GaussianBlur(max(0.6, r * 0.5))).point([0] * 128 + [255] * 128)
        codes_o = view.turn(codes, fview, smooth=smooth)
        mask_o = view.turn(mask, fview, smooth=True).point([0] * 128 + [255] * 128)
        colored = colorize(codes_o, mask_o, lut(kind, pal, field.names, table))
        img = compose(view, colored, inks, pal, counties=spec.has("counties"), roads=spec.has("roads"))
        # home's value, from the same small map the At home card reads
        home_text = ""
        if spec.home is not None:
            hv, hc = home_got if home_got is not None else (None, 0)
            if home_job is not None:
                try:
                    hv, hc = home_job.result()
                    with self.lock:
                        self.points[(spec.element, spec.region, spec.vt, round(spec.home[0], 4),
                                     round(spec.home[1], 4))] = (time.time(), (hv, hc))
                except ApiError:
                    hv = field.at(*fview.to_px(*spec.home))
                    hc = field.clamped(hv)
            res.home_value = hv
            cat = kind in ndfd.CATEGORICAL
            home_text = spec.home_name + ("  " + value_text(kind, hv, spec.imperial, hc)
                                          if spec.has("values") and not cat and hv is not None else "")
        # the towns, and their numbers
        places, late = [], []
        if places_job is not None:
            if places_job.wait(max(0.0, t0 + (PRINT_WAIT_S if patient else PLACES_WAIT_S) - time.time())):
                try:
                    places = places_job.result() or []
                except Exception as e:  # names are a nicety; the map stands without them
                    res.notes.append(f"place names: {e}")
            else:
                late.append(places_job)
        res.places = [(n, la, lo) for n, la, lo, _a in places[:400]]
        cat = kind in ndfd.CATEGORICAL
        right = cat or not spec.has("values")
        title_box = None
        if spec.look == "pixels":
            big = view.w >= 900
            box, home_box = label_boxes(big, right=right)
            if spec.title:
                title_box = overlay_box(gfx.Image.new("RGBA", (view.w, view.h)), spec.title, pal, big=big)
            limit = max(6, min(40, int(view.w * view.h / 48000)))
        else:
            xs, ys = view.w / float(max(1, spec.cols)), view.h / float(max(1, spec.rows))
            box, home_box = cell_boxes(xs, ys, right=right)
            if spec.title:
                tw = max(len(t) for t in spec.title) + 3
                title_box = (0, 0, tw * xs, (len(spec.title) + 1.2) * ys)
            limit = max(4, min(30, spec.cols * spec.rows // 260))
        reserved = [title_box] if title_box else []
        picked = pick_places(places, view, limit, box, home=spec.home, home_label=home_text or spec.home_name,
                             home_box=home_box, reserved=reserved)
        for name, la, lo, px, py in picked:
            v = field.at(*fview.to_px(la, lo)) if spec.has("values") and not cat else None
            res.labels.append((px, py, value_text(kind, v, spec.imperial, field.clamped(v)) if v is not None else "",
                               name))
        # the isotherms, numbered clear of the towns' labels
        if spec.has("isotherms") and kind == "temp" and spec.look == "pixels":
            avoid = list(reserved) + [box(px, py, name) for name, _la, _lo, px, py in picked]
            if spec.home is not None:
                avoid.append(home_box(*view.to_px(*spec.home), home_text or spec.home_name))
            img.alpha_composite(isotherms(codes_o, mask_o, 5, pal, spec.imperial, avoid=avoid))
        if hz_job is not None:
            self._hazards(img, hz_job, spec, view, res)
        if barb_job is not None:
            self._barbs(img, barb_job, spec, res)
        if spec.look == "ascii":
            res.ascii_lines = gfx.Image.merge("RGB", [inks.get("states", gfx.Image.new("L", (view.w, view.h), 0)),
                                                      inks.get("counties", gfx.Image.new("L", (view.w, view.h), 0)),
                                                      gfx.Image.new("L", (view.w, view.h), 0)])
        if spec.home is not None:
            hx, hy = view.to_px(*spec.home)
            if 0 <= hx < view.w and 0 <= hy < view.h:
                res.home = (hx, hy, home_text)
        if spec.look == "pixels":
            draw_labels(img, view, res.labels, pal, big=view.w >= 900, home=res.home)
            if spec.title:
                overlay_box(img, spec.title, pal, big=view.w >= 900)
        res.img = img.convert("RGB")
        res.lines_waiting = bool(waiting)
        res.built_at = time.time()
        res.sig = hash((spec.key(), res.built_at)) & 0xffffffff
        if (waiting or late) and not patient:
            threading.Thread(target=self._redraw_when_done, args=(spec.key(), res, waiting, late),
                             daemon=True).start()
        return res

    def _times_now(self, cfg, nd, region):
        """[(valid, issued)] of an element, fetched now if they aren't here (a worker thread)."""
        hit = self.times_cache.get((nd, region))
        if hit is not None and time.time() - hit[0] <= ndfd.TIMES_TTL:
            return hit[1]
        got = self.src.times(cfg, nd, region)
        self.times_cache[(nd, region)] = (time.time(), got)
        return got

    def _hazard_field(self, cfg, spec, need, mpp):
        """The watches, warnings and advisories in force at the map's time: (Field, View), or
        None (none listed near that time)."""
        times = self._times_now(cfg, "wwa", spec.region)
        if not times or spec.vt is None:
            return None
        vt = min((t for t, _i in times), key=lambda t: (abs(t - spec.vt), t))
        if abs(vt - spec.vt) > 3 * 3600:
            return None
        table = self.src.table(cfg, "wwa", spec.region)
        return self.field_for(cfg, "wwa", spec.region, vt, "wwa", table, need, mpp)

    def _hazards(self, img, job, spec, view, res):
        """The hazards, outlined in NWS's colors."""
        try:
            got = job.result()
        except ApiError as e:
            res.notes.append(f"hazards: {e}")
            return
        if got is None:
            return
        f, fview = got
        if not f.names:
            return
        codes = view.turn(f.codes, fview, smooth=False)
        mask = view.turn(f.mask, fview, smooth=False)
        rgb = view.turn(f.rgb, fview, smooth=False)
        fill = rgb.convert("RGBA")
        fill.putalpha(mask.point([0, 0] + [46] * 254))
        img.alpha_composite(fill)
        img.alpha_composite(outlines(codes, mask, rgb, width=2 if spec.look == "pixels" else 1))
        res.hazards = sorted(set(f.names.values()))
        res.hz = (f, fview)

    def _barb_picture(self, cfg, spec, view):
        """NWS's wind barbs at the map's time, the map's size: (picture, None), or (None, why)."""
        times = self._times_now(cfg, "windspd", spec.region)
        if not times or spec.vt is None:
            return None, None
        vt = min((t for t, _i in times), key=lambda t: (abs(t - spec.vt), t))
        if abs(vt - spec.vt) > 3 * 3600:
            return None, "wind barbs: none for this time"
        w, h = view.w, view.h
        cap = 1600
        sw, sh = (w, h) if w <= cap else (cap, int(round(h * cap / float(w))))
        pic = self.src.picture(cfg, self.src.map_url(cfg, "windspd.windbarbs", spec.region, vt,
                                                     (view.x0, view.y0, view.x1, view.y1), sw, sh))
        if pic.size != (w, h):
            pic = pic.resize((w, h), gfx.BILINEAR)
        return pic, None

    def _barbs(self, img, job, spec, res):
        """The wind barbs, white with a dark rim."""
        try:
            pic, why = job.result()
        except ApiError as e:
            res.notes.append(f"wind barbs: {e}")
            return
        if pic is None:
            if why:
                res.notes.append(why)
            return
        w, h = pic.size
        a = pic.getchannel("A")
        white = ink_pal(spec.pal)["value"]
        rim = a.filter(gfx.ImageFilter.MaxFilter(3))
        dark = gfx.Image.new("RGBA", (w, h), tuple(blend(ink_pal(spec.pal)["ink"], (0, 0, 0), 0.5)) + (0,))
        dark.putalpha(rim.point([int(v * 0.8) for v in range(256)]))
        img.alpha_composite(dark)
        lines = gfx.Image.new("RGBA", (w, h), tuple(white) + (0,))
        lines.putalpha(a)
        img.alpha_composite(lines)
