"""The Maps screen (M): NWS forecast maps, steered like the Radar screen.

One big map of any element of the National Digital Forecast Database at any of its times
(ndfd.py fetches the maps and reads them back to numbers, maps.py draws them in skydrop's
colors), the forecast's times and the map's key under it, and a toolbox beside it: what to
map, the area, the forecast at home, the layers, what's under the mouse and where it all
comes from. MapsScreen, mixed into App, has the screen's keys and the mouse."""

import copy
import math
import re
import time

from . import charts, gfx, ndfd, ui
from . import maps as MP
from .canvas import PIXEL_MODES
from .config import on
from .net import ApiError
from .term import KEY_DOWN, KEY_END, KEY_ESC, KEY_HOME, KEY_LEFT, KEY_RIGHT, KEY_SLEFT, KEY_SRIGHT, KEY_UP
from .text import clip, seglen, wrap, wrap_plain
from .theme import contrast, humidity_style, pop_style, temp_style, wind_style
from .util import num

# the sidebar's cards, in order: each rolls up into its title bar (maps_rolled)
SECTIONS = [("map", "Map"), ("area", "Area"), ("home", "At home"), ("layers", "Layers"),
            ("mouse", "Under the mouse"), ("source", "Source")]
LAYERS = [("values", "Values"), ("isotherms", "Isotherms"), ("counties", "Counties"), ("roads", "Roads"),
          ("barbs", "Wind barbs"), ("hazards", "Hazards")]
LAYER_KEYS = {"n": "values", "i": "isotherms", "o": "counties", "d": "roads", "b": "barbs", "w": "hazards"}
LAYER_KEY = {name: k for k, name in LAYER_KEYS.items()}
# the Map card's rows (ndfd.GROUPS) and the keys that step through each
GROUP_KEYS = {"T": "Temp", "P": "Precip", "S": "Sky", "W": "Wind", "H": "Moisture", "A": "Alerts"}
GROUP_KEY = {g: k for k, g in GROUP_KEYS.items()}
AREAS = ("local", "region", "all")      # Area > View, in the order a steps through them


def group_of(element):
    """The Map card's row an element is on ("Temp" …), or ""."""
    return next((g for g, keys in ndfd.GROUPS if element in keys), "")
# the At home card's title: "Highs at home"
PLURAL = {"high": "Highs", "low": "Lows", "temp": "Temperatures", "feels": "Feels like", "dewpoint": "Dew points",
          "chance": "Chances", "amount": "Amounts", "snow": "Snowfall", "ice": "Ice", "weather": "Weather",
          "clouds": "Clouds", "wind": "Wind", "gusts": "Gusts", "humidity": "Humidity", "hazards": "Hazards",
          "severe": "Severe outlook"}
# the hours a valid time closes, when the database's element list doesn't say (see period)
PERIOD_HOURS = {"pop12": 12, "qpf": 6, "snowamt": 6, "iceaccum": 6, "convoutlook": 24}
STEP_S = 1.2            # seconds each map shows while the times play
END_HOLD_S = 2.5        # and the last one, before they start over
WHEEL_GAP = 0.03        # seconds: wheel reports closer than this are one notch
PIXEL_CAP = 1600        # pictures wider than this are drawn smaller and enlarged
CAPTION = 9             # the toolbox's caption column
# map state that changes by itself (the mouse) and doesn't by itself change the screen
MAPS_VOLATILE = {"tick", "drag", "hover", "last_press", "wheel_at"}


# ----------------------------------------------------------------------------
# where, what and when
# ----------------------------------------------------------------------------

def new_state(cfg):
    st = {"element": "high", "span": MP.REGION, "lat": None, "lon": None, "vt": None, "playing": False,
          "tick": 0.0, "hover": None, "drag": None, "last_press": None, "wheel_at": None}
    from_cfg(st, cfg)
    return st


def from_cfg(st, cfg):
    """The map's element and width as Settings has them."""
    el = str(cfg.get("maps_element") or "high")
    st["element"] = el if el in ndfd.ELEMENT else "high"
    span = int(num(cfg.get("maps_span")) or MP.REGION)
    st["span"] = max(MP.SPANS[0], min(MP.SPANS[-1], span))


def rolled(cfg):
    """The sidebar's cards that are rolled up into their title bars."""
    return {x.strip().lower() for x in str(cfg.get("maps_rolled") or "").split(",") if x.strip()}


def layers_on(cfg):
    return tuple(k for k, _n in LAYERS if on(cfg, "maps_" + k))


def home_of(m):
    """(lat, lon, name) of home: the name as the map writes it (Dallas, not Dallas, TX)."""
    loc = m.get("loc") or {}
    name = str(loc.get("name") or "").split(",")[0].strip()
    return loc.get("lat"), loc.get("lon"), name or "Home"


def center_of(st, m):
    lat, lon, _n = home_of(m)
    if st.get("lat") is not None and st.get("lon") is not None:
        return st["lat"], st["lon"]
    return lat, lon


spans_for = MP.spans_for                 # the widths + and - step through on a grid


def area_name(region):
    """The Area card's third chip: the whole grid."""
    if region == "conus" or region not in ndfd.REGION:
        return "Country"
    return ndfd.REGION[region][1]


def pick_time(times, want, now=None):
    """The index of the time to show: the one nearest `want`, or (none wanted) the first that
    isn't past."""
    if not times:
        return None
    if want is None:
        now = time.time() if now is None else now
        return next((i for i, (t, _i) in enumerate(times) if t >= now - 1800), len(times) - 1)
    return min(range(len(times)), key=lambda i: (abs(times[i][0] - want), -i))


def period(element, vt, meta=None):
    """(start, end) of the hours a valid time closes, or None: the map is of that moment. A high
    is the daytime's (the 12 hours to 6 PM, Central time), a low the night's."""
    nd = ndfd.ELEMENT[element][1]
    if nd in ("maxt", "mint"):
        return vt - 12 * 3600, vt
    desc = str(((meta or {}).get(nd) or {}).get("period") or "")
    mt = re.search(r"(\d+)\s*hours?\s+ending", desc, re.I)
    hours = int(mt.group(1)) if mt else PERIOD_HOURS.get(nd)
    return (vt - hours * 3600, vt) if hours else None


def _dayname(F, d, night=False, long=False):
    if d == F.today():
        return "Tonight" if night else "Today"
    return (f"{d:%A}" if long else f"{d:%a}") + (" night" if night else "")


