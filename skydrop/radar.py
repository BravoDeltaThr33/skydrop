"""Local radar: map composition, animation frames, storm overlays and a simple nowcast.

Layers (all free, no keys):
  site radar NEXRAD Level 3 from one radar (NOAA Open Data on AWS, NWS tgftp): any
             product and tilt, with storm tracks, hail, mesocyclones and TVS
  mosaic     NOAA MRMS national mosaic via opengeo GeoServer (IEM NEXRAD and RainViewer
             as fallbacks)
  satellite  NASA GIBS GOES infrared
  map        U.S. Census TIGERweb (water, counties, states, interstates, places, ZIP outline)
             or USGS imagery/topo, or OpenStreetMap (when enabled)
Everything is Web Mercator (EPSG:3857) so the layers line up.
"""

import bz2
import copy
import hashlib
import io
import math
import os
import re
import struct
import threading
import time
import urllib.parse
from collections import OrderedDict

from . import gfx, level2, nexrad, palettes, placefile
from .alerts import rings_intersect
from . import sources as S
from .errlog import LOG
from .net import ApiError
from .store import nws_headers
from .theme import blend
from .util import bearing_deg, distance_mi, iso_epoch, num

R = 6378137.0
L3_ARCHIVE_START = 1583020800      # 2020-03-01: the Level 3 bucket's history begins
CONUS = (-127.0, 22.0, -64.0, 51.0)
ZOOMS = [15, 30, 60, 120, 240, 480, 960]   # miles across
FILE_MAX = 200 * 1024 * 1024               # an opened radar file can't be bigger than this
CELLS_WAIT_S = 0.3      # the loop waits this long past its scans for the storm cells (then goes without)
WORLD = 2 * math.pi * R                    # Web Mercator, edge to edge (meters)
SCALE_STEPS = 32        # map scales per doubling: every view snaps to one, so map pieces drawn at it fit any view
ZOOM_STEP = 2 ** 0.5    # about what one zoom step changes the map's span by (what's fetched ahead)
PIECE = 512             # the map's lines come in pieces of 512 x 512 pixels, kept for the next view
PIECE_WORKERS = 16      # pieces downloaded at once
PIECE_BYTES = 64 * 1024 * 1024
PIECE_DISK_S = 30 * 86400   # map pieces are kept on disk this long (the lines hardly ever change)
PRELOAD_WORKERS = 4         # downloads at once while preloading (the map in use goes first)
NATIONAL_SPAN = 680         # from this span up, the map pieces for the whole country are preloaded,
REGION_SPAN = 340           # from this one the region around home, below it the map at home
GRID_BYTES = 128 * 1024 * 1024             # mosaic pictures kept (on their own lon/lat grid)


def pmap(fn, items, workers=4):
    """map() on daemon threads, in order (daemon so quitting never waits for a download)."""
    items = list(items)
    out = [None] * len(items)
    nxt = [0]
    lock = threading.Lock()

    def run():
        while True:
            with lock:
                i = nxt[0]
                nxt[0] += 1
            if i >= len(items):
                return
            try:
                out[i] = fn(items[i])
            except Exception as e:  # keep going; raised once every item is done
                out[i] = _Raised(e)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(max(1, min(workers, len(items))))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for r in out:
        if isinstance(r, _Raised):
            raise r.error
    return out   # an exception fn returned (rather than raised) is the caller's to look at


class _Raised:
    __slots__ = ("error",)

    def __init__(self, error):
        self.error = error


def merc(lat, lon):
    lat = max(-85.0, min(85.0, lat))
    return math.radians(lon) * R, math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R


def inv_merc(x, y):
    return math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2), math.degrees(x / R)


MAP_ROLES = ("map_top", "map_bot", "map_water", "map_county", "map_road", "map_state", "map_glow", "map_tint")
MAP_COLORS = ((7, 14, 58), (16, 32, 104), (30, 56, 150), (78, 104, 186), (176, 62, 80), (214, 222, 250),
              (110, 130, 230), (120, 130, 175))


def _scale(rgb, k):
    return tuple(max(0, min(255, int(c * f))) for c, f in zip(rgb, k))


def _fsize(view, size):
    """A font size for map text at the chosen text size (Settings > Radar > Map)."""
    k = {"small": 0.85, "large": 1.25}.get(view.opt("text", "normal"), 1.0)
    return max(8, int(round(size * k)))


# the credits their providers ask to keep on the map wherever their tiles or radar show
# (OpenStreetMap's attribution guidelines, RainViewer's terms): they stay with Settings > Radar >
# Map credit off and show on the small maps too, in their short form where the long one won't fit
REQUIRED_CREDITS = {"© OpenStreetMap contributors": "© OpenStreetMap", "RainViewer": "RainViewer"}


def required_credits(parts):
    """Of a map's credits (its background's and its radar's, each a comma-separated list), the
    ones that must stay on it."""
    out = []
    for part in parts:
        for piece in str(part or "").split(", "):
            if piece in REQUIRED_CREDITS and piece not in out:
                out.append(piece)
    return out


def credit_text(pieces, short=False, ascii_only=False):
    """A map credit's words: the pieces with · between them (their short forms if short)."""
    pieces = [REQUIRED_CREDITS.get(p, p) if short else p for p in pieces]
    text = " · ".join(pieces)
    return text.replace("©", "(c)").replace(" · ", " - ") if ascii_only else text

class View:
    """What to draw: center, width in miles, output size in pixels and how
    tall each pixel is relative to its width (2.0 for one-pixel-per-cell ASCII).

    rot turns the map: the compass direction at the top of the picture, in degrees
    clockwise from north. style holds drawing choices that don't change the data:
    text size, attribution, layer order and hidden layers, warning types and colors..."""

    def __init__(self, lat, lon, span_mi, w, h, yscale=1.0, mode="pixels", layer="reflectivity",
                 basemap="classic", frames=8, step=10, labels=True, stations=True, warnings=True, mini=False,
                 imperial=True, source="mosaic", site=None, product="ref", tilt=0, smooth=True, cells=True,
                 min_dbz=5.0, opacity=100, home=None, layers=(), mapcolors=None, loop_min=None, end=None,
                 rf=False, past=True, fcst=True, rot=0.0, style=None):
        self.lat, self.lon, self.span_mi = lat, lon, span_mi
        self.w, self.h, self.yscale = max(8, int(w)), max(6, int(h)), yscale
        self.mode, self.layer, self.basemap = mode, layer, basemap
        self.frames, self.step = max(1, int(frames)), max(2, int(step))
        self.labels, self.stations, self.warnings, self.mini = labels, stations, warnings, mini
        self.imperial = imperial
        self.source = "site" if source == "site" and site else "mosaic"
        self.site, self.product, self.tilt = site, product, int(tilt or 0)
        self.smooth, self.cells, self.min_dbz, self.opacity = smooth, cells, min_dbz, opacity
        self.home = home or (lat, lon)
        self.layers = tuple(sorted(layers or ()))   # extra layers: range, sites, markers, placefiles
        self.loop_min = int(loop_min) if loop_min else None   # loop length (site radar); None = newest frames
        self.end = float(end) if end else None      # archive view: the loop ends here (epoch); None = live
        self.rf = bool(rf)                          # show range folding while smoothing
        self.past, self.fcst = bool(past), bool(fcst)   # storm tracks: past and forecast
        self.rot = round(float(rot or 0.0) % 360.0, 1)
        self.style = tuple(sorted((style or {}).items()))
        self._style = dict(self.style)
        # the map's colors follow the theme: (top, bottom, water, counties, roads, states, glow, tile tint)
        self.mapcolors = tuple(tuple(c) for c in (mapcolors or MAP_COLORS))
        self.cx, self.cy = merc(lat, lon)
        mpp = span_mi * 1609.344 / self.w / max(0.2, math.cos(math.radians(lat)))
        self.mpp = 2.0 ** (round(math.log2(mpp) * SCALE_STEPS) / SCALE_STEPS)   # within 1.1% of span_mi
        self.mpp_y = self.mpp * yscale
        self.mi_per_px = span_mi / self.w
        self._extents()

    def _extents(self):
        a = math.radians(self.rot)
        self._cos, self._sin = math.cos(a), math.sin(a)
        hw, hh = self.w / 2 * self.mpp, self.h / 2 * self.mpp_y
        if self.rot:   # what the turned picture covers, as a north-up box
            ex = hw * abs(self._cos) + hh * abs(self._sin)
            ey = hw * abs(self._sin) + hh * abs(self._cos)
        else:
            ex, ey = hw, hh
        self.x0, self.x1 = self.cx - ex, self.cx + ex
        self.y0, self.y1 = self.cy - ey, self.cy + ey

    def opt(self, name, default=None):
        return self._style.get(name, default)

    def shows(self, layer):
        """False when the Layers card hides this layer in this pane."""
        return layer not in self._style.get("hide", ())

    def key(self):
        return (round(self.lat, 4), round(self.lon, 4), self.span_mi, self.w, self.h, round(self.yscale, 3),
                self.mode, self.layer, self.basemap, self.frames, self.step, self.labels, self.stations,
                self.warnings, self.mini, self.imperial, self.source, self.site, self.product, self.tilt,
                self.smooth, self.cells, self.min_dbz, self.opacity,
                (round(self.home[0], 4), round(self.home[1], 4)), self.layers, self.mapcolors, self.loop_min,
                self.end, self.rf, self.past, self.fcst, self.rot, self.style)

    def family(self):
        """The same map at any size (used to show the old picture while a resize settles)."""
        return (round(self.lat, 4), round(self.lon, 4), self.span_mi, self.mode, self.layer, self.basemap,
                self.mini, self.source, self.site, self.product, self.tilt, self.end, self.rot)

    def kind(self):
        """Everything but where and when the map is (its center, area, turn, radar site and
        archive time): a newer view of the same kind takes an older one's place in its pane."""
        return (self.w, self.h, round(self.yscale, 3), self.mode, self.layer, self.basemap, self.frames,
                self.step, self.labels, self.stations, self.warnings, self.mini, self.imperial, self.source,
                self.product, self.tilt, self.smooth, self.cells, self.min_dbz, self.opacity, self.layers,
                self.mapcolors, self.loop_min, self.rf, self.past, self.fcst, self.style)

    def look(self):
        """Everything but where the map is and which radar shows it: a picture with the same
        look can stand in for this one, moved, zoomed and turned, while this one is drawn
        (also when the map moved on to the next radar)."""
        return (self.w, self.h, round(self.yscale, 3), self.mode, self.layer, self.basemap, self.mini, self.source,
                self.product, self.tilt, self.end, self.mapcolors, self.loop_min)

    def zoomed(self, f):
        """This view zoomed out f times (in: f < 1), about its center: what to fetch ahead."""
        v = copy.copy(self)
        v.span_mi = self.span_mi * f
        v.mpp = 2.0 ** (round(math.log2(self.mpp * f) * SCALE_STEPS) / SCALE_STEPS)
        v.mpp_y = v.mpp * v.yscale
        v.mi_per_px = v.span_mi / v.w
        v._extents()
        return v

    def temp_text(self, tc):
        """A station's temperature on the map: degrees marked, so it can't read as a count
        or a reflectivity."""
        return f"{tc * 9 / 5 + 32:.0f}°" if self.imperial else f"{tc:.0f}°"

    def geo_key(self):
        """Where and how big: what the radar data layers depend on."""
        return (round(self.lat, 4), round(self.lon, 4), self.span_mi, self.w, self.h, self.yscale, self.rot)

    def base_key(self):
        """The map underneath: the geography plus its style and colors."""
        return self.geo_key() + (self.basemap, self.mapcolors, self.opt("mapurl", ""))

    def bbox(self):
        return f"{self.x0:.1f},{self.y0:.1f},{self.x1:.1f},{self.y1:.1f}"

    def px_to_merc(self, px, py):
        dx, dy = (px - self.w / 2) * self.mpp, (self.h / 2 - py) * self.mpp_y
        if self.rot:
            dx, dy = self._cos * dx + self._sin * dy, -self._sin * dx + self._cos * dy
        return self.cx + dx, self.cy + dy

    def merc_to_px(self, x, y):
        dx, dy = x - self.cx, y - self.cy
        if self.rot:
            dx, dy = self._cos * dx - self._sin * dy, self._sin * dx + self._cos * dy
        return self.w / 2 + dx / self.mpp, self.h / 2 - dy / self.mpp_y

    def to_px(self, lat, lon):
        return self.merc_to_px(*merc(lat, lon))

    def from_px(self, px, py):
        return inv_merc(*self.px_to_merc(px, py))

    def screen_angle(self, bearing):
        """A compass bearing as an angle on the picture (radians, clockwise from up)."""
        return math.radians((bearing or 0.0) - self.rot)

    def lonlat_bounds(self):
        la0, lo0 = inv_merc(self.x0, self.y0)
        la1, lo1 = inv_merc(self.x1, self.y1)
        return lo0, la0, lo1, la1

    def in_conus(self):
        return CONUS[0] <= self.lon <= CONUS[2] and CONUS[1] <= self.lat <= CONUS[3]

    def upright(self):
        """This view with north up (the same size)."""
        if not self.rot:
            return self
        out = copy.copy(self)
        out.rot = 0.0
        out._extents()
        return out

    def carrier(self):
        """The north-up view a turned map is cut from: the same center and scale, big enough
        for any angle, so turning the map reuses the background and mosaic pictures."""
        if not self.rot:
            return self
        out = copy.copy(self)
        r = math.hypot(self.w / 2.0, self.h / 2.0 * self.yscale)
        out.w = int(math.ceil(2 * r)) + 2
        out.h = int(math.ceil(2 * r / self.yscale)) + 2
        out.span_mi = self.span_mi * out.w / self.w
        out.rot = 0.0
        out._extents()
        return out

    def affine_to(self, other):
        """Image.transform AFFINE data: for each pixel of this view, where it is in `other`."""
        (x0, y0), (x1, y1), (x2, y2) = [other.merc_to_px(*self.px_to_merc(x, y))
                                        for x, y in ((0, 0), (self.w, 0), (0, self.h))]
        return ((x1 - x0) / self.w, (x2 - x0) / self.h, x0, (y1 - y0) / self.w, (y2 - y0) / self.h, y0)

    def turn(self, img, src, smooth=True, fill=None):
        """A picture drawn for view `src` (its carrier, or an older view) as this view sees it;
        fill: the color where it has nothing (clear, or black)."""
        if src is self or img is None:
            return img
        kw = {}
        if fill is not None:
            kw["fillcolor"] = tuple(fill[:3]) + ((255,) if img.mode == "RGBA" else ())
        return img.transform((self.w, self.h), gfx.AFFINE, self.affine_to(src),
                             gfx.BILINEAR if smooth else gfx.NEAREST, **kw)


class _Superseded(Exception):
    """The map moved on while this picture was drawn: it is dropped."""


def _never():
    return False


class Result:
    def __init__(self, view):
        self.view = view
        self.gone = _never        # True once a newer view took this one's place (the build stops)
        self.frames = []          # [(epoch, PIL image)]
        self.labels = []          # [(name, px, py)]
        self.temps = []           # [(px, py, temp_c, id)]
        self.marker = view.to_px(*view.home)
        self.analysis = {}
        self.radar_src = ""
        self.base_src = ""
        self.base = None          # the map alone (ascii mode only)
        self.sat = False
        self.notes = []
        self.built_at = 0.0
        self.version = 0
        self.sig = ""             # changes only when the picture itself changes
        self.warn_boxes = []      # [(name, rgb, px, py)] label anchor for polygons
        self.l3_frames = []       # decoded Level 3 product behind each frame (site radar)
        self.site = None          # {id, name, lat, lon, ...} of the radar shown
        self.product = None       # nexrad.Product shown
        self.table = None         # palettes.ColorTable used
        self.cells = []           # storm cells with tracks, hail, meso, TVS (site radar)
        self.marks = []           # [(px, py, char, rgb, label)] storm symbols for text modes
        self.hover = []           # placefile items with hover text (see placefile.hover_at)
        self.site_marks = []      # [(site id, px, py)] radar sites drawn on the map
        self.scan = {}            # VCP, mode, elevation, times of the newest scan
        self.meso = []            # mesocyclone detections [{lat, lon, r_km, kind}]
        self.tvs = []             # tornado vortex signatures [{lat, lon, kind}]
        self.l2 = {}              # Level 2: {angles, vcp, volumes} of the newest volume
        self.scans = []           # [(time, source, url or key, bytes)] behind each frame (Radar data card)
        self.warn_hits = {}       # frame time (None: every frame) -> [(outline in pixels, warning)] for hover
        self.warn_src = {}        # {list, timed}: the warnings drawn
        self.north = None         # the north arrow's box on a turned map
        self.preview = False      # a moved older picture standing in while this one is drawn
        self.unfilled = False     # (a preview) its empty edge awaits the map from pieces here
        self.empty = False        # no radar scans to show: the map alone (the last note says why)
        self.stamp_box = None     # the time card's box (pixels)
        self.attrib_box = None    # the map credit's box (pixels)
        self.patches = []         # [(box, the map under it)]: a moved picture redraws its time card and credit
        self.file = None          # an opened file: {path, name, kind, site, lat, lon, time, product}
        self.grids = []           # the mosaic behind each frame on its own grid (hover reads dBZ from it)
        self.levels = {}          # time -> the mosaic's levels in the picture (the nowcast reads them once)
        self.base_waiting = []    # map pieces still downloading when this was drawn
        self.base_have = 0        # map pieces drawn (the picture changes when more come)
        self.grid_ahead = None    # (source, layer, newest time, grid, levels, url_of): the mosaic to fetch ahead

    def nbytes(self):
        return sum(img.size[0] * img.size[1] * 3 for _t, img in self.frames)

    def l3_at(self, idx):
        if not self.l3_frames:
            return None
        return self.l3_frames[max(0, min(len(self.l3_frames) - 1, idx))]


# ----------------------------------------------------------------------------
# intensity from radar colors
# ----------------------------------------------------------------------------

INTENSITY = [(0, "none"), (15, "very light"), (25, "light"), (35, "moderate"), (45, "heavy"),
             (53, "very heavy"), (62, "intense"), (70, "extreme")]
_dbz_cache = {}


def color_dbz(rgb):
    """Approximate reflectivity (dBZ) of a radar color (NWS-style palettes)."""
    hit = _dbz_cache.get(rgb)
    if hit is not None:
        return hit
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    v, s = mx, (mx - mn) / mx if mx else 0
    if mx == mn:
        h = 0.0
    elif mx == r:
        h = (60 * ((g - b) / (mx - mn)) + 360) % 360
    elif mx == g:
        h = 60 * ((b - r) / (mx - mn)) + 120
    else:
        h = 60 * ((r - g) / (mx - mn)) + 240
    if s < 0.22:
        dbz = 72 if v > 0.9 else 5
    elif 180 <= h < 260:
        dbz = 12 + (1 - v) * 8 if s > 0.35 else 10
    elif 150 <= h < 180:
        dbz = 18
    elif 85 <= h < 150:
        dbz = 22 + (1 - v) * 14          # bright green ~22, dark green ~35
    elif 70 <= h < 85:
        dbz = 35
    elif 45 <= h < 70:
        dbz = 38 + (1 - v) * 4
    elif 18 <= h < 45:
        dbz = 44 + (45 - h) / 27 * 5
    elif h < 18 or h >= 345:
        dbz = 52 + (1 - v) * 10
    elif 260 <= h < 345:
        dbz = 64 if h > 290 else 68
    else:
        dbz = 20
    _dbz_cache[rgb] = dbz
    return dbz


def intensity_word(dbz):
    word = "none"
    for lim, name in INTENSITY:
        if dbz >= lim:
            word = name
    return word


def precip_word(dbz, snowy=False):
    base = intensity_word(dbz)
    if dbz >= 55:
        return "strong storms, possible hail"
    if dbz >= 45:
        return "heavy " + ("snow" if snowy else "rain") + (" and thunderstorms" if dbz >= 50 else "")
    return f"{base} {'snow' if snowy else 'rain'}"


def _despeckle(m):
    """Drop lone wet pixels (fewer than two wet neighbours) from a small dBZ map."""
    w, h = m.size
    wet = gfx.Image.new("L", (w + 2, h + 2), 0)   # padded: the filter skips the outermost pixels
    wet.paste(m.point(lambda v: 255 if v else 0), (1, 1))
    near = wet.filter(gfx.ImageFilter.Kernel((3, 3), [1] * 9, scale=9)).crop((1, 1, w + 1, h + 1))
    keep = near.point(lambda v: 255 if v >= 84 else 0)   # mean of the 3x3 block: 3+ of 9 wet
    return gfx.ImageChops.darker(m, keep)


def dbz_map(img, maxdim=200):
    """RGBA radar image -> (small 'L' image of dBZ (0-80), scale factor)."""
    w, h = img.size
    f = min(1.0, maxdim / max(w, h))
    small = img.resize((max(1, int(w * f)), max(1, int(h * f))), gfx.NEAREST) if f < 1 else img
    px = small.load()
    sw, sh = small.size
    out = gfx.Image.new("L", (sw, sh), 0)
    op = out.load()
    for y in range(sh):
        for x in range(sw):
            p = px[x, y]
            if p[3] > 100:
                op[x, y] = int(color_dbz(p[:3]))
    return out, f


# ----------------------------------------------------------------------------
# national mosaics on their own lon/lat grid
# ----------------------------------------------------------------------------

# (west, north, cell size in degrees, columns, rows) of each mosaic's grid
MRMS_GRID = (-130.0, 55.0, 0.01, 7000, 3500)     # NOAA MRMS (opengeo)
IEM_GRID = (-126.0, 50.0, 0.005, 12000, 5400)    # IEM NEXRAD composite

# MRMS reflectivity colours back to dBZ: the ramp the layer is drawn with (its legend up to
# 37.5 dBZ and above 52, and the colours its pictures carry in between), read in 0.5 dBZ steps.
_MRMS_RAMP = ((-30.0, (141, 129, 127)), (-27.3, (141, 129, 127)), (-22.3, (151, 146, 84)),
              (-12.3, (210, 212, 180)), (-5.7, (167, 173, 180)), (-1.9, (143, 152, 180)), (3.5, (93, 114, 166)),
              (7.6, (68, 96, 160)), (12.6, (94, 174, 206)), (17.6, (81, 214, 159)), (22.6, (14, 213, 20)),
              (27.8, (11, 134, 15)), (32.5, (9, 95, 9)), (37.5, (255, 226, 0)), (42.5, (255, 177, 0)),
              (47.5, (255, 0, 0)), (48.0, (247, 0, 0)), (51.5, (193, 0, 0)), (52.0, (185, 0, 0)),
              (52.5, (162, 16, 17)), (57.4, (177, 0, 0)), (57.5, (255, 253, 255)), (62.4, (228, 119, 252)),
              (63.4, (232, 116, 253)), (67.4, (255, 117, 255)), (67.5, (171, 0, 252)), (72.4, (91, 0, 211)),
              (80.0, (91, 0, 211)))
_MRMS_STEPS = 221                                # -30 to 80 dBZ
_mrms_ref = []                                   # [(rgb, level)] of every step
_mrms_level = {}                                 # colour -> level, as read so far
_OPAQUE = [0] * 128 + [255] * 128
_ECHO = [0] + [255] * 255
_HOLE = [255] + list(range(1, 256))


def level_dbz(level):
    """dBZ of a mosaic level (as Level 3 reflectivity: 0 no echo, else 2 + 2 * (dBZ + 32))."""
    return (level - 2) / 2.0 - 32.0 if level and level >= 2 else None


_LEVEL_WET = [0] * 256       # level -> dBZ for the nowcast's wet map (18 dBZ and up)
for _lv in range(2, 256):
    _d = level_dbz(_lv)
    _LEVEL_WET[_lv] = min(80, int(_d)) if _d >= 18 else 0


