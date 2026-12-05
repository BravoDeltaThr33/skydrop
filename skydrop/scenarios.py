"""The Scenarios screen's pictures and numbers: the HRRR model's future radar (see hrrr.py) from
its last several runs, each a scenario of what the radar may show at home, drawn over the
Radar screen's map lines the way the Maps screen draws its forecasts.

The runs are a time-lagged ensemble: for each hour ahead, the newest few runs that reach it
(the newest first) are its scenarios. Where they agree, the forecast is surer; where they
don't, the map shows the range: the chance of rain or storms (how many of them bring it within
a few miles of a spot), the best and the worst case for home, and every run on its own.

Everything is fetched and drawn in the background (ScenariosManager): the hours in view first,
then the latest run's other hours, then every run's, each kept decoded a while and on the disk
two days; a picture moved or zoomed shows the last one moved into place while it's drawn, and
the next hour is drawn ahead of time, so stepping through the hours doesn't wait."""

import copy
import heapq
import math
import threading
import time
from collections import OrderedDict

from . import gfx, hrrr, nexrad, palettes
from . import maps as MP
from . import radar as RM
from . import sources as S
from .config import on
from .errlog import LOG
from .net import ApiError
from .theme import blend, full_palette

SPANS = MP.SPANS                                # miles across: + and - step through them
LOCAL, REGION = MP.LOCAL, MP.REGION
COUNTRY = 3100
COUNTRY_CENTER = (38.6, -96.0)
MEMBERS = 6                                     # runs an hour is read from (Settings: 3 to 8)
WINDOW_H = 12                                   # the outlook's hours (the runs every hour reach 18)
FIELD_WORKERS = 4                               # hours downloaded and decoded at once
BUILD_WORKERS = 2                               # pictures drawn at once
FIELDS_KEPT = 24                                # hours kept decoded (1.9 MB each)
CHANCES_KEPT = 12                               # chance maps kept (1.9 MB each)
RESULTS = 12                                    # finished pictures kept
BASES = 6                                       # maps (background, lines, towns) kept
FIELD_WAIT_S = 45.0                             # a picture waits this long for its hours
URGENT_HOLD_S = 3.0                             # work ahead of time waits this long for an hour on screen
ACTIVE_S = 90.0                                 # the screen counts as open this long after it's drawn
RETRY_S = 60.0                                  # an hour that failed is asked for again after this
LINES_WAIT_S, LINES_QUICK_S = MP.LINES_WAIT_S, MP.LINES_QUICK_S
PLACES_WAIT_S, PRINT_WAIT_S = MP.PLACES_WAIT_S, MP.PRINT_WAIT_S
MESH_STEP = 32                                  # the grid is laid on the map in squares this many pixels
LAYERS = ("counties", "roads", "towns", "ring")
VIEWS = [("latest", "Latest"), ("chance", "Rain %"), ("storms", "Storm %"), ("best", "Best"), ("worst", "Worst")]
VIEW_NAMES = {"latest": "Latest run", "chance": "Chance of rain", "storms": "Chance of storms",
              "best": "Best case", "worst": "Worst case"}
CHANCE_DBZ = {"chance": hrrr.WET_DBZ, "storms": hrrr.STORM_DBZ}
# how bad an outcome is, mildest first (the worst a run brings in the outlook's hours)
SEVERITY = ["dry", "rain", "snow", "sleet", "mix", "ice", "storms"]
KIND_WORDS = {"dry": "no rain", "rain": "rain", "snow": "snow", "sleet": "sleet", "mix": "a wintry mix",
              "ice": "freezing rain", "storms": "storms"}
KIND_TITLES = {"dry": "Dry", "rain": "Rain", "snow": "Snow", "sleet": "Sleet", "mix": "Wintry mix",
               "ice": "Freezing rain", "storms": "Storms"}
KIND_STYLES = {"dry": "dim", "rain": "p_rain2", "snow": "p_snow2", "sleet": "p_sleet", "mix": "p_mix",
               "ice": "p_ice", "storms": "p_storm"}