def when_text(F, element, vt, meta=None, style="strip"):
    """When a map is for, in words. style: title (the box on the map: 'Sunday, Dec 6 · daytime'),
    strip (the time row: 'Sun Dec 6, daytime high') or row (the At home card: 'Sun Dec 6')."""
    if vt is None:
        return ""
    nd = ndfd.ELEMENT[element][1]
    long = style == "title"
    sep = " · " if long else ", "

    def dated(d, night=False):
        name = _dayname(F, d, night, long)
        if name in ("Today", "Tonight"):
            return name
        return f"{name}, {d:%b} {d.day}" if long else f"{name} {d:%b} {d.day}"

    if nd in ("maxt", "mint"):
        night = nd == "mint"
        d = F.local(vt - 12 * 3600).date()
        if style == "row":
            return _dayname(F, d, night) if night else dated(d)
        if style == "title":
            return dated(d, night) + ("" if night else " · daytime")
        return dated(d, night) + (", overnight low" if night else ", daytime high")
    per = period(element, vt, meta)
    if per is not None:
        a, b = per
        da = F.local(a)
        hours = (b - a) / 3600.0
        if style == "row":
            if hours >= 24:
                return dated(da.date())
            if hours >= 12:
                return _dayname(F, da.date(), not 3 <= da.hour < 15)
            return f"{_dayname(F, da.date())} {F.hour_short(a)}–{F.hour_short(b)}"
        end = F.hour(b) if hours < 24 else f"{F.local(b):%a} {F.hour(b)}"
        return f"{dated(da.date())}{sep}{F.hour(a)} to {end}"
    if style == "row":
        return f"{_dayname(F, F.local(vt).date())} {F.hour(vt)}"
    return f"{dated(F.local(vt).date())}{sep}{F.hour(vt)}"


# ----------------------------------------------------------------------------
# values in words and styles
# ----------------------------------------------------------------------------

def value_words(element, value, imperial=True, clamp=0, unit=True):
    """A value as the sidebar says it: 68°, 40%, .25 in, Rain likely (-- for none)."""
    kind = MP.kind_of(element)
    if value is None:
        return "--"
    if isinstance(value, str):
        return MP.cat_name(kind, value)
    txt = MP.value_text(kind, value, imperial, clamp)
    if not unit or kind in ("temp", "pop", "sky", "rh"):
        return txt
    return f"{txt} {MP.unit_text(kind, imperial)}"


def value_style(element, value, theme=None):
    """A value's text style: the theme's own (temperatures by warmth, precipitation in the radar's
    colors, humidity along its spectrum). On a card (theme given), a color too faint for the
    card's fill gives way to the value color, so every word reads at 3.0 or better (the bar
    beside it keeps the map's color)."""
    style = _value_style(element, value)
    if theme is not None and isinstance(style, str):
        fg, bg = theme.spec(style)[:2]
        if tuple(bg) == tuple(theme.pal["bg"]) and contrast(fg, theme.pal["card_bg"]) < 3.0:
            return "value"
    return style


def _value_style(element, value):
    kind = MP.kind_of(element)
    if value is None:
        return "dim"
    if isinstance(value, str):
        n = value.lower()
        if kind == "wwa":
            return "alert" if "warning" in n else "watch" if "watch" in n else "advis"
        if kind == "cat":
            return "bad" if any(w in n for w in ("moderate", "high")) else "warn" if any(
                w in n for w in ("slight", "enhanced")) else "value"
        if "severe" in n:
            return "p_storm"
        if "rain" in n or "shower" in n or "drizzle" in n:
            return "p_rain1" if "chance" in n else "p_rain2"
        if "snow" in n:
            return "p_snow1" if "chance" in n else "p_snow3"
        if "ice" in n or "freezing" in n:
            return "p_ice"
        if "sleet" in n:
            return "p_sleet"
        if "mix" in n:
            return "p_mix"
        return "value"
    if kind == "temp":
        return temp_style((value - 32) * 5 / 9.0)
    if kind == "pop":
        return pop_style(value)
    if kind == "rh":
        return humidity_style(value)
    if kind == "wind":
        return wind_style(value * 0.514444)
    if kind == "qpf":
        return "dim" if value < 0.005 else "p_rain1" if value < 0.25 else "p_rain2" if value < 1 else "p_rain3"
    if kind == "snow":
        return "dim" if value < 0.05 else "p_snow1" if value < 2 else "p_snow2" if value < 6 else "p_snow3"
    if kind == "ice":
        return "dim" if value < 0.005 else "p_sleet" if value < 0.25 else "p_ice"
    return "value"


def value_rgb(element, value, pal, table=None):
    """A value's color on the map (None: none drawn there)."""
    kind = MP.kind_of(element)
    if value is None:
        return None
    if isinstance(value, str):
        return MP.category_color(kind, value, table or {}, pal)[0]
    st = MP.stops_for(kind, pal)
    if not st:
        return None
    rgb, alpha = MP.interp(st, value)
    return rgb if alpha else None


def nearest_place(res, lat, lon, span):
    """The named place nearest a point, if it's close (within a 40th of the map's width)."""
    if res is None or not res.places:
        return None
    k = math.cos(math.radians(lat))
    best, bd = None, max(4.0, span / 40.0) ** 2
    for name, la, lo in res.places:
        d = ((la - lat) * 69.0) ** 2 + ((lo - lon) * 69.0 * k) ** 2
        if d < bd:
            best, bd = name, d
    return best


def latlon_text(lat, lon, digits=3):
    return f"{abs(lat):.{digits}f}°{'N' if lat >= 0 else 'S'} {abs(lon):.{digits}f}°{'E' if lon >= 0 else 'W'}"


def span_text(v, span):
    if v.fmt.imp:
        return f"{span:g} mi across"
    return f"{span * 1.609344:.0f} km across"


# ----------------------------------------------------------------------------
# the map
# ----------------------------------------------------------------------------

def look_of(v, cols, rows):
    """(look, w, h, yscale, fine) of a map cols x rows cells big in this terminal: real pixels,
    sextants (2 x 3 a cell), half blocks or plain text."""
    cw, ch = v.cell if v.cell and v.cell[0] and v.cell[1] else (10, 20)
    fine = (cols * cw, rows * ch)
    if fine[0] > PIXEL_CAP:
        fine = (PIXEL_CAP, int(fine[1] * PIXEL_CAP / fine[0]))
    if v.gmode in PIXEL_MODES:
        w, h = cols * cw, rows * ch
        if w > PIXEL_CAP:
            f = PIXEL_CAP / float(w)
            w, h = int(w * f), int(h * f)
        return "pixels", w, h, (rows * ch / float(h)) / (cols * cw / float(w)), fine
    if v.gmode == "blocks" and getattr(v.images, "sextants", False):
        return "sextants", cols * 2, rows * 3, (ch / 3.0) / (cw / 2.0), fine
    if v.gmode == "blocks":
        return "halves", cols, rows * 2, (ch / 2.0) / cw, fine
    return "ascii", cols, rows, ch / float(cw), fine