def _ramp(d):
    pts = _MRMS_RAMP
    if d <= pts[0][0]:
        return pts[0][1]
    for (d0, c0), (d1, c1) in zip(pts, pts[1:]):
        if d <= d1:
            t = (d - d0) / (d1 - d0) if d1 > d0 else 1.0
            return tuple(int(round(a + (b - a) * t)) for a, b in zip(c0, c1))
    return pts[-1][1]


def _mrms_level_of(rgb):
    """The level of the step whose colour is nearest this one."""
    hit = _mrms_level.get(rgb)
    if hit is None:
        if not _mrms_ref:
            _mrms_ref.extend((_ramp(-30.0 + 0.5 * p), 6 + p) for p in range(_MRMS_STEPS))   # -30 dBZ is level 6
        hit = min(_mrms_ref, key=lambda e: sum((a - b) ** 2 for a, b in zip(e[0], rgb)))[1]
        if len(_mrms_level) < 20000:
            _mrms_level[rgb] = hit
    return hit


def mrms_levels(img):
    """An MRMS reflectivity picture (RGBA) as levels ('L'). Its pictures carry about 150 colours,
    so a palette of the picture's own colours (max coverage) holds each exactly."""
    idx = img.convert("RGB").quantize(colors=256, method=1)
    pal = idx.getpalette() or []
    lut = [_mrms_level_of(tuple(pal[3 * i:3 * i + 3])) if 3 * i + 2 < len(pal) else 0 for i in range(256)]
    lv = gfx.Image.frombytes("L", img.size, idx.tobytes()).point(lut)
    return gfx.ImageChops.darker(lv, img.getchannel("A").point(_OPAQUE))


class _GridLevels:
    """What palettes.lut needs to colour mosaic levels."""
    values = [None, None] + [level_dbz(i) for i in range(2, 256)]
    code = 0
    rf_level = None


class Grid:
    """A box of a national mosaic on its own lon/lat grid: levels ('L') or colours ('RGBA'),
    with the box's west and north edges and the cell size (degrees)."""
    __slots__ = ("img", "west", "north", "cell")

    def __init__(self, img, west, north, cell):
        self.img, self.west, self.north, self.cell = img, west, north, cell

    def nbytes(self):
        return self.img.size[0] * self.img.size[1] * len(self.img.getbands())

    def level_at(self, lat, lon):
        """The level of the cell holding this point (None off the box, or for colours)."""
        if self.img.mode != "L":
            return None
        x = int(math.floor((lon - self.west) / self.cell))
        y = int(math.floor((self.north - lat) / self.cell))
        if 0 <= x < self.img.size[0] and 0 <= y < self.img.size[1]:
            return self.img.getpixel((x, y))
        return None

    def mesh(self, view, strip=16):
        """MESH data drawing this box into a north-up view (the rows follow Mercator in strips)."""
        c0 = (math.degrees(view.x0 / R) - self.west) / self.cell
        c1 = (math.degrees(view.x1 / R) - self.west) / self.cell
        ys = list(range(0, view.h, strip)) + [view.h]
        rows = [(self.north - inv_merc(0.0, view.y1 - y * view.mpp_y)[0]) / self.cell for y in ys]
        return [((0, ys[k], view.w, ys[k + 1]), (c0, rows[k], c0, rows[k + 1], c1, rows[k + 1], c1, rows[k]))
                for k in range(len(ys) - 1)]

    def render(self, view, lut=None, smooth=True):
        """(RGBA picture for a north-up view, its levels or None). Smooth blends values, not
        colours: between echoes the values glide, and an echo's edge follows its cells' outline
        with the corners rounded (half the blend of echo and none) instead of stair steps."""
        size, mesh = (view.w, view.h), self.mesh(view)
        if not smooth:
            out = self.img.transform(size, gfx.MESH, mesh, gfx.NEAREST)
            return (nexrad.colorize(out, lut), out) if out.mode == "L" else (out, None)
        echo = self.img.point(_ECHO) if self.img.mode == "L" else self.img.getchannel("A").point(_OPAQUE)
        cover = echo.transform(size, gfx.MESH, mesh, gfx.BILINEAR)
        cpx = self.cell / max(1e-9, math.degrees((view.x1 - view.x0) / R) / view.w)   # a cell, in pixels
        if cpx >= 3:      # big cells: round the outline's corners too
            cover = cover.filter(gfx.ImageFilter.GaussianBlur(0.3 * cpx))
        cover = cover.point(_OPAQUE)
        if self.img.mode == "L":
            lv = self.img
            # cells without echo take their weakest neighbour's value, so edges don't fade to -32 dBZ
            weak = lv.point(_HOLE).filter(gfx.ImageFilter.MinFilter(3))
            vals = gfx.Image.composite(lv, weak, echo).transform(size, gfx.MESH, mesh, gfx.BILINEAR)
            levels = gfx.ImageChops.darker(vals, cover)
            return nexrad.colorize(levels, lut), levels
        # colours (precipitation type, other mosaics): blended with their alpha, the same outline
        out = self.img.convert("RGBa").transform(size, gfx.MESH, mesh, gfx.BILINEAR).convert("RGBA")
        out.putalpha(cover)
        return out, None


def grid_box(view, grid, margin=0.6):
    """What to fetch of a mosaic's grid for a north-up view: (k, cell size, box, need). The
    grid is thinned 2**k times (k = 0 unless the view's pixels are coarser than the cells);
    box (col0, row0, col1, row1) is the view and a margin (so the next pans and zooms find it
    here; less where that would pass 2048 cells), snapped to 64 cells so views near each other
    ask for the same box; need is the part the view itself covers. None off the grid."""
    west, north, cell0, cols0, rows0 = grid
    lo0, la0, lo1, la1 = view.lonlat_bounds()
    f = (lo1 - lo0) / max(1, view.w) / cell0
    k = 0 if f <= 1 else min(3, int(math.ceil(math.log2(f) - 1e-6)))
    cell = cell0 * 2 ** k
    cols, rows = cols0 >> k, rows0 >> k
    need = ((lo0 - west) / cell, (north - la1) / cell, (lo1 - west) / cell, (north - la0) / cell)
    if need[2] <= 0 or need[3] <= 0 or need[0] >= cols or need[1] >= rows:
        return None
    side = max(need[2] - need[0], need[3] - need[1])
    margin = min(margin, max(0.25, (2048 / max(1.0, side) - 1) / 2))
    mx, my = (need[2] - need[0]) * margin, (need[3] - need[1]) * margin
    if max(need[2] - need[0] + 2 * mx, need[3] - need[1] + 2 * my) > 3800:
        mx = my = 0.0
    box = (max(0, int(math.floor((need[0] - mx) / 64)) * 64), max(0, int(math.floor((need[1] - my) / 64)) * 64),
           min(cols, int(math.ceil((need[2] + mx) / 64)) * 64), min(rows, int(math.ceil((need[3] + my) / 64)) * 64))
    need = (max(0, int(math.floor(need[0]))), max(0, int(math.floor(need[1]))),
            min(cols, int(math.ceil(need[2]))), min(rows, int(math.ceil(need[3]))))
    return k, cell, box, need


def _grid_bbox(grid, cell, box):
    """A box of a mosaic's grid as a WMS bbox (west, south, east, north), its width and height."""
    west, north = grid[0], grid[1]
    return (f"{west + box[0] * cell:.3f},{north - box[3] * cell:.3f},"
            f"{west + box[2] * cell:.3f},{north - box[1] * cell:.3f}"), box[2] - box[0], box[3] - box[1]


class _Job:
    """fn(*args) on a daemon thread; result() waits for it and returns it (or raises its error)."""

    def __init__(self, fn, *args):
        self._out = (False, RuntimeError("not finished"))
        self._thread = threading.Thread(target=self._run, args=(fn, args), daemon=True)
        self._thread.start()

    def _run(self, fn, args):
        try:
            self._out = (True, fn(*args))
        except Exception as e:  # handed to whoever waits for it
            self._out = (False, e)

    def done(self):
        return not self._thread.is_alive()

    def wait(self, secs):
        """True once it's done (waiting at most secs)."""
        self._thread.join(secs)
        return self.done()

    def result(self):
        self._thread.join()
        ok, value = self._out
        if not ok:
            raise value
        return value