_ECHO = [0] + [255] * 255
_OPAQUE = [0] * 128 + [255] * 128
_HOLE = [255] + list(range(1, 256))
# a code -> the radar's level (0 none, else 2 + 2 * (dBZ + 32)), and -> its class (0 none, else 1 + class)
LEVEL_OF = [0] + [int(round(2 + 2 * (hrrr.dbz_of(c) + 32))) for c in range(1, 256)]
CLASS_OF = [0] + [1 + hrrr.class_of(c) for c in range(1, 256)]
# a radar level -> 1 + its 2 dBZ step (0: none); a class (1 + class) -> class * BUCKETS
LEVEL_BUCKET = [0, 0] + [0 if (lv - 2) / 2.0 - 32 < 0 else 1 + min(hrrr.BUCKETS - 1, int(((lv - 2) / 2.0 - 32) // 2))
                         for lv in range(2, 256)]
CLASS_SHIFT = [0] + [(k - 1) * hrrr.BUCKETS for k in range(1, 7)] + [0] * 249


def kind_rank(kind):
    return SEVERITY.index(kind) if kind in SEVERITY else 0


# ----------------------------------------------------------------------------
# which runs make up each hour
# ----------------------------------------------------------------------------

class Plan:
    """The hours ahead and each one's scenarios: hours [valid time], members {vt: [(cycle, f)]}
    (the newest runs reaching it, newest first, at most n), runs (every run used, newest first)."""

    def __init__(self, runs, now=None, n=MEMBERS, horizon=48):
        now = time.time() if now is None else now
        self.n = max(1, int(n))
        self.start = hrrr.utc_hour(now + 1800)          # the hour nearest now
        ordered = sorted((r for r in runs if r.ready), key=lambda r: -r.cycle)
        self.hours, self.members = [], {}
        last = max((r.last_valid() for r in ordered), default=None)
        if last is not None:
            for vt in range(self.start, min(last, self.start + horizon * 3600) + 1, 3600):
                got = [(r.cycle, r.hour_of(vt)) for r in ordered if r.has(vt)][:self.n]
                if got:
                    self.hours.append(vt)
                    self.members[vt] = got
        used = {c for got in self.members.values() for c, _f in got}
        self.runs = sorted(used, reverse=True)
        self.latest = ordered[0].cycle if ordered else None
        self.sig = (self.start, self.n, tuple((vt, tuple(m)) for vt, m in sorted(self.members.items())))

    def keys(self):
        """Every hour of every run the plan reads, once."""
        seen, out = set(), []
        for vt in self.hours:
            for key in self.members[vt]:
                if key not in seen:
                    seen.add(key)
                    out.append(key)
        return out

    def index_of(self, vt):
        """The index of the hour nearest vt (None: no hours)."""
        if not self.hours:
            return None
        if vt is None:
            return 0
        return min(range(len(self.hours)), key=lambda i: (abs(self.hours[i] - vt), i))

    def window(self, hours=WINDOW_H):
        return self.hours[:hours]


def wanted_cycles(latest, n=MEMBERS):
    """The runs worth listing when `latest` is the newest out: the last n + 2 hourly ones and
    the long (48-hour) ones of the last two days."""
    out = {latest - k * 3600 for k in range(n + 3)}
    six = latest - (latest % (6 * 3600))
    out |= {six - k * 6 * 3600 for k in range(9)}
    return sorted((c for c in out if c >= latest - 48 * 3600), reverse=True)


# ----------------------------------------------------------------------------
# the outlook: what the scenarios bring home
# ----------------------------------------------------------------------------

def hour_rows(plan, stats):
    """For every hour: (vt, members, known, wet, storms, {kind: runs}), from the home numbers of
    the runs read so far (known of them)."""
    out = []
    for vt in plan.hours:
        mem = plan.members[vt]
        kinds = {}
        known = wet = storm = 0
        for key in mem:
            st = stats.get(key)
            if st is None:
                continue
            known += 1
            k = hrrr.kind_of(st)
            kinds[k] = kinds.get(k, 0) + 1
            if k != "dry":
                wet += 1
            if k == "storms":
                storm += 1
        out.append((vt, len(mem), known, wet, storm, kinds))
    return out


def run_story(plan, stats, cycle, hours):
    """What one run brings home through these hours: (kind, first wet hour, last wet hour, peak
    dBZ, peak hour, hours known, hours it reaches)."""
    worst, first, last, peak, peak_vt = "dry", None, None, None, None
    known = reach = 0
    for vt in hours:
        f = (vt - cycle) // 3600
        if (cycle, f) not in plan.members.get(vt, ()) and not any(c == cycle for c, _f in plan.members.get(vt, ())):
            continue
        reach += 1
        st = stats.get((cycle, f))
        if st is None:
            continue
        known += 1
        k = hrrr.kind_of(st)
        if k != "dry":
            first = vt if first is None else first
            last = vt
            if kind_rank(k) > kind_rank(worst):
                worst = k
        mx = st.get("max")
        if mx is not None and (peak is None or mx > peak):
            peak, peak_vt = mx, vt
    return worst, first, last, peak, peak_vt, known, reach


def outlook(plan, stats, hours=WINDOW_H):
    """The scenarios for home over the outlook's hours, grouped: {n: the runs counted, known:
    how many of their hours are read, need: how many there are, groups: [{kind, runs, first,
    last, peak_vt, rep, rep_first}] most runs first (then the worst), later: (vt, wet, storms, members)
    of the wettest hour after it, or None}. A run counts when it reaches most of the hours."""
    win = plan.window(hours)
    out = {"n": 0, "known": 0, "need": 0, "groups": [], "later": None, "window": (win[0], win[-1]) if win else None}
    if not win:
        return out
    cycles = []
    for c in plan.runs:
        reach = sum(1 for vt in win if any(k[0] == c for k in plan.members[vt]))
        if reach >= max(1, int(len(win) * 0.75)):
            cycles.append(c)
    cycles = cycles[:plan.n]
    stories = {}
    for c in cycles:
        s = run_story(plan, stats, c, win)
        stories[c] = s
        out["known"] += s[5]
        out["need"] += s[6]
    out["n"] = len(cycles)
    # by what they bring, then (rain or worse) by when it starts: a new group where the
    # starts are more than three hours apart
    by_kind = {}
    for c in cycles:
        by_kind.setdefault(stories[c][0], []).append(c)
    groups = []
    for kind, cs in by_kind.items():
        if kind == "dry":
            groups.append({"kind": kind, "runs": sorted(cs, reverse=True), "first": None, "last": None,
                           "peak_vt": None, "rep": max(cs), "rep_first": None})
            continue
        cs = sorted(cs, key=lambda c: (stories[c][1], -c))
        part = [cs[0]]
        for c in cs[1:]:
            if stories[c][1] - stories[part[-1]][1] > 3 * 3600:
                groups.append(_group(kind, part, stories))
                part = []
            part.append(c)
        groups.append(_group(kind, part, stories))
    groups.sort(key=lambda g: (-len(g["runs"]), -kind_rank(g["kind"]), g["first"] or 0))
    out["groups"] = groups
    rows = hour_rows(plan, stats)
    later = [r for r in rows if r[0] > win[-1] and r[2]]
    if later:
        best = max(later, key=lambda r: (r[3] / float(r[2]), r[4], -r[0]))
        out["later"] = (best[0], best[3], best[4], best[2])
    return out


def _group(kind, cycles, stories):
    """Runs that bring the same kind at about the same time: when the first and the last of them
    start (first, last), and the newest run (rep) with the hour its own rain starts (rep_first)."""
    firsts = [stories[c][1] for c in cycles]
    peaks = [stories[c][4] for c in cycles if stories[c][4] is not None]
    return {"kind": kind, "runs": sorted(cycles, reverse=True), "first": min(firsts), "last": max(firsts),
            "peak_vt": min(peaks) if peaks else None, "rep": max(cycles), "rep_first": stories[max(cycles)][1]}


def pick(plan, stats, view, vt, story_hours=WINDOW_H):
    """The (cycle, f) a scenario shows at vt: latest, best or worst (None: none reaches it).
    Best and worst follow one run through the outlook's hours (the run that brings home the
    least, or the most), so the hours play as one story; past them, or where that run doesn't
    reach, each hour's own best or worst run, judged over the hours around it."""
    mem = plan.members.get(vt) or []
    if not mem:
        return None
    if view not in ("best", "worst"):
        return mem[0]
    worst = view == "worst"
    win = plan.window(story_hours)
    if vt in win:
        ranked = []
        for c in plan.runs:
            s = run_story(plan, stats, c, win)
            if s[6] < max(1, int(len(win) * 0.75)) or s[5] < s[6]:
                continue
            wet_hours = sum(1 for h in win if hrrr.kind_of(stats.get((c, (h - c) // 3600))) not in (None, "dry"))
            ranked.append(((kind_rank(s[0]), s[3] or -1, wet_hours, c), c))
        if ranked:
            ranked.sort(reverse=worst)
            if not worst:
                ranked.sort(key=lambda r: (r[0][0], r[0][2], r[0][1], -r[0][3]))
            c = ranked[0][1]
            hit = next((k for k in mem if k[0] == c), None)
            if hit is not None:
                return hit

    def score(key):
        c = key[0]
        total = 0.0
        for d in (-2, -1, 0, 1, 2):
            st = stats.get((c, key[1] + d))
            if st is not None and st.get("max") is not None:
                total += st["max"] * (1.0 if d == 0 else 0.5)
        return total
    known = [k for k in mem if k in stats]
    if not known:
        return mem[0]
    if worst:
        return max(known, key=lambda k: (score(k), k[0]))
    return min(known, key=lambda k: (score(k), -k[0]))


# ----------------------------------------------------------------------------
# what a picture shows
# ----------------------------------------------------------------------------

class ScenSpec:
    """Everything a picture depends on. what: latest, chance, storms, best, worst or run;
    keys: the (cycle, f) hours it's drawn from (one, or every scenario for a chance)."""

    def __init__(self, what, vt, keys, lat, lon, span, w, h, yscale=1.0, look="pixels", fine=None, layers=(),
                 theme=None, home=None, home_name="", radius=10, colors="type", min_dbz=5.0, imperial=True,
                 title=(), cols=0, rows=0):
        self.what, self.vt, self.keys = what, vt, tuple(tuple(k) for k in keys)
        self.lat, self.lon, self.span = float(lat), float(lon), float(span)
        self.w, self.h, self.yscale, self.look = max(8, int(w)), max(6, int(h)), float(yscale), look
        self.fine = tuple(fine or (self.w, self.h))
        self.layers = tuple(sorted(x for x in layers if x in LAYERS))
        self.theme = theme
        self.pal = theme.pal if theme is not None else full_palette("weatherstar")
        self.home = tuple(home) if home and home[0] is not None else None
        self.home_name = home_name or ""
        self.radius = float(radius)
        self.colors = colors if colors in ("type", "radar") else "type"
        self.min_dbz = float(min_dbz)
        self.imperial = bool(imperial)
        self.title = tuple(title)
        self.cols, self.rows = int(cols), int(rows)
        self.mapcolors = tuple(tuple(self.pal.get(r, (0, 0, 0))) for r in RM.MAP_ROLES)

    def has(self, layer):
        return layer in self.layers

    def theme_key(self):
        return (self.theme.name, self.theme.background, self.theme.light) if self.theme is not None else None

    def base_key(self):
        """The map under the forecast: where, how big, its lines, towns and home."""
        return (round(self.lat, 4), round(self.lon, 4), self.span, self.w, self.h, round(self.yscale, 3), self.look,
                self.layers, self.theme_key(), self.mapcolors,
                (round(self.home[0], 4), round(self.home[1], 4)) if self.home else None, self.home_name,
                self.radius, self.cols, self.rows)

    def key(self):
        return self.base_key() + (self.what, self.vt, self.keys, self.colors, self.min_dbz, self.imperial,
                                  self.title)

    def look_key(self):
        """The same picture at another time or place: it can stand in while this one is drawn."""
        return (self.w, self.h, round(self.yscale, 3), self.look, self.layers, self.mapcolors, self.cols, self.rows)

    def view(self):
        mode = "pixels" if self.look == "pixels" else "sextants" if self.look == "sextants" else \
            "blocks" if self.look == "halves" else "ascii"
        return RM.View(self.lat, self.lon, self.span, self.w, self.h, self.yscale, mode, mapcolors=self.mapcolors,
                       labels=True, stations=False, warnings=False, mini=True)

    def zoomed(self, span):
        out = copy.copy(self)
        out.span = float(span)
        return out

    def at(self, vt, keys, title=None):
        """This picture at another hour."""
        out = copy.copy(self)
        out.vt, out.keys = vt, tuple(tuple(k) for k in keys)
        if title is not None:
            out.title = tuple(title)
        return out


class ScenResult:
    def __init__(self, spec):
        self.spec = spec
        self.view = None
        self.img = None
        self.labels = []           # [(px, py, '', name)] towns, as maps.draw_labels takes them
        self.home = None           # (px, py, name)
        self.places = []           # [(name, lat, lon)]
        self.notes = []
        self.built_at = time.time()
        self.lines_waiting = False
        self.sig = 0
        self.chance = None         # the chance map read under the mouse ('L', the grid's), for chance views
        self.empty = False         # no scenario reaches this hour
        self.ascii_lines = None    # plain text: the state and county lines ('RGB': states, counties)
        self.ascii_cells = None    # plain text: what each character cell shows (see ascii_cells)


# ----------------------------------------------------------------------------
# colors
# ----------------------------------------------------------------------------

def type_stops(pal):
    """Each type's scale: {class: [(dBZ, rgb, alpha)]}, in skydrop's precipitation colors (rain in
    greens, storms gold, snow white, sleet pink, freezing rain magenta, a wintry mix violet;
    echoes that don't reach the ground faint)."""
    bot = pal.get("map_bot", (16, 32, 104))
    white = (255, 255, 255)
    aloft = blend(pal.get("snow", (220, 228, 250)), bot, 0.45)
    return {
        "echo": [(0, aloft, 70), (20, aloft, 110), (40, blend(aloft, white, 0.3), 150)],
        "rain": [(0, pal["p_rain1"], 150), (20, pal["p_rain1"], 205), (30, pal["p_rain2"], 235),
                 (39.9, pal["p_rain3"], 250), (40, pal["p_storm"], 255), (58, blend(pal["p_storm"], white, 0.3), 255)],
        "snow": [(0, pal["p_snow1"], 140), (15, pal["p_snow1"], 200), (25, pal["p_snow2"], 235),
                 (35, pal["p_snow3"], 255)],
        "sleet": [(0, pal["p_sleet"], 160), (25, pal["p_sleet"], 235), (40, pal["p_sleet"], 255)],
        "ice": [(0, pal["p_ice"], 170), (25, pal["p_ice"], 240), (40, pal["p_ice"], 255)],
        "mix": [(0, pal["p_mix"], 165), (25, pal["p_mix"], 240), (40, pal["p_mix"], 255)],
    }


def type_lut(pal, min_dbz=5.0):
    """256 RGBA colors for a code (see hrrr.code_of)."""
    out = [(0, 0, 0, 0)] * 256
    stops = type_stops(pal)
    for code in range(1, 1 + len(hrrr.CLASSES) * hrrr.BUCKETS):
        d = hrrr.dbz_of(code)
        if d < min_dbz:
            continue
        rgb, a = MP.interp(stops[hrrr.CLASSES[hrrr.class_of(code)]], d)
        out[code] = tuple(rgb) + (a,)
    return out


def chance_stops(what, pal):
    """The chance maps' scale: [(percent, rgb, alpha)]."""
    bot = pal.get("map_bot", (16, 32, 104))
    if what == "storms":
        c = pal["p_storm"]
        return [(0, bot, 0), (9, bot, 0), (10, blend(bot, c, 0.45), 150), (30, blend(bot, c, 0.65), 200),
                (50, blend(bot, c, 0.8), 225), (70, c, 245), (100, blend(c, (255, 255, 255), 0.25), 255)]
    return [(0, bot, 0), (9, bot, 0), (10, blend(bot, pal["p_rain1"], 0.45), 150), (30, pal["p_rain1"], 205),
            (50, pal["p_rain2"], 230), (70, pal["p_rain3"], 245), (100, blend(pal["p_rain3"], pal["p_rain1"], 0.3), 255)]


def chance_lut(what, pal):
    st = chance_stops(what, pal)
    out = [(0, 0, 0, 0)]
    for v in range(1, 256):
        rgb, a = MP.interp(st, v * 100 / 255.0)
        out.append(tuple(rgb) + (a,))
    return out


def legend(colors, what, pal, table=None, ascii_only=False):
    """The key under the map: [(label, rgb)]."""
    if what in CHANCE_DBZ:
        st = chance_stops(what, pal)
        return [(f"{p}%", MP.interp(st, p)[0]) for p in (10, 30, 50, 70, 90)]
    if colors == "radar" and table is not None:
        out = []
        for d in (10, 20, 30, 40, 50, 60):
            c = table.color(d)
            if c is not None:
                out.append((str(d), tuple(c[:3])))
        return out
    st = type_stops(pal)
    return [("Light rain", MP.interp(st["rain"], 15)[0]), ("Rain", MP.interp(st["rain"], 30)[0]),
            ("Heavy", MP.interp(st["rain"], 38)[0]), ("Storms", MP.interp(st["rain"], 45)[0]),
            ("Snow", MP.interp(st["snow"], 25)[0]), ("Sleet", MP.interp(st["sleet"], 25)[0]),
            ("Freezing rain", MP.interp(st["ice"], 25)[0]), ("Mix", MP.interp(st["mix"], 25)[0]),
            ("Aloft", MP.interp(st["echo"], 30)[0])]


# plain text: each character cell shows the strongest echo under it, a character for its type
# and strength (and a digit, tens of percent, on a chance map), so it reads without colors too
_PACK = [0] + [1 + (((c - 1) % hrrr.BUCKETS) // 2) * len(hrrr.CLASSES) + (c - 1) // hrrr.BUCKETS
               for c in range(1, 1 + len(hrrr.CLASSES) * hrrr.BUCKETS)]
_PACK += [0] * (256 - len(_PACK))
ASCII_RAIN = (("-", 0), ("o", 20), ("O", 35), ("@", 40))        # light rain, rain, heavy, storms (from dBZ)
ASCII_TYPE = {"echo": "'", "snow": "*", "sleet": "%", "ice": "~", "mix": "&"}
ASCII_LEAST = {"rain": 16, "echo": 24}                         # dBZ a character needs (else min_dbz)


def ascii_cells(view, grid_img, chance=False, k=3):
    """An 'L' picture as big as the view (a cell a pixel) of what each cell shows most of:
    packed codes (see cell_char), or the chance (0-255) on a chance map. Each cell takes the
    strongest of k x k points across it."""
    big = RM.View(view.lat, view.lon, view.span_mi, view.w * k, view.h * k, view.yscale, "ascii", mini=True)
    mesh, box = grid_mesh(big)
    if mesh is None:
        return None
    src = grid_img.crop(box)
    if not chance:
        src = src.point(_PACK)
    out = src.transform((big.w, big.h), gfx.MESH, _shift(mesh, box[0], box[1]), gfx.NEAREST)
    if k == 3:
        out = _max3(out)
    return out.resize((view.w, view.h), gfx.NEAREST)


def cell_char(value, chance=False, min_dbz=5.0):
    """A character cell's character: what the forecast shows there (None: nothing)."""
    if not value:
        return None
    if chance:
        pct = value * 100 / 255.0
        return None if pct < 10 else str(min(9, int(pct // 10)))
    strength, k = divmod(value - 1, len(hrrr.CLASSES))
    dbz = strength * 4                   # the 4 dBZ step's bottom
    cls = hrrr.CLASSES[k]
    # the faintest echoes (drizzle, and what falls only aloft) stay blank: their colors show them
    if dbz + 3 < max(min_dbz, ASCII_LEAST.get(cls, 0)):
        return None
    if cls != "rain":
        return ASCII_TYPE.get(cls, "o")
    ch = "-"
    for c, lo in ASCII_RAIN:
        if dbz >= lo:
            ch = c
    return ch


def legend_chars(what):
    """The key's characters in plain text, as legend() orders its entries."""
    if what in CHANCE_DBZ:
        return ["1", "3", "5", "7", "9"]
    return [c for c, _lo in ASCII_RAIN] + [ASCII_TYPE[k] for k in ("snow", "sleet", "ice", "mix", "echo")]


def text_lines(res, cols, rows):
    """A picture as block art (sextants or half blocks) or plain text: in plain text each cell
    its color, the lines, and a character for what's forecast there; the names written over it."""
    from . import ui
    if res.spec.look != "ascii":
        return MP.text_lines(res, cols, rows)
    grid = MP.ascii_grid(res, cols, rows)
    cells = res.ascii_cells
    if cells is not None:
        if cells.size != (cols, rows):
            cells = cells.resize((cols, rows), gfx.NEAREST)
        px = cells.load()
        chance = res.chance is not None
        for y in range(rows):
            row = grid[y]
            for x in range(cols):
                ch = cell_char(px[x, y], chance, res.spec.min_dbz)
                if ch is not None:
                    row[x] = (ch, row[x][1])
    return ui._grid_to_lines(MP.stamp_labels(grid, res, cols, rows, res.spec.pal, ascii_only=True))


def colorize(codes, table):
    """Codes ('L') through a 256-color RGBA table."""
    chans = [codes.point([c[i] for c in table]) for i in range(4)]
    return gfx.Image.merge("RGBA", chans)


# ----------------------------------------------------------------------------
# the model's grid on the map
# ----------------------------------------------------------------------------

def work_scale(view, smooth=True):
    """How many times smaller than the view the forecast is laid out before it's enlarged: a
    grid cell stays at least two of its pixels (so nothing is lost), and the work is a
    fraction (1, 1/4, 1/9 or 1/16) of laying it out at the view's own size."""
    if not smooth:
        return 1
    return max(1, min(4, int(cell_px(view) // 2)))


def smooth_for(spec, view):
    """Whether a picture is smoothed: where a grid cell is more than a pixel or so (smaller ones
    gain nothing from it), in pictures, and in block art where a cell spans two of its dots."""
    cpx = cell_px(view)
    return cpx >= 1.25 and (spec.look == "pixels" or cpx >= 2)


def grid_mesh(view, step=MESH_STEP, s=1):
    """(MESH data laying the HRRR grid's picture on a north-up view drawn s times smaller,
    the grid's box under the view: (c0, r0, c1, r1)), or (None, None) off the grid. The quads'
    corners are exact: the projection curves gently enough that a straight-edged square of
    MESH_STEP pixels follows it within a tenth of a pixel."""
    ww, wh = -(-view.w // s), -(-view.h // s)
    xs = list(range(0, ww, step)) + [ww]
    ys = list(range(0, wh, step)) + [wh]
    nodes = []
    lo_c = lo_r = float("inf")
    hi_c = hi_r = float("-inf")
    g = hrrr.GRID
    for y in ys:
        row = []
        for x in xs:
            lat, lon = view.from_px(x * s, y * s)
            c, r = g.colrow(lat, lon)
            row.append((c, r))
            lo_c, hi_c = min(lo_c, c), max(hi_c, c)
            lo_r, hi_r = min(lo_r, r), max(hi_r, r)
        nodes.append(row)
    if hi_c < 0 or hi_r < 0 or lo_c > g.nx or lo_r > g.ny:
        return None, None
    mesh = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            ul, ur = nodes[j][i], nodes[j][i + 1]
            ll, lr = nodes[j + 1][i], nodes[j + 1][i + 1]
            mesh.append(((xs[i], ys[j], xs[i + 1], ys[j + 1]), ul + ll + lr + ur))
    box = (max(0, int(math.floor(lo_c)) - 3), max(0, int(math.floor(lo_r)) - 3),
           min(g.nx, int(math.ceil(hi_c)) + 3), min(g.ny, int(math.ceil(hi_r)) + 3))
    if box[2] <= box[0] or box[3] <= box[1]:
        return None, None
    return mesh, box


def _shift(mesh, dx, dy):
    """MESH data for the grid's picture cut at (dx, dy)."""
    out = []
    for box, q in mesh:
        out.append((box, (q[0] - dx, q[1] - dy, q[2] - dx, q[3] - dy, q[4] - dx, q[5] - dy, q[6] - dx, q[7] - dy)))
    return out


def cell_px(view):
    """How many of the view's pixels a grid cell spans (about)."""
    return hrrr.GRID.dx / max(1e-6, view.mpp * math.cos(math.radians(view.lat)))


def _up(img, view, s, resample=None):
    """A picture laid out s times smaller, at the view's size."""
    if s == 1:
        return img
    big = img.resize((img.size[0] * s, img.size[1] * s), gfx.BILINEAR if resample is None else resample)
    return big.crop((0, 0, view.w, view.h))


def _min3(img):
    """A 3 x 3 Min filter (as two passes of three: a small part of MinFilter(3)'s cost)."""
    ch = gfx.ImageChops
    row = ch.darker(ch.darker(img, ch.offset(img, 1, 0)), ch.offset(img, -1, 0))
    return ch.darker(ch.darker(row, ch.offset(row, 0, 1)), ch.offset(row, 0, -1))


def _max3(img):
    ch = gfx.ImageChops
    row = ch.lighter(ch.lighter(img, ch.offset(img, 1, 0)), ch.offset(img, -1, 0))
    return ch.lighter(ch.lighter(row, ch.offset(row, 0, 1)), ch.offset(row, 0, -1))


def render_codes(view, codes, mesh, box, colors, lut, smooth=True, s=1):
    """A field's codes laid on the view: (RGBA picture, its radar levels 'L'). Smooth blends the
    strengths, not the colors, and rounds an echo's edge (as the Radar screen's mosaic does);
    the types keep their areas, with edges as smooth. The work is done s times smaller than
    the view (see work_scale) and enlarged."""
    work = (-(-view.w // s), -(-view.h // s))
    src = codes.crop(box)
    m = _shift(mesh, box[0], box[1])
    cpx = cell_px(view) / s
    if not smooth:
        out = _up(src.transform(work, gfx.MESH, m, gfx.NEAREST), view, s, gfx.NEAREST)
        lv = out.point(LEVEL_OF)
        if colors == "radar":
            return nexrad.colorize(lv, lut), lv
        return colorize(out, lut), lv
    echo = src.point(_ECHO)
    cover = echo.transform(work, gfx.MESH, m, gfx.BILINEAR)
    if cpx >= 3:
        cover = cover.filter(gfx.ImageFilter.GaussianBlur(0.3 * cpx))
    cover = _up(cover, view, s).point(_OPAQUE)
    lv = src.point(LEVEL_OF)
    weak = _min3(lv.point(_HOLE))
    vals = _up(gfx.Image.composite(lv, weak, echo).transform(work, gfx.MESH, m, gfx.BILINEAR), view, s)
    levels = gfx.ImageChops.darker(vals, cover)
    if colors == "radar":
        return nexrad.colorize(levels, lut), levels
    # the types: each cell's class (cells with no echo take a neighbor's, so an edge keeps its
    # type); the commonest fills the echoes, the others are laid over it, edges smoothed
    cls = src.point(CLASS_OF)
    cls = gfx.Image.composite(cls, _max3(cls), echo)
    hist = cls.histogram(echo)
    kinds = sorted((k for k in range(1, 8) if hist[k]), key=lambda k: -hist[k])
    if not kinds:
        cls_o = gfx.Image.new("L", (view.w, view.h), 1)
    elif cpx * s < 1.5:
        if s > 1:
            cls_o = cls.transform((view.w, view.h), gfx.MESH, _shift(grid_mesh(view)[0], box[0], box[1]), gfx.NEAREST)
        else:
            cls_o = cls.transform(work, gfx.MESH, m, gfx.NEAREST)
    else:
        # each spot takes the type whose smoothed share of it is biggest: edges between types
        # are as smooth as an echo's, and meet without a seam
        cls_o = gfx.Image.new("L", (view.w, view.h), kinds[0])
        best = None
        for k in kinds if len(kinds) > 1 else ():
            mask = cls.point([255 if v == k else 0 for v in range(256)]).transform(work, gfx.MESH, m, gfx.BILINEAR)
            if cpx >= 3:
                mask = mask.filter(gfx.ImageFilter.GaussianBlur(0.25 * cpx))
            mask = _up(mask, view, s)
            if best is not None:
                cls_o.paste(k, mask=gfx.ImageChops.subtract(mask, best).point(_ECHO))
                mask = gfx.ImageChops.lighter(best, mask)
            best = mask
    strength = levels.point(LEVEL_BUCKET)
    code = gfx.ImageChops.add(gfx.ImageChops.darker(cls_o.point(CLASS_SHIFT), strength.point(_ECHO)), strength)
    return colorize(code, lut), levels


def render_chance(view, chance, mesh, box, lut, s=1):
    """A chance map ('L', 255 = every scenario) laid on the view, smooth."""
    work = (-(-view.w // s), -(-view.h // s))
    src = chance.crop(box)
    vals = _up(src.transform(work, gfx.MESH, _shift(mesh, box[0], box[1]), gfx.BILINEAR), view, s)
    return colorize(vals, lut)


def dilate(mask, half):
    """A 0/255 mask grown by `half` cells each way (a square): box blurs, at most 5 cells at a
    time, keep any spot near the mask (a box's mean is above 0 where any of it is)."""
    left = int(round(half))
    while left > 0:
        r = min(5, left)
        mask = mask.filter(gfx.ImageFilter.BoxBlur(r)).point(_ECHO)
        left -= r
    return mask


def chance_map(fields, dbz, radius_mi):
    """How many of the fields bring at least `dbz` within radius_mi of each spot (the square of
    hrrr.near_box), as a share of them: 'L', 255 = all of them."""
    n = len(fields)
    if not n:
        return None
    half = max(0.5, radius_mi * 1609.344 / hrrr.GRID.dx * 0.886)
    thr = hrrr.at_least_lut(dbz)
    one = [0] * 255 + [1]
    count = None
    for codes in fields:
        m = dilate(codes.point(thr), half).point(one)
        count = m if count is None else gfx.ImageChops.add(count, m)
    share = count.point([min(255, int(round(c * 255.0 / n))) for c in range(256)])
    # smoothed, as forecasters smooth such maps: the squares' corners rounded off
    return share.filter(gfx.ImageFilter.GaussianBlur(max(1.0, half * 0.5)))


def chance_at(fields, dbz, lat, lon, radius_mi):
    """(runs bringing at least dbz near a place, runs) from decoded fields."""
    box = hrrr.near_box(lat, lon, radius_mi)
    if box is None:
        return None
    n = hit = 0
    for codes in fields:
        n += 1
        cells = codes.crop(box).tobytes()
        if any(c and hrrr.dbz_of(c) >= dbz for c in cells):
            hit += 1
    return hit, n


def draw_ring(img, view, home, radius_mi, pal, width=2):
    """The circle around home the outlook counts as 'at home'."""
    if home is None:
        return
    hx, hy = view.to_px(*home)
    lat = home[0]
    rx = radius_mi * 1609.344 / max(1e-6, view.mpp * math.cos(math.radians(lat)))
    ry = rx * view.mpp / max(1e-6, view.mpp_y)
    if rx < 3 or hx + rx < 0 or hy + ry < 0 or hx - rx > view.w or hy - ry > view.h:
        return
    ink = MP.ink_pal(pal)
    d = gfx.ImageDraw.Draw(img, "RGBA")
    halo = tuple(blend(ink["ink"], (0, 0, 0), 0.5)) + (200,)
    d.ellipse([hx - rx, hy - ry, hx + rx, hy + ry], outline=halo, width=width + 2)
    d.ellipse([hx - rx, hy - ry, hx + rx, hy + ry], outline=tuple(ink["accent"]) + (235,), width=width)


# ----------------------------------------------------------------------------
# the manager
# ----------------------------------------------------------------------------

class _NotYet(Exception):
    """A picture drawn ahead of time whose hours aren't here yet (they're fetched, and the
    picture is asked for again when they've come)."""


class _Base:
    """A map without its forecast: background and lines under it, the lines drawn dark over
    it, and the towns, home and the ring on top."""
    __slots__ = ("under", "over", "labels_img", "labels", "home", "places", "ascii_lines", "complete", "built_at")


class ScenariosManager:
    def __init__(self, store, radar):
        self.store = store
        self.http = store.http
        self.radar = radar
        self.src = hrrr.Source(self.http)
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.runs = {}                   # cycle -> hrrr.Run
        self.newest = None               # the newest cycle with hours out
        self.listed_at = 0.0
        self.listing = False
        self.list_error = ""
        self.fields = OrderedDict()      # (cycle, f) -> codes ('L'), decoded, newest used last
        self.packed = {}                 # (cycle, f) -> packed codes, when the disk can't keep them
        self.disk_ok = True
        self.stats = {}                  # (cycle, f) -> home numbers (hrrr.stats) for self.home_key
        self.home_key = None             # (lat, lon, radius) the numbers are for
        self.queue = []                  # heap of (priority, order, key)
        self.queued = {}                 # key -> its best priority
        self.order = 0
        self.loading = set()
        self.urgent = set()              # the hours loading that a picture on screen waits for
        self.failed = {}                 # key -> (when, error)
        self.field_workers = 0
        self.chances = OrderedDict()     # (vt, what, keys, radius) -> chance map
        self.results = OrderedDict()     # spec key -> ScenResult
        self.latest = OrderedDict()      # look key -> the newest result with that look (stand-ins)
        self.bases = OrderedDict()       # base key -> _Base
        self.jobs = []                   # [(job key, fn)] pictures to draw, most wanted first
        self.running = set()
        self.build_failed = {}
        self.build_workers = 0
        self.wanted = None               # the spec key on screen
        self.active_at = 0.0             # when the screen was last drawn
        self.preloading = False
        self.plan_cache = None
        self.outlook_cache = None
        self.stats_version = 0
        self.notify = None
        self.version = 0
        self.error = ""
        self.pruned = False
        self.warmed = set()

    def cfg(self):
        return self.store.cfg_copy()

    def _ping(self):
        fn = self.notify
        if fn is not None:
            try:
                fn()
            except Exception:  # the wake is a nicety
                pass

    def busy(self):
        with self.lock:
            return bool(self.jobs or self.running or self.loading or self.listing)

    def touch(self):
        """The screen is drawn (downloads behind it go on while it's open, or preloading)."""
        self.active_at = time.time()

    def active(self):
        return self.preloading or time.time() - self.active_at < ACTIVE_S

    # -- the runs ---------------------------------------------------------------------
    def refresh(self, cfg=None, force=False):
        """Look for new runs and new hours of the runs coming in (in the background): at once the
        first time, then every few minutes."""
        now = time.time()
        with self.lock:
            if self.listing:
                return
            stale = force or not self.runs or now - self.listed_at > hrrr.LIST_TTL
            if not stale:
                return
            self.listing = True
        threading.Thread(target=self._list, args=(cfg or self.cfg(),), daemon=True).start()

    def _list(self, cfg):
        try:
            self.list_now(cfg)
            self.list_error = ""
            LOG.resolve("hrrr")
        except ApiError as e:
            self.list_error = str(e)
            LOG.report("hrrr", "HRRR future radar", str(e))
        finally:
            with self.lock:
                self.listing = False
                self.listed_at = time.time()
                self.version += 1
            self._ping()
        if not self.pruned:
            self.pruned = True
            hrrr.disk_prune()

    def list_now(self, cfg, n=None):
        """List the runs (this thread): the newest out, then the ones the scenarios use."""
        n = n or members_of(cfg)
        now = time.time()
        top = hrrr.utc_hour(now)
        newest = None
        for k in range(6):
            cyc = top - k * 3600
            run = self._run(cfg, cyc, now)
            if run is not None and run.ready:
                newest = cyc
                break
        if newest is None:
            raise ApiError(0, "no HRRR run is out in the last six hours")
        want = wanted_cycles(newest, n)
        got = RM.pmap(lambda c: self._run(cfg, c, now, quiet=True), want, 6)
        with self.lock:
            self.newest = newest
            keep = set(want)
            for c in list(self.runs):
                if c not in keep:
                    del self.runs[c]
            for run in got:
                if run is not None:
                    self.runs[run.cycle] = run
            self.plan_cache = None
        return newest

    def _run(self, cfg, cycle, now, quiet=False):
        with self.lock:
            run = self.runs.get(cycle)
        if run is not None and (run.complete() or now - run.listed_at < hrrr.LIST_TTL):
            return run
        try:
            run = self.src.list_run(cfg, cycle)
        except ApiError:
            if quiet:
                return run
            raise
        with self.lock:
            self.runs[cycle] = run
        return run

    def plan(self, cfg=None, now=None):
        """The hours ahead and their scenarios (see Plan), from the runs listed so far."""
        cfg = cfg if cfg is not None else self.cfg()
        n = members_of(cfg)
        now = time.time() if now is None else now
        start = hrrr.utc_hour(now + 1800)
        with self.lock:
            runs = list(self.runs.values())
            sig = (start, n, tuple(sorted((r.cycle, len(r.ready)) for r in runs)))
            hit = self.plan_cache
        if hit is not None and hit[0] == sig:
            return hit[1]
        p = Plan(runs, now, n)
        with self.lock:
            self.plan_cache = (sig, p)
        return p

    # -- home's numbers ---------------------------------------------------------------
    def set_home(self, lat, lon, radius):
        """The place (and how far around it) the outlook reads: its numbers are worked out again
        for every hour read when it changes."""
        key = (round(float(lat), 4), round(float(lon), 4), float(radius)) if lat is not None else None
        with self.lock:
            if key == self.home_key:
                return
            self.home_key = key
            self.stats = {}
            self.outlook_cache = None
            self.stats_version += 1
            have = [k for k in self.fields]
        for k in have:
            self._stat(k)

    def _stat(self, key, codes=None):
        hk = self.home_key
        if hk is None:
            return
        if codes is None:
            with self.lock:
                codes = self.fields.get(key)
            if codes is None:
                return
        st = hrrr.stats(codes, hrrr.near_box(hk[0], hk[1], hk[2]), (hk[0], hk[1]))
        with self.lock:
            if self.home_key == hk and st is not None:
                self.stats[key] = st
                self.stats_version += 1

    def outlook(self, plan, hours=WINDOW_H):
        with self.lock:
            sig = (plan.sig, self.stats_version, self.home_key, hours)
            hit = self.outlook_cache
            stats = dict(self.stats)
        if hit is not None and hit[0] == sig:
            return hit[1]
        out = outlook(plan, stats, hours)
        out["rows"] = hour_rows(plan, stats)
        with self.lock:
            self.outlook_cache = (sig, out)
        return out

    def stats_copy(self):
        with self.lock:
            return dict(self.stats)

    # -- the hours: downloaded, decoded, kept -------------------------------------------
    def want(self, key, prio=0):
        """Fetch an hour (cycle, f) in the background, sooner the lower prio is (0: on screen)."""
        key = (int(key[0]), int(key[1]))
        start = 0
        with self.lock:
            if key in self.fields and (self.home_key is None or key in self.stats):
                return
            hit = self.failed.get(key)
            if hit is not None and time.time() - hit[0] < RETRY_S:
                return
            if key in self.loading:
                return
            best = self.queued.get(key)
            if best is not None and best <= prio:
                return
            self.queued[key] = prio
            self.order += 1
            heapq.heappush(self.queue, (prio, self.order, key))
            if self.field_workers < FIELD_WORKERS:
                start = 1
                self.field_workers += 1
        if start:
            threading.Thread(target=self._field_worker, daemon=True).start()

    def want_many(self, keys, prio):
        for k in keys:
            self.want(k, prio)

    def _field_worker(self):
        while True:
            with self.lock:
                job = None
                while self.queue:
                    prio, _o, key = heapq.heappop(self.queue)
                    if self.queued.get(key) != prio:
                        continue
                    del self.queued[key]
                    if prio >= 2 and not self.active():
                        continue            # ahead-of-time work stops when the screen's closed
                    job = (prio, key)
                    break
                if job is None:
                    self.field_workers -= 1
                    return
                self.loading.add(job[1])
                if job[0] == 0:
                    self.urgent.add(job[1])
            prio, key = job
            try:
                codes = self._load(key, prio)
                self._stat(key, codes)
                with self.lock:
                    self.failed.pop(key, None)
            except ApiError as e:
                with self.lock:
                    self.failed[key] = (time.time(), str(e))
                if prio <= 1:
                    self.error = str(e)
                    LOG.report("hrrr", "HRRR future radar", str(e))
            except Exception as e:  # a field that can't be read is skipped, never the app
                with self.lock:
                    self.failed[key] = (time.time(), f"{type(e).__name__}: {e}")
            finally:
                with self.lock:
                    self.loading.discard(key)
                    self.urgent.discard(key)
                    self.version += 1
                    self.cond.notify_all()
                self._ping()

    def _keep(self, key, codes):
        with self.lock:
            self.fields[key] = codes
            self.fields.move_to_end(key)
            while len(self.fields) > FIELDS_KEPT:
                self.fields.popitem(last=False)

    def _load(self, key, prio=0):
        """An hour's codes: kept, on the disk, or downloaded now (this thread). Work ahead of
        time (prio 2 and up) holds back a moment while an hour on screen downloads."""
        with self.lock:
            hit = self.fields.get(key)
            if hit is not None:
                self.fields.move_to_end(key)
                return hit
            packed = self.packed.get(key)
        codes = hrrr.unpack(packed) if packed is not None else hrrr.disk_load(*key)
        if codes is None:
            until = time.time() + URGENT_HOLD_S
            while prio >= 2 and self._screen_waits(key) and time.time() < until:
                time.sleep(0.05)          # the picture on screen goes first
            codes = self.src.field(self.cfg(), *key)
            if self.disk_ok and not hrrr.disk_save(key[0], key[1], codes):
                self.disk_ok = False
            if not self.disk_ok:
                with self.lock:
                    self.packed[key] = hrrr.pack(codes)
                    if len(self.packed) > 400:
                        self.packed.pop(next(iter(self.packed)))
        self._keep(key, codes)
        return codes

    def _screen_waits(self, key):
        """Is a picture on screen waiting for another hour's download?"""
        with self.lock:
            return any(k != key for k in self.urgent)

    def field_now(self, key):
        """An hour's codes if they're decoded or on the disk (None: not yet)."""
        with self.lock:
            hit = self.fields.get(key)
            if hit is not None:
                self.fields.move_to_end(key)
                return hit
            packed = self.packed.get(key)
        codes = hrrr.unpack(packed) if packed is not None else hrrr.disk_load(*key)
        if codes is not None:
            self._keep(key, codes)
        return codes

    def has_field(self, key):
        with self.lock:
            if key in self.fields or key in self.packed:
                return True
        return hrrr.disk_has(*key)

    def field_wait(self, key, gone=None, until=None, prio=0):
        """An hour's codes, waited for (a worker thread): fetched first of everything (prio 0,
        for the picture on screen) or soon (1, a picture drawn ahead of time)."""
        gone = gone or (lambda: False)
        until = until or time.time() + FIELD_WAIT_S
        codes = self.field_now(key)
        if codes is not None:
            return codes
        with self.lock:
            self.failed.pop(key, None)
        self.want(key, prio)
        while True:
            with self.cond:
                hit = self.fields.get(key)
                if hit is not None:
                    return hit
                err = self.failed.get(key)
                if err is not None:
                    raise ApiError(0, err[1])
                if key not in self.loading and key not in self.queued:
                    self.queued[key] = prio
                    self.order += 1
                    heapq.heappush(self.queue, (prio, self.order, key))
                    if self.field_workers < FIELD_WORKERS:
                        self.field_workers += 1
                        threading.Thread(target=self._field_worker, daemon=True).start()
                self.cond.wait(0.1)
            if gone():
                raise RM._Superseded()
            if time.time() > until:
                raise ApiError(0, "the HRRR model's server is slow to answer")
            codes = self.field_now(key) if self.has_field(key) else None
            if codes is not None:
                return codes

    def progress(self, plan):
        """(hours read, hours in the plan)."""
        keys = plan.keys()
        with self.lock:
            done = sum(1 for k in keys if k in self.stats or (self.home_key is None and k in self.fields))
        return done, len(keys)

    def preload(self, cfg, plan, first=None, view="latest"):
        """Queue every hour of every scenario, the ones on screen soonest: the scenario's hour
        on screen and those next to it (1), the latest run's hours and the outlook's (2), the
        rest (3)."""
        if not plan.hours:
            return
        if first is not None:
            i = plan.index_of(first)
            near = [plan.hours[j] for j in (i, i + 1, i - 1, i + 2) if 0 <= j < len(plan.hours)]
            for vt in near:
                keys = plan.members[vt] if view in CHANCE_DBZ else [plan.members[vt][0]]
                self.want_many(keys, 1)
        self.want_many([plan.members[vt][0] for vt in plan.hours], 2)
        for vt in plan.window():
            self.want_many(plan.members[vt], 2)
        self.want_many(plan.keys(), 3)

    def start_preload(self, cfg, home, radius):
        """At startup (Settings > Scenarios > Preload): list the runs, then fetch every hour in
        the background, so the screen opens on them."""
        def go():
            self.preloading = True
            try:
                if home and home[0] is not None:
                    self.set_home(home[0], home[1], radius)
                self.list_now(cfg)
                with self.lock:
                    self.listed_at = time.time()
                    self.version += 1
                self.preload(cfg, self.plan(cfg))
                while True:
                    time.sleep(2.0)
                    with self.lock:
                        if not self.queue and not self.loading:
                            break
            except ApiError as e:
                self.list_error = str(e)
            except Exception as e:  # a head start only
                LOG.report("hrrr", "HRRR future radar", f"{type(e).__name__}: {e}")
            finally:
                self.preloading = False
                self._ping()
        threading.Thread(target=go, daemon=True).start()

    # -- chance maps ------------------------------------------------------------------
    def chance(self, what, vt, keys, radius, gone=None, prio=0):
        """The chance map of an hour (this thread; its scenarios waited for)."""
        ck = (vt, what, tuple(keys), float(radius))
        with self.lock:
            hit = self.chances.get(ck)
            if hit is not None:
                self.chances.move_to_end(ck)
                return hit
        fields = []
        for key in keys:
            fields.append(self.field_wait(key, gone, prio=prio))
            if gone is not None and gone():
                raise RM._Superseded()
        got = chance_map(fields, CHANCE_DBZ[what], radius)
        with self.lock:
            self.chances[ck] = got
            while len(self.chances) > CHANCES_KEPT:
                self.chances.popitem(last=False)
        return got

    def read_at(self, res, lat, lon):
        """What a picture shows at a place: {dbz, cls} for a scenario (dbz None: no echo there),
        {chance} for a chance map; None off the model's grid, or while the hour isn't here."""
        if res is None or not hrrr.in_grid(lat, lon):
            return None
        c, r = hrrr.GRID.colrow(lat, lon)
        ci, ri = int(c), int(r)
        if not (0 <= ci < hrrr.GRID.nx and 0 <= ri < hrrr.GRID.ny):
            return None
        spec = res.spec
        if res.chance is not None:
            return {"chance": res.chance.getpixel((ci, ri)) * 100 / 255.0}
        if not spec.keys:
            return {}
        codes = self.field_now(spec.keys[0])     # from the disk when it's no longer kept decoded
        if codes is None:
            return None
        code = codes.getpixel((ci, ri))
        return {"dbz": hrrr.dbz_of(code), "cls": hrrr.class_of(code)}

    # -- pictures ---------------------------------------------------------------------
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
            if self.build_workers < BUILD_WORKERS:
                self.build_workers += 1
                threading.Thread(target=self._build_worker, daemon=True).start()

    def _build_worker(self):
        while True:
            with self.lock:
                job = None
                while self.jobs:
                    key, fn = self.jobs.pop(0)
                    if key[0] == "build" and key[1] != self.wanted and not key[2]:
                        continue           # the map moved on
                    job = (key, fn)
                    break
                if job is None:
                    self.build_workers -= 1
                    return
                self.running.add(job[0])
            key, fn = job
            changed = True
            try:
                fn()
                with self.lock:
                    self.build_failed.pop(key, None)
            except (RM._Superseded, _NotYet):
                changed = False            # nothing new to show (and no redraw to ask for)
            except Exception as e:  # shown on the map and the status line, tried again later
                msg = str(e) if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
                with self.lock:
                    self.build_failed[key] = (time.time(), msg)
                if key[0] == "build" and not key[2]:
                    self.error = msg
                    LOG.report("hrrr", "HRRR future radar", msg)
            finally:
                with self.lock:
                    self.running.discard(key)
                    if changed:
                        self.version += 1
                if changed:
                    self._ping()

    def failure(self, key, retry_s=RETRY_S):
        hit = self.build_failed.get(key)
        if hit is None or time.time() - hit[0] > retry_s:
            return None
        return hit[1]

    def error_for(self, spec):
        return self.failure(("build", spec.key(), False))

    def get(self, spec, start=True):
        """The picture for this spec, or one that stands in for it (another hour or place with its
        look) while it's drawn; starts drawing it when it's missing. start=False: only look."""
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
        stale = res is None or res.built_at == 0.0
        if start and stale and self.failure(("build", key, False)) is None:
            self._submit(("build", key, False), lambda: self._build_into(spec), urgent=True)
        return res if res is not None else standin

    def ready(self, spec):
        res = self.results.get(spec.key())
        return res is not None and res.built_at > 0

    def prefetch(self, spec):
        key = spec.key()
        if key in self.results or self.failure(("build", key, True)) is not None:
            return
        self._submit(("build", key, True), lambda: self._build_into(spec, ahead=True), urgent=False)

    def _shown(self, spec, res):
        lk = spec.look_key()
        self.latest[lk] = res
        self.latest.move_to_end(lk)
        while len(self.latest) > 6:
            self.latest.popitem(last=False)

    def _build_into(self, spec, ahead=False):
        key = spec.key()
        res = self.build(spec, self.cfg(), (lambda: False) if ahead else (lambda: self.wanted != key),
                         prio=1 if ahead else 0)
        LOG.resolve("hrrr")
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

    def drawing(self):
        with self.lock:
            want = ("build", self.wanted, False)
            return want in self.running or any(k == want for k, _f in self.jobs)

    def invalidate(self):
        """Look again for new runs and draw everything again (r refreshes)."""
        with self.lock:
            for res in self.results.values():
                res.built_at = 0.0
            self.listed_at = 0.0
            self.failed.clear()
            self.build_failed.clear()
            self.bases.clear()
            self.version += 1
        self.refresh(force=True)

    # -- the map's lines (the Radar screen's pieces) ------------------------------------
    def _line_keys(self, view, cfg, spec):
        radar = self.radar
        if radar is None or not S.enabled(cfg, "tigerweb"):
            return None
        small = view.mode != "pixels"
        lines = [ln for ln in radar._map_lines(view, small)
                 if MP.LINE_NAMES.get(ln[:2]) in ("water", "states") or
                 (MP.LINE_NAMES.get(ln[:2]) == "counties" and spec.has("counties")) or
                 (MP.LINE_NAMES.get(ln[:2]) == "roads" and spec.has("roads"))]
        q, px0, py0, pw, ph, ij = RM._pieces(view, 2 if small else 1)
        keys = [(svc, lay, dpi, q, i, j) for svc, lay, dpi, *_r in lines for i, j in ij]
        return lines, q, px0, py0, pw, ph, ij, keys

    def _lines(self, view, want, t0, gone, patient=False):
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
            out[MP.LINE_NAMES.get((svc, lay), lay)] = radar._stitch(view, (svc, lay, dpi), q, px0, py0, pw, ph, ij)
        return out, waiting

    def look_ahead(self, spec):
        """What the next move or zoom will want, fetched behind the map on screen: its lines just
        around it and a zoom step either way."""
        key = spec.key()
        if self.wanted != key:
            return
        cfg = self.cfg()
        spans = spans_for()
        i = min(range(len(spans)), key=lambda k: abs(spans[k] - spec.span))
        near = [spans[j] for j in (i - 1, i + 1) if 0 <= j < len(spans) and spans[j] != spec.span]
        view = spec.view()
        want = self._line_keys(view, cfg, spec)
        if want is None:
            return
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

    # -- drawing ----------------------------------------------------------------------
    def _base(self, spec, cfg, view, t0, gone, patient):
        """The map without its forecast (kept: the next hour on the same map draws only the
        forecast)."""
        bk = spec.base_key()
        with self.lock:
            hit = self.bases.get(bk)
            if hit is not None:
                self.bases.move_to_end(bk)
                return hit, [], []
        pal = spec.pal
        want = self._line_keys(view, cfg, spec)
        if want is not None:
            self.radar._want_pieces(cfg, want[-1], owner=("scen",) + view.kind())
        places_job = RM._Job(self.radar._places, view, cfg) if self.radar is not None and spec.has("towns") else None
        inks, waiting = self._lines(view, want, t0, gone, patient)
        if gone():
            raise RM._Superseded()
        b = _Base()
        b.under = MP.compose(view, None, inks, pal, counties=spec.has("counties"), roads=spec.has("roads"))
        top, _bot, c_water, _c_county, c_road, _c_state, _g, _t = view.mapcolors
        dark = blend(MP.ink_pal(pal)["ink"], (0, 0, 0), 0.4)
        over = gfx.Image.new("RGBA", (view.w, view.h), (0, 0, 0, 0))
        if spec.has("counties") and "counties" in inks:
            over.alpha_composite(MP.tint(inks["counties"], dark, 0.28))
        if spec.has("roads") and "roads" in inks:
            over.alpha_composite(MP.tint(inks["roads"], blend(c_road, (0, 0, 0), 0.3), 0.6))
        if "water" in inks:
            over.alpha_composite(MP.tint(inks["water"], blend(c_water, top, 0.3), 0.45))
        if "states" in inks:
            over.alpha_composite(MP.tint(inks["states"], dark, 0.85))
        b.over = over
        b.ascii_lines = None
        if spec.look == "ascii":
            blank = gfx.Image.new("L", (view.w, view.h), 0)
            b.ascii_lines = gfx.Image.merge("RGB", [inks.get("states", blank), inks.get("counties", blank), blank])
        # towns, and home
        places, late = [], []
        if places_job is not None:
            if places_job.wait(max(0.0, t0 + (PRINT_WAIT_S if patient else PLACES_WAIT_S) - time.time())):
                try:
                    places = places_job.result() or []
                except Exception:  # names are a nicety
                    places = []
            else:
                late.append(places_job)
        b.places = [(n, la, lo) for n, la, lo, _a in places[:400]]
        if spec.look == "pixels":
            big = view.w >= 900
            box, home_box = MP.label_boxes(big, right=True)
            limit = max(6, min(36, int(view.w * view.h / 52000)))
            title_box = (0, 0, min(view.w, 470 if big else 330), 128 if big else 92)
        else:
            xs, ys = view.w / float(max(1, spec.cols)), view.h / float(max(1, spec.rows))
            box, home_box = MP.cell_boxes(xs, ys, right=True)
            limit = max(4, min(26, spec.cols * spec.rows // 280))
            title_box = (0, 0, 40 * xs, 4.2 * ys)
        picked = MP.pick_places(places, view, limit, box, home=spec.home, home_label=spec.home_name,
                                home_box=home_box, reserved=[title_box]) if spec.has("towns") else []
        b.labels = [(px, py, "", name) for name, _la, _lo, px, py in picked]
        b.home = None
        if spec.home is not None:
            hx, hy = view.to_px(*spec.home)
            if 0 <= hx < view.w and 0 <= hy < view.h:
                b.home = (hx, hy, spec.home_name)
        lab = gfx.Image.new("RGBA", (view.w, view.h), (0, 0, 0, 0))
        if spec.has("ring"):
            draw_ring(lab, view, spec.home, spec.radius, pal, width=2 if spec.look == "pixels" else 1)
        if spec.look == "pixels":
            MP.draw_labels(lab, view, b.labels, pal, big=view.w >= 900, home=b.home)
        b.labels_img = lab
        b.complete = not waiting and not late
        b.built_at = time.time()
        with self.lock:
            self.bases[bk] = b
            while len(self.bases) > BASES:
                self.bases.popitem(last=False)
        return b, waiting, late

    def build(self, spec, cfg, gone=None, patient=False, prio=0):
        """Draw a picture (a worker thread). The forecast's hours are waited for; the lines get
        a moment, the towns a little longer, and the picture is drawn again when they've come."""
        gone = gone or (lambda: False)
        if not S.enabled(cfg, "hrrr"):
            raise ApiError(0, "the HRRR model is turned off in Settings (Data sources)")
        t0 = time.time()
        if prio >= 1 and spec.keys:
            need = [k for k in (spec.keys if spec.what in CHANCE_DBZ else spec.keys[:1]) if not self.has_field(k)]
            if need:
                self.want_many(need, 1)    # drawn ahead of time only once its hours are here
                raise _NotYet()
        res = ScenResult(spec)
        view = spec.view()
        res.view = view
        smooth = smooth_for(spec, view)
        ws = work_scale(view, smooth)
        mesh, box = grid_mesh(view, s=ws)
        field = None
        if spec.keys and mesh is not None:
            if spec.what in CHANCE_DBZ:
                ch = self.chance(spec.what, spec.vt, spec.keys, spec.radius, gone, prio)
                res.chance = ch
                field = render_chance(view, ch, mesh, box, chance_lut(spec.what, spec.pal), ws)
            else:
                codes = self.field_wait(spec.keys[0], gone, prio=prio)
                if spec.colors == "radar":
                    table = palettes.load("ref")
                    lut = palettes.lut(RM._GridLevels, table, "value", min_value=spec.min_dbz)
                else:
                    lut = type_lut(spec.pal, spec.min_dbz)
                field, _lv = render_codes(view, codes, mesh, box, spec.colors, lut, smooth, ws)
        elif not spec.keys:
            res.empty = True
        if gone():
            raise RM._Superseded()
        base, waiting, late = self._base(spec, cfg, view, t0, gone, patient)
        if gone():
            raise RM._Superseded()
        img = base.under.copy()
        if field is not None:
            img.alpha_composite(field)
            over = base.over.copy()
            over.putalpha(gfx.ImageChops.multiply(base.over.getchannel("A"), field.getchannel("A")))
            img.alpha_composite(over)
        img.alpha_composite(base.labels_img)
        res.labels, res.home, res.places = base.labels, base.home, base.places
        if base.ascii_lines is not None:
            res.ascii_lines = base.ascii_lines
        if spec.look == "ascii" and spec.keys:
            try:
                if res.chance is not None:
                    res.ascii_cells = ascii_cells(view, res.chance, chance=True)
                else:
                    with self.lock:
                        codes = self.fields.get(spec.keys[0])
                    codes = codes if codes is not None else self.field_now(spec.keys[0])
                    res.ascii_cells = ascii_cells(view, codes) if codes is not None else None
            except Exception:  # the characters are a nicety: the colors show it
                res.ascii_cells = None
        if spec.look == "pixels" and spec.title:
            MP.overlay_box(img, spec.title, spec.pal, big=view.w >= 900)
        res.img = img.convert("RGB")
        res.lines_waiting = bool(waiting)
        res.built_at = time.time()
        res.sig = hash((spec.key(), res.built_at)) & 0xffffffff
        if (waiting or late) and not patient:
            threading.Thread(target=self._redraw_when_done, args=(spec, res, waiting, late), daemon=True).start()
        return res

    def _redraw_when_done(self, spec, res, keys, jobs):
        """Draw a picture again once its map's lines and towns have come."""
        until = time.time() + 60
        if keys:
            self.radar._await_pieces(keys, until)
        for job in jobs:
            job.wait(max(0.0, until - time.time()))
        bk = spec.base_key()
        with self.lock:
            b = self.bases.get(bk)
            if b is not None and not b.complete:
                del self.bases[bk]
            again = False
            for r in self.results.values():
                if r.spec.base_key() == bk:
                    r.built_at = 0.0
                    again = True
            self.version += 1
        if again:
            self._ping()


def members_of(cfg):
    try:
        n = int(cfg.get("scen_members") or MEMBERS)
    except (TypeError, ValueError):
        n = MEMBERS
    return max(3, min(8, n))


def spans_for():
    return list(SPANS)


def radius_of(cfg):
    try:
        r = float(cfg.get("scen_radius") or 10)
    except (TypeError, ValueError):
        r = 10.0
    return max(3.0, min(50.0, r))


def layers_on(cfg):
    return tuple(k for k in LAYERS if on(cfg, "scen_" + k))