def make_spec(v, m, st, cols, rows, element, region, vt, meta=None):
    """The map to draw: everything its picture depends on (maps.MapSpec)."""
    look, w, h, ys, fine = look_of(v, cols, rows)
    lat, lon = center_of(st, m)
    hlat, hlon, hname = home_of(m)
    title = (ndfd.ELEMENT[element][3], when_text(v.fmt, element, vt, meta, "title"))
    return MP.MapSpec(element, region, vt, lat, lon, st.get("span") or MP.REGION, w, h, ys, look, fine,
                      layers_on(v.cfg), v.theme, home=(hlat, hlon), home_name=hname, imperial=v.fmt.imp,
                      title=title, cols=cols, rows=rows)


def view_key(spec):
    return (round(spec.lat, 4), round(spec.lon, 4), spec.span, spec.w, spec.h, round(spec.yscale, 3), spec.look)


def picture(v, spec, res, cols, rows, slot="maps"):
    """The map's lines: res drawn for this spec, or (it's another time, element or place,
    standing in while this one is drawn) moved to where this one is."""
    same = view_key(res.spec) == view_key(spec)
    back = tuple(spec.pal.get("map_top", (7, 14, 58)))
    key = f"maps:{res.sig}:{cols}x{rows}:{spec.look}"
    if not same:
        key += ":%08x" % (hash(view_key(spec)) & 0xffffffff)

    def build(mode, w, h):
        if same:
            return res.img if mode == "pixels" else MP.text_lines(res, cols, rows)
        view = spec.view()
        img = view.turn(res.img, res.view, fill=back)
        if mode == "pixels":
            return img
        ghost = MP.MapResult(copy.copy(spec))
        ghost.spec.title = ()
        ghost.view, ghost.img = view, img
        return MP.text_lines(ghost, cols, rows)

    return v.images.block(slot, key, cols, rows, build, back=back)