def _pieces(view, scale):
    """The map pieces under a north-up view at scale (1, or 2 for text pictures): the scale's
    step, the view's top-left pixel and size in the pieces' pixels, and the pieces' (i, j)."""
    q = int(round(math.log2(view.mpp / scale) * SCALE_STEPS))
    r = 2.0 ** (q / SCALE_STEPS)
    px0 = int(round((view.x0 + WORLD / 2) / r))
    py0 = int(round((WORLD / 2 - view.y1) / r))
    pw, ph = int(round(view.w * scale)), int(round(view.h * view.yscale * scale))
    rows = int(WORLD / (PIECE * r)) + 1
    ij = [(i, j) for i in range(px0 // PIECE, (px0 + pw - 1) // PIECE + 1)
          for j in range(max(0, py0 // PIECE), min(rows, (py0 + ph - 1) // PIECE + 1))]
    return q, px0, py0, pw, ph, ij


# ----------------------------------------------------------------------------
# the manager
# ----------------------------------------------------------------------------

class RadarManager:
    def __init__(self, store):
        self.store = store
        self.http = store.http
        self.lock = threading.Lock()
        self.frame_lock = threading.Lock()
        self.results = OrderedDict()
        self.building = {}                 # view key -> its kind (View.kind) while it's drawn
        self.newest = OrderedDict()        # view kind -> the key of the newest view of it asked for
        self.notify = None                 # called (from any thread) when there's something new to show
        self.gen = 0                       # bumped by invalidate()
        self.frame_cache = OrderedDict()   # url -> decoded RGBA frame
        self.frame_bytes = 0
        self.base_cache = OrderedDict()
        self.places_cache = OrderedDict()
        self.failed = {}                   # view key -> time of the last failed build
        self.first_seen = {}               # view key -> when it was first asked for
        self.version = 0
        self.status = ""
        self.last_error = ""
        self.refresh_s = 150
        self.retry_s = 60
        self.l3_lock = threading.Lock()
        # one radar scan drawn at a time: a drawing makes thousands of short calls into Pillow,
        # and several at once slow each other (and the app) down many times over
        self.render_lock = threading.Lock()
        self.l3_cache = OrderedDict()      # url -> decoded Level 3 product
        self._decoding = {}                # url -> Event: a scan being fetched and read right now
        self.l3_bytes = 0
        self.layer_cache = OrderedDict()   # (url, view, colours) -> RGBA radar layer
        self.analysis_cache = {}           # (view, scans) -> nowcast
        self.layer_bytes = 0
        self._sites, self._sites_t, self._sites_loading = [], 0.0, False
        self.avail = OrderedDict()         # (site, hour) -> AWIPS IDs with recent scans
        self.avail_loading = set()
        self.l2_index = OrderedDict()      # volume url/key -> {moment: [angles]}, vcp
        self.hold_until = 0.0              # no new pictures until then (the map is moving)
        self._deferred = {}                # kind -> (view, model) held back: started once the map rests
        self._resume_at = 0.0              # when the timer that starts them goes off
        self._preview = None               # (view key, Result) shown while that view is drawn
        self._standin = None               # (view key, the map from pieces here) filling a preview's edges
        self._standin_want = None          # the view a stand-in map is wanted for next
        self._file = None                  # ((path, (size, mtime)), bytes) of the radar file open
        self.opened = []                   # the warnings of an opened warning text (Open file)
        # the map's lines in pieces (see _basemap): key -> 'L' ink, or None for a blank piece
        self.piece_lock = threading.Lock()
        self.piece_ready = threading.Condition(self.piece_lock)
        self.pieces = OrderedDict()
        self.piece_bytes = 0
        self.piece_queue = []              # [(key, url, urgent, owner)] waiting, most wanted first
        self.piece_busy = set()            # keys queued or downloading
        self.piece_failed = {}             # key -> when its download failed
        self.piece_error = ""
        self.piece_workers = 0
        self.piece_scales = {}             # (service, layers, dpi) -> scale steps with pieces here
        self.grid_lock = threading.Lock()
        self.grids = OrderedDict()         # (source, layer, time, k, box) -> Grid of a national mosaic
        self.grid_bytes = 0
        self._warm_queue = []              # views whose radar's newest scan to fetch ahead (newest last)
        self._warm_busy = False
        self._warm_first = None            # where a zoom is heading: fetched before the queue
        self._warmed = OrderedDict()       # (site, product, tilt, loop) -> when it was fetched ahead
        self._avail_wait = False           # an availability check waits for the map to rest
        self.place_index = None            # every named place [(x, y, name, lat, lon, area)], biggest first
        self._index_loading = False
        self.preload_state = {}            # {phase, done, total, started, finished}: the startup preload

    def cfg(self):
        return self.store.cfg_copy()

    def get(self, view, model):
        """The newest picture for this view (or the same map at another size while a
        resize settles); starts a background build when it's missing or old."""
        key = view.key()
        kind = view.kind()
        now = time.time()
        refresh = self.site_refresh_s() if view.source == "site" else self.refresh_s
        with self.lock:
            if self.newest.get(kind) != key:
                self.newest[kind] = key       # an older view of this pane's map is no longer drawn
                self.newest.move_to_end(kind)
                while len(self.newest) > 32:
                    self.newest.popitem(last=False)
            res = self.results.get(key)
            if res is not None:
                self.results.move_to_end(key)
            stale = res is None or now - res.built_at > refresh
            standin = None
            if res is None:
                fam = view.family()
                standin = next((r for r in reversed(self.results.values()) if r.view.family() == fam), None)
            start = stale and key not in self.building and now - self.failed.get(key, 0) > self.retry_s
            ahead = False
            if start and now < self.hold_until:
                # the map is being dragged, turned or zoomed: draw it once it settles
                start = False
                ahead = True
                self._deferred[kind] = (view, model)
                if self._resume_at < self.hold_until:      # one timer for the whole move
                    self._resume_at = self.hold_until + 0.02
                    self._later(self._resume_at - now, self._resume)
            if start and res is None and standin is not None:
                # probably a terminal resize in progress: wait until the size stops changing
                first = self.first_seen.setdefault(key, now)
                if now - first < 0.4:
                    start = False
                    self._later(0.45)
            if start and sum(1 for k, kd in self.building.items() if self.newest.get(kd, k) == k) >= 4:
                start = False                 # four maps at once at most (each pane has one); the next
                self._later(0.5)              # starts when one is done (a superseded one stops soon)
            if start:
                self.building[key] = kind
                self.first_seen.pop(key, None)
                snap = {k: model.get(k) for k in ("sbw", "sbw_all", "watches", "zcta", "loc", "stations",
                                                  "area_alerts", "placefiles", "markers")}
                snap["iem"] = self.store.get("iem_currents") or {}
                snap["opened"] = list(self.opened) if view.opt("opened", ()) else []
                threading.Thread(target=self._build, args=(view, snap, self.gen), daemon=True).start()
            if len(self.first_seen) > 50:
                self.first_seen.clear()
        if ahead:      # meanwhile the radar it'll show gets its newest scan here
            self.warm(view)
        if res is None and standin is None:
            standin = self.preview(view)
        return res if res is not None else standin

    def hold(self, secs=0.35):
        """The map is moving under the mouse or keys: new pictures wait until it rests."""
        self.hold_until = time.time() + secs

    def preview(self, view):
        """An older picture with the same look, moved, zoomed and turned to this view: shown
        at once while this view's own picture is drawn."""
        key = view.key()
        hit = self._preview
        if hit is not None and hit[0] == key:
            return hit[1]
        p = self._compose_preview(view)
        if p is not None:
            with self.lock:
                st = self._standin
                late = p.unfilled and st is not None and st[0] == key
                if not late:
                    self._preview = (key, p)
            if late:
                # the map from pieces came while this was drawn, too soon to fill the kept
                # picture: fill it now, or it would stay unfilled
                p = self._compose_preview(view, st) or p
                with self.lock:
                    self._preview = (key, p)
        return p

    def _compose_preview(self, view, standin=None):
        key = view.key()
        look = view.look()
        with self.lock:
            cands = [r for r in reversed(self.results.values())
                     if r.frames and not r.preview and r.view.look() == look]
        old = self._pick_preview(view, cands)
        if old is None:
            return None
        ov = old.view

        def move(px, py):
            return view.merc_to_px(*ov.px_to_merc(px, py))

        p = copy.copy(old)
        p.view, p.preview, p.built_at, p.unfilled = view, True, 0.0, False
        idx = max(0, min(len(old.frames) - 1, getattr(old, "shown", len(old.frames) - 1)))
        t, img = old.frames[idx]
        smooth = view.mode == "pixels"
        if smooth and old.patches:     # the time card, north arrow and credit stay put: drawn again below
            img = img.copy()
            for box, patch in old.patches:
                img.paste(patch, box[:2])
        frame = view.turn(img, ov, smooth, fill=view.mapcolors[1])
        filled = False
        if view.mode != "ascii" and not self._covers(ov, view):
            # the old picture leaves part of this view empty: fill it with the map from pieces here
            # (not in text mode, which tells echoes from the map by the plain map in p.base)
            st = standin or self._standin
            if st is not None and st[0] == key:
                cover = gfx.Image.new("L", (ov.w, ov.h), 255).transform(
                    (view.w, view.h), gfx.AFFINE, view.affine_to(ov), gfx.NEAREST, fillcolor=0)
                frame = gfx.Image.composite(frame.convert("RGB"), st[1].convert("RGB"), cover)
                filled = True
            else:
                p.unfilled = True
                self._want_standin(view)
        p.base = view.turn(old.base, ov, False, fill=view.mapcolors[1]) if old.base is not None else None
        p.l3_frames = old.l3_frames[idx:idx + 1] if old.l3_frames else []
        p.labels = [(n, *move(x, y), a) for n, x, y, a in old.labels]
        p.temps = [(*move(x, y), tc, sid) for x, y, tc, sid in old.temps]
        p.marks = [(*move(x, y), ch, rgb, lab) for x, y, ch, rgb, lab in old.marks if lab != "N"]
        p.site_marks = [(sid, *move(x, y)) for sid, x, y in old.site_marks]
        p.marker = view.to_px(*self.focus(view))
        p.warn_boxes, p.hover, p.warn_hits, p.north = [], [], {}, None
        p.patches, p.stamp_box, p.attrib_box = [], None, None
        if ov.site != view.site:
            # the map moved on to another radar: the old one's scan and storms aren't this one's
            p.site = self.site_info(view.site) if view.site else None
            p.scan, p.scans, p.l2, p.l3_frames, p.analysis = {}, [], {}, [], {}
            p.cells, p.meso, p.tvs, p.marks = [], [], [], []
        self.compass(view, p, smooth)
        if smooth:
            frame = frame.convert("RGBA")
            self._compass_draw(frame, view, p)
            self._stamp_time(frame, t, view, p)
            self._attribution(frame, view, p)
            frame = frame.convert("RGB")
        p.frames = [(t, frame)]
        p.sig = hashlib.md5(repr((old.sig, key, filled)).encode()).hexdigest()[:16]
        return p

    @staticmethod
    def _pick_preview(view, cands):
        """Which older picture stands in (cands: newest first): one showing at least a quarter
        of this view, the nearest in scale, from the same radar, the newest; else the newest."""
        best, best_score = None, None
        for n, r in enumerate(cands):
            ov = r.view
            ix = max(0.0, min(ov.x1, view.x1) - max(ov.x0, view.x0))
            iy = max(0.0, min(ov.y1, view.y1) - max(ov.y0, view.y0))
            cover = ix * iy / max(1.0, (view.x1 - view.x0) * (view.y1 - view.y0))
            near = round(abs(math.log2(max(1e-9, ov.mpp) / max(1e-9, view.mpp)))) if cover >= 0.25 else 0
            score = (cover < 0.25, near, ov.site != view.site, n)
            if best_score is None or score < best_score:
                best, best_score = r, score
        return best

    @staticmethod
    def _covers(old, view):
        """True when a picture of view `old` covers all of `view`."""
        pts = [old.merc_to_px(*view.px_to_merc(x, y)) for x, y in ((0, 0), (view.w, 0), (0, view.h), (view.w, view.h))]
        return all(-0.5 <= x <= old.w + 0.5 and -0.5 <= y <= old.h + 0.5 for x, y in pts)

    def _want_standin(self, view):
        """Draw the map for this view from the pieces here, on a thread (the newest view wins)."""
        if view.basemap not in ("classic", "plain"):
            return
        with self.lock:
            busy = self._standin_want is not None
            self._standin_want = view
        if not busy:
            threading.Thread(target=self._standin_worker, daemon=True).start()

    def _standin_worker(self):
        while True:
            with self.lock:
                view = self._standin_want
            try:
                img = self._standin_map(view)
            except Exception:  # a stand-in is only a nicety
                img = None
            key = view.key()
            with self.lock:
                shown = self._preview is not None and self._preview[0] == key and key not in self.results
            p = None
            if img is not None and shown:
                # the preview on screen again, filled: drawn here rather than on the app's thread
                try:
                    p = self._compose_preview(view, (key, img))
                except Exception:  # a stand-in is only a nicety
                    p = None
            with self.lock:
                if img is not None:
                    self._standin = (key, img)
                    if self._preview is not None and self._preview[0] == key:
                        # filled (or, if that failed, drawn again filled by whoever asks next)
                        self._preview = (key, p) if p is not None else None
                    self.version += 1
                done = self._standin_want is view
                if done:
                    self._standin_want = None
            if img is not None:
                self._ping()
            if done:
                return

    def _standin_map(self, view):
        """The map for a view from the pieces already here (any scale), or None: no downloads."""
        car = view.carrier()
        small = car.mode != "pixels"
        q, px0, py0, pw, ph, ij = _pieces(car, 2 if small else 1)
        lines = self._map_lines(car, small)
        with self.piece_lock:
            if not any(self.piece_scales.get((svc, lay, dpi)) for svc, lay, dpi, *_r in lines):
                return None
        h = car.h
        top, bot = car.mapcolors[0], car.mapcolors[1]
        grad = gfx.Image.new("RGBA", (1, h))
        grad.putdata([blend(top, bot, y / max(1, h - 1)) + (255,) for y in range(h)])
        img = grad.resize((car.w, h), gfx.NEAREST)
        for svc, lay, dpi, rgb, strength, glow in lines:
            ink = self._stitch(car, (svc, lay, dpi), q, px0, py0, pw, ph, ij)
            if glow:
                img.alpha_composite(self._tint(ink.filter(gfx.ImageFilter.MaxFilter(3)), car.mapcolors[6], 0.3))
            img.alpha_composite(self._tint(ink, rgb, strength))
        return view.turn(img, car, fill=car.mapcolors[1])

    def site_refresh_s(self):
        """Site radar checks for a new scan at the app's refresh interval."""
        cfg = self.store.cfg
        try:
            secs = int(float(cfg.get("refresh_seconds") or 30))
        except (TypeError, ValueError):
            secs = 30
        return max(15, min(600, secs))

    def _later(self, secs, fn=None):
        t = threading.Timer(secs, fn or self._poke)
        t.daemon = True
        t.start()

    def _resume(self):
        """The map has come to rest: the pictures held back start right away (rather than at the
        app's next drawing, a draw later), then the app is woken."""
        with self.lock:
            now = time.time()
            if now < self.hold_until:          # held again meanwhile: once more when it ends
                again = None
                if self._resume_at <= now + 0.01:      # (unless a later timer is set already)
                    self._resume_at = self.hold_until + 0.02
                    again = self._resume_at - now
                jobs = None
            else:
                jobs = [(v, m) for kind, (v, m) in self._deferred.items() if self.newest.get(kind) == v.key()]
                self._deferred.clear()
        if jobs is None:
            if again is not None:
                self._later(again, self._resume)
            return
        for view, model in jobs:
            try:
                self.get(view, model)
            except Exception as e:  # the app's next drawing asks again
                LOG.report("radar", "Radar", f"{type(e).__name__}: {e}")
        self._poke()

    def _poke(self):
        """Ask the app to draw again (a deferred build may be ready to start)."""
        with self.lock:
            self.version += 1
        self._ping()

    def busy(self):
        return bool(self.building)

    def _gone(self, key, kind):
        """True once a newer view of the same kind was asked for (the map moved on)."""
        return self.newest.get(kind, key) != key

    def _ping(self):
        """There is something new to show: wake the app, which may be waiting for a key."""
        fn = self.notify
        if fn is not None:
            try:
                fn()
            except Exception:  # a wake-up is only a nicety
                pass

    def invalidate(self):
        with self.lock:
            self.gen += 1          # a build already under way started from old data: it won't count as fresh
            self.failed.clear()
            for res in self.results.values():
                res.built_at = 0

    def _build(self, view, snap, gen=None):
        """gen: the invalidate() count when snap was taken. If it moves on while we build,
        the result is drawn but counts as stale, so the next frame builds it again."""
        key, kind = view.key(), view.kind()
        with self.lock:
            have = key in self.results
            gen = self.gen if gen is None else gen
        try:
            if not have and not view.mini and view.frames > 1:
                # A new map or product: show the newest scan right away, then the loop.
                self._build_once(view, snap, quick=True, gen=gen)
            if not self._gone(key, kind):
                self._build_once(view, snap, gen=gen)
        finally:
            with self.lock:
                self.building.pop(key, None)
                self.version += 1
            self._ping()

    def _build_once(self, view, snap, quick=False, gen=0):
        key, kind = view.key(), view.kind()

        def check():
            if self._gone(key, kind):
                raise _Superseded()
        late = None
        try:
            res = Result(view)
            res.marker = view.to_px(*self.focus(view))
            res.gone = lambda: self._gone(key, kind)
            cfg = self.cfg()
            tables = cfg.get("radar_tables") if isinstance(cfg.get("radar_tables"), dict) else {}
            palettes.configure(tables, lambda u: self.http.get_text(u, ttl=3600, disk_ttl=7 * 86400))
            car = view.carrier()          # a turned map is cut from a north-up one
            # the map, the places to label it with and the radar load at the same time
            self.status = "Loading radar…"
            mapjob = _Job(self._basemap, car, cfg, res, 0.8 if quick else 2.5, quick)
            placejob = _Job(self._places, view, cfg) if view.labels and view.shows("labels") else None
            nowjob = None
            if view.source == "site":
                celljob = None
                if not quick:      # the nowcast's scans come beside the loop's
                    nowjob = _Job(self._analyze_l3, view.upright(), cfg, res)
                if view.cells and not view.mini and not view.opt("file", ""):
                    if quick:      # the first picture doesn't wait for them: the last ones meanwhile
                        self._last_cells(view, res)
                    else:          # downloaded beside the scans
                        celljob = _Job(self._storm_cells, view, cfg, res)
                frames = self._site_frames(view, cfg, res, limit=1 if quick else None)
                if celljob is not None and not celljob.wait(CELLS_WAIT_S):
                    # a slow storm-cell server doesn't hold the loop back: the last cells meanwhile,
                    # and the picture is drawn again once they come
                    late = celljob
                    self._last_cells(view, res)
                elif celljob is not None:
                    celljob.result()
            else:
                frames = self._radar_frames(car, cfg, res, limit=1 if quick else None)
                check()
                res.analysis = self._analyze(car, frames, snap, res.levels)
                res.levels = {}
                frames = [(t, view.turn(img, car)) for t, img in frames]
            check()
            self.status = "Loading map…"
            base = view.turn(mapjob.result(), car)
            check()
            res.empty = not frames
            times = [t for t, _ in frames]
            sat = {}
            if view.layer in ("satellite", "radar+sat"):
                sat = {t: view.turn(img, car) for t, img in self._satellite(car, cfg, res, times).items()}
            cw, ch = self._metrics(view)
            mx, my = res.marker
            rr = 8 if view.mode == "pixels" else 0.9
            boxes = [(mx - rr * (1 if view.mode == "pixels" else cw), my - rr * (1 if view.mode == "pixels" else ch),
                      mx + rr * (1 if view.mode == "pixels" else cw), my + rr * (1 if view.mode == "pixels" else ch))]
            if placejob is not None:
                # the first picture after a move doesn't wait for place names: it shows those here
                held = quick and not placejob.done()
                if not held:
                    placejob.result()
                res.labels = self._place_labels(view, cfg, boxes, held)
            if view.stations and view.shows("labels"):
                res.temps = self._station_temps(view, snap, boxes)
            if view.source == "site" and frames:
                if quick:   # the nowcast of the picture before, until this one's is worked out
                    res.analysis = self._last_analysis(view)
                else:
                    res.analysis = nowjob.result() if nowjob is not None else {}
                    if not res.analysis and res.l3_frames and view.product in ("ref", "cr"):
                        res.analysis = self._analyze_l3(view.upright(), cfg, res)   # from the scans shown
            pix = view.mode == "pixels"
            warns = self._frame_warnings(view, cfg, snap, times) if view.warnings else {"list": [], "timed": False}
            res.warn_src = warns
            groups = self._groups(view, snap, warns)
            sig = hashlib.md5()
            # the bottom: the map and every layer under the radar that never changes
            bottom = base
            first = 0
            if groups and groups[0][0] == "static":
                bottom = base.copy()
                self._draw_static(groups[0][1], bottom, view, snap, res, pix)
                first = 1
            res.base = bottom if view.mode == "ascii" else None   # text mode tells echoes from map by it
            statics = {}
            for gi, (kind, keys) in enumerate(groups[first:], first):
                if kind == "static":
                    img = gfx.Image.new("RGBA", (view.w, view.h), (0, 0, 0, 0))
                    self._draw_static(keys, img, view, snap, res, pix)
                    statics[gi] = img
                    sig.update(img.tobytes())
            composed = []
            for t, rimg in (frames or [(view.end or time.time(), None)]):
                check()
                img = bottom.copy()
                for gi in range(first, len(groups)):
                    kind, keys = groups[gi]
                    if kind == "static":
                        img.alpha_composite(statics[gi])
                    elif kind == "radar":
                        simg = sat.get(t) if t in sat else (next(iter(sat.values())) if sat and not frames else None)
                        if simg is not None:
                            img.alpha_composite(simg)
                        if rimg is not None and view.layer != "satellite":
                            img.alpha_composite(rimg)
                    else:
                        self._draw_frame(keys, img, view, snap, res, pix, t, times)
                if pix:
                    self._compass_draw(img, view, res)
                    self._stamp_time(img, t, view, res)
                    self._attribution(img, view, res)
                composed.append((t, img.convert("RGB")))
            if pix:
                for b in (res.stamp_box, res.north, res.attrib_box):
                    if b:
                        box = tuple(int(round(v)) for v in (max(0, b[0] - 1), max(0, b[1] - 1),
                                                            min(view.w, b[2] + 2), min(view.h, b[3] + 2)))
                        if box[2] > box[0] and box[3] > box[1]:
                            res.patches.append((box, bottom.crop(box).convert("RGB")))
            res.frames = composed
            res.built_at = time.time() if not quick else 0.0
            with self.lock:
                if self.gen != gen:
                    res.built_at = 0.0     # invalidated while building (a new warning): build again now
            sig.update(repr((key, res.labels, [(round(x), round(y), round(t, 1)) for x, y, t, _s in res.temps],
                             res.warn_boxes, res.radar_src, res.base_src, res.base_have,
                             [round(t) for t, _i in frames], res.marks,
                             sorted((k, len(v)) for k, v in res.warn_hits.items()))).encode())
            res.sig = sig.hexdigest()[:16]
            with self.lock:
                self.version += 1
                res.version = self.version
                self.results[key] = res
                self.failed.pop(key, None)
                total = sum(r.nbytes() for r in self.results.values())
                while len(self.results) > 1 and (len(self.results) > 8 or total > 160 * 1024 * 1024):
                    _k, gone = self.results.popitem(last=False)
                    total -= gone.nbytes()
            self.status = ""
            self.last_error = ""
            LOG.resolve("radar")
            if late is not None:
                threading.Thread(target=self._redraw_when_done, args=(key, res, late), daemon=True).start()
            if not quick:
                if res.base_waiting:
                    threading.Thread(target=self._redraw_when_pieces, args=(key, res, res.base_waiting),
                                     daemon=True).start()
                self._prefetch_ring(car, cfg)
                self._prefetch_grid(car, res)
        except _Superseded:
            self.status = ""            # the map moved on: the newer view's picture is drawn instead
        except Exception as e:  # keep the old result; report the problem; retry in a minute
            self.last_error = f"{type(e).__name__}: {e}"
            self.status = f"Radar problem: {e}"
            LOG.report("radar", "Radar map", self.last_error)
            with self.lock:
                self.failed[key] = time.time()
                old = self.results.get(key)
                if old:
                    old.built_at = time.time() - self.refresh_s + self.retry_s
        finally:
            with self.lock:
                self.version += 1
            self._ping()

    # -- layers ---------------------------------------------------------------------
    def _groups(self, view, snap, warns):
        """The layers over the map, bottom to top, as runs: ("static", keys) drawn once,
        ("frame", keys) drawn on each frame, ("radar", ["radar"])."""
        pfs = [pf.get("url") or "" for pf in snap.get("placefiles") or []] \
            if "placefiles" in view.layers and not view.mini else []
        order = layer_order(view.opt("order", ()), pfs, view.opt("above", True))
        timed_pf = {pf.get("url") or "" for pf in snap.get("placefiles") or [] if pf.get("timed")}
        parts = []
        for k in order:
            if not view.shows(k) or not self._wanted(view, k):
                continue
            if k == "radar":
                parts.append(("radar", k))
            elif k.startswith("warn:") and warns.get("timed"):
                parts.append(("frame", k))
            elif k.startswith("pf:"):
                parts.append(("static", k))
                if k[3:] in timed_pf:
                    parts.append(("frame", k))
            else:
                parts.append(("static", k))
        parts.append(("static", "compass"))
        groups = []
        for kind, k in parts:
            if groups and groups[-1][0] == kind and kind != "radar":
                groups[-1][1].append(k)
            else:
                groups.append((kind, [k]))
        return groups

    @staticmethod
    def _wanted(view, k):
        """The toolbox switches (every pane) and the mini maps' few layers."""
        if k.startswith("warn:"):
            opened = view.opt("opened", ())        # an opened warning text shows whatever its type
            return view.warnings and (k[5:] in view.opt("warn", SBW_PHEN) or (bool(opened) and k[5:] in opened[1]))
        if k == "watches":
            return view.warnings and view.opt("watches", True)
        if k == "labels":
            return view.labels or view.stations
        if k == "tracks":
            return view.source == "site" and view.cells and not view.mini
        if k == "range":
            return "range" in view.layers and view.source == "site"
        if k == "wire":
            return bool(view.opt("wire")) and view.source == "site" and view.mode == "pixels"
        if k in ("sites", "markers"):
            return k in view.layers
        if k.startswith("pf:"):
            return "placefiles" in view.layers and not view.mini
        return True

    def _draw_static(self, keys, img, view, snap, res, pix):
        d = gfx.ImageDraw.Draw(img, "RGBA")
        lw = 2 if pix and view.w > 500 else 1
        for k in keys:
            try:
                if k.startswith("warn:"):
                    self._draw_warnings(d, view, res, res.warn_src["list"], k[5:], None, pix, lw)
                elif k == "watches":
                    self._draw_watches(d, view, snap, pix, lw)
                elif k == "home":
                    self._draw_home(d, view, snap, res, pix, lw)
                elif k == "labels":
                    if pix:
                        self._draw_labels(d, view, res)
                elif k == "range":
                    self._draw_range(d, view, res, pix)
                elif k == "tracks":
                    self._draw_cells(d, view, res, pix)
                elif k == "wire":
                    self._draw_wire(d, view, res)
                elif k == "sites":
                    self._draw_sites(d, view, res, pix)
                elif k == "markers":
                    self._draw_markers(img, d, view, snap, res, pix)
                elif k.startswith("pf:"):
                    pf = next((p for p in snap.get("placefiles") or [] if (p.get("url") or "") == k[3:]), None)
                    if pf is not None:
                        placefile.draw(img, d, view, pf, res, pix, self.http)
                elif k == "compass":
                    self.compass(view, res, pix)
            except Exception as e:   # one bad layer must never break the radar
                res.notes.append(f"{layer_name(k, snap)}: {type(e).__name__}: {e}")

    def _draw_frame(self, keys, img, view, snap, res, pix, t, times):
        # drawn on a clear layer laid over the frame, as the static layers are: drawing straight
        # on the (opaque) frame would set each pixel's alpha instead of blending, and a warning's
        # see-through fill would come out solid
        layer = gfx.Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = gfx.ImageDraw.Draw(layer, "RGBA")
        lw = 2 if pix and view.w > 500 else 1
        t_last = max(times) if times else t
        for k in keys:
            try:
                if k.startswith("warn:"):
                    self._draw_warnings(d, view, res, res.warn_src["list"], k[5:], (t, t_last), pix, lw)
                elif k.startswith("pf:"):
                    pf = next((p for p in snap.get("placefiles") or [] if (p.get("url") or "") == k[3:]), None)
                    if pf is not None:
                        placefile.draw(layer, d, view, pf, res, pix, self.http, at_time=t)
            except Exception as e:
                res.notes.append(f"{layer_name(k, snap)}: {type(e).__name__}: {e}")
        img.alpha_composite(layer)

    def _frame_warnings(self, view, cfg, snap, times):
        """The storm-based warnings to draw. In a loop (and the archive) each frame shows the
        ones in effect at its time, from the Iowa Environmental Mesonet's archive; those over
        by the loop's end are drawn dimmed. Otherwise: the ones in effect now."""
        end = view.end
        if end is None and view.opt("file", "") and times:
            end = max(times)                   # an opened file: the warnings of its own time
        opened = list(snap.get("opened") or [])  # an opened warning text: drawn whatever the time
        mine = {w.get("id") for w in opened}
        cur = [w for w in storm_warnings(snap) if w.get("id") not in mine] if end is None else []
        if view.mini or not S.enabled(cfg, "iem") or not times or (end is None and len(times) < 2):
            return {"list": cur + opened, "timed": False}
        from .model import build_sbw
        archive = end is not None
        base = S.url(cfg, "iem")
        url = self._warn_url(cfg, times)
        try:
            j = self.http.get_json(url, ttl=86400 if archive else 120, disk_ttl=86400 * 7 if archive else 0,
                                   min_age=60)
        except ApiError as e:
            if archive:
                self._note_once(f"past warnings: {e}")
            return {"list": cur + opened, "timed": False}
        for f in (j or {}).get("features") or []:
            p = f.get("properties") or {}
            for a, b in (("utc_expire", "expire_utc"), ("utc_issue", "issue"), ("utc_polygon_begin", "polygon_begin"),
                         ("utc_polygon_end", "polygon_end")):
                if p.get(a) and not p.get(b):
                    p[b] = p[a]
        loc = {"lat": view.home[0], "lon": view.home[1]}
        past = [w for w in build_sbw(j, loc, radius_mi=10 ** 6, keep_expired=True) if w["phen"] in SBW_PHEN
                and w.get("sig") == "W"]
        tags = {}
        if archive:   # the impact tags of the ones in effect at the end (the interval list has none)
            try:
                jt = self.http.get_json(f"{base}/geojson/sbw.geojson?ts="
                                        f"{time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(int(end)))}",
                                        ttl=86400, disk_ttl=86400 * 7, min_age=60)
                tags = {w["id"]: w for w in build_sbw(jt, loc, radius_mi=10 ** 6, keep_expired=True)}
            except ApiError:
                pass
        for w in cur:
            tags[w.get("id")] = w
        lo0, la0, lo1, la1 = view.lonlat_bounds()
        out = []
        for w in past:
            bb = w.get("bbox")
            if bb and (bb[2] < lo0 or bb[0] > lo1 or bb[3] < la0 or bb[1] > la1):
                continue
            t = tags.get(w["id"])
            if t is not None:
                w = dict(w, **{k: t.get(k) for k in ("tornado", "damage", "emergency", "pds", "wind", "hail",
                                                       "flood_damage", "squall", "windthreat", "hailthreat")})
            out.append(w)
        have = {w["id"] for w in out}
        out += [w for w in cur if w.get("id") not in have or not w.get("begin")]
        return {"list": [w for w in out if w.get("id") not in mine] + opened, "timed": True}

    @staticmethod
    def _warn_url(cfg, times):
        """The address of the storm-based warnings in effect while these frames were scanned."""
        t0 = int(min(times) - 60) // 300 * 300
        t1 = (int(max(times) + 60) // 300 + 1) * 300
        return (f"{S.url(cfg, 'iem')}/api/1/vtec/sbw_interval.geojson?begints="
                f"{time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(t0))}"
                f"&endts={time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(t1))}")

    def _warm_warnings(self, view, cfg, times):
        """Fetch a loop's warnings beside its scans (the scans' times are known from their names)."""
        if view.mini or not view.warnings or view.end or len(times) < 2 or not S.enabled(cfg, "iem"):
            return

        def run():
            try:
                self.http.get_json(self._warn_url(cfg, times), ttl=120, min_age=60)
            except ApiError:
                pass       # the loop asks again itself
        threading.Thread(target=run, daemon=True).start()

    def _note_once(self, msg):
        LOG.report("radar-warnings", "Radar warnings", msg)

    def _draw_warnings(self, d, view, res, ws, phen, when, pix, lw):
        """One warning type's outlines; when=(frame time, the loop's newest time) in a loop."""
        colors = {k: dict(val) for k, val in view.opt("wcolors", ())}
        key = None if when is None else int(when[0])
        hits = res.warn_hits.setdefault(key, [])
        for w in ws:
            if w.get("phen") != phen:
                continue
            dim = False
            if when is not None and w.get("begin"):
                t, t_last = when
                end = w.get("end") or w.get("expire") or 9e18
                if not (w["begin"] - 30 <= t < end):
                    continue
                dim = end <= t_last
            look = warn_look(w, colors)
            fade = 0.45 if dim else 1.0
            line = look["line"]
            for ring in w["rings"]:
                pts = [view.to_px(p[1], p[0]) for p in ring]
                if len(pts) < 3:
                    continue
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                if max(xs) < 0 or min(xs) > view.w or max(ys) < 0 or min(ys) > view.h:
                    continue
                if pix:
                    if look["fill"]:
                        d.polygon(pts, fill=line + (int(look["fill"] * fade),))
                    if look["bwidth"]:
                        d.line(pts + [pts[0]], fill=look["border"] + (int(170 * fade),),
                               width=lw + look["width"] + 2 * look["bwidth"] - 2, joint="curve")
                    d.line(pts + [pts[0]], fill=line + (int(255 * fade),), width=lw + look["width"] - 1, joint="curve")
                else:
                    d.line(pts + [pts[0]], fill=tuple(int(c * (0.6 if dim else 1)) for c in line) + (255,), width=1)
                hits.append((pts, w))
                if not dim:
                    res.warn_boxes.append((w["name"] + (f" {look['tag']}" if look["tag"] else ""), line,
                                           sum(xs) / len(xs), min(ys)))

    def _draw_watches(self, d, view, snap, pix, lw):
        for wx in (snap.get("watches") or []):
            for ring in wx["rings"]:
                pts = [view.to_px(p[1], p[0]) for p in ring]
                if len(pts) > 2:
                    _dashed(d, pts + [pts[0]], wx["rgb"] + (210,), lw, 10 if pix else 3)
        if pix:
            for a in (snap.get("area_alerts") or []):
                mo = a.get("motion")
                if mo and mo.get("lat") is not None:
                    self._motion_arrow(d, view, mo, a.get("rgb") or (255, 255, 255))

    def focus(self, view, res=None):
        """The map's focal point, (lat, lon): on a site radar the radar shown (the one picked,
        or the one the map roamed to), so the marker and its rings move on with it; on the
        national mosaic and the small maps, home."""
        if view.source == "site" and view.site and not view.mini:
            st = self.site_info(view.site)
            try:
                return float(st["lat"]), float(st["lon"])
            except (KeyError, TypeError, ValueError):
                pass
            l3 = res.l3_frames[-1] if res is not None and res.l3_frames else None
            if l3 is not None and getattr(l3, "lat", None) is not None:
                return float(l3.lat), float(l3.lon)     # a radar the list lacks (an opened file's)
        return view.home

    def _draw_home(self, d, view, snap, res, pix, lw):
        """The focal point (see focus()) with rings around it, and home's ZIP code outline.
        The rings are left out when the Range layer draws the radar's own."""
        mx, my = view.to_px(*self.focus(view, res))
        ranged = self._wanted(view, "range") and view.shows("range") and bool(res.l3_frames)
        if not view.mini and pix and not ranged:
            span = view.span_mi
            ring = next((r for r in (5, 10, 25, 50, 100, 200, 400) if r >= span / 6), 400)
            for k in (1, 2, 3):
                rad = ring * k / view.mi_per_px
                if rad > max(view.w, view.h) * 1.5:
                    break
                d.ellipse([mx - rad, my - rad / view.yscale, mx + rad, my + rad / view.yscale],
                          outline=(150, 175, 255, 60), width=1)
        rings = (snap.get("zcta") or {}).get("rings") or []
        allpts = [view.to_px(p[1], p[0]) for ring in rings for p in ring]
        if allpts:
            xs, ys = [p[0] for p in allpts], [p[1] for p in allpts]
            if max(xs) - min(xs) >= (10 if pix else 7) or max(ys) - min(ys) >= (10 if pix else 7):
                for ring in rings:
                    pts = [view.to_px(p[1], p[0]) for p in ring]
                    if len(pts) > 2:
                        if pix:
                            d.line(pts + [pts[0]], fill=(0, 0, 0, 150), width=lw + 2)
                        d.line(pts + [pts[0]], fill=(255, 214, 0, 255), width=lw)
        if pix:
            r = 8 if view.w > 500 else 6
            if -20 <= mx < view.w + 20 and -20 <= my < view.h + 20:
                diamond = [(mx, my - r), (mx + r, my), (mx, my + r), (mx - r, my)]
                d.polygon([(x + 1, y + 2) for x, y in diamond], fill=(0, 0, 0, 120))
                d.polygon(diamond, fill=(255, 140, 0, 255), outline=(40, 15, 0, 255))
                d.ellipse([mx - 2.5, my - 2.5, mx + 2.5, my + 2.5], fill=(255, 255, 255, 255))

    def compass(self, view, res, pix):
        """Where the north arrow goes on a turned map (a click on it turns north up again)."""
        if not view.rot or view.mini:
            res.north = None
            return False
        if pix:
            r = 16 if view.w > 700 else 12
            cx, cy = view.w - r - 10, r + 10
            res.north = (cx - r, cy - r, cx + r, cy + r)
        else:
            cx, cy = view.w - 2.5 * (2 if view.mode in ("blocks", "sextants") else 1), \
                2.0 * (2 if view.mode == "blocks" else 3 if view.mode == "sextants" else 1)
            a = view.screen_angle(0)
            arrows = "↑↗→↘↓↙←↖" if view.mode != "ascii" else "^>>v v<<^"
            k = int(round((math.degrees(a) % 360) / 45.0)) % 8
            ch = arrows[k] if view.mode != "ascii" else "^>>vv<<^"[k]
            res.north = (cx - 2, cy - 2, cx + 2, cy + 2)
            if not any(m[4] == "N" for m in res.marks):
                res.marks.append((cx, cy, ch, (255, 236, 120), "N"))
        return True

    def _compass_draw(self, img, view, res):
        if not res.north or view.mode != "pixels":
            return
        d = gfx.ImageDraw.Draw(img, "RGBA")
        x0, y0, x1, y1 = res.north
        cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2
        d.ellipse([x0, y0, x1, y1], fill=(6, 12, 46, 190), outline=(200, 210, 255, 200), width=1)
        a = view.screen_angle(0)
        tip = (cx + math.sin(a) * r * 0.82, cy - math.cos(a) * r * 0.82)
        tail = (cx - math.sin(a) * r * 0.82, cy + math.cos(a) * r * 0.82)
        side = r * 0.32
        left = (cx + math.cos(a) * side, cy + math.sin(a) * side)
        right = (cx - math.cos(a) * side, cy - math.sin(a) * side)
        d.polygon([tip, left, right], fill=(255, 70, 70, 255))
        d.polygon([tail, left, right], fill=(225, 230, 245, 230))
        fnt = gfx.font(max(9, int(r * 0.7)), bold=True)
        nx, ny = cx + math.sin(a) * (r + 2) * 0.0, cy
        gfx.draw_text(d, (nx, ny), "N", fnt, (255, 255, 255, 255), anchor="mm", stroke=2, stroke_fill=(0, 0, 0, 255))

    def _attribution(self, img, view, res):
        """The map data credit in the corner (Settings > Radar > Map > Map credit). The credits
        their providers require (OpenStreetMap's, RainViewer's) stay with it off, and show on the
        small maps too."""
        parts = [p for p in (res.base_src, res.radar_src) if p]
        if not view.opt("attrib", True) or view.mini:
            parts = required_credits(parts)
        if not parts:
            return
        d = gfx.ImageDraw.Draw(img, "RGBA")
        fnt = gfx.font(_fsize(view, 10 if view.w > 900 else 9), bold=False)
        text = " · ".join(parts)
        tw = gfx.text_width(d, text, fnt)
        if tw > view.w - 16 and required_credits(parts):
            text = credit_text(required_credits(parts), short=True)   # a small map: the credits it must keep
            tw = gfx.text_width(d, text, fnt)
        x1, y1 = view.w - 4, view.h - 3
        d.rectangle([x1 - tw - 8, y1 - 14, x1, y1], fill=(0, 0, 20, 120))
        gfx.draw_text(d, (x1 - 4, y1 - 2), text, fnt, (215, 222, 245, 230), anchor="rb")
        res.attrib_box = (x1 - tw - 8, y1 - 14, x1, y1)

    def _draw_wire(self, d, view, res):
        """Radar bin outlines when they're big enough on screen to see (a check of the decoding)."""
        l3 = res.l3_frames[-1] if res.l3_frames else None
        if l3 is None or not l3.radials or not l3.nbins:
            return
        km_px = 1.0 / (view.mi_per_px * 1.609344)
        if l3.bin_km * km_px < 6:
            return
        sx, sy = view.to_px(l3.lat, l3.lon)
        far = math.hypot(view.w, view.h * view.yscale) / km_px     # km from any corner, roughly
        cx, cy = view.w / 2, view.h / 2
        dc = math.hypot((cx - sx), (cy - sy) * view.yscale) / km_px
        r0, r1 = max(0.0, dc - far / 2), dc + far / 2
        col = (255, 255, 255, 70)
        b0 = max(0, int(r0 / l3.bin_km + l3.first_bin))
        b1 = min(l3.nbins, int(r1 / l3.bin_km + l3.first_bin) + 1)
        if b1 - b0 > 400:
            return
        for b in range(b0, b1 + 1):
            r = (b - l3.first_bin) * l3.bin_km * km_px
            d.ellipse([sx - r, sy - r / view.yscale, sx + r, sy + r / view.yscale], outline=col, width=1)
        n = 0
        for start, _w, _data in l3.radials:
            a = view.screen_angle(start)
            ra, rb = (b0 - l3.first_bin) * l3.bin_km * km_px, (b1 - l3.first_bin) * l3.bin_km * km_px
            d.line([(sx + math.sin(a) * ra, sy - math.cos(a) * ra / view.yscale),
                    (sx + math.sin(a) * rb, sy - math.cos(a) * rb / view.yscale)], fill=col, width=1)
            n += 1
            if n > 1000:
                break

    # -- fetch helpers ----------------------------------------------------------
    def _img(self, url, ttl=600, disk_ttl=0, headers=None):
        raw = self.http.get_image(url, headers=headers, ttl=ttl, disk_ttl=disk_ttl)
        try:
            return gfx.Image.open(io.BytesIO(raw)).convert("RGBA")
        except (OSError, ValueError) as e:  # a truncated or odd image
            raise ApiError(0, f"couldn't read the image: {e}")

    def _tiles(self, view, template, zmax=19, ttl=86400 * 7):
        """Stitch XYZ tiles covering the view. template has {z} {x} {y}."""
        world = 2 * math.pi * R
        span_m = view.x1 - view.x0
        want_mpp = span_m / view.w
        z = int(max(0, min(zmax, math.floor(math.log2(world / 256 / max(want_mpp, 0.01))))))
        n = 2 ** z
        tile_m = world / n

        def tx(xm):
            return (xm + world / 2) / tile_m

        def ty(ym):
            return (world / 2 - ym) / tile_m

        fx0, fx1 = tx(view.x0), tx(view.x1)
        fy0, fy1 = ty(view.y1), ty(view.y0)
        ix0, ix1, iy0, iy1 = int(math.floor(fx0)), int(math.floor(fx1)), int(math.floor(fy0)), int(math.floor(fy1))
        if (ix1 - ix0 + 1) * (iy1 - iy0 + 1) > 100:
            raise ApiError(0, "too many map tiles for this view")
        canvas = gfx.Image.new("RGBA", ((ix1 - ix0 + 1) * 256, (iy1 - iy0 + 1) * 256), (0, 0, 0, 0))
        jobs = [(x, y) for x in range(ix0, ix1 + 1) for y in range(iy0, iy1 + 1) if 0 <= y < n]

        def one(xy):
            x, y = xy
            url = template.format(z=z, x=x % n, y=y)
            try:  # time-stamped radar tiles change hourly: keep them in memory only
                return xy, self._img(url, ttl=ttl, disk_ttl=ttl if ttl >= 86400 else 0)
            except ApiError:
                return xy, None

        for (x, y), img in pmap(one, jobs, 6):
            if img is not None:
                canvas.paste(img.resize((256, 256)) if img.size != (256, 256) else img,
                             ((x - ix0) * 256, (y - iy0) * 256))
        left, top = (fx0 - ix0) * 256, (fy0 - iy0) * 256
        right, bottom = (fx1 - ix0) * 256, (fy1 - iy0) * 256
        crop = canvas.crop((int(left), int(top), int(math.ceil(right)), int(math.ceil(bottom))))
        return crop.resize((view.w, view.h), gfx.LANCZOS)

    # -- map ----------------------------------------------------------------------
    # The map's lines (water, counties, roads, states) are TIGERweb drawings in pieces of
    # PIECE x PIECE pixels on a grid fixed to the world at one of SCALE_STEPS scales per doubling
    # (every view snaps to one). A view stitches the pieces under it, so a moved map only
    # downloads the pieces it didn't have, and all of them download at the same time.
    def _piece_url(self, cfg, key):
        service, layers, dpi, q, i, j = key
        r = 2.0 ** (q / SCALE_STEPS)
        x0, y1 = -WORLD / 2 + i * PIECE * r, WORLD / 2 - j * PIECE * r
        return (f"{S.url(cfg, 'tigerweb')}/arcgis/rest/services/TIGERweb/{service}/MapServer/export"
                f"?bbox={x0:.2f},{y1 - PIECE * r:.2f},{x0 + PIECE * r:.2f},{y1:.2f}&bboxSR=3857&imageSR=3857"
                f"&size={PIECE},{PIECE}&layers=show:{layers}&format=png32&transparent=true&dpi={dpi}&f=image")

    def _want_pieces(self, cfg, keys, urgent=True, owner=None):
        """Start downloading the pieces not here yet: urgent ones ahead of the queue; the others
        (around the view) behind it, in place of any still waiting from an earlier view.

        owner: the kind of view (View.kind) asking. Pieces an older view of that kind asked for
        and still waiting fall behind the queue (the map moved on), and the next look-ahead
        drops them."""
        now = time.time()
        with self.piece_lock:
            if urgent:        # wanted now: ones waiting behind the queue move to its front
                want = set(keys)
                ahead = [(k, u, True, owner) for k, u, g, _o in self.piece_queue if not g and k in want]
                if ahead:
                    self.piece_queue = [j for j in self.piece_queue if j[2] or j[0] not in want]
                if owner is not None:
                    self.piece_queue = [(k, u, False, None) if g and o == owner and k not in want else (k, u, g, o)
                                        for k, u, g, o in self.piece_queue]
            else:
                ahead = []
                stale = [k for k, _u, g, _o in self.piece_queue if not g]
                self.piece_queue = [j for j in self.piece_queue if j[2]]
                self.piece_busy.difference_update(stale)
            jobs = [(k, self._piece_url(cfg, k), urgent, owner if urgent else None) for k in keys
                    if k not in self.pieces and k not in self.piece_busy and now - self.piece_failed.get(k, 0) > 60]
            self.piece_busy.update(j[0] for j in jobs)
            self.piece_queue = ahead + jobs + self.piece_queue if urgent else self.piece_queue + jobs
            while self.piece_workers < PIECE_WORKERS and self.piece_workers < len(self.piece_queue):
                self.piece_workers += 1
                threading.Thread(target=self._piece_worker, daemon=True).start()

    def _piece_worker(self):
        while True:
            with self.piece_lock:
                if not self.piece_queue:
                    self.piece_workers -= 1
                    return
                key, url, _urgent, _owner = self.piece_queue.pop(0)
            ink, err = None, None
            try:
                ink = self._img(url, ttl=86400 * 7, disk_ttl=PIECE_DISK_S).getchannel("A")
                if ink.size != (PIECE, PIECE):
                    ink = ink.resize((PIECE, PIECE), gfx.LANCZOS)
                if ink.getbbox() is None:
                    ink = None        # nothing drawn here
            except Exception as e:  # a failed piece leaves a gap; asked for again in a minute
                err = e
            with self.piece_lock:
                self.piece_busy.discard(key)
                if err is None:
                    old = self.pieces.pop(key, None)
                    self.piece_bytes += (PIECE * PIECE if ink is not None else 0) - \
                        (PIECE * PIECE if old is not None else 0)
                    self.pieces[key] = ink
                    self.piece_scales.setdefault(key[:3], set()).add(key[3])
                    while self.pieces and self.piece_bytes > PIECE_BYTES:
                        _k, gone = self.pieces.popitem(last=False)
                        self.piece_bytes -= PIECE * PIECE if gone is not None else 0
                else:
                    self.piece_failed[key] = time.time()
                    self.piece_error = str(err)
                    if len(self.piece_failed) > 2000:
                        self.piece_failed.clear()
                self.piece_ready.notify_all()

    def _await_pieces(self, keys, until, gone=_never):
        """Wait until every piece is here (or has failed), or until `until` (or the map moved on:
        gone): the keys still coming."""
        with self.piece_lock:
            while True:
                waiting = [k for k in keys if k in self.piece_busy]
                left = until - time.time()
                if not waiting or left <= 0 or gone():
                    return waiting
                self.piece_ready.wait(min(0.1, left))

    def _redraw_when_pieces(self, key, res, keys):
        """Draw a map again once the pieces it went without have come."""
        self._await_pieces(keys, time.time() + 60)
        with self.lock:
            again = self.results.get(key) is res
            if again:
                res.built_at = 0.0
                self.version += 1
        if again:
            self._ping()

    def _redraw_when_done(self, key, res, job, secs=30.0):
        """Draw a map again once a part of it that came late (its storm cells) is here."""
        if not job.wait(secs):
            return
        with self.lock:
            again = self.results.get(key) is res
            if again:
                res.built_at = 0.0
                self.version += 1
        if again:
            self._ping()

    def _map_lines(self, view, small):
        """(service, layers, dpi, colour, strength, glow) of the TIGERweb lines on this map: water,
        counties, roads and states on Classic; only the states on Plain; on the tile backgrounds
        (imagery, topo, OpenStreetMap, your own) the lines but the water, which the tiles have."""
        _top, _bot, c_water, c_county, c_road, c_state, _glow, _tint = view.mapcolors
        out = []
        plain = view.basemap == "plain"
        if view.basemap == "classic":
            out.append(("Hydro", "1", 96, c_water, 0.9, False))
        if not plain:
            out.append(("tigerWMS_Current", "82", 96 if small else 64, c_county, 0.7 if small else 0.9, False))
            if view.span_mi <= 600:
                out.append(("Transportation", "0,1,2", 96 if small else 72, c_road, 0.85 if small else 0.95, False))
        out.append(("tigerWMS_Current", "80", 96 if small else 72, c_state, 1.0, not small))
        return out

    def _prefetch_ring(self, view, cfg):
        """Download the pieces just outside the view, then the view's own a zoom step in and
        out, so the next move or zoom finds them here."""
        small = view.mode != "pixels"
        in_us = view.in_conus() or (view.lat > 17 and view.lon < -60)
        if not (S.enabled(cfg, "tigerweb") and in_us):
            return
        q, _px0, _py0, _pw, _ph, ij = _pieces(view, 2 if small else 1)
        if not ij:
            return
        i0, i1 = min(i for i, _j in ij), max(i for i, _j in ij)
        j0, j1 = min(j for _i, j in ij), max(j for _i, j in ij)
        ring = [(i, j) for i in range(i0 - 1, i1 + 2) for j in range(max(0, j0 - 1), j1 + 2)
                if not (i0 <= i <= i1 and j0 <= j <= j1)]
        keys = [(svc, lay, dpi, q, i, j) for svc, lay, dpi, *_r in self._map_lines(view, small) for i, j in ring]
        if not view.mini:
            for f in (1 / ZOOM_STEP, ZOOM_STEP):
                zv = view.zoomed(f)
                zq, _a, _b, _c, _d, zij = _pieces(zv, 2 if small else 1)
                keys += [(svc, lay, dpi, zq, i, j) for svc, lay, dpi, *_r in self._map_lines(zv, small)
                         for i, j in zij]
        self._want_pieces(cfg, keys, urgent=False)

    def _stitch(self, view, key0, q, px0, py0, pw, ph, ij, standin=True):
        """One line layer under the view: the pieces' ink pasted together ('L', the view's size).
        Where a piece isn't here, the same place drawn at another scale stands in (standin)."""
        ink = gfx.Image.new("L", (pw, ph), 0)
        with self.piece_lock:
            got, missing = [], []
            for i, j in ij:
                k = key0 + (q, i, j)
                if k in self.pieces:
                    self.pieces.move_to_end(k)
                    got.append((i, j, self.pieces[k]))
                else:
                    missing.append((i, j))
        for i, j, piece in got:
            if piece is not None:
                ink.paste(piece, (i * PIECE - px0, j * PIECE - py0))
        if (pw, ph) != (view.w, view.h):
            ink = ink.resize((view.w, view.h), gfx.LANCZOS)
        alt = self._alt_ink(view, key0, q) if missing and standin else None
        if alt is not None:
            sx, sy = view.w / float(pw), view.h / float(ph)
            for i, j in missing:
                box = (max(0, int((i * PIECE - px0) * sx)), max(0, int((j * PIECE - py0) * sy)),
                       min(view.w, int(math.ceil(((i + 1) * PIECE - px0) * sx))),
                       min(view.h, int(math.ceil(((j + 1) * PIECE - py0) * sy))))
                if box[2] > box[0] and box[3] > box[1]:
                    ink.paste(alt.crop(box), box[:2])
        return ink

    def _alt_ink(self, view, key0, q, cover=0.6):
        """A line layer under the view from pieces at the nearest other scale that has most of
        them here (resized: the lines a little thinner or thicker), or None."""
        with self.piece_lock:
            scales = sorted((s for s in self.piece_scales.get(key0, ()) if s != q), key=lambda s: abs(s - q))
        for q2 in scales[:4]:
            if abs(q2 - q) > 3 * SCALE_STEPS:
                break
            r2 = 2.0 ** (q2 / SCALE_STEPS)
            px0, py0 = int(round((view.x0 + WORLD / 2) / r2)), int(round((WORLD / 2 - view.y1) / r2))
            pw, ph = max(1, int(round((view.x1 - view.x0) / r2))), max(1, int(round((view.y1 - view.y0) / r2)))
            if pw * ph > 4 * view.w * view.h * max(1.0, view.yscale):
                continue
            ij = [(i, j) for i in range(px0 // PIECE, (px0 + pw - 1) // PIECE + 1)
                  for j in range(max(0, py0 // PIECE), (py0 + ph - 1) // PIECE + 1)]
            with self.piece_lock:
                have = sum(1 for i, j in ij if key0 + (q2, i, j) in self.pieces)
            if have < cover * len(ij):
                continue
            ink = self._stitch(view, key0, q2, px0, py0, pw, ph, ij, standin=False)
            return ink
        return None

    @staticmethod
    def _tint(ink, rgb, strength=1.0):
        """A layer's ink ('L') as its colour."""
        if strength != 1.0:
            ink = ink.point([int(v * strength) for v in range(256)])
        out = gfx.Image.new("RGBA", ink.size, tuple(rgb[:3]) + (0,))
        out.putalpha(ink)
        return out

    def _basemap(self, view, cfg, res, wait=30.0, quick=False):
        """The map under the radar. It waits for its pieces `wait` seconds (less for a quick first
        picture when pieces at another scale can stand in), then shows without them, and the
        picture is drawn again when they come."""
        bkey = view.base_key()
        hit = self.base_cache.get(bkey)
        if hit is not None:
            res.base_src = hit[1]
            return hit[0].copy()
        w, h = view.w, view.h
        top, bot = view.mapcolors[0], view.mapcolors[1]
        c_glow, tint = view.mapcolors[6], view.mapcolors[7]
        grad = gfx.Image.new("RGBA", (1, h))
        grad.putdata([blend(top, bot, y / max(1, h - 1)) + (255,) for y in range(h)])
        img = grad.resize((w, h), gfx.NEAREST)
        src = []
        style = view.basemap
        small = view.mode != "pixels"
        in_us = view.in_conus() or (view.lat > 17 and view.lon < -60)
        lines, keys, waiting = [], [], []
        until = time.time() + wait
        if S.enabled(cfg, "tigerweb") and in_us:
            lines = self._map_lines(view, small)
            q, px0, py0, pw, ph, ij = _pieces(view, 2 if small else 1)
            keys = [(svc, lay, dpi, q, i, j) for svc, lay, dpi, *_r in lines for i, j in ij]
            self._want_pieces(cfg, keys, owner=view.kind())   # downloading while the background below loads
            if quick:
                with self.piece_lock:
                    short = all(any(s != q and abs(s - q) <= 3 * SCALE_STEPS for s in self.piece_scales.get(k0, ()))
                                for k0 in {k[:3] for k in keys if k not in self.pieces})
                if short:
                    until = time.time() + 0.15
        try:
            if style == "imagery" and S.enabled(cfg, "usgs_basemap"):
                t = self._tiles(view, S.url(cfg, "usgs_basemap") +
                                "/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}", zmax=16)
                t = gfx.ImageChops.multiply(t.convert("RGB"), gfx.Image.new("RGB", t.size, tint)).convert("RGBA")
                img.alpha_composite(t)
                src.append("USGS imagery")
            elif style == "topo" and S.enabled(cfg, "usgs_basemap"):
                t = self._tiles(view, S.url(cfg, "usgs_basemap") +
                                "/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}", zmax=16)
                t = gfx.ImageChops.multiply(t.convert("RGB"), gfx.Image.new("RGB", t.size, _scale(tint, (0.75, 0.85, 0.97)))).convert("RGBA")
                img.alpha_composite(t)
                src.append("USGS topo")
            elif style == "custom" and view.opt("mapurl"):
                tpl = str(view.opt("mapurl"))
                if not all(k in tpl for k in ("{z}", "{x}", "{y}")) or not tpl.startswith(("https://", "http://")):
                    raise ApiError(0, "the custom map address needs https:// and {z}, {x} and {y}")
                t = self._tiles(view, tpl, zmax=19)
                t = gfx.ImageChops.multiply(t.convert("RGB"), gfx.Image.new("RGB", t.size, _scale(tint, (1.25, 1.23, 1.14)))).convert("RGBA")
                img.alpha_composite(t)
                src.append("custom map")
            elif style == "osm" and S.enabled(cfg, "osm_tiles"):
                t = self._tiles(view, S.url(cfg, "osm_tiles") + "/{z}/{x}/{y}.png", zmax=17)
                t = gfx.ImageChops.multiply(t.convert("RGB"), gfx.Image.new("RGB", t.size, _scale(tint, (1.25, 1.23, 1.14)))).convert("RGBA")
                img.alpha_composite(t)
                src.append("© OpenStreetMap contributors")
        except ApiError as e:
            res.notes.append(f"background: {e}")
        failed = False
        if lines:
            waiting = self._await_pieces(keys, until, res.gone)
            if res.gone():
                return img          # the map moved on: nobody will see this one
            with self.piece_lock:
                failed = any(k not in self.pieces and k not in self.piece_busy for k in keys)
                res.base_have = sum(1 for k in keys if k in self.pieces)
                err = self.piece_error
            for svc, lay, dpi, rgb, strength, glow in lines:
                ink = self._stitch(view, (svc, lay, dpi), q, px0, py0, pw, ph, ij)
                if glow:
                    img.alpha_composite(self._tint(ink.filter(gfx.ImageFilter.MaxFilter(3)), c_glow, 0.3))
                img.alpha_composite(self._tint(ink, rgb, strength))
            src.append("U.S. Census TIGERweb")
            if failed:
                res.notes.append(f"map lines: {err or 'some pieces could not be downloaded'}")
        res.base_src = ", ".join(src)
        res.base_waiting = waiting
        if not waiting and not failed:
            self.base_cache[bkey] = (img.copy(), res.base_src)
            while len(self.base_cache) > 6:
                self.base_cache.popitem(last=False)
        return img

    # -- radar ----------------------------------------------------------------------
    def _noaa_times(self, cfg, layer):
        base = S.url(cfg, "noaa_radar")
        caps = self.http.get_text(f"{base}/conus/{layer}/ows?service=WMS&version=1.1.1&request=GetCapabilities",
                                  ttl=110)
        m = re.search(r'<Extent name="time"[^>]*>([^<]+)</Extent>', caps)
        if not m:
            m = re.search(r'<Dimension name="time"[^>]*>([^<]+)</Dimension>', caps)
        if not m:
            return []
        times = [iso_epoch(t.strip()) for t in m.group(1).split(",")]
        return sorted(t for t in times if t)

    @staticmethod
    def _pick_times(times, n, step_min):
        if not times:
            return []
        out = [times[-1]]
        target = times[-1] - step_min * 60
        for t in reversed(times[:-1]):
            if len(out) >= n:
                break
            if t <= target + 60:
                out.append(t)
                target = t - step_min * 60
        return sorted(out)

    def _grid(self, key, need, url, cell, west, north, levels):
        """One frame of a national mosaic: a box of its grid (see grid_box), from memory when
        a box already held covers what the view needs."""
        with self.grid_lock:
            for k in reversed(self.grids):
                b = k[4]
                if k[:4] == key[:4] and b[0] <= need[0] and b[1] <= need[1] and b[2] >= need[2] and b[3] >= need[3]:
                    self.grids.move_to_end(k)
                    return self.grids[k]
        img = self._img(url, ttl=3600)
        box = key[4]
        g = Grid(mrms_levels(img) if levels else img, west + box[0] * cell, north - box[1] * cell, cell)
        with self.grid_lock:
            if key not in self.grids:
                self.grids[key] = g
                self.grid_bytes += g.nbytes()
            while len(self.grids) > 1 and self.grid_bytes > GRID_BYTES:
                _k, gone = self.grids.popitem(last=False)
                self.grid_bytes -= gone.nbytes()
        return g

    def _prefetch_grid(self, view, res):
        """Fetch the mosaic's newest frame for this view zoomed out a step (a box that also
        holds the next pans), so the first picture after a zoom out or pan finds it here."""
        ahead = getattr(res, "grid_ahead", None)
        if not ahead or view.mini:
            return
        src, layer, t, grid, levels, url_of = ahead
        gb = grid_box(view.zoomed(ZOOM_STEP), grid)
        if gb is None:
            return
        k, cell, box, need = gb
        with self.grid_lock:
            if any(g[:4] == (src, layer, t, k) and g[4][0] <= need[0] and g[4][1] <= need[1]
                   and g[4][2] >= need[2] and g[4][3] >= need[3] for g in self.grids):
                return
        bbox, pw, ph = _grid_bbox(grid, cell, box)

        def run():
            try:
                self._grid((src, layer, t, k, box), need, url_of(t, bbox, pw, ph), cell, grid[0], grid[1], levels)
            except Exception:  # only a head start: the build itself fetches what it needs
                pass
        threading.Thread(target=run, daemon=True).start()

    def _grid_frames(self, view, res, src, layer, times, grid, levels, url_of):
        """A national mosaic's frames for a north-up view, fetched on the mosaic's own grid (as
        sharp as it is) and drawn smooth: [(time, RGBA)], or None when the view is off the grid.
        levels: the colours are MRMS reflectivity, read back to dBZ and drawn with the
        reflectivity colour table (the mosaic then has a dBZ legend, hover values and the
        lowest dBZ shown from Settings); else the mosaic's own colours."""
        gb = grid_box(view, grid)
        if gb is None:
            return None
        k, cell, box, need = gb
        west, north = grid[0], grid[1]
        bbox, pw, ph = _grid_bbox(grid, cell, box)
        if times:
            res.grid_ahead = (src, layer, times[-1], grid, levels, url_of)
        smooth = view.smooth and view.mode == "pixels"
        lut = None
        if levels:
            table = palettes.load("ref")
            res.table = table
            lut = palettes.lut(_GridLevels, table, "value", min_value=view.min_dbz, opacity=view.opacity / 100.0)

        def one(t):
            try:
                g = self._grid((src, layer, t, k, box), need, url_of(t, bbox, pw, ph), cell, west, north, levels)
            except ApiError as e:
                return t, e, None, None
            if res.gone():
                raise _Superseded()
            img, lv = g.render(view, lut, smooth)
            return (t, img, lv, g)

        got = pmap(one, times, 8)
        ok = [g for g in got if not isinstance(g[1], Exception)]
        if not ok:
            raise got[-1][1]
        if levels:
            res.grids = [g[3] for g in ok]
            res.levels = {g[0]: g[2] for g in ok}
        return [(g[0], g[1]) for g in ok]

    def _radar_frames(self, view, cfg, res, limit=None):
        """The mosaic's frames for a north-up view (limit: only the newest few)."""
        n = 1 if view.mini else view.frames
        if view.loop_min and not view.mini:
            n = max(1, min(n, view.loop_min // max(2, view.step) + 1))
        errors = []
        if view.end:
            return self._archive_mosaic(view, cfg, res, n, limit)
        if view.in_conus() and S.enabled(cfg, "noaa_radar"):
            layer = "conus_pcpn_typ" if view.layer == "type" else "conus_bref_qcd"
            try:
                times = self._pick_times(self._noaa_times(cfg, layer), n, view.step)[-(limit or n):]
                if times:
                    base = S.url(cfg, "noaa_radar")

                    def url_of(t, bbox, pw, ph):
                        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
                        return (f"{base}/conus/{layer}/ows?service=WMS&version=1.1.1&request=GetMap&layers={layer}"
                                f"&styles=&srs=EPSG:4326&bbox={bbox}&width={pw}&height={ph}"
                                f"&format=image/png&transparent=true&time={stamp}")

                    frames = self._grid_frames(view, res, "noaa", layer, times, MRMS_GRID,
                                               layer == "conus_bref_qcd", url_of)
                    if frames:
                        res.radar_src = "NOAA MRMS " + ("precipitation type" if layer == "conus_pcpn_typ"
                                                        else "reflectivity")
                        return frames
            except ApiError as e:
                errors.append(f"NOAA: {e}")
        if S.enabled(cfg, "iem") and (view.in_conus() or view.lat > 15):
            try:
                base = S.url(cfg, "iem")
                now = int(time.time()) // 300 * 300
                mins = sorted({min(50, round(k * view.step / 5) * 5) for k in range(n)}, reverse=True)
                mins = mins[-(limit or n):]
                by_t = {now - mm * 60: mm for mm in mins}

                def layer_of(t):
                    mm = by_t[t]
                    return "nexrad-n0q-900913" + (f"-m{mm:02d}m" if mm else "")

                def url_of(t, bbox, pw, ph):
                    return (f"{base}/cgi-bin/wms/nexrad/n0q.cgi?service=WMS&version=1.1.1&request=GetMap"
                            f"&layers={layer_of(t)}&styles=&srs=EPSG:4326&bbox={bbox}&width={pw}"
                            f"&height={ph}&format=image/png&transparent=true&_t={now}")

                frames = self._grid_frames(view, res, "iem", "n0q", sorted(by_t), IEM_GRID, False, url_of)
                if frames is None:     # off the composite's grid (Alaska, Hawaii, Puerto Rico): the map's own

                    def one(t):
                        url = (f"{base}/cgi-bin/wms/nexrad/n0q.cgi?service=WMS&version=1.1.1&request=GetMap"
                               f"&layers={layer_of(t)}&styles=&srs=EPSG:3857&bbox={view.bbox()}&width={view.w}"
                               f"&height={view.h}&format=image/png&transparent=true&_t={now}")
                        return t, self._cached_frame(url)

                    frames = pmap(one, sorted(by_t), 4)
                res.radar_src = "IEM NEXRAD composite"
                res.notes += errors
                return sorted(frames, key=lambda f: f[0])
            except ApiError as e:
                errors.append(f"IEM: {e}")
        if S.enabled(cfg, "rainviewer"):
            try:
                j = self.http.get_json(f"{S.url(cfg, 'rainviewer')}/public/weather-maps.json", ttl=110)
                host = j.get("host") or "https://tilecache.rainviewer.com"
                past = (j.get("radar") or {}).get("past") or []
                pick = self._pick_times([int(p["time"]) for p in past], n, view.step)[-(limit or n):]
                paths = {int(p["time"]): p["path"] for p in past}
                frames = []
                for t in pick:
                    tpl = host + paths[t] + "/256/{z}/{x}/{y}/2/1_1.png"
                    frames.append((t, self._tiles(view, tpl, zmax=7, ttl=3600)))
                res.radar_src = "RainViewer"
                res.notes += errors
                return frames
            except (ApiError, KeyError, ValueError) as e:
                errors.append(f"RainViewer: {e}")
        res.notes += errors or ["every radar source is turned off"]
        return []

    def _archive_mosaic(self, view, cfg, res, n, limit=None):
        """The national composite at a past time (IEM keeps every 5 minutes since 1995)."""
        if not S.enabled(cfg, "iem"):
            res.notes.append("the archive mosaic comes from the Iowa Environmental Mesonet, which is turned off")
            return []
        base = S.url(cfg, "iem")
        end = int(view.end) // 300 * 300
        step = max(5, int(round(view.step / 5.0)) * 5)
        times = sorted(end - k * step * 60 for k in range(n))[-(limit or n):]

        def url_of(t, bbox, pw, ph, srs="EPSG:4326"):
            stamp = time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(t))
            return (f"{base}/cgi-bin/wms/nexrad/n0q-t.cgi?service=WMS&version=1.1.1&request=GetMap"
                    f"&layers=nexrad-n0q-wmst&styles=&srs={srs}&bbox={bbox}&width={pw}"
                    f"&height={ph}&format=image/png&transparent=true&time={stamp}")

        frames = self._grid_frames(view, res, "iem-t", "n0q", times, IEM_GRID, False, url_of)
        if frames is None:

            def one(t):
                try:
                    return t, self._cached_frame(url_of(t, view.bbox(), view.w, view.h, "EPSG:3857"))
                except ApiError as e:
                    return t, e

            got = pmap(one, times, 4)
            frames = [(t, img) for t, img in got if not isinstance(img, Exception)]
            if not frames:
                raise got[-1][1]
        res.radar_src = "IEM NEXRAD composite (archive)"
        return frames

    # -- site radar (NEXRAD Level 3) ------------------------------------------------
    def sites(self, block=True):
        """Every WSR-88D (NWS API, cached for a week; the list rarely changes).

        With block=False (the drawing thread) it never waits: a load starts in the
        background and the list fills in on a later frame."""
        now = time.time()
        if self._sites and now - self._sites_t < 6 * 3600:
            return self._sites
        if now - self._sites_t < 300 and not self._sites:
            return self._sites          # a recent attempt failed: don't hammer the API
        if not block:
            if not self._sites_loading:
                self._sites_loading = True
                threading.Thread(target=self._load_sites, daemon=True).start()
            return self._sites
        self._load_sites()
        return self._sites

    def _load_sites(self):
        cfg = self.cfg()
        got = []
        try:
            if S.enabled(cfg, "nws"):
                j = self.http.get_json(f"{S.url(cfg, 'nws')}/radar/stations?stationType=WSR-88D",
                                       nws_headers(cfg), ttl=7 * 86400, disk_ttl=30 * 86400)
                got = nexrad.parse_sites(j)
            if S.enabled(cfg, "tdwr"):
                try:
                    j = self.http.get_json(f"{S.url(cfg, 'tdwr')}/radar/stations?stationType=TDWR",
                                           nws_headers(cfg), ttl=7 * 86400, disk_ttl=30 * 86400)
                    have = {g["id"] for g in got}
                    got += [t for t in nexrad.parse_sites(j) if t["id"] not in have]
                except ApiError:
                    pass
            if got:
                self._sites = got
        except ApiError:
            pass
        finally:
            self._sites_t = time.time()
            self._sites_loading = False
            self._poke()

    def site_info(self, site_id):
        for st in self.sites(block=False):
            if st["id"] == site_id:
                return st
        return {"id": site_id, "name": site_id}

    def nearest_site(self, lat, lon, skip=0):
        near = nexrad.nearest_sites(self.sites(block=False), lat, lon, n=skip + 1)
        return near[skip] if len(near) > skip else None

    def _decoded(self, url, ttl, immutable):
        for _turn in range(2):
            with self.l3_lock:
                hit = self.l3_cache.get(url)
                if hit is not None and (immutable or time.time() - hit[0] < ttl):
                    self.l3_cache.move_to_end(url)
                    return hit[1]
                busy = self._decoding.get(url)
                if busy is None:
                    busy = self._decoding[url] = threading.Event()
                    break
            busy.wait(30)       # fetched ahead right now: wait for that rather than read it twice
        else:
            return self._decode_now(url, ttl, immutable)
        try:
            return self._decode_now(url, ttl, immutable)
        finally:
            with self.l3_lock:
                self._decoding.pop(url, None)
            busy.set()

    def _decode_now(self, url, ttl, immutable):
        raw = self.http.get_bytes(url, ttl=ttl, disk_ttl=2 * 86400 if immutable else 0, min_age=10)
        try:
            l3 = nexrad.decode(raw, url)
        except (nexrad.L3Error, struct.error, IndexError, ValueError, EOFError, OSError) as e:
            raise ApiError(0, f"couldn't read radar product {url.rsplit('/', 1)[-1]}: {e}")
        with self.l3_lock:
            old = self.l3_cache.pop(url, None)
            if old is not None:
                self.l3_bytes -= old[1].nbytes()
            self.l3_cache[url] = (time.time(), l3)
            self.l3_bytes += l3.nbytes()
            while len(self.l3_cache) > 1 and (self.l3_bytes > 160 * 1024 * 1024 or len(self.l3_cache) > 400):
                _u, gone = self.l3_cache.popitem(last=False)
                self.l3_bytes -= gone[1].nbytes()
        return l3

    def _layer(self, url, l3, view, prod, table, gone=_never):
        """A scan drawn for the view (RGBA), kept for the next frame; gone: stop (_Superseded)
        rather than draw for a view the map already left."""
        min_value = view.min_dbz if prod.palette == "ref" else None
        smooth = view.smooth and prod.smooth and view.mode == "pixels"
        key = (url, view.geo_key(), prod.key, table.name, table.path, min_value, smooth, view.opacity,
               view.mode, view.rf)
        with self.l3_lock:
            hit = self.layer_cache.get(key)
            if hit is not None:
                self.layer_cache.move_to_end(key)
                return hit
        if gone():
            raise _Superseded()
        lut = palettes.lut(l3, table, prod.kind, min_value=min_value, opacity=view.opacity / 100.0,
                           show_rf=view.rf or not smooth)
        with self.render_lock:
            with self.l3_lock:
                hit = self.layer_cache.get(key)      # drawn while this waited its turn
            if hit is None and gone():
                raise _Superseded()
            img = hit if hit is not None else nexrad.render(l3, view, lut, smooth=smooth)
        with self.l3_lock:
            self.layer_cache[key] = img
            self.layer_bytes += img.size[0] * img.size[1] * 4
            while len(self.layer_cache) > 1 and (self.layer_bytes > 200 * 1024 * 1024 or len(self.layer_cache) > 160):
                _k, gone = self.layer_cache.popitem(last=False)
                self.layer_bytes -= gone.size[0] * gone.size[1] * 4
        return img

    def product_keys(self, cfg, site_id, prod, tilt, n, window_min=None, end=None):
        """[(time, url)] of up to n scans of a product/tilt, oldest first: the newest n of the
        last 3 hours, or with window_min the scans of that many minutes up to `end` (now when
        None), spread evenly when there are more than n.

        Tries each AWIPS ID listed for the tilt and uses the first one with scans."""
        ids = prod.tilts[max(0, min(tilt, len(prod.tilts) - 1))]
        errors = []
        if S.enabled(cfg, "nexrad_aws"):
            base = S.url(cfg, "nexrad_aws")
            until = end or time.time()
            since = until - (window_min * 60 if window_min else 3 * 3600)
            # a little earlier too, so a loop shorter than the scan interval still has its scan
            since_q = since - (900 if window_min else 0)
            for awips in ids:
                try:
                    keys = nexrad.list_keys(self.http, base, nexrad.site3(site_id), awips, since_q,
                                            ttl=self.site_refresh_s(), until=until)
                except ApiError as e:
                    errors.append(f"AWS: {e}")
                    break
                out = {}
                for k in keys:
                    t = nexrad.key_time(k)
                    if t:
                        out[t] = f"{base}/{k}"
                if out:
                    items = sorted(out.items())
                    inside = [it for it in items if it[0] >= since] or items[-1:]
                    return (nexrad.thin(inside, n) if window_min else inside[-n:]), errors
        return [], errors

    def site_products(self, site_id, end=None, block=False):
        """The AWIPS product IDs with scans at a site in the 6 hours up to `end` (now when
        None), or None while that's being found out (in the background)."""
        cfg = self.cfg()
        if not S.enabled(cfg, "nexrad_aws") or not site_id:
            return None
        hour = int((end or time.time()) // 3600)
        key = (site_id, hour if end is None else int(end))
        hit = self.avail.get(key)
        if hit is not None:
            return hit or None
        if not block:
            if key not in self.avail_loading:
                # about 30 listings: not while the map moves or its picture is drawn (they'd slow it)
                wait = self.hold_until + 1.5 - time.time()
                if wait > 0 or self.drawing():
                    if not self._avail_wait:
                        self._avail_wait = True
                        t = threading.Timer(max(0.5, wait), self._avail_ready)
                        t.daemon = True
                        t.start()
                    return None
                self.avail_loading.add(key)
                threading.Thread(target=self._find_products, args=(cfg, site_id, end, key), daemon=True).start()
            return None
        self._find_products(cfg, site_id, end, key)
        return self.avail.get(key) or None

    def _avail_ready(self):
        self._avail_wait = False
        self._poke()           # the toolbox asks again

    def drawing(self):
        """True while a picture the screen is waiting for is drawn."""
        with self.lock:
            return any(self.newest.get(kd, k) == k for k, kd in self.building.items())

    # -- ahead of time ---------------------------------------------------------------
    def warm(self, view, first=False):
        """Fetch the view's radar ahead (the map is moving there): the listing, the newest scan,
        then the loop's older ones wait in the caches for its picture. The newest asked for goes
        first, and a loop is left for a newer place; first: where a zoom is heading, ahead of the
        places the map passes on the way."""
        if view.source != "site" or not view.site or view.end or view.opt("file", ""):
            return
        prod = nexrad.PRODUCT_BY_KEY.get(view.product) or nexrad.PRODUCTS[0]
        if prod.level2:
            return
        k = (view.site, prod.key, view.tilt, None if view.mini else view.loop_min)
        now = time.time()
        with self.lock:
            if now - self._warmed.get(k, 0) < min(60, self.site_refresh_s()):
                return
            self._warmed[k] = now
            while len(self._warmed) > 64:
                self._warmed.popitem(last=False)
            if first:
                self._warm_first = view
            else:
                self._warm_queue = [v for v in self._warm_queue if v.site != view.site][-7:] + [view]
            start = not self._warm_busy
            self._warm_busy = True
        if start:
            threading.Thread(target=self._warm_worker, daemon=True).start()

    def warm_at(self, view, lat, lon):
        """Fetch ahead the newest scan of the radar nearest (lat, lon): where a zoom is going."""
        if view.source != "site":
            return
        near = self.nearest_site(lat, lon)
        if near and near.get("id") and near["id"] != view.site:
            v = copy.copy(view)
            v.site = near["id"]
            self.warm(v, first=True)

    def _warm_worker(self):
        while True:
            with self.lock:
                first = self._warm_first is not None
                if first:
                    view, self._warm_first = self._warm_first, None
                elif self._warm_queue:
                    view = self._warm_queue.pop()
                else:
                    self._warm_busy = False
                    return
            try:
                cfg = self.cfg()
                prod = nexrad.PRODUCT_BY_KEY.get(view.product) or nexrad.PRODUCTS[0]
                tilt = max(0, min(view.tilt, len(prod.tilts) - 1))
                picks, _errors = self.product_keys(cfg, view.site, prod, tilt, 1 if view.mini else view.frames,
                                                   None if view.mini else view.loop_min, None)
                if picks:
                    self._decoded(picks[-1][1], 6 * 3600, True)      # the first picture's scan

                    def older(pick):
                        with self.lock:
                            if self._warm_first is not None or (self._warm_queue and not first):
                                return                    # a newer place to fetch first
                        self._decoded(pick[1], 6 * 3600, True)
                    pmap(older, picks[-2::-1], 3)
            except Exception:  # only a head start: the picture fetches what it needs
                pass

    def _find_products(self, cfg, site_id, end, key):
        base = S.url(cfg, "nexrad_aws")
        s3 = nexrad.site3(site_id)
        try:
            ever = nexrad.site_product_ids(self.http, base, s3)
            wanted = {a for p in nexrad.PRODUCTS for ids in p.tilts for a in ids}
            until = end or time.time()

            def one(awips):
                try:
                    return awips if nexrad.has_recent(self.http, base, s3, awips, until - 6 * 3600, until) else None
                except ApiError:
                    return awips          # can't tell: don't dim it
            got = pmap(one, sorted(ever & wanted), 8)
            found = {g for g in got if g}
            with self.lock:
                self.avail[key] = found
                if len(self.avail) > 24:
                    self.avail.pop(next(iter(self.avail)))
        except ApiError:
            with self.lock:
                self.avail[key] = set()       # unknown: nothing dimmed
        finally:
            self.avail_loading.discard(key)
            self._poke()

    def _site_frames(self, view, cfg, res, limit=None):
        if view.opt("file", ""):
            return self._file_frames(view, res, view.opt("file", ""))
        prod = nexrad.PRODUCT_BY_KEY.get(view.product) or nexrad.PRODUCTS[0]
        res.product = prod
        self.sites()
        res.site = self.site_info(view.site)
        table = palettes.load(prod.palette)
        res.table = table
        n = 1 if view.mini else (limit or view.frames)
        if prod.level2:
            return self._l2_frames(view, cfg, res, prod, table, n)
        tilt = max(0, min(view.tilt, len(prod.tilts) - 1))
        picks, errors = self.product_keys(cfg, view.site, prod, tilt, n, None if view.mini else view.loop_min,
                                          view.end)
        if res.gone():
            raise _Superseded()
        if n > 1 and picks:
            self._warm_warnings(view, cfg, [t for t, _u in picks])
        immutable = True
        if not picks and view.end is None and S.enabled(cfg, "tgftp") and prod.tgftp:
            ds = prod.tgftp[min(tilt, len(prod.tgftp) - 1)]
            picks = [(0, nexrad.tgftp_url(view.site, ds, S.url(cfg, "tgftp")))]
            immutable = False
        if not picks:
            when = "then" if view.end else "in the last 3 hours"
            if view.end and view.end < L3_ARCHIVE_START:
                when += " (the Level 3 archive starts in March 2020; Level 2 goes back to the 1990s)"
            res.notes += errors or [f"no {prod.name.lower()} scans from {view.site} {when}"]
            return []

        def one(item):
            t, url = item
            if res.gone():
                raise _Superseded()
            try:
                l3 = self._decoded(url, 60 if not immutable else 6 * 3600, immutable)
            except ApiError as e:
                return e
            if not l3.radials and l3.raster is None:
                return ApiError(0, f"{prod.name} from {view.site} has no data")
            return (l3.vol_time or t, self._layer(url, l3, view, prod, table, res.gone), l3, url)

        got = pmap(one, picks, 8)
        ok = [g for g in got if not isinstance(g, Exception)]
        bad = [g for g in got if isinstance(g, Exception)]
        if not ok:
            raise bad[-1] if bad else ApiError(0, "no radar data")
        if bad:
            res.notes.append(f"{len(bad)} scan(s) couldn't be read: {bad[-1]}")
        ok.sort(key=lambda g: g[0])
        res.l3_frames = [g[2] for g in ok]
        res.scans = [(g[0], "Level 3", g[3], g[2].nbytes()) for g in ok]
        last = ok[-1][2]
        res.scan = last.summary()
        el = res.scan.get("elevation")
        kind = "TDWR" if (res.site.get("type") == "TDWR" or prod.tdwr) else "NEXRAD"
        res.radar_src = f"{kind} {view.site} {prod.name}" + (f" {el:.1f}°" if el else "")
        if res.site.get("lat") is None:
            res.site = dict(res.site, lat=last.lat, lon=last.lon)
        return [(g[0], g[1]) for g in ok]

    # -- an opened file ----------------------------------------------------------------
    def _file_bytes(self, path):
        """The bytes of a radar file on disk or at an address (kept while it stays open)."""
        if path.startswith(("https://", "http://")):
            raw = self.http.get_bytes(path, ttl=3600, disk_ttl=86400, sniff=False)
        else:
            try:
                stamp = (os.path.getsize(path), os.path.getmtime(path))
                if self._file and self._file[0] == (path, stamp):
                    return self._file[1]
                with open(path, "rb") as fh:
                    raw = fh.read(FILE_MAX + 1)
            except OSError as e:
                raise ApiError(0, f"couldn't open {os.path.basename(path)}: {e.strerror or e}")
            if len(raw) > FILE_MAX:
                raise ApiError(0, f"{os.path.basename(path)} is too big for a radar file")
            if raw[:3] == b"BZh" and not level2.is_level2(raw):     # a whole file saved bzip2'd
                try:
                    raw = bz2.decompress(raw)
                except (OSError, ValueError, EOFError):
                    pass
            self._file = ((path, stamp), raw)
        return raw

    def _file_frames(self, view, res, path):
        """An opened radar file (Level 2 or Level 3, on disk or at an address): one frame."""
        name = os.path.basename(path.rstrip("/")) or path
        raw = self._file_bytes(path)
        if level2.is_level2(raw):
            prod = nexrad.PRODUCT_BY_KEY.get(view.product) or nexrad.PRODUCTS[0]
            if not prod.level2:
                prod = nexrad.PRODUCT_BY_KEY[nexrad.L2_OF.get(prod.key, "l2ref")]
            try:
                vol = level2.decode(raw, want=(prod.moment,), name=name)
            except (level2.L2Error, struct.error, IndexError, ValueError, EOFError, OSError) as e:
                raise ApiError(0, f"couldn't read {name}: {e}")
            angles = vol.angles(prod.moment)
            if not angles:
                res.notes.append(f"{name} has no {prod.name.lower()}")
                return []
            tenths = view.tilt if view.tilt >= 3 else nexrad.L2_TILT
            cut = vol.pick(prod.moment, tenths / 10.0, complete=False) or \
                vol.pick(prod.moment, angles[0], complete=False)
            if cut is None:
                res.notes.append(f"{name} has no {prod.moment} sweep near {tenths / 10.0:.1f}°")
                return []
            l3 = vol.sweep(prod.moment, cut.elnum)
            if l3.lat is None:
                info = self.site_info(vol.site) if vol.site else {}
                l3.lat, l3.lon = info.get("lat"), info.get("lon")
            if l3.lat is None:
                raise ApiError(0, f"{name} doesn't say where its radar is")
            l3.raw_bytes = len(raw)
            site, kind, t = vol.site or "", "Level 2", l3.vol_time or vol.start or time.time()
            res.l2 = {"angles": angles, "vcp": vol.vcp, "volumes": 1, "live": False}
            src = f"{name} · Level 2 {prod.moment} {l3.elevation:.1f}°"
        else:
            try:
                l3 = nexrad.decode(raw, name=name)
            except (nexrad.L3Error, struct.error, IndexError, ValueError, EOFError, OSError) as e:
                raise ApiError(0, f"{name} isn't a Level 2 or Level 3 radar file ({e})")
            key = nexrad.PRODUCT_BY_CODE.get(l3.code)
            if key is None or (not l3.radials and l3.raster is None):
                raise ApiError(0, f"{name}: product {l3.code} isn't one skydrop draws")
            prod = nexrad.PRODUCT_BY_KEY[key]
            near = nexrad.nearest_sites(self.sites(block=False), l3.lat, l3.lon, n=1, kind=None)
            site = near[0]["id"] if near and near[0]["dist"] < 5 else ""
            kind, t = "Level 3", l3.vol_time or time.time()
            el = l3.elevation
            src = f"{name} · {prod.name}" + (f" {el:.1f}°" if el else "")
        table = palettes.load(prod.palette)
        res.product, res.table = prod, table
        info = self.site_info(site) if site else {}
        res.site = dict(info, id=site or "file", name=info.get("name") or name, lat=l3.lat, lon=l3.lon)
        res.l3_frames = [l3]
        res.scans = [(t, kind, path, len(raw))]
        res.scan = l3.summary()
        res.radar_src = src
        res.file = {"path": path, "name": name, "kind": kind, "site": site, "lat": l3.lat, "lon": l3.lon,
                    "time": t, "product": prod.key}
        return [(t, self._layer(f"file:{path}#{prod.key}{view.tilt}", l3, view, prod, table))]

    # -- Level 2 ---------------------------------------------------------------------
    def l2_volumes(self, cfg, site, end, window_s, errors):
        """[(start, ref)] of Level 2 volumes from end - window to end, oldest first.

        ref is ("arch", url) for an archived volume or ("live", number, keys, done) for one
        in the real-time feed (the newest, and any not archived yet)."""
        vols = {}
        if S.enabled(cfg, "nexrad_l2"):
            try:
                for st, url in level2.list_volumes(self.http, S.url(cfg, "nexrad_l2"), site, end - window_s - 900,
                                                   end, ttl=self.site_refresh_s()):
                    vols[st] = ("arch", url)
            except ApiError as e:
                errors.append(f"Level 2 archive: {e}")
        if end >= time.time() - 120 and S.enabled(cfg, "nexrad_l2_live"):
            base = S.url(cfg, "nexrad_l2_live")
            try:
                for vnum in level2.newest_chunk_volumes(self.http, base, site, ttl=min(30, self.site_refresh_s())):
                    keys, done = level2.chunk_keys(self.http, base, site, vnum, ttl=min(15, self.site_refresh_s()))
                    st = level2.chunk_start(keys)
                    if not st or any(abs(st - t) < 5 for t in vols):
                        continue
                    if st >= end - window_s - 900:
                        vols[st] = ("live", vnum, tuple(k for _q, k in keys), done)
            except ApiError as e:
                errors.append(f"Level 2 live: {e}")
        return sorted(vols.items())

    def _l2_sweep(self, cfg, site, ref, moment, tenths):
        """(Sweep or None, angles, cache key) for one volume; decoded sweeps are kept."""
        if ref[0] == "arch":
            vkey = ref[1]
        else:
            vkey = f"live:{site}:{ref[1]}:{len(ref[2])}"
        ckey = f"{vkey}#{moment}{tenths}"
        with self.l3_lock:
            hit = self.l3_cache.get(ckey)
            if hit is not None:
                self.l3_cache.move_to_end(ckey)
            idx = self.l2_index.get(vkey)
        if hit is not None:
            return hit[1], (idx or {}).get(moment, []), ckey
        if ref[0] == "arch":
            raw = self.http.get_bytes(ref[1], ttl=0, disk_ttl=86400, min_age=30, sniff=False)
        else:
            base = S.url(cfg, "nexrad_l2_live")
            parts = pmap(lambda k: self.http.get_bytes(f"{base}/{k}", ttl=1800, disk_ttl=6 * 3600), ref[2], 8)
            raw = b"".join(parts)
        try:
            vol = level2.decode(raw, want=(moment,), name=vkey)
        except (level2.L2Error, struct.error, IndexError, ValueError, EOFError, OSError) as e:
            raise ApiError(0, f"couldn't read Level 2 volume {vkey.rsplit('/', 1)[-1]}: {e}")
        angles = vol.angles(moment)
        info = {m: vol.angles(m) for m in level2.MOMENT_ORDER}
        info["vcp"] = vol.vcp
        info["start"] = vol.start
        info["bytes"] = len(raw)
        cut = vol.pick(moment, tenths / 10.0)
        sweep = None
        if cut is not None:
            sweep = vol.sweep(moment, cut.elnum)
            if sweep.lat is None:
                st = self.site_info(site)
                sweep.lat, sweep.lon = st.get("lat"), st.get("lon")
            sweep.raw_bytes = len(raw)
        with self.l3_lock:
            self.l2_index[vkey] = info
            while len(self.l2_index) > 200:
                self.l2_index.popitem(last=False)
            if sweep is not None:
                old = self.l3_cache.pop(ckey, None)
                if old is not None:
                    self.l3_bytes -= old[1].nbytes()
                self.l3_cache[ckey] = (time.time(), sweep)
                self.l3_bytes += sweep.nbytes()
                while len(self.l3_cache) > 1 and (self.l3_bytes > 160 * 1024 * 1024 or len(self.l3_cache) > 400):
                    _u, gone = self.l3_cache.popitem(last=False)
                    self.l3_bytes -= gone[1].nbytes()
        return sweep, angles, ckey

    def _l2_frames(self, view, cfg, res, prod, table, n):
        site = view.site
        if self.site_info(site).get("type") == "TDWR":
            res.notes.append("Level 2 data comes from WSR-88D radars only; pick a NEXRAD site")
            return []
        errors = []
        end = view.end or time.time()
        window = (view.loop_min or 30) * 60 if not view.mini else 0
        vols = self.l2_volumes(cfg, site, end, window, errors)
        if not vols:
            res.notes += errors or [f"no Level 2 volumes from {site} " + ("then" if view.end else "in the last hour")]
            return []
        inside = [v for v in vols if v[0] >= end - window] or vols[-1:]
        picks = nexrad.thin(inside, n)
        # the volume being scanned may not have reached this angle yet: keep the one before as a stand-in
        if picks and picks[-1][1][0] == "live" and not picks[-1][1][3]:
            k = vols.index(picks[-1])
            if k > 0 and vols[k - 1] not in picks:
                picks = picks[:-1] + [vols[k - 1], picks[-1]]
        tenths = view.tilt if view.tilt else nexrad.L2_TILT

        def one(item):
            st, ref = item
            try:
                sweep, angles, ckey = self._l2_sweep(cfg, site, ref, prod.moment, tenths)
            except ApiError as e:
                return e
            if sweep is None:
                return None
            return (sweep.vol_time or st, self._layer(ckey, sweep, view, prod, table, res.gone), sweep,
                    ref[1] if ref[0] == "arch" else f"real-time volume {ref[1]}", angles, ref)

        got = pmap(one, picks, 3)
        ok = [g for g in got if g is not None and not isinstance(g, Exception)]
        bad = [g for g in got if isinstance(g, Exception)]
        if not ok:
            if bad:
                raise bad[-1]
            res.notes.append(f"no {prod.moment} at {tenths / 10.0:.1f}° in the newest volume")
            return []
        if bad:
            res.notes.append(f"{len(bad)} volume(s) couldn't be read: {bad[-1]}")
        ok.sort(key=lambda g: g[0])
        if len(ok) > n:
            ok = ok[-n:]
        res.l3_frames = [g[2] for g in ok]
        res.scans = [(g[0], "Level 2", g[3], getattr(g[2], "raw_bytes", 0)) for g in ok]
        last = ok[-1]
        res.scan = last[2].summary()
        angles = sorted(set().union(*[set(g[4]) for g in ok]))
        res.l2 = {"angles": angles, "vcp": last[2].vcp, "volumes": len(vols), "live": last[5][0] == "live"}
        res.radar_src = f"NEXRAD {site} Level 2 {prod.moment} {last[2].elevation:.1f}°"
        if res.site.get("lat") is None:
            res.site = dict(res.site, lat=last[2].lat, lon=last[2].lon)
        return [(g[0], g[1]) for g in ok]

    def _storm_cells(self, view, cfg, res):
        """Storm-algorithm overlays from the radar: cell tracks, hail, mesocyclones, TVS."""
        site = view.site
        objs = {}
        if res.gone():
            return
        if view.end and S.enabled(cfg, "nexrad_aws"):
            # archive view: the overlays saved in the bucket just before the chosen time
            base = S.url(cfg, "nexrad_aws")

            def one_old(item):
                name, (awips, _ds) = item
                try:
                    keys = nexrad.list_keys(self.http, base, nexrad.site3(site), awips, view.end - 1200, until=view.end)
                    return name, self._decoded(f"{base}/{keys[-1]}", 6 * 3600, True) if keys else None
                except ApiError:
                    return name, None

            for name, obj in pmap(one_old, list(nexrad.OVERLAYS.items()), 4):
                if obj is not None:
                    objs[name] = obj
        elif S.enabled(cfg, "tgftp"):
            base = S.url(cfg, "tgftp")

            def one(item):
                name, (_awips, ds) = item
                if res.gone():
                    return name, None
                try:
                    return name, self._decoded(nexrad.tgftp_url(site, ds, base), 90, False)
                except ApiError:
                    return name, None

            for name, obj in pmap(one, list(nexrad.OVERLAYS.items()), 4):
                if obj is not None:
                    objs[name] = obj
        attrs = {}
        if S.enabled(cfg, "iem") and not view.end:
            try:
                j = self.http.get_json(f"{S.url(cfg, 'iem')}/geojson/nexrad_attr.geojson", ttl=120, min_age=60)
                s3 = nexrad.site3(site)
                for f in j.get("features") or []:
                    p = f.get("properties") or {}
                    if p.get("nexrad") == s3 and p.get("storm_id"):
                        attrs[p["storm_id"]] = p
            except ApiError:
                pass
        sti = objs.get("sti")
        anchor = sti or next(iter(objs.values()), None)
        if anchor is None:
            return
        slat, slon = anchor.lat, anchor.lon

        def ll(x, y):
            return nexrad.from_xy(slat, slon, x, y)

        cells = []
        by_pos = {}
        if sti is not None:
            tracks_p = {(round(t[0][0], 2), round(t[0][1], 2)): t for t in sti.past if t}
            tracks_f = {(round(t[0][0], 2), round(t[0][1], 2)): t for t in sti.forecast if t}
            for st in sti.storms:
                pos = (round(st["x"], 2), round(st["y"], 2))
                lat, lon = ll(st["x"], st["y"])
                c = {"id": st["id"], "lat": lat, "lon": lon, "x": st["x"], "y": st["y"],
                     "past": [ll(x, y) for x, y in (tracks_p.get(pos) or [])[1:]],
                     "fcst": [ll(x, y) for x, y in (tracks_f.get(pos) or [])[1:]]}
                cells.append(c)
                by_pos[pos] = c
        for h in (objs.get("hail").hail if objs.get("hail") else []):
            if h["poh"] is None or h["poh"] < 0:
                continue
            pos = (round(h["x"], 2), round(h["y"], 2))
            c = by_pos.get(pos)
            if c is None:
                lat, lon = ll(h["x"], h["y"])
                c = {"id": "", "lat": lat, "lon": lon, "x": h["x"], "y": h["y"], "past": [], "fcst": []}
                cells.append(c)
                by_pos[pos] = c
            c["hail"] = {"poh": h["poh"], "posh": h["posh"], "size": h["size"]}
        meso = []
        for m in (objs.get("meso").meso if objs.get("meso") else []):
            lat, lon = ll(m["x"], m["y"])
            meso.append({"lat": lat, "lon": lon, "r_km": m.get("r") or 2.0, "kind": m.get("kind") or "meso"})
        tvs = []
        for t in (objs.get("tvs").tvs if objs.get("tvs") else []):
            lat, lon = ll(t["x"], t["y"])
            tvs.append({"lat": lat, "lon": lon, "kind": t["kind"]})
        for c in cells:
            a = attrs.get(c["id"])
            if a:
                c.update({"dbz": num(a.get("max_dbz")), "top": num(a.get("top")), "vil": num(a.get("vil")),
                          "drct": num(a.get("drct")), "sknt": num(a.get("sknt")),
                          "meso_rank": a.get("meso") if a.get("meso") not in (None, "NONE") else None,
                          "tvs_flag": a.get("tvs") if a.get("tvs") not in (None, "NONE") else None})
                if "hail" not in c and num(a.get("poh")) is not None:
                    c["hail"] = {"poh": num(a.get("poh")), "posh": num(a.get("posh")),
                                 "size": num(a.get("max_size")) or 0}
            self._cell_motion(c, anchor.vol_time)
            hlat, hlon = view.home
            c["dist"] = distance_mi(hlat, hlon, c["lat"], c["lon"])
            c["bearing"] = bearing_deg(hlat, hlon, c["lat"], c["lon"])
            c["eta"] = self._cell_eta(c, view.home, anchor.vol_time)
            px, py = view.to_px(c["lat"], c["lon"])
            c["in_view"] = 0 <= px < view.w and 0 <= py < view.h
        res.cells = sorted(cells, key=self._cell_rank)
        res.meso, res.tvs = meso, tvs

    @staticmethod
    def _cell_motion(c, t0):
        f = c.get("fcst") or []
        if f:
            d = distance_mi(c["lat"], c["lon"], f[0][0], f[0][1])
            c["speed_mph"] = d * 4.0 if d is not None else None       # forecast points are 15 minutes apart
            c["toward"] = bearing_deg(c["lat"], c["lon"], f[0][0], f[0][1])
        elif c.get("sknt"):
            c["speed_mph"] = c["sknt"] * 1.15078
            c["toward"] = (c["drct"] + 180.0) % 360.0 if c.get("drct") is not None else None

    @staticmethod
    def _cell_eta(c, home, t0):
        """When the cell's forecast track passes within 4 miles of home (epoch), or None."""
        pts = [(c["lat"], c["lon"])] + list(c.get("fcst") or [])
        if len(pts) < 2 or not t0:
            return None
        hlat, hlon = home
        best = None
        for k in range(len(pts) - 1):
            (a_lat, a_lon), (b_lat, b_lon) = pts[k], pts[k + 1]
            for step in range(0, 11):
                f = step / 10.0
                la, lo = a_lat + (b_lat - a_lat) * f, a_lon + (b_lon - a_lon) * f
                d = distance_mi(hlat, hlon, la, lo)
                if d is not None and (best is None or d < best[0]):
                    best = (d, (k + f) * 15 * 60)
        if best and best[0] <= 4.0:
            return {"t": t0 + best[1], "miss_mi": best[0]}
        return None

    @staticmethod
    def _cell_rank(c):
        """Cells on the map first, then the most threatening: TVS, mesocyclone, severe hail, strength."""
        h = c.get("hail") or {}
        return (0 if c.get("in_view") else 1, 0 if c.get("eta") else 1, 0 if c.get("tvs_flag") else 1,
                0 if c.get("meso_rank") else 1, -(h.get("posh") or 0), -(c.get("dbz") or 0), c.get("dist") or 9e9)

    def _cached_frame(self, url):
        with self.frame_lock:
            hit = self.frame_cache.get(url)
            if hit is not None:
                self.frame_cache.move_to_end(url)
                return hit
        img = self._img(url, ttl=3600)
        with self.frame_lock:
            if url not in self.frame_cache:
                self.frame_cache[url] = img
                self.frame_bytes += img.size[0] * img.size[1] * 4
            while self.frame_cache and (self.frame_bytes > 96 * 1024 * 1024 or len(self.frame_cache) > 80):
                _u, gone = self.frame_cache.popitem(last=False)
                self.frame_bytes -= gone.size[0] * gone.size[1] * 4
        return img

    def _satellite(self, view, cfg, res, times):
        if not S.enabled(cfg, "gibs"):
            return {}
        layer = "GOES-West_ABI_Band13_Clean_Infrared" if view.lon < -105 else "GOES-East_ABI_Band13_Clean_Infrared"
        base = S.url(cfg, "gibs")
        out = {}
        for t in times or [time.time()]:
            tt = int(t - 15 * 60) // 600 * 600
            stamp = time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(tt))
            url = (f"{base}/wms/epsg3857/best/wms.cgi?SERVICE=WMS&REQUEST=GetMap&VERSION=1.1.1&LAYERS={layer}"
                   f"&STYLES=&SRS=EPSG:3857&BBOX={view.bbox()}&WIDTH={view.w}&HEIGHT={view.h}"
                   f"&FORMAT=image/png&TRANSPARENT=true&TIME={stamp}")
            try:
                img = self._cached_frame(url)
            except ApiError as e:
                res.notes.append(f"satellite: {e}")
                break
            lum = img.convert("L")
            alpha = lum.point(lambda v: max(0, min(210, (v - 120) * 3)))
            cloud = img.copy()
            cloud.putalpha(gfx.ImageChops.multiply(alpha, img.getchannel("A")))
            out[t] = cloud
        if out:
            res.sat = True
        return out

    # -- overlays ---------------------------------------------------------------------
    def _places(self, view, cfg, held=False):
        """Named places to label the map with, the biggest first. They're asked for a box
        around the view snapped to a grid, so the next pan (or a zoom in) finds them here.
        held: only places already here (the first picture after a move doesn't wait)."""
        if not S.enabled(cfg, "tigerweb") or not (view.in_conus() or view.lat > 17):
            return []
        x0, y0, x1, y1 = view.x0, view.y0, view.x1, view.y1
        ext = max(1.0, x1 - x0, y1 - y0)
        for box, out in reversed(list(self.places_cache.items())):
            # a box much bigger than the view (it was zoomed in) has too few of the places in it
            if (box[0] <= x0 and box[1] <= y0 and box[2] >= x1 and box[3] >= y1
                    and (held or max(box[2] - box[0], box[3] - box[1]) <= 4 * ext)):
                return out
        g = 2.0 ** math.floor(math.log2(ext))     # half the view's size to all of it
        box = (math.floor((x0 - ext / 4) / g) * g, math.floor((y0 - ext / 4) / g) * g,
               math.ceil((x1 + ext / 4) / g) * g, math.ceil((y1 + ext / 4) / g) * g)
        index = self.place_index
        if index is not None:          # every place is here (preloaded): no download, no wait
            out = [(name, la, lo, area) for x, y, name, la, lo, area in index
                   if box[0] <= x <= box[2] and box[1] <= y <= box[3]][:1000]
            self.places_cache[box] = out
            while len(self.places_cache) > 40:
                self.places_cache.popitem(last=False)
            return out
        if held:
            return []
        base = S.url(cfg, "tigerweb")
        q = urllib.parse.urlencode({
            "geometry": f"{box[0]:.0f},{box[1]:.0f},{box[2]:.0f},{box[3]:.0f}",
            "geometryType": "esriGeometryEnvelope", "inSR": 3857, "spatialRel": "esriSpatialRelIntersects",
            "outFields": "BASENAME,CENTLAT,CENTLON,AREALAND", "returnGeometry": "false",
            "orderByFields": "AREALAND DESC", "resultRecordCount": 1000, "f": "json"})
        try:
            j = self.http.get_json(f"{base}/arcgis/rest/services/TIGERweb/tigerWMS_Current/MapServer/28/query?{q}",
                                   ttl=86400 * 7, disk_ttl=86400 * 30)
        except ApiError:
            return []
        out = []
        for f in j.get("features") or []:
            a = f.get("attributes") or {}
            la, lo = num(a.get("CENTLAT")), num(a.get("CENTLON"))
            if la is None or lo is None:
                continue
            out.append((a.get("BASENAME") or "", la, lo, num(a.get("AREALAND")) or 0))
        self.places_cache[box] = out
        while len(self.places_cache) > 40:
            self.places_cache.popitem(last=False)
        return out

    def load_place_index(self, cfg=None):
        """Every named place in the country (about 20,000, one download kept on disk for a month),
        so the map's place names never wait for the network. False when it couldn't load."""
        cfg = cfg or self.cfg()
        if self.place_index is not None:
            return True
        if not S.enabled(cfg, "tigerweb"):
            return False
        base = S.url(cfg, "tigerweb")
        out, offset = [], 0
        try:
            for _page in range(10):
                q = urllib.parse.urlencode({
                    "where": "1=1", "outFields": "BASENAME,CENTLAT,CENTLON,AREALAND", "returnGeometry": "false",
                    "orderByFields": "AREALAND DESC", "resultOffset": offset, "resultRecordCount": 25000,
                    "f": "json"})
                j = self.http.get_json(f"{base}/arcgis/rest/services/TIGERweb/tigerWMS_Current/MapServer/28/query?{q}",
                                       ttl=0, disk_ttl=PIECE_DISK_S, keep=False, min_age=0)
                feats = j.get("features") or [] if isinstance(j, dict) else []
                for f in feats:
                    a = f.get("attributes") or {} if isinstance(f, dict) else {}
                    la, lo = num(a.get("CENTLAT")), num(a.get("CENTLON"))
                    if la is None or lo is None or not -85 < la < 85:
                        continue
                    x, y = merc(la, lo)
                    out.append((x, y, str(a.get("BASENAME") or ""), la, lo, num(a.get("AREALAND")) or 0))
                if not feats or not j.get("exceededTransferLimit"):
                    break
                offset += len(feats)
        except ApiError:
            return False
        if len(out) < 1000:            # not the whole country: the per-view queries stay
            return False
        out.sort(key=lambda p: -p[5])
        with self.lock:
            self.place_index = out
            self.places_cache.clear()
        return True

    def preload(self, views, spans, cfg=None):
        """What the Radar screen needs, fetched at startup on a background thread (Settings >
        Radar > Map > Preload): the radar list, every place name, the map pieces for the whole
        country at the national zooms and around home at the others (kept on disk for a month,
        so later startups only check them), and the newest scans of the radars around home.

        views: the Radar screen's map at home as it'd be drawn now (one per pane size); spans:
        its zooms (miles across). It runs a few downloads at a time and waits while the map
        moves or a picture is drawn."""
        cfg = cfg or self.cfg()
        st = self.preload_state = {"phase": "radars", "done": 0, "total": 0, "started": time.time()}
        try:
            self.sites()
            st["phase"] = "places"
            self.load_place_index(cfg)
            home = views[0] if views else None
            if home is not None and home.source == "site":
                st["phase"] = "radar scans"
                for near in nexrad.nearest_sites(self.sites(block=False), home.lat, home.lon, n=6):
                    v = copy.copy(home)
                    v.site = near["id"]
                    self.warm(v)
            if S.enabled(cfg, "tigerweb"):
                st["phase"] = "map"
                urls = []
                seen = set()
                for view in views:
                    for key in self._preload_pieces(view, spans):
                        if key not in seen:
                            seen.add(key)
                            urls.append(self._piece_url(cfg, key))
                todo = [u for u in urls if not self.http.on_disk(u, PIECE_DISK_S)]
                st["total"], st["done"] = len(urls), len(urls) - len(todo)
                lock = threading.Lock()

                def one(url):
                    while self.drawing() or time.time() < self.hold_until + 0.5:
                        time.sleep(0.2)        # the map in use goes first
                    try:
                        self.http.get_image(url, ttl=0, min_age=0, disk_ttl=PIECE_DISK_S, keep=False)
                    except ApiError:
                        pass
                    with lock:
                        st["done"] += 1

                pmap(one, todo, PRELOAD_WORKERS)
        except Exception as e:  # a head start only: the screen fetches what it needs as before
            st["error"] = f"{type(e).__name__}: {e}"
        st["phase"] = "done"
        st["finished"] = time.time()
        self._poke()

    def _preload_pieces(self, view, spans):
        """The map pieces to preload for a pane like this one: the whole country (lower 48) at
        the national zooms, the region around home (where the view is) at the regional ones,
        and the map at home closer in."""
        view = view.carrier()
        small = view.mode != "pixels"
        scale = 2 if small else 1
        keys = []
        for span in spans:
            centers = [(view.lat, view.lon)]
            if span >= NATIONAL_SPAN:
                # the map centered anywhere over the lower 48, every half a view (each latitude
                # has its own scale: a span is that many miles across at the map's center)
                probe = View(38.0, -96.0, span, view.w, view.h, view.yscale, view.mode)
                dx, dy = (probe.x1 - probe.x0) / 2, (probe.y1 - probe.y0) / 2
                xa, ya = merc(28.0, -122.0)
                xb, yb = merc(46.0, -72.0)
                centers = [inv_merc(xa + i * dx, ya + j * dy)
                           for j in range(int((yb - ya) / dy) + 2) for i in range(int((xb - xa) / dx) + 2)]
            elif span >= REGION_SPAN:
                # the region around home: the map moved a view's width or height either way
                probe = View(view.lat, view.lon, span, view.w, view.h, view.yscale, view.mode)
                w, h = probe.x1 - probe.x0, probe.y1 - probe.y0
                centers = [inv_merc(probe.cx + i * w, probe.cy + j * h) for j in (-1, 0, 1) for i in (-1, 0, 1)]
            for lat, lon in centers:
                v = View(lat, lon, span, view.w, view.h, view.yscale, view.mode, basemap=view.basemap,
                         mapcolors=view.mapcolors)
                q, _px0, _py0, _pw, _ph, ij = _pieces(v, scale)
                keys += [(svc, lay, dpi, q, i, j) for svc, lay, dpi, *_r in self._map_lines(v, small) for i, j in ij]
        return keys

    def _metrics(self, view):
        """Approximate size of one label character in image pixels."""
        if view.mode == "pixels":
            fsize = _fsize(view, 15 if view.w > 900 else 13 if view.w > 500 else 11)
            return fsize * 0.62, fsize * 1.25
        if view.mode == "blocks":
            return 1.0, 2.0
        if view.mode == "sextants":
            return 2.0, 3.0
        return 1.0, 1.0

    def _place_labels(self, view, cfg, boxes, held=False):
        places = self._places(view, cfg, held)
        if not places:
            return []
        cw, ch = self._metrics(view)
        if view.mode == "pixels":
            limit = 40 if not view.mini else 12
        else:
            limit = (16 if view.mode in ("blocks", "sextants") else 12) if not view.mini else 5
        out = []
        for name, la, lo, _area in places:
            px, py = view.to_px(la, lo)
            if not (0 <= px < view.w and 0 <= py < view.h):
                continue
            wbox = (len(name) + 1.5) * cw
            for anchor in ("l", "r", "t", "b"):
                if anchor == "l":
                    box = (px - 0.8 * cw, py - ch * 0.55, px + wbox, py + ch * 0.55)
                elif anchor == "r":
                    box = (px - wbox, py - ch * 0.55, px + 0.8 * cw, py + ch * 0.55)
                elif anchor == "t":
                    box = (px - wbox / 2, py - ch * 1.6, px + wbox / 2, py + ch * 0.3)
                else:
                    box = (px - wbox / 2, py - ch * 0.3, px + wbox / 2, py + ch * 1.6)
                if box[0] < 0 or box[2] > view.w or box[1] < 0 or box[3] > view.h:
                    continue
                if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes):
                    continue
                boxes.append(box)
                out.append((name, px, py, anchor))
                break
            if len(out) >= limit:
                break
        return out

    def _station_temps(self, view, snap, boxes):
        rows = (snap.get("iem") or {}).get("rows") or []
        cand = []
        now = time.time()
        for r in rows:
            t = num(r.get("tmpf"))
            la, lo = num(r.get("lat")), num(r.get("lon"))
            ts = iso_epoch(r.get("utc_valid"))
            if t is None or la is None or not ts or now - ts > 2 * 3600:
                continue
            px, py = view.to_px(la, lo)
            if not (2 <= px < view.w - 2 and 2 <= py < view.h - 2):
                continue
            pri = 0 if (r.get("network") or "").endswith(("ASOS", "AWOS")) else 1
            cand.append((pri, r.get("_dist") or 0, px, py, (t - 32) * 5 / 9, r.get("station")))
        for st in ((snap.get("stations") or {}).get("list") or []):
            o = st.get("obs") or {}
            if o.get("temp") is None or st.get("stale") or st.get("lat") is None:
                continue
            px, py = view.to_px(st["lat"], st["lon"])
            if 2 <= px < view.w - 2 and 2 <= py < view.h - 2:
                cand.append((2, st["dist"], px, py, o["temp"], st["id"]))
        cand.sort()
        cw, ch = self._metrics(view)
        limit = 28 if view.mode == "pixels" else 14 if view.mode in ("blocks", "sextants") else 10
        if view.mini:
            limit = max(3, limit // 3)
        out = []
        for _p, _d, px, py, tc, sid in cand:
            box = (px - 1.6 * cw, py - ch * 0.55, px + 1.6 * cw, py + ch * 0.55)
            if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes):
                continue
            boxes.append(box)
            out.append((px, py, tc, sid))
            if len(out) >= limit:
                break
        return out

    def _draw_range(self, d, view, res, pix):
        """Range rings every 50 km around the radar, and its edge for this product."""
        l3 = res.l3_frames[-1] if res.l3_frames else None
        if l3 is None or not pix:
            return
        sx, sy = view.to_px(l3.lat, l3.lon)
        km_px = 1.0 / (view.mi_per_px * 1.609344)
        edge = l3.nbins * l3.bin_km if l3.radials else 230.0
        small = gfx.font(_fsize(view, 11 if view.w > 900 else 10), bold=True)
        for k in range(50, int(edge) + 1, 50):
            r = k * km_px
            if r < 8:
                continue
            _dashed(d, [(sx + r * math.cos(a / 36.0 * math.pi), sy + r * math.sin(a / 36.0 * math.pi) / view.yscale)
                        for a in range(73)], (200, 210, 255, 90), 1, 6)
            lx, ly = sx, sy - r / view.yscale
            if 0 <= lx < view.w and 0 <= ly < view.h:
                gfx.draw_text(d, (lx, ly - 2), f"{k} km" if not view.imperial else f"{k / 1.609344:.0f} mi", small,
                              (210, 220, 255, 200), anchor="mb", stroke=2, stroke_fill=(0, 0, 30, 255))
        r = edge * km_px
        d.ellipse([sx - r, sy - r / view.yscale, sx + r, sy + r / view.yscale], outline=(255, 255, 255, 120), width=1)

    def _draw_sites(self, d, view, res, pix):
        """Every radar on the map (click one to switch to it); hidden on maps wider than the
        Settings > Radar > Map threshold."""
        res.site_marks = []
        if view.span_mi > (view.opt("sitespan") or 2000):
            return
        small = gfx.font(_fsize(view, 11 if view.w > 900 else 10), bold=True) if pix else None
        for st in self.sites():
            px, py = view.to_px(st["lat"], st["lon"])
            if not (0 <= px < view.w and 0 <= py < view.h):
                continue
            on = st["id"] == view.site
            tdwr = st.get("type") == "TDWR"
            res.site_marks.append((st["id"], px, py))
            if pix:
                col = (255, 214, 0, 255) if on else (255, 170, 120, 235) if tdwr else (120, 230, 255, 235)
                if tdwr:
                    d.rectangle([px - 5, py - 5, px + 5, py + 5], outline=(0, 0, 0, 200), width=4)
                    d.rectangle([px - 5, py - 5, px + 5, py + 5], outline=col, width=2)
                else:
                    d.ellipse([px - 6, py - 6, px + 6, py + 6], outline=(0, 0, 0, 200), width=4)
                    d.ellipse([px - 6, py - 6, px + 6, py + 6], outline=col, width=2)
                d.ellipse([px - 2, py - 2, px + 2, py + 2], fill=col)
                gfx.draw_text(d, (px, py + 8), st["id"], small, col, anchor="mt", stroke=2,
                              stroke_fill=(0, 0, 30, 255))
            else:
                res.marks.append((px, py, "◉" if on else "▣" if tdwr else "◎",
                                  (255, 214, 0) if on else (255, 170, 120) if tdwr else (120, 230, 255), st["id"]))

    def _draw_markers(self, img, d, view, snap, res, pix):
        """Your markers: a shape (or your own picture) in its color, with its name."""
        small = gfx.font(_fsize(view, 12 if view.w > 900 else 10), bold=True) if pix else None
        for m in snap.get("markers") or []:
            try:
                px, py = view.to_px(float(m["lat"]), float(m["lon"]))
            except (KeyError, TypeError, ValueError):
                continue
            if not (-10 <= px < view.w + 10 and -10 <= py < view.h + 10):
                continue
            rgb = _hex(m.get("color"), (240, 60, 120))
            icon = m.get("icon") or "pin"
            name = str(m.get("name") or "")
            if not pix:
                res.marks.append((px, py, MARKER_CHARS.get(icon, "⚑"), rgb, name[:10]))
                continue
            top = marker_icon(img, d, px, py, icon, rgb, m.get("image"))
            if name:
                gfx.draw_text(d, (px + 9, top + 6), name, small, (255, 245, 250, 255), anchor="lm", stroke=2,
                              stroke_fill=(30, 0, 15, 255))
            res.hover.append(("pt", px, top + 6, 9, f"{name}\n{float(m['lat']):.4f}, {float(m['lon']):.4f}"))

    def _motion_arrow(self, d, view, mo, rgb):
        px, py = view.to_px(mo["lat"], mo["lon"])
        if not (0 <= px < view.w and 0 <= py < view.h):
            return
        mph = (mo.get("kt") or 0) * 1.15078
        if mph < 3 or mo.get("toward") is None:
            d.ellipse([px - 4, py - 4, px + 4, py + 4], outline=(255, 255, 255, 230), width=2)
            return
        dist_mi = mph * 0.25           # 15 minutes of travel
        ang = view.screen_angle(mo["toward"])
        ex = px + math.sin(ang) * dist_mi / view.mi_per_px
        ey = py - math.cos(ang) * dist_mi / view.mi_per_px / view.yscale
        d.line([(px, py), (ex, ey)], fill=(0, 0, 0, 180), width=5)
        d.line([(px, py), (ex, ey)], fill=(255, 255, 255, 240), width=2)
        for side in (-1, 1):
            a2 = ang + math.pi + side * 0.45
            d.line([(ex, ey), (ex + math.sin(a2) * 9, ey - math.cos(a2) * 9)], fill=(255, 255, 255, 240), width=2)
        d.ellipse([px - 3, py - 3, px + 3, py + 3], fill=rgb + (255,), outline=(255, 255, 255, 255))

    def _draw_cells(self, d, view, res, pix):
        """Storm tracks and algorithm symbols (site radar)."""
        if view.source != "site" or not view.cells:
            return
        w, h = view.w, view.h

        def inside(px, py, pad=0):
            return -pad <= px < w + pad and -pad <= py < h + pad

        small = gfx.font(_fsize(view, 11 if view.w > 900 else 10), bold=True) if pix else None
        for c in res.cells:
            px, py = view.to_px(c["lat"], c["lon"])
            if not inside(px, py, 40):
                continue
            past = [view.to_px(la, lo) for la, lo in c.get("past") or []] if view.past else []
            fc = [view.to_px(la, lo) for la, lo in c.get("fcst") or []] if view.fcst else []
            if pix:
                if past:
                    d.line([(px, py)] + past, fill=(200, 200, 225, 150), width=1)
                    for qx, qy in past:
                        d.ellipse([qx - 2, qy - 2, qx + 2, qy + 2], fill=(200, 200, 225, 170))
                if fc:
                    d.line([(px, py)] + fc, fill=(0, 0, 0, 160), width=4)
                    d.line([(px, py)] + fc, fill=(255, 255, 255, 235), width=2)
                    for qx, qy in fc:
                        d.ellipse([qx - 3, qy - 3, qx + 3, qy + 3], fill=(255, 255, 255, 235), outline=(0, 0, 0, 200))
                hail = c.get("hail") or {}
                if (hail.get("posh") or 0) >= 50 or (hail.get("poh") or 0) >= 50:
                    severe = (hail.get("posh") or 0) >= 50
                    col = (255, 230, 0, 255) if severe else (60, 230, 90, 255)
                    tri = [(px, py - 15), (px - 7, py - 4), (px + 7, py - 4)]
                    d.polygon(tri, fill=col if severe else None, outline=(0, 0, 0, 255) if severe else col)
                    if severe and hail.get("size"):
                        gfx.draw_text(d, (px + 9, py - 12), f'{hail["size"]:.2f}"'.replace("0.", "."), small,
                                      (255, 240, 120, 255), anchor="lm", stroke=2, stroke_fill=(0, 0, 0, 255))
                d.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(30, 30, 40, 220), outline=(255, 255, 255, 255),
                          width=2)
                if c.get("id"):
                    gfx.draw_text(d, (px + 6, py + 5), c["id"], small, (235, 240, 255, 255), anchor="lt",
                                  stroke=2, stroke_fill=(0, 0, 0, 255))
            else:
                hail = c.get("hail") or {}
                ch, col = "+", (235, 240, 255)
                if (hail.get("posh") or 0) >= 50:
                    ch, col = "▲", (255, 230, 0)
                res.marks.append((px, py, ch, col, c.get("id") or ""))
        for m in getattr(res, "meso", []):
            px, py = view.to_px(m["lat"], m["lon"])
            if not inside(px, py, 20):
                continue
            weak = "weak" in m["kind"]
            if pix:
                r = max(6.0, (m["r_km"] or 2.0) / 1.609344 / view.mi_per_px)
                d.ellipse([px - r, py - r, px + r, py + r], outline=(0, 0, 0, 170), width=4 if not weak else 3)
                d.ellipse([px - r, py - r, px + r, py + r], outline=(255, 225, 0, 255 if not weak else 170),
                          width=2 if not weak else 1)
            else:
                res.marks.append((px, py, "◎" if not weak else "o", (255, 225, 0), ""))
        for t in getattr(res, "tvs", []):
            px, py = view.to_px(t["lat"], t["lon"])
            if not inside(px, py, 20):
                continue
            if pix:
                tri = [(px - 8, py - 6), (px + 8, py - 6), (px, py + 9)]
                if t["kind"] == "TVS":
                    d.polygon(tri, fill=(255, 20, 30, 255), outline=(0, 0, 0, 255))
                else:
                    d.polygon(tri, outline=(255, 40, 40, 255))
            else:
                res.marks.append((px, py, "▼", (255, 40, 40), t["kind"]))

    def _draw_labels(self, d, view, res):
        fsize = _fsize(view, 15 if view.w > 900 else 13 if view.w > 500 else 11)
        fnt = gfx.font(fsize, bold=True)
        small = gfx.font(max(9, fsize - 2), bold=True)
        if view.labels:
            for name, px, py, anchor in res.labels:
                d.ellipse([px - 3, py - 3, px + 3, py + 3], fill=(255, 255, 255, 255), outline=(0, 0, 40, 255))
                pos, anc = {"l": ((px + 6, py), "lm"), "r": ((px - 6, py), "rm"),
                            "t": ((px, py - 5), "mb"), "b": ((px, py + 5), "mt")}[anchor]
                gfx.draw_text(d, pos, name, fnt, (255, 255, 255, 255), anchor=anc, stroke=2,
                              stroke_fill=(5, 10, 40, 255))
        if view.stations:
            for px, py, tc, _sid in res.temps:
                txt = view.temp_text(tc)
                col = (255, 236, 120) if tc >= 22.2 else (150, 220, 255) if tc < 4.4 else (255, 255, 255)
                gfx.draw_text(d, (px, py), txt, small, col + (255,), anchor="mm", stroke=2,
                              stroke_fill=(30, 10, 60, 255))

    def _stamp_time(self, img, t, view, res=None):
        """A small translucent card in the corner: radar, product, tilt and scan time."""
        if view.mini:
            return
        d = gfx.ImageDraw.Draw(img, "RGBA")
        big = gfx.font(_fsize(view, 16 if view.w > 900 else 12), bold=True)
        small = gfx.font(_fsize(view, 13 if view.w > 900 else 10), bold=True)
        when = clock_text(t, view.opt("tz", ""), view.opt("clock", "12"))
        if view.end:
            import datetime as _dt
            day = _dt.datetime.fromtimestamp(t, zone(view.opt("tz", ""))) if view.opt("tz") else \
                _dt.datetime.fromtimestamp(t)
            when = day.strftime("%Y-%m-%d ") + when
        if res is not None and view.source == "site" and res.product is not None:
            el = (res.scan or {}).get("elevation")
            title = f"{view.site}  {res.product.name}" + (f"  {el:.1f}°" if el else "")
        else:
            title = "NOAA MRMS mosaic" if "MRMS" in (getattr(res, "radar_src", "") or "") else \
                (getattr(res, "radar_src", "") or "Radar")
        why = ""
        if res is not None and getattr(res, "empty", False) and res.notes:
            why = str(res.notes[-1])                   # no scans: say why on the map itself
            why = why if len(why) <= 64 else why[:63] + "…"
        tw = max(gfx.text_width(d, title, small), gfx.text_width(d, when, big),
                 gfx.text_width(d, why, small) if why else 0)
        lh1 = (small.size if hasattr(small, "size") else 12) + 4
        lh2 = (big.size if hasattr(big, "size") else 16) + 2
        box = [8, 8, 8 + tw + 20, 8 + lh1 + lh2 + 12 + (lh1 if why else 0)]
        if hasattr(d, "rounded_rectangle"):
            d.rounded_rectangle(box, radius=7, fill=(6, 12, 46, 200), outline=(120, 150, 255, 120), width=1)
        else:
            d.rectangle(box, fill=(6, 12, 46, 200))
        gfx.draw_text(d, (18, 14), title, small, (205, 220, 255, 255), anchor="la")
        gfx.draw_text(d, (18, 14 + lh1), when, big, (255, 214, 0, 255), anchor="la")
        if why:
            gfx.draw_text(d, (18, 14 + lh1 + lh2 + 2), why, small, (255, 160, 130, 255), anchor="la")
        res.stamp_box = tuple(box)

    # -- nowcast ----------------------------------------------------------------------
    def _analyze(self, view, frames, snap, levels=None):
        """Nowcast from mosaic frames: from their levels (MRMS reflectivity, levels: time ->
        'L' picture), else reading reflectivity back from the colours."""
        valid = [(t, img) for t, img in frames if img is not None]
        if not valid:
            return {}

        def wet_map(t, img):
            lv = (levels or {}).get(t)
            if lv is not None:
                w, h = lv.size
                f = min(1.0, 200 / max(w, h))
                small = lv.resize((max(1, int(w * f)), max(1, int(h * f))), gfx.NEAREST) if f < 1 else lv
                return _despeckle(small.point(_LEVEL_WET)), f
            m, f = dbz_map(img)
            return _despeckle(m.point(lambda v: v if v >= 18 else 0)), f

        t_last, last = valid[-1]
        dmap, f = wet_map(t_last, last)
        old = None
        if len(valid) >= 3:
            t_old, img_old = valid[max(0, len(valid) - 4)]
            old = (t_old, wet_map(t_old, img_old)[0])
        return self._nowcast(view, t_last, dmap, old, f, len(valid))

    def _last_cells(self, view, res):
        """The storm cells of the newest picture from this radar (a first picture's, until its own)."""
        with self.lock:
            for r in reversed(self.results.values()):
                if r.view.site == view.site and r.view.source == "site" and not r.preview:
                    res.cells, res.meso, res.tvs = r.cells, r.meso, r.tvs
                    return

    def _last_analysis(self, view):
        """The nowcast of the newest picture of this radar and look (a moment old)."""
        look = view.look()
        with self.lock:
            for r in reversed(self.results.values()):
                if r.analysis and r.view.look() == look and r.view.site == view.site:
                    return r.analysis
        return {}

    def _analyze_l3(self, view, cfg, res):
        """Nowcast straight from the decoded scans (true dBZ, not colours), whatever product
        is on screen: it always reads base reflectivity (0.5 degrees).

        Only echo that the radar's own dual-pol rain-rate product (DPR, from the same volume
        scan) calls precipitation counts, so the 'bloom' of birds, insects, dust and clutter
        around a radar on a clear night is never reported as rain. DPR comes out a few
        minutes after the volume's first tilt, so this uses the newest volume that has both."""
        ref = nexrad.PRODUCT_BY_KEY["ref"]
        try:
            refs, _e = self.product_keys(cfg, view.site, ref, 0, 30)
        except ApiError:
            refs = []
        rate = nexrad.PRODUCT_BY_KEY.get("rate")
        try:
            dprs = self.product_keys(cfg, view.site, rate, 0, 30)[0] if rate else []
        except ApiError:
            dprs = []

        def dpr_near(t):
            m = min(dprs, key=lambda p: abs(p[0] - t), default=None)
            return m[1] if m is not None and abs(m[0] - t) <= 300 else None

        chosen = []   # [(time, ref url or Level3, dpr url)] newest first
        if refs:
            new = next(((t, u, dpr_near(t)) for t, u in reversed(refs) if dpr_near(t)), None)
            if new is None or refs[-1][0] - new[0] > 900:
                new = (refs[-1][0], refs[-1][1], None)   # no rain-rate product: go by reflectivity alone
            chosen.append(new)
            older = [(t, u) for t, u in refs if 600 <= new[0] - t <= 1800]
            if older:
                t, u = min(older, key=lambda p: abs(new[0] - p[0] - 1200))
                chosen.append((t, u, dpr_near(t)))
        elif view.product in ("ref", "cr") and res.l3_frames:
            frames = res.l3_frames   # no listing (e.g. the AWS source is off): the scans on screen
            chosen.append((frames[-1].vol_time or time.time(), frames[-1], None))
            if len(frames) >= 3:
                old = frames[max(0, len(frames) - 4)]
                chosen.append((old.vol_time or 0, old, None))
        if not chosen:
            return {}
        ckey = (view.geo_key(), view.site, (round(view.home[0], 4), round(view.home[1], 4)),
                tuple((t, bool(d)) for t, _u, d in chosen))
        with self.lock:
            hit = self.analysis_cache.get(ckey)
        if hit is not None:
            return hit
        scans = []
        for t, u, d in chosen:
            try:
                l3 = u if isinstance(u, nexrad.Level3) else self._decoded(u, 6 * 3600, True)
            except ApiError:
                if not scans:
                    return {}
                break
            try:
                dl3 = self._decoded(d, 6 * 3600, True) if d else None
            except ApiError:
                dl3 = None
            scans.append((t, l3, dl3))
        slat, slon = scans[0][1].lat, scans[0][1].lon
        clear_air = (scans[0][1].summary().get("mode") or "") == "clear air"
        f = min(1.0, 160.0 / max(view.w, view.h, 1))
        sw, sh = max(1, int(view.w * f)), max(1, int(view.h * f))
        pts = [nexrad.to_xy(slat, slon, *view.from_px((x + 0.5) / f, (y + 0.5) / f))
               for y in range(sh) for x in range(sw)]
        maps = []
        rejected = strong = 0
        for n, (t, l3, d) in enumerate(scans):
            floor = 25 if clear_air else 18   # without the dual-pol check
            vals = bytearray(sw * sh)
            for i, (xk, yk) in enumerate(pts):
                v = l3.value_at(xk, yk)[1]
                if v is None or v < 5:
                    continue
                if d is not None:
                    lev = d.value_at(xk, yk)[0]
                    if lev is not None:          # inside the rain-rate product's range
                        if n == 0 and v >= 18:
                            strong += 1
                            rejected += lev == 0
                        if lev > 0:              # the radar says: precipitation
                            vals[i] = int(max(15, min(80, v)))
                        continue
                if v >= floor:
                    vals[i] = int(min(80, v))
            maps.append(_despeckle(gfx.Image.frombytes("L", (sw, sh), bytes(vals))))
        old = (scans[1][0], maps[1]) if len(maps) > 1 else None
        out = self._nowcast(view, scans[0][0], maps[0], old, f, len(scans))
        out["checked"] = scans[0][2] is not None
        if strong >= 12 and rejected >= strong * 0.5:
            out["nonmet"] = rejected / max(1, strong)
        with self.lock:
            if len(self.analysis_cache) > 40:
                self.analysis_cache.clear()
            self.analysis_cache[ckey] = out
        return out

    def _nowcast(self, view, t_last, dmap, old, f, nframes):
        """Nearest / heaviest precipitation, motion and arrival from small maps of dBZ
        (0 where it's dry)."""
        sw, sh = dmap.size
        mpp = view.mi_per_px / f
        hx, hy = view.to_px(*view.home)
        cx, cy = hx * f, hy * f
        px = dmap.load()
        ys = view.yscale
        best_near, best_heavy = None, None
        total = wet = 0
        for y in range(sh):
            for x in range(sw):
                v = px[x, y]
                total += 1
                if not v:
                    continue
                wet += 1
                dist = math.hypot((x - cx), (y - cy) * ys) * mpp
                if best_near is None or dist < best_near[0]:
                    best_near = (dist, x, y, v)
                if best_heavy is None or v > best_heavy[3] or (v == best_heavy[3] and dist < best_heavy[0]):
                    best_heavy = (dist, x, y, v)
        out = {"time": t_last, "coverage": wet / max(1, total), "frames": nframes}

        def where(entry):
            dist, x, y, v = entry
            lat, lon = view.from_px(x / f, y / f)
            return {"dist": dist, "bearing": bearing_deg(view.home[0], view.home[1], lat, lon), "dbz": v,
                    "word": intensity_word(v)}

        if best_near:
            out["nearest"] = where(best_near)
            out["overhead"] = best_near[0] <= max(2.0, mpp * 1.5)
        if best_heavy:
            out["heaviest"] = where(best_heavy)
        if old is not None and wet >= 12:
            t_old, omap = old
            dt_h = (t_last - t_old) / 3600.0
            if dt_h > 0.05:
                motion = self._motion(omap, dmap, dt_h, mpp, ys)
                if motion:
                    out["motion"] = motion
                    eta = self._eta(dmap, cx, cy, motion, mpp, ys)
                    if eta:
                        out["eta"] = eta
        return out

    @staticmethod
    def _motion(a, b, dt_h, mpp, ys=1.0):
        """Storm motion: the shift that best lines up two small dBZ maps."""
        a = a.point(lambda v: 255 if v else 0)
        b = b.point(lambda v: 255 if v else 0)
        w, h = b.size
        maxs = int(min(w, h) * 0.25)
        maxs = max(2, min(maxs, int(80 * dt_h / max(mpp, 0.01)) + 1))
        ImageStat = gfx.ImageStat
        best = None
        step = 2 if maxs > 12 else 1
        for dy in range(-maxs, maxs + 1, step):
            for dx in range(-maxs, maxs + 1, step):
                sh = gfx.Image.new("L", (w, h), 0)
                sh.paste(a, (dx, dy))
                x0, y0 = max(0, dx), max(0, dy)
                x1, y1 = min(w, w + dx), min(h, h + dy)
                if x1 - x0 < w * 0.5 or y1 - y0 < h * 0.5:
                    continue
                box = (x0, y0, x1, y1)
                diff = gfx.ImageChops.difference(sh.crop(box), b.crop(box))
                score = ImageStat.Stat(diff).mean[0]
                if best is None or score < best[0]:
                    best = (score, dx, dy)
        if best is None:
            return None
        if step == 2:
            _s, bx, by = best
            for dy in range(by - 1, by + 2):
                for dx in range(bx - 1, bx + 2):
                    sh = gfx.Image.new("L", (w, h), 0)
                    sh.paste(a, (dx, dy))
                    x0, y0 = max(0, dx), max(0, dy)
                    x1, y1 = min(w, w + dx), min(h, h + dy)
                    box = (x0, y0, x1, y1)
                    score = ImageStat.Stat(gfx.ImageChops.difference(sh.crop(box), b.crop(box))).mean[0]
                    if score < best[0]:
                        best = (score, dx, dy)
        _score, dx, dy = best
        speed = math.hypot(dx, dy * ys) * mpp / dt_h   # rows can be taller than columns are wide
        if speed < 3:
            return {"speed": 0.0, "toward": None, "dx": 0, "dy": 0, "stationary": True}
        if speed > 90:
            return None
        toward = (math.degrees(math.atan2(dx, -dy * ys)) + 360) % 360
        return {"speed": speed, "toward": toward, "dx": dx / dt_h, "dy": dy / dt_h, "stationary": False}

    @staticmethod
    def _eta(dmap, cx, cy, motion, mpp, ys):
        if motion.get("stationary") or not motion.get("speed"):
            return None
        px = dmap.load()
        w, h = dmap.size
        vx, vy = motion["dx"], motion["dy"]   # pixels per hour (small map)
        norm = math.hypot(vx, vy) or 1
        ux, uy = -vx / norm, -vy / norm       # look upstream
        steps = int(min(motion["speed"] * 2.0 / mpp, max(w, h)))
        for k in range(1, steps):
            x, y = cx + ux * k, cy + uy * k
            hit = False
            for ox, oy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                xi, yi = int(x + ox), int(y + oy)
                if 0 <= xi < w and 0 <= yi < h and px[xi, yi]:
                    hit = px[xi, yi]
                    break
            if hit:
                dist = math.hypot(ux * k, uy * k * ys) * mpp
                return {"minutes": dist / motion["speed"] * 60, "dist": dist, "dbz": hit,
                        "word": intensity_word(hit)}
            if not (0 <= x < w and 0 <= y < h):
                break
        return None


WARNING_COLORS = {"TO": (255, 25, 25), "SV": (255, 214, 0), "FF": (30, 225, 70), "FA": (0, 160, 60),
                  "FL": (0, 160, 60), "MA": (255, 150, 0), "SQ": (190, 120, 255), "EW": (255, 100, 160),
                  "DS": (230, 200, 160)}


SBW_PHEN = ("TO", "EW", "SV", "FF", "SQ", "MA", "DS")
WARNING_NAMES = {"TO": "Tornado", "EW": "Extreme wind", "SV": "Severe thunderstorm", "FF": "Flash flood",
                 "SQ": "Snow squall", "MA": "Special marine", "DS": "Dust storm"}


# Map layers over the background, bottom to top. "placefiles" stands for each loaded
# placefile ("pf:" + its address); the Layers card can put them in any order.
LAYER_DEFAULT = ["radar", "wire", "warn:DS", "warn:MA", "warn:SQ", "warn:FF", "warn:SV", "warn:EW", "warn:TO",
                 "watches", "home", "labels", "range", "tracks", "sites", "markers", "placefiles"]
LAYER_NAMES = {"radar": "Radar", "wire": "Bin outlines", "warn:TO": "Tornado warnings",
               "warn:EW": "Extreme wind warnings", "warn:SV": "Severe thunderstorm warnings",
               "warn:FF": "Flash flood warnings", "warn:SQ": "Snow squall warnings",
               "warn:MA": "Special marine warnings", "warn:DS": "Dust storm warnings", "watches": "Watches",
               "home": "Focal point, rings and ZIP outline", "labels": "City names and temperatures", "range": "Range rings",
               "tracks": "Storm tracks and symbols", "sites": "Radar sites", "markers": "Markers",
               "legend": "Color legend", "map": "Map background", "compass": "North arrow"}


def layer_order(saved=(), placefiles=(), labels_above=True):
    """Every layer over the map, bottom to top: the saved order (top first, from the Layers
    card) with anything it lacks in its usual place; city names just above or below the radar."""
    keys = list(LAYER_DEFAULT)
    i = keys.index("placefiles")
    keys[i:i + 1] = ["pf:" + u for u in placefiles]
    want = [k for k in reversed(list(saved or ())) if k in keys]
    if want:
        out = []
        for k in want:
            if k not in out:
                out.append(k)
        for j, k in enumerate(keys):
            if k in out:
                continue
            prev = next((p for p in reversed(keys[:j]) if p in out), None)
            out.insert(out.index(prev) + 1 if prev is not None else 0, k)
        keys = out
    if "labels" in keys and "radar" in keys:
        li, ri = keys.index("labels"), keys.index("radar")
        if bool(labels_above) != (li > ri):
            keys.remove("labels")
            ri = keys.index("radar")
            keys.insert(ri + 1 if labels_above else ri, "labels")
    return keys


def layer_name(key, snap=None):
    if key.startswith("pf:"):
        for pf in (snap or {}).get("placefiles") or []:
            if (pf.get("url") or "") == key[3:]:
                return pf.get("title") or key[3:]
        return key[3:]
    return LAYER_NAMES.get(key, key)


THREATS = ("base", "observed", "considerable", "destructive", "catastrophic", "possible")
THREAT_NAMES = {"base": "Base", "observed": "Observed", "considerable": "Considerable", "destructive": "Destructive",
                "catastrophic": "Catastrophic", "possible": "Tornado possible"}
THREATS_OF = {"TO": ("base", "observed", "considerable", "catastrophic"),
              "SV": ("base", "considerable", "destructive", "possible"),
              "FF": ("base", "considerable", "catastrophic"), "SQ": ("base",), "MA": ("base",), "EW": ("base",),
              "DS": ("base",)}


def threat_of(w):
    """A warning's impact level from its tags: base, observed, considerable, destructive,
    catastrophic or possible (tornado possible)."""
    tor = str(w.get("tornado") or "").upper()
    dmg = str(w.get("damage") or "").upper()
    flood = str(w.get("flood_damage") or "").upper()
    if w.get("emergency") or dmg == "CATASTROPHIC" or flood == "CATASTROPHIC":
        return "catastrophic"
    if dmg == "DESTRUCTIVE":
        return "destructive"
    if dmg == "CONSIDERABLE" or w.get("pds") or flood == "CONSIDERABLE":
        return "considerable"
    if "OBSERVED" in tor:
        return "observed"
    if "POSSIBLE" in tor:
        return "possible"
    return "base"


def _hex(c, default):
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return tuple(int(x) for x in c[:3])
    s = str(c or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    return default


def warn_default(phen, threat):
    """The standard look of a warning type at an impact level."""
    line = WARNING_COLORS.get(phen, (255, 255, 255))
    width, fill, tag = 2, 40, ""
    if threat == "observed":
        width, fill, tag = 3, 60, "OBSERVED"
    elif threat == "considerable":
        width, fill, tag = 4, 70, "PDS" if phen == "TO" else "considerable"
        if phen == "TO":
            line = (255, 40, 140)
    elif threat == "destructive":
        line, width, fill, tag = (255, 90, 0), 3, 55, "destructive"
    elif threat == "catastrophic":
        width, fill, tag = 5, 90, "EMERGENCY"
        line = (230, 40, 255) if phen == "TO" else (255, 60, 200)
    elif threat == "possible":
        line, tag = (255, 140, 0), "tornado possible"
    return {"line": line, "width": width, "border": (0, 0, 0), "bwidth": 2, "fill": fill, "tag": tag}


def warn_look(w, colors=None):
    """How a warning is drawn: line color and width, border color and width, fill (0-255) and
    its tag, from the Warning colors card when it has the type and level."""
    phen = w.get("phen") or ""
    threat = threat_of(w)
    if threat not in THREATS_OF.get(phen, ("base",)):
        threat = "base"
    look = warn_default(phen, threat)
    if threat == "base" and w.get("rgb") and phen not in WARNING_COLORS:
        look["line"] = tuple(w["rgb"])
    mine = (colors or {}).get(f"{phen}.{threat}")
    if isinstance(mine, dict):
        look = dict(look)
        look["line"] = _hex(mine.get("line"), look["line"])
        look["border"] = _hex(mine.get("border"), look["border"])
        for k, hi in (("width", 8), ("bwidth", 6), ("fill", 255)):
            v = num(mine.get(k))
            if v is not None:
                look[k] = max(0, min(hi, int(v)))
    look["threat"] = threat
    return look


def zone(name):
    """tzinfo for a zone name such as America/Chicago (or UTC); None for the computer's own."""
    if not name:
        return None
    if str(name).upper() == "UTC":
        import datetime as _dt
        return _dt.timezone.utc
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        from . import tzfile
        return tzfile.load(name)


def clock_text(t, tzname="", clock="12", seconds=False):
    """A radar time in the chosen zone and clock: 4:05 PM, 16:05 or 21:05Z."""
    import datetime as _dt
    d = _dt.datetime.fromtimestamp(t, zone(tzname)) if tzname else _dt.datetime.fromtimestamp(t)
    sec = f":{d.second:02d}" if seconds else ""
    if clock == "24":
        out = f"{d.hour:02d}:{d.minute:02d}{sec}"
    else:
        out = f"{d.hour % 12 or 12}:{d.minute:02d}{sec} {'AM' if d.hour < 12 else 'PM'}"
    if str(tzname).upper() == "UTC":
        out += " UTC"
    return out


def storm_warnings(snap):
    """Storm-based warning polygons to draw: the IEM feed (whole country), plus any
    warning the NWS feed has already issued near home that IEM hasn't picked up yet."""
    sbw = list(snap.get("sbw_all") or snap.get("sbw") or [])
    extra = []
    for a in snap.get("area_alerts") or []:
        if a.get("src") != "NWS" or a.get("sig") != "W" or a.get("phen") not in SBW_PHEN or not a.get("rings"):
            continue
        if any(w.get("phen") == a["phen"] and rings_intersect(w.get("rings") or [], a["rings"]) for w in sbw):
            continue
        tags = a.get("tags") or {}
        extra.append({"phen": a["phen"], "name": a.get("event") or "Warning", "rings": a["rings"],
                      "tornado": tags.get("tornado"), "damage": tags.get("damage"),
                      "emergency": a.get("emergency"), "pds": a.get("pds")})
    return sbw + extra


def warning_style(w, colors=None):
    """(rgb, fill alpha, extra line width, tag) for a storm-based warning, by impact."""
    look = warn_look(w, colors)
    return look["line"], look["fill"], max(0, look["width"] - 2), look["tag"]


# Marker shapes (the Markers card), and what stands for each in text drawing
MARKER_ICONS = ("pin", "circle", "square", "triangle", "diamond", "star", "cross", "x", "flag", "house")
MARKER_CHARS = {"pin": "⚑", "circle": "●", "square": "■", "triangle": "▲", "diamond": "◆", "star": "★",
                "cross": "✚", "x": "✖", "flag": "⚑", "house": "⌂", "image": "▣"}
_marker_images = OrderedDict()


def _marker_image(path, size):
    """A picture file of yours for a marker, scaled to `size` pixels tall (None if unreadable)."""
    key = (path, size)
    if key in _marker_images:
        return _marker_images[key]
    img = None
    try:
        import os
        full = os.path.expanduser(str(path))
        if os.path.isfile(full) and os.path.getsize(full) < 8 * 1024 * 1024:
            raw = gfx.Image.open(full).convert("RGBA")
            k = size / max(1, raw.size[1])
            img = raw.resize((max(1, int(raw.size[0] * k)), size), gfx.LANCZOS)
    except (OSError, ValueError):
        img = None
    _marker_images[key] = img
    while len(_marker_images) > 32:
        _marker_images.popitem(last=False)
    return img


def marker_icon(img, d, px, py, icon, rgb, image=None):
    """Draw a marker at (px, py) (its point); returns the top of the drawing."""
    fill = tuple(rgb) + (255,)
    edge = (255, 255, 255, 255)
    dark = (0, 0, 0, 150)
    if image:
        pic = _marker_image(image, 22)
        if pic is not None:
            x, y = int(round(px - pic.size[0] / 2)), int(round(py - pic.size[1]))
            placefile._paste_clipped(img, pic, x, y)
            return py - pic.size[1]
    if icon == "pin":
        d.polygon([(px, py), (px - 6, py - 12), (px + 6, py - 12)], fill=(0, 0, 0, 140))
        d.ellipse([px - 7, py - 20, px + 7, py - 6], fill=fill, outline=edge, width=2)
        d.polygon([(px, py), (px - 5, py - 10), (px + 5, py - 10)], fill=fill)
        d.ellipse([px - 2.5, py - 15.5, px + 2.5, py - 10.5], fill=edge)
        return py - 20
    if icon == "flag":
        d.line([(px, py), (px, py - 18)], fill=edge, width=2)
        d.polygon([(px + 1, py - 18), (px + 13, py - 14), (px + 1, py - 10)], fill=fill, outline=dark)
        return py - 18
    r = 7
    cy = py
    if icon == "circle":
        d.ellipse([px - r, cy - r, px + r, cy + r], fill=fill, outline=edge, width=2)
    elif icon == "square":
        d.rectangle([px - r + 1, cy - r + 1, px + r - 1, cy + r - 1], fill=fill, outline=edge, width=2)
    elif icon == "triangle":
        d.polygon([(px, cy - r - 1), (px + r, cy + r - 2), (px - r, cy + r - 2)], fill=fill, outline=edge)
    elif icon == "diamond":
        d.polygon([(px, cy - r - 1), (px + r, cy), (px, cy + r + 1), (px - r, cy)], fill=fill, outline=edge)
    elif icon == "star":
        pts = []
        for k in range(10):
            a = math.pi / 5 * k - math.pi / 2
            rr = r + 1 if k % 2 == 0 else (r + 1) * 0.45
            pts.append((px + math.cos(a) * rr, cy + math.sin(a) * rr))
        d.polygon(pts, fill=fill, outline=edge)
    elif icon == "cross":
        for wd, col in ((6, dark), (4, fill)):
            d.line([(px - r, cy), (px + r, cy)], fill=col, width=wd)
            d.line([(px, cy - r), (px, cy + r)], fill=col, width=wd)
    elif icon == "x":
        for wd, col in ((6, dark), (4, fill)):
            d.line([(px - r + 1, cy - r + 1), (px + r - 1, cy + r - 1)], fill=col, width=wd)
            d.line([(px - r + 1, cy + r - 1), (px + r - 1, cy - r + 1)], fill=col, width=wd)
    elif icon == "house":
        d.polygon([(px - r, cy), (px, cy - r - 1), (px + r, cy)], fill=fill, outline=edge)
        d.rectangle([px - r + 2, cy, px + r - 2, cy + r - 1], fill=fill, outline=edge)
    else:
        d.ellipse([px - 4, cy - 4, px + 4, cy + 4], fill=fill, outline=edge, width=2)
    return cy - r


def _dashed(d, pts, fill, width, dash):
    """A dashed polyline (Pillow has no dash style)."""
    on = True
    left = dash
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while seg > 0 and pos < seg:
            step = min(left, seg - pos)
            if on:
                f0, f1 = pos / seg, (pos + step) / seg
                d.line([(x0 + (x1 - x0) * f0, y0 + (y1 - y0) * f0), (x0 + (x1 - x0) * f1, y0 + (y1 - y0) * f1)],
                       fill=fill, width=width)
            pos += step
            left -= step
            if left <= 0:
                on = not on
                left = dash


def summary_lines(res, F, compact=False):
    """Plain-language nowcast from a Result: list of (text, style)."""
    a = res.analysis if res else {}
    if not a:
        return []
    out = []
    if a.get("overhead"):
        out.append((f"Precipitation over you now ({a['nearest']['word']}).", "rain"))
    elif a.get("nearest"):
        n = a["nearest"]
        out.append((f"Nearest precipitation: {n['word']}, {F.dist(n['dist'])} {_dir8(n['bearing'])}.", "text"))
    else:
        out.append(("No precipitation on the radar here.", "good"))
    if a.get("nonmet") and not compact:
        out.append(("Some echo is birds, insects or dust, not rain (dual-pol check).", "dim"))
    mo = a.get("motion")
    if mo and not mo.get("stationary"):
        out.append((f"Moving {_dir8(mo['toward'])} at about {F.speed_mph(mo['speed'])}.", "text"))
    elif mo:
        out.append(("Little movement.", "dim"))
    eta = a.get("eta")
    if eta and not a.get("overhead"):
        mins = eta["minutes"]
        when = "within 10 minutes" if mins < 10 else f"in about {int(round(mins / 5.0) * 5)} minutes" \
            if mins < 90 else f"in about {mins / 60:.1f} hours"
        out.append((f"Arrival estimate: {eta['word']} {when}.", "accent"))
    elif mo and not mo.get("stationary") and a.get("nearest") and not a.get("overhead"):
        out.append(("Not headed your way right now.", "good"))
    hv = a.get("heaviest")
    if hv and not compact and hv["dbz"] >= 40:
        out.append((f"Heaviest: {hv['word']} ({hv['dbz']:.0f} dBZ) {F.dist(hv['dist'])} {_dir8(hv['bearing'])}.",
                    "warn" if hv["dbz"] < 55 else "bad"))
    return out


def _dir8(b):
    if b is None:
        return ""
    return ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"][int((b % 360) / 45 + 0.5) % 8]


LEGEND = [(5, (100, 120, 140)), (15, (80, 150, 200)), (22, (20, 210, 30)), (30, (10, 150, 15)),
          (38, (255, 220, 0)), (45, (255, 140, 0)), (52, (230, 0, 0)), (60, (150, 0, 0)), (66, (230, 60, 230)),
          (72, (240, 240, 255))]