def message_lines(cols, rows, text, style="dim"):
    """A few words in the middle of the map's place (a long message wrapped, line by line)."""
    out = [[(" " * cols, "text")] for _ in range(rows)]
    if rows:
        lines = wrap_plain(text, max(4, min(cols - 4, 76)))[:rows]
        top = max(0, (rows - len(lines)) // 2)
        for k, ln in enumerate(lines):
            out[top + k] = [(ln[:cols].center(cols), style)]
    return out


# ----------------------------------------------------------------------------
# under the map: the times and the key
# ----------------------------------------------------------------------------

def time_row(v, st, times, sel, element, meta, width, row, note="", note_style="dim"):
    """The play buttons, the forecast's times as a slider, when the map is for and when NWS
    issued it; on the right where the mouse is (or the map's center) and the clock. Returns
    (line, hits)."""
    F, asc = v.fmt, v.ascii
    segs, hits = [(" ", "text")], []
    x = 1

    def add(text, style, action=None):
        nonlocal x
        if action:
            hits.append((row, x, x + len(text), action))
        segs.append((text, style))
        x += len(text)

    play = st.get("playing")
    keys = (("|◀" if not asc else "|<", "act", "time:begin"), ("◀" if not asc else "<", "act", "time:back"),
            (("❚❚" if not asc else "||") if play else ("▶" if not asc else ">"), "sel" if play else "act",
             "time:play"),
            ("▶" if not asc else ">", "act", "time:next"), ("▶|" if not asc else ">|", "act", "time:end"))
    for k, (label, kind, action) in enumerate(keys):
        if k:
            add(" ", "text")
        (text, style), = ui.control(label, kind, asc)
        add(text, style, action)
    add("  ", "text")
    if times:
        n = len(times)
        sw = max(10, min(36, width // 5))
        t0, t1 = times[0][0], times[-1][0]
        span = max(1.0, t1 - t0)
        cells = {}
        for i, (t, _i) in enumerate(times):
            c = int(round((t - t0) / span * (sw - 1))) if n > 1 else sw - 1
            cells.setdefault(c, []).append(i)
        for c in range(sw):
            here = cells.get(c)
            nearest = min(range(n), key=lambda i: abs((times[i][0] - t0) / span * (sw - 1) - c))
            if here and sel in here:
                ch, sty = ("●" if not asc else "O"), "accent"
            elif here:
                ch, sty = ("•" if not asc else "+"), "dim"
            else:
                ch, sty = ("─" if not asc else "-"), "faint"
            add(ch, sty, f"t:{nearest}")
        vt, issued = times[sel]
        add("  " + when_text(F, element, vt, meta, "strip"), "value")
        issued_text = f"   NWS forecast of {F.dtime(issued)}" if issued else ""
        if issued_text and x + len(issued_text) <= width:      # whole, or not at all
            add(issued_text, "dim")
    if note:
        add(("  " if times else "") + note, note_style)
    pt = st.get("hover")
    right = []
    if pt is not None:
        right.append((latlon_text(*pt), "text"))
    elif st.get("_center") is not None:
        right.append((latlon_text(*st["_center"]), "dim"))
    right.append(("  " + F.clock(False) + " ", "label"))
    rlen = sum(len(t) for t, _s in right)
    if x + rlen + 2 <= width:
        segs.append((" " * (width - x - rlen), "text"))
        segs += right
    return clip(segs, width), [h for h in hits if h[2] <= width]


def legend_row(v, element, res, width):
    """The map's key: its colors and what they stand for (the categories on the map, for
    weather, hazards and the outlook), and the unit."""
    kind = MP.kind_of(element)
    pal = v.theme.pal
    asc, imp = v.ascii, v.fmt.imp
    field = res.field if res is not None and res.spec.element == element else None
    if kind in ndfd.CATEGORICAL:
        if field is None or not field.names:
            return [("  ", "text"), ("nothing on this map" if field is not None else "", "dim")]
        hist = field.codes.histogram(field.mask)
        names = sorted(field.names.items(), key=lambda kv: -hist[kv[0]] if kv[0] < 256 else 0)
        entries = [(MP.cat_name(kind, n), MP.category_color(kind, n, res.table, pal)[0]) for _k, n in names]
    else:
        entries = MP.legend(kind, pal, rng=field.range if field is not None else None, imperial=imp)
    segs = [("  ", "text")]
    unit = MP.unit_text(kind, imp) if kind not in ("pop", "sky", "rh") else ""
    room = width - len(unit) - 2
    for label, rgb in entries:
        piece = [("██" if not asc else "##", ("rgb", tuple(rgb), None, "")), (f" {label}", "label"), ("  ", "text")]
        if seglen(segs) + seglen(piece) - 2 > room:
            break
        segs += piece
    if unit:
        segs.append((unit, "dim"))
    return clip(segs, width)


# ----------------------------------------------------------------------------
# the sidebar
# ----------------------------------------------------------------------------

class _Cards:
    """Lines with card headings (ui.Head) and the click targets on them, as the Radar screen's
    toolbox builds them: captions in a column, each with the key that steps through its row,
    the controls after them."""

    def __init__(self, v, sw, keyw=1):
        self.v, self.sw = v, sw
        self.width = sw - 1
        self.keyw = keyw
        self.cw = CAPTION + keyw + 1 if self.width >= 40 else 0
        self.out, self.hits = [], []
        self.shut = rolled(v.cfg)

    def head(self, sid, title, note="", summary="", keys=""):
        is_rolled = sid in self.shut
        self.hits.append((len(self.out), 0, self.sw, f"fold:{sid}"))
        self.out.append(ui.section(title, self.sw, summary if is_rolled else note, roll=is_rolled, keys=keys))
        return is_rolled

    def row(self, caption, items, full=False, grid=0, pad=0, key=""):
        """Controls after a caption and the key that steps through them (key)."""
        lines, hh = self._lay(caption, items, full, grid, pad, key)
        base = len(self.out)
        self.out.extend(lines)
        self.hits.extend((base + r, x0, x1, a) for r, x0, x1, a in hh)

    def fits(self, caption, items, key=""):
        """Would this row take one line?"""
        return len(self._lay(caption, items, False, 0, 0, key)[0]) <= 1

    def _lay(self, caption, items, full, grid, pad, key):
        cw, width = self.cw, self.width
        indent = 2 if full or not cw else 2 + cw
        top = []
        if caption and not cw and grid:     # a grid's caption, its key with it, in the grid's first cell
            items = [(caption.ljust(pad), "lbl", None, key)] + list(items)
        elif caption and not cw and not pad and ui.caption_alone(caption, key, items, width, indent, self.v.ascii):
            top = [ui.caption_line(caption, key, indent)]
        elif caption and not cw:
            items = [(caption.ljust(pad), "lbl", None)] + ([(key, "key", None)] if key else []) + list(items)
        lines, hh = ui.buttons(items, width, indent=indent, ascii_only=self.v.ascii, grid=grid)
        if top:
            return top + lines, [(r + 1, x0, x1, a) for r, x0, x1, a in hh]
        lines = lines or [[(" " * indent, "text")]]
        if caption and cw and not full:
            lines[0] = [("  ", "text")] + ui.caption_cell(caption, key, cw - self.keyw - 2, self.keyw) + lines[0][1:]
        return lines, hh

    def text(self, caption, segs, action=None):
        cw = self.cw
        line = [("  ", "text"), (caption.ljust(cw) if cw else caption + " " if caption else "", "btnlbl")]
        for k, seg in enumerate(segs):
            if k and seglen(line) + len(seg[0]) > self.width:
                break
            line.append(seg)
        if action:
            self.hits.append((len(self.out), 0, self.sw, action))
        self.out.append(clip(line, self.width))

    def line(self, segs, action=None):
        if action:
            self.hits.append((len(self.out), 0, self.sw, action))
        self.out.append(clip(list(segs), self.width))


def center_row(c, at_home, key="c"):
    """Area > Center: Home, and (at home, where it fits) how to move the map."""
    home = [("Home", "sel" if at_home else "act", "center:home")]
    items = home
    for hint in ("drag the map to move it", "drag to move it"):
        if at_home and c.fits("Center", home + [(hint, "lbl", None)], key):
            items = home + [(hint, "lbl", None)]
            break
    c.row("Center", items, key=key)


def sidebar(v, m, st, ctx, side_w, height):
    """The toolbox as cards side_w wide: Map, Area, At home, Layers, Under the mouse and
    Source. Its click targets go in st["_side_hits"] as (row, x0, x1, action)."""
    asc = v.ascii
    cfg = v.cfg
    F = v.fmt
    sw = side_w - 2                       # built two cells narrower: the cards' edges take them
    c = _Cards(v, sw)
    element, region, avail = ctx["element"], ctx["region"], ctx["avail"]
    times, sel, meta = ctx["times"], ctx["sel"], ctx["meta"]
    hlat, hlon, hname = home_of(m)
    left, right = ("◀", "▶") if not asc else ("<", ">")
    label = ndfd.ELEMENT[element][2]

    # -- Map: what's mapped
    if not c.head("map", "Map", "", f"{ndfd.ELEMENT[element][3]}", keys="m M"):
        def chips(keys):
            return [(ndfd.ELEMENT[k][2], "sel" if k == element else "opt" if k in avail else "na", f"el:{k}")
                    for k in keys]
        for caption, keys in ndfd.GROUPS:
            c.row(caption, chips(keys), key=GROUP_KEY.get(caption, ""))

    # -- Area: how much of the map, and where
    span = st.get("span") or MP.REGION
    full = ndfd.REGION[region][4] if region in ndfd.REGION else MP.SPANS[-1]
    at_home = st.get("lat") is None
    if not c.head("area", "Area", "", span_text(v, span), keys="+ −" if not asc else "+ -"):
        c.row("View", [("Local", "sel" if span == MP.LOCAL and at_home else "opt", "view:local"),
                       ("Region", "sel" if span == MP.REGION and at_home else "opt", "view:region"),
                       (area_name(region), "sel" if span == full and not at_home else "opt", "view:all")], key="a")
        center_row(c, at_home)
        where = hname if at_home else latlon_text(*ctx["center"], digits=2)
        c.text("", [(span_text(v, span), "dim"), (" · ", "dim"), (where, "label")])

    # -- At home: the forecast at home through the times around the one on the map
    kind = MP.kind_of(element)
    unit = MP.unit_text(kind, F.imp) if kind not in ("temp", "pop", "sky", "rh") and \
        kind not in ndfd.CATEGORICAL else ""
    title = f"{PLURAL.get(element, label)} at home"
    if not c.head("home", title, hname + (f" · {unit}" if unit else ""), hname,
                  keys="← →" if not asc else "left/right"):
        if ndfd.region_at(hlat, hlon) != region:
            c.out.extend(wrap("Home is on another grid: c returns home.", c.width, "dim"))
        elif not times:
            c.line([("  …", "dim")])
        else:
            home_rows(v, c, st, ctx, hlat, hlon, max(4, min(10, height - 34)))

    # -- Layers
    lay = layers_on(cfg)
    if not c.head("layers", "Layers", "", f"{len(lay)} of {len(LAYERS)} on"):
        c.row("", [(name, "on" if key in lay else "off", f"layer:{key}", LAYER_KEY.get(key, "")) for key, name in LAYERS],
              full=True, grid=3)
        if "isotherms" in lay and (kind != "temp" or ctx["look"] != "pixels"):
            c.out.extend(wrap("Isotherms: temperature maps in pictures", c.width, "dim"))

    # -- Under the mouse
    if on(cfg, "maps_hover") and not c.head("mouse", "Under the mouse", "" if st.get("hover") else "point or click"):
        mouse_rows(v, c, st, ctx)

    # -- Source
    if not c.head("source", "Source", "NWS"):
        for ln in wrap("NWS National Digital Forecast Database", c.width, "text", 2):
            c.out.append(ln)
        c.line([("  digital.weather.gov", "text")])
        if times:
            vt, issued = times[sel]
            bits = []
            if issued:
                bits.append(f"Forecast of {F.dtime(issued)}")
            bits.append("to " + when_text(F, element, times[-1][0], meta, "row"))
            c.out.extend(wrap(" · ".join(bits), c.width, "dim"))
            if ndfd.region_at(hlat, hlon) == region and v.maps.grid_value(element, vt) is not None:
                c.out.extend(wrap("Home: NWS forecast, api.weather.gov", c.width, "dim"))
        err = ctx.get("error")
        if err:
            for ln in wrap(err, c.width, "warn", 2):
                c.out.append(ln)
        c.row("", [("Info…", "act", "info", "I"), ("the data and technology", "lbl", None)], full=True)
    side, where = ui.cardify(c.out, side_w, asc)
    st["_side_hits"] = [(where[r], x0, x1, a) for r, x0, x1, a in c.hits if r < len(where)]
    return side


def home_bar(v, i, frac, rgb, width):
    """Row i's bar on the At home card as a picture, where the terminal draws pictures: solid
    in the value's color and outlined in a darker shade of it, with a strip of the card
    above and below, so each bar stands apart from the bars over and under it (the row's
    spans for it). None elsewhere, for the bar in text."""
    images = getattr(v, "images", None)
    if (images is None or not getattr(images, "pixels", False) or not gfx.HAVE_PIL or getattr(v, "printing", False)
            or width < 1):
        return None
    back = tuple(v.theme.rgb("card_bg"))
    rgb = tuple(rgb)
    key = f"homebar:{round(frac, 4)}:{rgb}:{back}:{width}"

    def build(mode, w, h):
        return charts.bar_image(frac, rgb, w, h, back) if mode == "pixels" else None
    return images.block(f"mapshome{i}x{width}", key, width, 1, build, back=back)[0]


def home_rows(v, c, st, ctx, hlat, hlon, most):
    """The At home card: the forecast at home at the times around the map's (a click picks one),
    with bars, and a day much colder than the one before it marked."""
    F, asc = v.fmt, v.ascii
    element, region, times, sel, meta = ctx["element"], ctx["region"], ctx["times"], ctx["sel"], ctx["meta"]
    kind = MP.kind_of(element)
    n = len(times)
    k = min(n, most)
    start = max(0, min(sel - (k - 1) // 2, n - k))
    shown = times[start:start + k]
    got = [v.maps.point(element, region, t, hlat, hlon, home=True) for t, _i in shown]
    vals = [g[0] if g else None for g in got]
    nums = [x for x in vals if isinstance(x, (int, float))]
    labels = [when_text(F, element, t, meta, "row") for t, _i in shown]
    lw = max(len(x) for x in labels)
    cat = kind in ndfd.CATEGORICAL
    texts = [("…" if g is None else value_words(element, g[0], F.imp, g[1], unit=False)) for g in got]
    vw = max(len(t) for t in texts) if texts else 3
    daily = ndfd.ELEMENT[element][1] in ("maxt", "mint")
    flag_w = 11 if daily else 0
    bar_w = max(3, min(14, c.width - (4 + lw + 2 + vw + 2) - flag_w))
    if kind == "temp":
        lo, hi = (min(nums) - 5, max(nums)) if nums else (0, 1)
    elif kind in ("pop", "sky", "rh"):
        lo, hi = 0.0, 100.0
    elif kind == "wind":
        lo, hi = 0.0, max(nums + [20.0])
    elif kind in ndfd.AMOUNTS:
        lo, hi = 0.0, max(nums + [{"qpf": 0.25, "snow": 1.0, "ice": 0.1}[kind]])
    else:
        lo, hi = 0.0, 1.0
    pal = v.theme.pal
    table = ctx["res"].table if ctx["res"] is not None and ctx["res"].spec.element == element else {}
    for i, ((t, _i), val, lab, txt) in enumerate(zip(shown, vals, labels, texts)):
        here = start + i == sel
        line = [("  ", "text"), ((("▸ " if not asc else "> ") if here else "  "), "accent"),
                (lab.ljust(lw), "value" if here else "text"), ("  ", "text")]
        style = value_style(element, val, v.theme)
        if cat:
            line.append((txt, style if val is not None else "dim"))
        else:
            line.append((txt.rjust(vw), style if val is not None else "dim"))
            line.append(("  ", "text"))
            if isinstance(val, (int, float)):
                rgb = value_rgb(element, val, pal, table)
                frac = max(0.0, min(1.0, (val - lo) / float(hi - lo))) if hi > lo else 0.0
                pic = home_bar(v, i, frac, rgb, bar_w) if rgb is not None else None
                if pic is not None:
                    line.extend(pic)
                else:
                    # in text a bar a little short of the cell's height, so the bars of rows
                    # under each other don't run together
                    cells = 0 if rgb is None else max(1, int(round(frac * bar_w)))
                    if cells:
                        line.append((("▇" if not asc else "#") * cells, ("rgb", tuple(rgb), None, "")))
                    line.append((" " * (bar_w - cells), "text"))
                prev = vals[i - 1] if i else None
                if daily and isinstance(prev, (int, float)) and prev - val >= 10:
                    drop = prev - val if F.imp else (prev - val) * 5 / 9.0
                    room = c.width - seglen(line)
                    flag = next((f for f in (f" {drop:.0f}° colder", f" {'−' if not asc else '-'}{drop:.0f}°")
                                 if len(f) <= room), "")
                    if flag:
                        line.append((flag, "warn"))
        c.line(line, action=f"t:{start + i}")


def mouse_rows(v, c, st, ctx):
    """Under the mouse: the place, the forecast there (as the map has it), and the hazard."""
    F = v.fmt
    res, element = ctx["res"], ctx["element"]
    hover = st.get("hover")
    if hover is None:
        c.out.extend(wrap("Point at the map (or click it) to read the forecast there.", c.width, "dim"))
        return
    lat, lon = hover
    place = nearest_place(res, lat, lon, st.get("span") or MP.REGION)
    if place:
        c.text("Place", [(place, "value")])
    val, clamp = None, 0
    if res is not None and res.spec.element == element:
        val = res.value_at(lat, lon)
        clamp = res.field.clamped(val) if res.field is not None else 0
    c.text(ndfd.ELEMENT[element][2], [(value_words(element, val, F.imp, clamp), value_style(element, val, v.theme)),
                                      ("   " + latlon_text(lat, lon, 2), "dim")])
    if res is not None and res.hz is not None:
        f, fview = res.hz
        hz = f.at(*fview.to_px(lat, lon))
        if isinstance(hz, str):
            c.text("Hazard", [(hz, value_style("hazards", hz, v.theme))])


# ----------------------------------------------------------------------------
# the screen
# ----------------------------------------------------------------------------

def compact_bar(v, st, element, region, avail, width):
    """No room for the toolbox: what's mapped and the zoom, as a bar above the map."""
    asc = v.ascii
    left, right = ("◀", "▶") if not asc else ("<", ">")
    span = st.get("span") or MP.REGION
    items = [(left, "act", "el:prev"), (ndfd.ELEMENT[element][3], "val", None), (right, "act", "el:next"),
             ("−" if not asc else "-", "act", "zoom:out"), (span_text(v, span), "val", None), ("+", "act", "zoom:in"),
             ("Home", "sel" if st.get("lat") is None else "act", "center:home")]
    lines, hits = ui.buttons(items, width, indent=1, ascii_only=asc)
    return lines[:2], [h for h in hits if h[0] < 2]


def render_maps(m, v, W, H, printing=False):
    loc = m.get("loc") or {}
    if loc.get("lat") is None:
        return {"lines": [[("  Waiting for the location lookup.", "dim")]] + ui.error_lines(m, ("loc",), W)}
    mg = getattr(v, "maps", None)
    if mg is None:
        return {"lines": [[("  The forecast maps need Pillow (the installer adds it).", "warn")]]}
    st = getattr(v, "maps_state", None)
    if st is None:
        st = v.maps_state = new_state(v.cfg)
    if printing:
        return print_maps(m, v, W, st)
    cfg = v.cfg
    element = st.get("element") if st.get("element") in ndfd.ELEMENT else "high"
    lat, lon = center_of(st, m)
    region = ndfd.region_at(lat, lon)
    side_w = 0 if W < 90 else max(34, min(46, W // 4))
    map_w = W - side_w - (1 if side_w else 0)
    avail = mg.available(region) if region else []
    meta = mg.meta
    hits, top = [], []
    if not side_w:
        top, hits = compact_bar(v, st, element, region, avail, map_w)
    off = len(top)
    map_h = max(6, H - 2 - off)
    times = mg.times(element, region) if region and element in avail else None
    sel = pick_time(times, st.get("vt"))
    res, err, note, spec = None, "", "", None
    nd = ndfd.ELEMENT[element][1]
    if region is None:
        lines = message_lines(map_w, map_h, "No NWS forecast grid covers this spot: c returns home.", "warn")
    elif element not in avail:
        lines = message_lines(map_w, map_h, f"NWS doesn't forecast {ndfd.ELEMENT[element][3].lower()} for "
                                            f"{ndfd.REGION[region][1]}: m picks another map.", "warn")
    elif times is None:
        err = mg.failure(("times", (nd, region))) or ""
        lines = message_lines(map_w, map_h, f"Forecast maps: {err}" if err else "Loading the forecast's times…",
                              "warn" if err else "dim")
    elif not times:
        lines = message_lines(map_w, map_h, f"NWS has no {ndfd.ELEMENT[element][3].lower()} maps right now.", "dim")
    else:
        vt = times[sel][0]
        spec = make_spec(v, m, st, map_w, map_h, element, region, vt, meta)
        dragging = st.get("drag") is not None
        res = mg.get(spec, start=not dragging)
        err = mg.error_for(spec) or ""
        if res is None:
            lines = message_lines(map_w, map_h, f"Forecast maps: {err}" if err else "Drawing the forecast map…",
                                  "warn" if err else "dim")
        else:
            lines = picture(v, spec, res, map_w, map_h)
            if res.spec.key() != spec.key():
                note = err or "drawing…"
            elif not dragging:
                # the next time ahead of time (and the one after it while the times play)
                for k in (1, 2) if st.get("playing") else (1,):
                    nxt = (sel + k) % len(times)
                    if nxt != sel:
                        mg.prefetch(make_spec(v, m, st, map_w, map_h, element, region, times[nxt][0], meta))
    # what the keys and the clock need from this drawing
    st["_times"], st["_sel"], st["_region"], st["_avail"] = times or [], sel or 0, region, avail
    st["_mk"] = (map_w, map_h, element, region)
    st["_center"] = (lat, lon)
    st["_view"] = spec.view() if spec is not None else None
    st["_res"] = res if res is not None and spec is not None and res.spec.key() == spec.key() else None
    if err and res is not None and res.spec.key() == spec.key():
        note = ""
    tl, tl_hits = time_row(v, st, times, sel, element, meta, map_w, off + map_h,
                           note or (err if res is None and err else ""), "warn" if err else "dim")
    hits += tl_hits
    L = list(top) + list(lines)
    L.append(tl)
    L.append(legend_row(v, element, res if res is not None and res.spec.element == element else None, map_w))
    out = {"lines": L, "fixed": True, "map_rect": (0, off, map_w, map_h), "toolbar_hits": hits, "maps": res}
    if side_w:
        ctx = {"element": element, "region": region, "avail": avail, "times": times or [], "sel": sel or 0,
               "res": res, "meta": meta, "center": (lat, lon), "error": err,
               "look": spec.look if spec is not None else look_of(v, map_w, map_h)[0]}
        out["side"], out["side_w"] = sidebar(v, m, st, ctx, side_w, H), side_w
        if not on(cfg, "maps_hover"):
            st["hover"] = None
    return out


def print_maps(m, v, W, st):
    """--maps: the map as text, its key, and the forecast at home, fetched now."""
    mg, F, cfg = v.maps, v.fmt, v.cfg
    hlat, hlon, hname = home_of(m)
    region = ndfd.region_at(hlat, hlon)
    element = st.get("element") if st.get("element") in ndfd.ELEMENT else "high"
    nd = ndfd.ELEMENT[element][1]
    if region is None:
        return {"lines": [[("  NWS forecast maps cover the United States and its territories.", "warn")]]}
    try:
        mg.meta = mg.src.meta(cfg)
        times = mg._times_now(cfg, nd, region)
    except ApiError as e:
        return {"lines": [[(f"  Forecast maps: {e}", "warn")]]}
    if not times:
        return {"lines": [[(f"  NWS has no {ndfd.ELEMENT[element][3].lower()} maps right now.", "dim")]]}
    sel = pick_time(times, st.get("vt"))
    cols, rows = min(W, 100), 30
    spec = make_spec(v, m, st, cols, rows, element, region, times[sel][0], mg.meta)
    try:
        res = mg.build(spec, cfg, patient=True)
    except ApiError as e:
        return {"lines": [[(f"  Forecast maps: {e}", "warn")]]}
    st["_res"], st["_times"], st["_sel"] = res, times, sel
    out = list(MP.text_lines(res, cols, rows))
    out.append(legend_row(v, element, res, cols))
    vt, issued = times[sel]
    out.append([("  " + when_text(F, element, vt, mg.meta, "strip"), "value"),
                (f"   NWS forecast of {F.dtime(issued)}" if issued else "", "dim")])
    out.append([])
    out.append([(f"  {PLURAL.get(element, element)} at {hname}", "title")])
    for t, _i in times[sel:sel + 8]:
        try:
            val, clamp = mg.grid_value(element, t) or mg.point_now(cfg, element, region, t, hlat, hlon)
        except ApiError:
            val, clamp = None, 0
        out.append([("  " + when_text(F, element, t, mg.meta, "row").ljust(14), "text"),
                    (value_words(element, val, F.imp, clamp), value_style(element, val))])
    out.append([])
    out.append([("  NWS National Digital Forecast Database, digital.weather.gov", "dim")])
    return {"lines": out}


# ----------------------------------------------------------------------------
# keys and the mouse
# ----------------------------------------------------------------------------

class MapsScreen:
    """Mixed into App: everything the Maps screen does with keys and the mouse."""

    def maps_key(self, k):
        st = self.maps_state
        if k == KEY_ESC and st.get("playing"):
            st["playing"] = False
            return True
        if not isinstance(k, str):
            return False
        if k == "I":
            self.open_info("maps")
            return True
        action = {"m": "el:next", KEY_DOWN: "el:next", "M": "el:prev", KEY_UP: "el:prev",
                  KEY_RIGHT: "time:next", KEY_LEFT: "time:back", KEY_SRIGHT: "time:day+", KEY_SLEFT: "time:day-",
                  KEY_HOME: "time:begin", KEY_END: "time:end", " ": "time:play", "+": "zoom:in", "=": "zoom:in",
                  "-": "zoom:out", "_": "zoom:out", "c": "center:home", "a": "area:next"}.get(k)
        if action is None and k in LAYER_KEYS:
            action = "layer:" + LAYER_KEYS[k]
        if action is None and k in GROUP_KEYS:
            action = "group:" + GROUP_KEYS[k]
        if action is None:
            return False
        self.maps_action(action)
        return True

    def maps_action(self, action):
        st = self.maps_state
        kind, _s, arg = str(action).partition(":")
        if kind == "el":
            self.maps_element(arg)
        elif kind == "info":
            self.open_info("maps")
        elif kind == "group":
            self.maps_group(arg)
        elif kind == "area":
            self.maps_area_step(arg)
        elif kind == "time":
            self.maps_step(arg)
        elif kind == "t":
            times = st.get("_times") or []
            try:
                i = int(arg)
            except ValueError:
                return True
            if 0 <= i < len(times):
                st["vt"], st["playing"] = times[i][0], False
        elif kind == "zoom":
            self.maps_zoom(arg)
        elif kind == "view":
            region = st.get("_region") or "conus"
            if arg == "all":
                st["span"] = spans_for(region)[-1]
                st["lat"], st["lon"] = ndfd.REGION[region][3] if region in ndfd.REGION else (None, None)
            else:
                st["span"] = MP.LOCAL if arg == "local" else MP.REGION
                st["lat"] = st["lon"] = None
            st["hover"] = None
        elif kind == "center":
            st["lat"] = st["lon"] = None
            st["hover"] = None
        elif kind == "layer":
            key = "maps_" + arg
            if key in self.cfg:
                with self.store.cfg_lock:
                    self.cfg[key] = "off" if on(self.cfg, key) else "on"
                self.save_cfg(key)
                self.flash(f"{dict(LAYERS).get(arg, arg)} {'on' if on(self.cfg, key) else 'off'}")
        elif kind == "fold":
            shut = rolled(self.cfg)
            shut ^= {arg}
            with self.store.cfg_lock:
                self.cfg["maps_rolled"] = ",".join(sid for sid, _t in SECTIONS if sid in shut)
            self.save_cfg("maps_rolled")
        return True

    def maps_element(self, arg):
        st = self.maps_state
        avail = st.get("_avail") or [e[0] for e in ndfd.ELEMENTS]
        order = [k for k in ndfd.ORDER if k in avail] or list(ndfd.ORDER)
        cur = st.get("element")
        if arg in ("next", "prev"):
            i = order.index(cur) if cur in order else -1
            new = order[(i + (1 if arg == "next" else -1)) % len(order)]
        elif arg in ndfd.ELEMENT:
            new = arg
        else:
            return
        if new != cur:
            times, sel = st.get("_times") or [], st.get("_sel") or 0
            if st.get("vt") is not None or st.get("playing"):
                st["vt"] = times[sel][0] if times and sel < len(times) else st.get("vt")
            st["element"] = new
            group = group_of(new)
            if group:
                st.setdefault("group_last", {})[group] = new
            if new not in avail:
                self.flash(f"{ndfd.ELEMENT[new][3]} isn't forecast on this grid.")

    def maps_group(self, group):
        """T P S W H A: a row of the Map card. The first press shows the row's map shown last (or
        its first); each press after steps along the row."""
        st = self.maps_state
        keys = dict(ndfd.GROUPS).get(group)
        if not keys:
            return
        avail = st.get("_avail") or [e[0] for e in ndfd.ELEMENTS]
        have = [k for k in keys if k in avail] or list(keys)
        cur = st.get("element")
        if cur in keys:
            order = have if cur in have else list(keys)
            new = order[(order.index(cur) + 1) % len(order)]
        else:
            last = (st.get("group_last") or {}).get(group)
            new = last if last in have else have[0]
        self.maps_element(new)

    def maps_area_step(self, way):
        """a: Area > View's next choice: Local, Region, the whole grid."""
        st = self.maps_state
        region = st.get("_region") or "conus"
        full = ndfd.REGION[region][4] if region in ndfd.REGION else MP.SPANS[-1]
        at_home = st.get("lat") is None
        span = st.get("span") or MP.REGION
        cur = "local" if span == MP.LOCAL and at_home else "region" if span == MP.REGION and at_home else \
            "all" if span == full and not at_home else None
        step = -1 if way == "prev" else 1
        if cur in AREAS:
            new = AREAS[(AREAS.index(cur) + step) % len(AREAS)]
        else:
            new = AREAS[0] if step > 0 else AREAS[-1]
        self.maps_action("view:" + new)

    def maps_step(self, arg):
        st = self.maps_state
        times = st.get("_times") or []
        if arg == "play":
            st["playing"] = not st.get("playing") and len(times) > 1
            st["tick"] = time.time()
            return
        st["playing"] = False
        if not times:
            return
        n = len(times)
        sel = min(st.get("_sel") or 0, n - 1)
        if arg == "next":
            sel = min(n - 1, sel + 1)
        elif arg == "back":
            sel = max(0, sel - 1)
        elif arg == "begin":
            sel = 0
        elif arg == "end":
            sel = n - 1
        elif arg in ("day+", "day-"):
            want = times[sel][0] + (86400 if arg == "day+" else -86400)
            i = pick_time(times, want)
            sel = max(i, min(n - 1, sel + 1)) if arg == "day+" else min(i, max(0, sel - 1))
        st["vt"] = times[sel][0]
        st["_sel"] = sel

    def maps_zoom(self, way, at=None):
        """+ and - (and the wheel, about the point under the mouse: at = (view, px, py))."""
        from .radar import inv_merc, merc
        st = self.maps_state
        region = st.get("_region") or "conus"
        spans = spans_for(region)
        cur = st.get("span") or MP.REGION
        i = min(range(len(spans)), key=lambda k: abs(spans[k] - cur))
        if way == "in" and spans[i] >= cur:
            i -= 1
        elif way == "out" and spans[i] <= cur:
            i += 1
        if not 0 <= i < len(spans) or spans[i] == cur:
            return
        new = spans[i]
        if at is not None:
            view, px, py = at
            mx, my = merc(*view.from_px(px, py))
            f = new / float(cur)
            st["lat"], st["lon"] = inv_merc(mx + (view.cx - mx) * f, my + (view.cy - my) * f)
        st["span"] = new
        st["hover"] = None

    # -- the clock --------------------------------------------------------------------------
    def maps_next_at(self):
        """When the next map is due while the times play (None: they aren't playing)."""
        st = self.maps_state
        if self.screen_name() != "maps" or not st.get("playing") or self.local8s is not None:
            return None
        times = st.get("_times") or []
        if len(times) < 2:
            return None
        last = (st.get("_sel") or 0) >= len(times) - 1
        return (st.get("tick") or 0.0) + (END_HOLD_S if last else STEP_S)

    def maps_animate(self, now):
        """The times playing: the next map once it's drawn (a slow download holds the loop back;
        it never skips a time)."""
        due = self.maps_next_at()
        if due is None or now < due:
            return False
        st = self.maps_state
        times = st.get("_times") or []
        sel = st.get("_sel") or 0
        nxt = 0 if sel >= len(times) - 1 else sel + 1
        mk = st.get("_mk")
        if mk is not None and self.maps is not None and self.model is not None:
            cols, rows, element, region = mk
            spec = make_spec(self, self.model, st, cols, rows, element, region, times[nxt][0], self.maps.meta)
            if not self.maps.ready(spec):
                self.maps.prefetch(spec)
                st["tick"] = now - (END_HOLD_S if sel >= len(times) - 1 else STEP_S) + 0.25
                return False
        st["vt"], st["_sel"], st["tick"] = times[nxt][0], nxt, now
        return True

    # -- saving ---------------------------------------------------------------------------
    def persist_maps(self):
        """Save what's mapped and how wide, when they changed."""
        st = self.maps_state
        vals = {"maps_element": st.get("element"), "maps_span": st.get("span")}
        changed = [k for k, val in vals.items() if val is not None and self.cfg.get(k) != val]
        if not changed:
            return
        with self.store.cfg_lock:
            for k in changed:
                self.cfg[k] = vals[k]
        self.store.persist()
        self.settings.adopt(*changed)

    # -- the mouse ----------------------------------------------------------------------------
    def maps_hit(self, ev):
        """((lat, lon), (view, px, py)) of the map under the mouse, or None."""
        lay = self.layout
        top, rect, view = lay.get("body_top"), lay.get("map_rect"), self.maps_state.get("_view")
        if top is None or rect is None or view is None:
            return None
        mx, my, mw, mh = rect
        cx, cy = ev.x - mx, ev.y - top - my
        if not (0 <= cx < mw and 0 <= cy < mh):
            return None
        px, py = (cx + 0.5) / mw * view.w, (cy + 0.5) / mh * view.h
        return view.from_px(px, py), (view, px, py)

    def maps_mouse(self, ev):
        """The mouse over the map (the sidebar is maps_side_click's)."""
        st = self.maps_state
        if ev.kind == "move":
            if st.get("drag"):
                return True
            hit = self.maps_hit(ev)
            new = (round(hit[0][0], 4), round(hit[0][1], 4)) if hit and on(self.cfg, "maps_hover") else None
            if new != st.get("hover"):
                st["hover"] = new
                return True
            return None
        if ev.kind in ("wheel_up", "wheel_down"):
            now = time.time()
            last = st.get("wheel_at")
            if last is not None and last[1] == ev.kind and 0 <= now - last[0] < WHEEL_GAP:
                return None             # the same notch: Ghostty reports each one three times
            st["wheel_at"] = (now, ev.kind)
            hit = self.maps_hit(ev)
            self.maps_zoom("in" if ev.kind == "wheel_up" else "out", hit[1] if hit else None)
            return True
        if st.get("drag") and ev.kind in ("drag", "release"):
            return self.maps_drag(ev)
        if ev.kind != "press":
            return True
        lay = self.layout
        top = lay.get("body_top") or 0
        for row, x0, x1, action in lay.get("toolbar_hits") or []:
            if ev.y - top == row and x0 <= ev.x < x1:
                self.click_blink(ev.y, x0, x1)
                self.maps_action(action)
                return True
        hit = self.maps_hit(ev)
        if hit is None:
            return True
        (lat, lon), at = hit
        now = time.time()
        last = st.get("last_press")
        double = last is not None and now - last[0] < 0.4 and last[1] == ev.button and \
            abs(last[2] - ev.x) <= 1 and abs(last[3] - ev.y) <= 1
        st["last_press"] = None if double else (now, ev.button, ev.x, ev.y)
        if double and ev.button in (0, 2):
            st["drag"] = None
            self.maps_zoom("in" if ev.button == 0 else "out", at)
            return True
        if ev.button == 0:
            view = at[0]
            st["drag"] = (ev.x, ev.y, view, view.cx, view.cy, False, lat, lon)
        elif ev.button == 2:
            st["lat"], st["lon"] = lat, lon
            st["hover"] = None
            self.flash("Map centered there (c returns home)")
        return True

    def maps_drag(self, ev):
        from .radar import inv_merc
        st = self.maps_state
        x0, y0, view, cx, cy, moved, plat, plon = st["drag"]
        if ev.kind == "release":
            st["drag"] = None
            if not moved:
                st["hover"] = (round(plat, 4), round(plon, 4))     # a click reads the forecast there
            return True
        if abs(ev.x - x0) + abs(ev.y - y0) < 1:
            return True
        lay = self.layout
        mx, my, mw, mh = lay.get("map_rect") or (0, 0, 1, 1)
        top = lay.get("body_top") or 0

        def px(x, y):
            return (x - mx + 0.5) / mw * view.w, (y - top - my + 0.5) / mh * view.h

        ax, ay = view.px_to_merc(*px(x0, y0))
        bx, by = view.px_to_merc(*px(ev.x, ev.y))
        st["lat"], st["lon"] = inv_merc(cx - (bx - ax), cy - (by - ay))
        st["drag"] = (x0, y0, view, cx, cy, True, plat, plon)
        st["hover"] = None
        return True

    def maps_side_click(self, ev):
        lay = self.layout
        line = ev.y - lay["body_top"] + self.fscroll[self.idx]
        rel = ev.x - lay["side_x"]
        for row, x0, x1, action in self.maps_state.get("_side_hits") or []:
            if row == line and x0 <= rel < x1:
                self.click_blink(ev.y, lay["side_x"] + x0, lay["side_x"] + x1)
                self.maps_action(action)
                return True
        return True
