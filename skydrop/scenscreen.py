"""The Scenarios screen (F): future radar from NOAA's HRRR model, centered on home.

One big map of the model's simulated radar at any hour of the next day or two (scenarios.py
draws it, hrrr.py fetches it), the hours under it with the chance of rain at home in each,
the map's key, and a toolbox beside it: the outlook for home (what the runs bring, and when),
which scenario to show (the latest run, the chance of rain or storms, the best and the worst
case, or any run on its own), home's hours, the area, the layers, what's under the mouse and
where it all comes from. ScenariosScreen, mixed into App, has the screen's keys and the mouse.

Everything on it is a model's forecast, not a radar's observation, and says so."""

import copy
import math
import re
import time

from . import hrrr, ui
from . import mapscreen as MS
from . import maps as MP
from . import scenarios as SC
from .config import on
from .net import ApiError
from .term import KEY_DOWN, KEY_END, KEY_ESC, KEY_HOME, KEY_LEFT, KEY_RIGHT, KEY_SLEFT, KEY_SRIGHT, KEY_UP
from .text import clip, seglen, wrap
from .util import num

# the sidebar's cards, in order: each rolls up into its title bar (scen_rolled)
SECTIONS = [("outlook", "Outlook"), ("scenario", "Scenario"), ("home", "At home"), ("area", "Area"),
            ("layers", "Layers"), ("mouse", "Under the mouse"), ("source", "Source")]
LAYER_NAMES = [("counties", "Counties"), ("roads", "Roads"), ("towns", "Towns"), ("ring", "Home ring")]
LAYER_KEYS = {"o": "counties", "i": "roads", "n": "towns", "d": "ring"}
LAYER_KEY = {name: k for k, name in LAYER_KEYS.items()}
# the toolbox's rows and the keys that step through them (Shift steps back)
ROW_KEYS = {"g": "outlook:next", "G": "outlook:prev", "w": "show:next", "W": "show:prev", "e": "runs:next",
            "E": "runs:prev", "a": "area:next"}
AREAS = ("local", "region", "all")      # Area > View, in the order a steps through them
STEP_S = 0.8            # seconds each hour shows while the hours play
END_HOLD_S = 2.0        # and the last one, before they start over
WHEEL_GAP = MS.WHEEL_GAP
SHIFT_HOURS = 6         # Shift-arrows step this many hours
# state that changes by itself (the mouse) and doesn't by itself change the screen
SCEN_VOLATILE = {"tick", "drag", "hover", "last_press", "wheel_at"}
SPARK = "▁▂▃▄▅▆▇█"
SPARK_ASCII = ".:-=+*#@"


# ----------------------------------------------------------------------------
# state
# ----------------------------------------------------------------------------

def new_state(cfg):
    st = {"what": "latest", "run": None, "span": SC.REGION, "lat": None, "lon": None, "vt": None,
          "playing": False, "tick": 0.0, "hover": None, "drag": None, "last_press": None, "wheel_at": None}
    from_cfg(st, cfg)
    return st


def from_cfg(st, cfg):
    """The scenario and the map's width as Settings has them."""
    what = str(cfg.get("scen_view") or "latest")
    st["what"] = what if what in dict(SC.VIEWS) else "latest"
    st["run"] = None
    span = int(num(cfg.get("scen_span")) or SC.REGION)
    st["span"] = max(SC.SPANS[0], min(SC.SPANS[-1], span))


def rolled(cfg):
    return {x.strip().lower() for x in str(cfg.get("scen_rolled") or "").split(",") if x.strip()}


def colors_of(cfg):
    return "radar" if str(cfg.get("scen_colors") or "type") == "radar" else "type"


def min_dbz_of(cfg):
    try:
        return float(cfg.get("radar_min_dbz", 5))
    except (TypeError, ValueError):
        return 5.0


# ----------------------------------------------------------------------------
# words
# ----------------------------------------------------------------------------

def ahead_text(vt, now=None):
    now = time.time() if now is None else now
    h = int(round((vt - now) / 3600.0))
    if h <= 0:
        return "now"
    return "in 1 hour" if h == 1 else f"in {h} hours"


def day_hour(F, t, long=False):
    """'7 PM' today, else 'Sun 7 AM' (long: 'Sunday 7 AM')."""
    d = F.local(t)
    if d.date() == F.today():
        return F.hour(t)
    return f"{d:%A} {F.hour(t)}" if long else f"{d:%a} {F.hour(t)}"


def run_text(F, cycle):
    """A run, by the time it started (local): 'run of 6 PM', 'run of Fri 6 PM'."""
    return f"run of {day_hour(F, cycle)}"


def run_chip(F, cycle):
    d = F.local(cycle)
    short = F.hour_short(cycle)
    return short if d.date() == F.today() else f"{d:%a} {short}"


def when_title(F, vt, now=None):
    return f"{day_hour(F, vt, long=True)} · {ahead_text(vt, now)}"


def day_word(F, t):
    """'' today, else the day's name ('Saturday')."""
    d = F.local(t)
    return "" if d.date() == F.today() else f"{d:%A}"


def span_words(F, a, b):
    """When something starts, over a range of hours: 'around 4 PM', 'between 4 and 7 PM',
    'Saturday between 4 and 6 AM', 'between 11 PM and 2 AM Saturday'."""
    if a is None:
        return ""
    day = day_word(F, a)
    if b is None or b == a:
        return f"{day} around {F.hour(a)}".strip()
    da, db = F.local(a), F.local(b)
    if da.date() == db.date():
        if (da.hour < 12) == (db.hour < 12):
            return f"{day} between {da.hour % 12 or 12} and {F.hour(b)}".strip()
        return f"{day} between {F.hour(a)} and {F.hour(b)}".strip()
    return f"between {F.hour(a)} {day} and {F.hour(b)} {day_word(F, b)}".replace("  ", " ").strip()


def span_short(F, a, b):
    """The same, short, for a card: '4-6 AM', 'Sat 4-6 AM', '~3 AM', '11 PM-Sat 2 AM'."""
    if a is None:
        return ""
    da = F.local(a)
    day = "" if da.date() == F.today() else f"{da:%a} "
    if b is None or b == a:
        return f"~{day}{F.hour(a)}"
    db = F.local(b)
    if da.date() == db.date():
        if (da.hour < 12) == (db.hour < 12):
            return f"{day}{da.hour % 12 or 12}-{F.hour(b)}"
        return f"{day}{F.hour(a)}-{F.hour(b)}"
    return f"{day}{F.hour(a)}-{day_hour(F, b)}"


def likely_word(share):
    return "likely" if share >= 0.66 else "possible" if share >= 0.34 else "unlikely"


def day_part(F, t):
    d = F.local(t)
    part = "overnight" if d.hour < 6 else "morning" if d.hour < 12 else "afternoon" if d.hour < 18 else "evening"
    if d.date() == F.today():
        return {"overnight": "early today", "morning": "this morning", "afternoon": "this afternoon",
                "evening": "this evening"}[part]
    return f"{d:%A} {part}"


def headline(o, F, home, hours=SC.WINDOW_H):
    """(title, its style, a sentence) for the outlook's top: what most runs bring home."""
    n = o.get("n") or 0
    if not n:
        return "Reading the runs…", "dim", ""
    wet = [g for g in o["groups"] if g["kind"] != "dry"]
    wet_runs = sum(len(g["runs"]) for g in wet)
    if not wet_runs:
        return "Dry", "good", f"None of the {n} runs bring rain to {home} in the next {hours} hours."
    wet = sorted(wet, key=lambda g: (-len(g["runs"]), -SC.kind_rank(g["kind"])))
    top = wet[0]
    k = len(top["runs"])
    kind = top["kind"]
    title = f"{SC.KIND_TITLES[kind]} {likely_word(k / float(n))}"
    text = f"{k} of {n} runs bring{'s' if k == 1 else ''} {SC.KIND_WORDS[kind]} to {home}" + \
        _starting(o, F, top, ", starting ") + "."
    if len(wet) > 1:
        g = wet[1]
        k2 = len(g["runs"])
        text += f" {k2} bring{'s' if k2 == 1 else ''} {SC.KIND_WORDS[g['kind']]}" + _starting(o, F, g, ", starting ") + "."
        rest = wet_runs - k - k2
        if rest:
            text += f" {rest} more bring{'s' if rest == 1 else ''} rain or worse at other times."
    dry = n - wet_runs
    if dry:
        text += f" {dry} stay{'s' if dry == 1 else ''} dry."
    return title, SC.KIND_STYLES.get(kind, "value"), text


def _starting(o, F, g, lead):
    when = group_when(o, F, g)
    return lead + when if when else ""


def _from_now(o, g):
    """For a group whose first run is wet in the outlook's first hour: True when they all are
    (it starts now), False when the others start later; None when the first starts later."""
    w0 = (o.get("window") or (None,))[0]
    if w0 is None or g.get("first") is None or g["first"] > w0:
        return None
    return g.get("last") is None or g["last"] <= w0


def group_when(o, F, g):
    """When an outlook line's rain starts: 'now', 'between now and 5 PM', 'around 4 PM', 'between
    4 and 7 PM' ('' for a dry line). Its runs can start at different hours: the first and last."""
    if g.get("kind") == "dry" or g.get("first") is None:
        return ""
    now = _from_now(o, g)
    if now is None:
        return span_words(F, g["first"], g["last"])
    if now:
        return "now"
    day = day_word(F, g["last"])
    return f"between now and {F.hour(g['last'])}" + (f" {day}" if day else "")


def group_when_short(o, F, g):
    """The same, short, for a card or a message: 'now', 'now-5 PM', '4-7 PM', '~3 AM'."""
    if g.get("kind") == "dry" or g.get("first") is None:
        return ""
    now = _from_now(o, g)
    if now is None:
        return span_short(F, g["first"], g["last"])
    return "now" if now else "now-" + day_hour(F, g["last"])


def later_text(o, F):
    lt = o.get("later")
    if not lt:
        return ""
    vt, wet, storms, known = lt
    if not wet:
        return "Later: dry in every run that reaches it."
    what = "storms" if storms * 2 >= wet else "rain"
    return f"Later: {what} in {wet} of {known} runs {day_part(F, vt)}."


def hour_words(row):
    """(text, style) for an hour at home: '4/6 storms'."""
    _vt, mem, known, wet, storm, kinds = row
    if not known:
        return "…", "dim"
    if not wet:
        return f"0/{known} dry", "dim"
    kind = max((k for k in kinds if k != "dry"), key=lambda k: (kinds[k], SC.kind_rank(k)))
    if storm and SC.kind_rank("storms") >= SC.kind_rank(kind):
        kind = "storms" if storm * 2 >= wet else kind
    return f"{wet}/{known} {SC.KIND_TITLES[kind].lower()}", SC.KIND_STYLES.get(kind, "value")


def kind_rgb(kind, pal):
    st = SC.type_stops(pal)
    return {"rain": MP.interp(st["rain"], 30)[0], "storms": MP.interp(st["rain"], 45)[0],
            "snow": MP.interp(st["snow"], 25)[0], "sleet": MP.interp(st["sleet"], 25)[0],
            "ice": MP.interp(st["ice"], 25)[0], "mix": MP.interp(st["mix"], 25)[0]}.get(kind)


def row_kind(row):
    _vt, _mem, known, wet, storm, kinds = row
    if not known or not wet:
        return "dry"
    if storm * 2 >= wet:
        return "storms"
    return max((k for k in kinds if k != "dry"), key=lambda k: (kinds[k], SC.kind_rank(k)))


# ----------------------------------------------------------------------------
# what's shown
# ----------------------------------------------------------------------------

def shown_keys(mg, plan, stats, what, run, vt):
    """The (cycle, f) hours the map draws: one, or every scenario's for a chance; [] when the
    run picked doesn't reach this hour."""
    if what == "run" and run is not None:
        r = mg.runs.get(run)
        f = r.hour_of(vt) if r is not None else None
        return [(run, f)] if f is not None and f in r.ready else []
    if what in SC.CHANCE_DBZ:
        return list(plan.members.get(vt) or [])
    k = SC.pick(plan, stats, what, vt)
    return [k] if k is not None else []


def titles(F, what, run, keys, vt, now=None):
    """The map's title box: when, which scenario (and its run), and that it's simulated."""
    when = when_title(F, vt, now)
    if what in SC.CHANCE_DBZ:
        second = f"{SC.VIEW_NAMES[what]} · {len(keys)} run{'s' if len(keys) != 1 else ''}"
    elif what == "run":
        second = "Run of " + day_hour(F, run) if run is not None else "Run"
    elif what == "latest" and keys:
        second = f"Latest run · {day_hour(F, keys[0][0])}"
    elif keys:
        second = f"{SC.VIEW_NAMES[what]} · {run_text(F, keys[0][0])}"
    else:
        second = SC.VIEW_NAMES.get(what, "")
    return (when, second, "Simulated radar · HRRR model")


def make_spec(v, m, st, cols, rows, what, run, vt, keys):
    look, w, h, ys, fine = MS.look_of(v, cols, rows)
    lat, lon = MS.center_of(st, m)
    hlat, hlon, hname = MS.home_of(m)
    cfg = v.cfg
    return SC.ScenSpec(what if what != "run" else "run", vt, keys, lat, lon, st.get("span") or SC.REGION, w, h, ys,
                       look, fine, SC.layers_on(cfg), v.theme, home=(hlat, hlon), home_name=hname,
                       radius=SC.radius_of(cfg), colors=colors_of(cfg), min_dbz=min_dbz_of(cfg),
                       imperial=v.fmt.imp, title=titles(v.fmt, what, run, keys, vt), cols=cols, rows=rows)


def picture(v, spec, res, cols, rows, slot="scen"):
    """The map's lines: res drawn for this spec, or (another hour, scenario or place, standing in
    while this one is drawn) moved to where this one is (as the Maps screen's)."""
    same = MS.view_key(res.spec) == MS.view_key(spec)
    back = tuple(spec.pal.get("map_top", (7, 14, 58)))
    key = f"scen:{res.sig}:{cols}x{rows}:{spec.look}"
    if not same:
        key += ":%08x" % (hash(MS.view_key(spec)) & 0xffffffff)

    def build(mode, w, h):
        if same:
            return res.img if mode == "pixels" else SC.text_lines(res, cols, rows)
        view = spec.view()
        img = view.turn(res.img, res.view, fill=back)
        if mode == "pixels":
            return img
        ghost = SC.ScenResult(copy.copy(spec))
        ghost.spec.title = ()
        ghost.view, ghost.img = view, img
        return SC.text_lines(ghost, cols, rows)

    return v.images.block(slot, key, cols, rows, build, back=back)


# ----------------------------------------------------------------------------
# under the map: the hours and the key
# ----------------------------------------------------------------------------

def time_row(v, st, plan, sel, rows, width, row, note="", note_style="dim"):
    """The play buttons, the hours as a strip (each hour's chance of rain at home, its height
    and color), when the map is for and what the runs bring home then; on the right where the
    mouse is and the clock. Returns (line, hits)."""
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
    keys = (("|◀" if not asc else "|<", "time:begin"), ("◀" if not asc else "<", "time:back"),
            (("❚❚" if not asc else "||") if play else ("▶" if not asc else ">"), "time:play"),
            ("▶" if not asc else ">", "time:next"), ("▶|" if not asc else ">|", "time:end"))
    for k, (label, action) in enumerate(keys):
        if k:
            add(" ", "text")
        (text, style), = ui.control(label, "sel" if action == "time:play" and play else "act", asc)
        add(text, style, action)
    add("  ", "text")
    hours = plan.hours if plan is not None else []
    if hours:
        n = len(hours)
        sw = max(8, min(n, width // 3))
        pal = v.theme.pal
        bars = SPARK_ASCII if asc else SPARK
        for c in range(sw):
            a, b = c * n // sw, max(c * n // sw + 1, (c + 1) * n // sw)
            if a <= sel < b:
                add("●" if not asc else "O", "accent", f"t:{sel}")
                continue
            part = [r for r in rows[a:b] if r[2]] if rows else []
            if not part:
                add("·" if not asc else ".", "faint", f"t:{a}")
                continue
            share = max(r[3] / float(r[2]) for r in part)
            if share <= 0:
                add("─" if not asc else "-", "faint", f"t:{a}")
                continue
            kind = row_kind(max(part, key=lambda r: r[3] / float(r[2])))
            rgb = kind_rgb(kind, pal) or pal.get("p_rain2", (64, 206, 92))
            ch = bars[max(0, min(len(bars) - 1, int(math.ceil(share * len(bars))) - 1))]
            add(ch, ("rgb", tuple(rgb), None, ""), f"t:{a}")
        vt = hours[sel]
        need = 2 + len(note) if note else 0          # the note's room comes first, then what the runs bring
        words, style = hour_words(rows[sel]) if rows and sel < len(rows) else ("", "")
        forms = ("  " + when_title(F, vt), f"  {day_hour(F, vt)} · {ahead_text(vt)}", "  " + day_hour(F, vt))
        when = next((w for w in forms if words and x + len(w) + len(words) + 4 + need <= width), None)
        if when is None:                             # the hour alone, as long as it fits
            words = ""
            when = next((w for w in forms if x + len(w) + need <= width), forms[-1])
        add(when, "value")
        if words:
            add("  ", "text")
            add(words, style if style != "dim" else "label")
    if note:
        room = width - x - 2
        if room >= 6:
            add("  " + (note if len(note) <= room else note[:room - 1] + ("…" if not asc else ".")), note_style)
    pt = st.get("hover")
    right = []
    if pt is not None:
        right.append((MS.latlon_text(*pt), "text"))
    elif st.get("_center") is not None:
        right.append((MS.latlon_text(*st["_center"]), "dim"))
    right.append(("  " + F.clock(False) + " ", "label"))
    rlen = sum(len(t) for t, _s in right)
    if x + rlen + 2 <= width:
        segs.append((" " * (width - x - rlen), "text"))
        segs += right
    return clip(segs, width), [h for h in hits if h[2] <= width]


def legend_row(v, what, width, radius):
    """The map's key: its colors and what they stand for, and that it's simulated."""
    pal = v.theme.pal
    asc = v.ascii
    colors = colors_of(v.cfg)
    table = None
    if colors == "radar" and what not in SC.CHANCE_DBZ:
        from . import palettes
        try:
            table = palettes.load("ref")
        except Exception:  # the key is a nicety
            table = None
    entries = SC.legend(colors, what, pal, table)
    chars = SC.legend_chars(what) if asc and colors != "radar" else []
    segs = [("  ", "text")]
    if what in SC.CHANCE_DBZ:
        tail = f"of {'rain' if what == 'chance' else 'storms'} within {v.fmt.dist(radius)}  · simulated"
        if asc:
            tail = "(tens of %) " + tail
    elif colors == "radar":
        tail = "dBZ · simulated"
    else:
        tail = "simulated"
    if asc:
        tail = tail.replace("·", ".")
    room = width - len(tail) - 2
    for i, (label, rgb) in enumerate(entries):
        mark = ("██" if not asc else (chars[i] if i < len(chars) else "##"))
        piece = [(mark, ("rgb", tuple(rgb), None, "")), (f" {label}", "label"), ("  ", "text")]
        if seglen(segs) + seglen(piece) - 2 > room:
            break
        segs += piece
    segs.append((tail, "dim"))
    return clip(segs, width)


# ----------------------------------------------------------------------------
# the sidebar
# ----------------------------------------------------------------------------

def sidebar(v, m, st, ctx, side_w, height):
    """The toolbox as cards: Outlook, Scenario, At home, Area, Layers, Under the mouse and
    Source. Its click targets go in st["_side_hits"]."""
    cfg = v.cfg
    F = v.fmt
    sw = side_w - 2
    c = MS._Cards(v, sw, keyw=3)
    c.shut = rolled(cfg)
    plan, o, rows = ctx["plan"], ctx["outlook"], ctx["rows"]
    hlat, hlon, hname = MS.home_of(m)
    what, run, sel = ctx["what"], ctx["run"], ctx["sel"]
    radius = SC.radius_of(cfg)

    # -- Outlook: what the runs bring home in the next hours
    title, tstyle, text = headline(o, F, hname)
    if not c.head("outlook", "Outlook", f"next {SC.WINDOW_H} hours" if c.cw else f"{SC.WINDOW_H} hours", title,
                  keys="g G"):
        c.line([("  " + title, tstyle if tstyle != "dim" else "label")])
        if text:
            c.out.extend(wrap(text, c.width, "text", 2))
        for i, g in enumerate(o.get("groups") or []):
            when = group_when_short(o, F, g)
            count = f"{len(g['runs'])} run{'s' if len(g['runs']) != 1 else ''}"
            name = SC.KIND_TITLES[g["kind"]]
            shown = what == "run" and run == g["rep"]
            room = max(4, c.width - 4 - 10 - len(count) - 1)
            if len(when) > room:       # a narrow toolbox: 10a-12p, not 10 AM-12 P
                when = re.sub(r" ?([AP])M\b", lambda mm: mm.group(1).lower(), when)
            line = [("  ", "text"), (("▸ " if not v.ascii else "> ") if shown else "  ", "accent"),
                    (name[:9].ljust(10), SC.KIND_STYLES.get(g["kind"], "value")),
                    (clip([(when, "text")], room)[0][0].ljust(room) if when else " " * room, "text"), (" ", "text"),
                    (count, "dim")]
            c.line(line, action=f"group:{i}")
        lt = later_text(o, F)
        if lt:
            c.out.extend(wrap(lt, c.width, "dim", 2))
        if o.get("need") and o.get("known", 0) < o["need"]:
            c.line([(f"  reading {o['known']} of {o['need']} hours…", "dim")])

    # -- Scenario: what the map shows
    view_name = SC.VIEW_NAMES.get(what, "") if what != "run" else run_text(F, run)
    if not c.head("scenario", "Scenario", "", view_name, keys="↑ ↓" if not v.ascii else "up/down"):
        c.row("Show", [(name, "sel" if what == key else "opt", f"view:{key}") for key, name in SC.VIEWS], grid=3,
              key="w W")
        vt = plan.hours[sel] if plan.hours else None
        reach = {k[0] for k in plan.members.get(vt, ())} if vt is not None else set()
        chips = []
        for cyc in plan.runs:
            r = ctx["mg"].runs.get(cyc)
            style = "sel" if what == "run" and run == cyc else "opt" if (r is not None and vt is not None and r.has(vt)) \
                or cyc in reach else "na"
            chips.append((run_chip(F, cyc), style, f"run:{cyc}"))
        if chips:
            c.row("Runs", chips, key="e E")
        colors = colors_of(cfg)
        c.row("Colors", [("Type", "sel" if colors == "type" else "opt", "colors:type"),
                         ("Radar", "sel" if colors == "radar" else "opt", "colors:radar")], key="t")

    # -- At home: each hour, how many runs bring rain within the ring
    if not c.head("home", "At home", f"{hname} · {F.dist(radius)}" if c.cw else F.dist(radius), hname,
                  keys="← →" if not v.ascii else "left/right"):
        if not ctx["home_ok"]:
            c.out.extend(wrap("Home is off the model's grid (it covers the lower 48).", c.width, "dim"))
        elif not rows:
            c.line([("  …", "dim")])
        else:
            home_rows(v, c, ctx, max(4, min(12, height - 40)))

    # -- Area
    span = st.get("span") or SC.REGION
    at_home = st.get("lat") is None
    if not c.head("area", "Area", "", MS.span_text(v, span), keys="+ −" if not v.ascii else "+ -"):
        c.row("View", [("Local", "sel" if span == SC.LOCAL and at_home else "opt", "view_area:local"),
                       ("Region", "sel" if span == SC.REGION and at_home else "opt", "view_area:region"),
                       ("Country", "sel" if span == SC.COUNTRY and not at_home else "opt", "view_area:all")],
              key="a")
        MS.center_row(c, at_home)
        where = hname if at_home else MS.latlon_text(*ctx["center"], digits=2)
        c.text("", [(MS.span_text(v, span), "dim"), (" · ", "dim"), (where, "label")])

    # -- Layers
    lay = SC.layers_on(cfg)
    if not c.head("layers", "Layers", "", f"{len(lay)} of {len(LAYER_NAMES)} on"):
        c.row("", [(name, "on" if key in lay else "off", f"layer:{key}", LAYER_KEY[key]) for key, name in LAYER_NAMES],
              full=True, grid=2)

    # -- Under the mouse
    if on(cfg, "scen_hover") and not c.head("mouse", "Under the mouse", "" if st.get("hover") else "point or click"):
        mouse_rows(v, c, st, ctx)

    # -- Source
    if not c.head("source", "Source", "NOAA"):
        c.out.extend(wrap("NOAA High-Resolution Rapid Refresh (HRRR), 3 km", c.width, "text", 2))
        c.line([("  NOAA Open Data on AWS", "text")])
        if plan.latest is not None:
            c.out.extend(wrap(f"Newest run: {run_text(F, plan.latest)[7:]} · {len(plan.runs)} runs in use",
                              c.width, "dim"))
        c.out.extend(wrap("A model's forecast of what radar would show: simulated, not observed.", c.width, "dim"))
        from . import grib2
        if not grib2.numpy_in_use():
            c.out.extend(wrap("Decoding in plain Python (installing numpy makes it faster).", c.width, "dim"))
        err = ctx.get("error")
        if err:
            c.out.extend(wrap(err, c.width, "warn", 2))
        c.row("", [("Info…", "act", "info", "I"), ("the data and technology", "lbl", None)], full=True)
    side, where = ui.cardify(c.out, side_w, v.ascii)
    st["_side_hits"] = [(where[r], x0, x1, a) for r, x0, x1, a in c.hits if r < len(where)]
    return side


def home_rows(v, c, ctx, most):
    """At home: the hours around the map's (a click picks one), each with a bar as long as the
    share of runs that bring rain within the ring, in the color of what they bring."""
    F, asc = v.fmt, v.ascii
    rows, sel = ctx["rows"], ctx["sel"]
    n = len(rows)
    k = min(n, most)
    start = max(0, min(sel - (k - 1) // 3, n - k))
    pal = v.theme.pal
    labels = [day_hour(F, r[0]) for r in rows[start:start + k]]
    lw = max(len(x) for x in labels) if labels else 5
    words = [hour_words(r) for r in rows[start:start + k]]
    ww = max(len(w[0]) for w in words) if words else 6
    bar_w = max(3, min(12, c.width - (4 + lw + 2 + ww + 2)))
    for i, (r, lab, (txt, style)) in enumerate(zip(rows[start:start + k], labels, words)):
        here = start + i == sel
        line = [("  ", "text"), ((("▸ " if not asc else "> ") if here else "  "), "accent"),
                (lab.ljust(lw), "value" if here else "text"), ("  ", "text")]
        known, wet = r[2], r[3]
        frac = wet / float(known) if known else 0.0
        kind = row_kind(r)
        rgb = kind_rgb(kind, pal)
        pic = MS.home_bar(v, i, frac, rgb, bar_w) if rgb is not None and frac > 0 else None
        if pic is not None:
            line.extend(pic)
        else:
            cells = max(1, int(round(frac * bar_w))) if frac > 0 and rgb is not None else 0
            if cells:
                line.append((("▇" if not asc else "#") * cells, ("rgb", tuple(rgb), None, "")))
            line.append((" " * (bar_w - cells), "text"))
        line += [("  ", "text"), (txt, style)]
        c.line(line, action=f"t:{start + i}")


def mouse_rows(v, c, st, ctx):
    res = ctx.get("res")
    hover = st.get("hover")
    if hover is None:
        c.out.extend(wrap("Point at the map (or click it) to read the forecast there.", c.width, "dim"))
        return
    lat, lon = hover
    place = MS.nearest_place(res, lat, lon, st.get("span") or SC.REGION) if res is not None else None
    if place:
        c.text("Place", [(place, "value")])
    got = ctx["mg"].read_at(res, lat, lon) if res is not None else None
    if got is None:
        c.text("", [("off the model's grid" if not hrrr.in_grid(lat, lon) else "…", "dim")])
    elif "chance" in got:
        pct = got["chance"]
        what = "rain" if res.spec.what == "chance" else "storms"
        c.text("Chance", [(f"{pct:.0f}% {what}", "p_storm" if what == "storms" and pct >= 10 else
                           "p_rain2" if pct >= 10 else "dim")])
    elif got.get("dbz") is None:
        c.text("Radar", [("no echo", "dim")])
    else:
        cls = hrrr.CLASSES[got["cls"]] if got.get("cls") is not None else "rain"
        kind = "storms" if cls in ("rain", "echo") and got["dbz"] >= hrrr.STORM_DBZ else cls
        name = hrrr.CLASS_NAMES.get(cls, "Rain") if kind != "storms" else "Storms"
        style = SC.KIND_STYLES.get(kind if kind != "echo" else "dry", "value")
        c.text("Radar", [(f"{got['dbz']:.0f} dBZ ", "value"), (name, style if cls != "echo" else "label")])
    c.text("", [(MS.latlon_text(lat, lon, 2), "dim")])


def compact_bar(v, st, width):
    """No room for the toolbox: the scenario and the zoom, as a bar above the map."""
    asc = v.ascii
    left, right = ("◀", "▶") if not asc else ("<", ">")
    span = st.get("span") or SC.REGION
    what = st.get("what") or "latest"
    name = SC.VIEW_NAMES.get(what, "Run") if what != "run" else "One run"
    items = [(left, "act", "view:prev"), (name, "val", None), (right, "act", "view:next"),
             ("−" if not asc else "-", "act", "zoom:out"), (MS.span_text(v, span), "val", None), ("+", "act", "zoom:in"),
             ("Home", "sel" if st.get("lat") is None else "act", "center:home")]
    lines, hits = ui.buttons(items, width, indent=1, ascii_only=asc)
    return lines[:2], [h for h in hits if h[0] < 2]


# ----------------------------------------------------------------------------
# the screen
# ----------------------------------------------------------------------------

def render_scenarios(m, v, W, H, printing=False):
    loc = m.get("loc") or {}
    if loc.get("lat") is None:
        return {"lines": [[("  Waiting for the location lookup.", "dim")]] + ui.error_lines(m, ("loc",), W)}
    mg = getattr(v, "scen", None)
    if mg is None:
        return {"lines": [[("  Future radar needs Pillow (the installer adds it).", "warn")]]}
    st = getattr(v, "scen_state", None)
    if st is None:
        st = v.scen_state = new_state(v.cfg)
    if printing:
        return print_scenarios(m, v, W, st)
    cfg = v.cfg
    hlat, hlon, hname = MS.home_of(m)
    side_w = 0 if W < 90 else max(34, min(46, W // 4))
    map_w = W - side_w - (1 if side_w else 0)
    hits, top = [], []
    if not side_w:
        top, hits = compact_bar(v, st, map_w)
    off = len(top)
    map_h = max(6, H - 2 - off)
    radius = SC.radius_of(cfg)
    home_ok = hrrr.in_grid(hlat, hlon)
    woke = not mg.active()                 # opened again: the work ahead (dropped while away) queued again
    mg.touch()
    if home_ok:
        mg.set_home(hlat, hlon, radius)
    mg.refresh(cfg)
    plan = mg.plan(cfg)
    lat, lon = MS.center_of(st, m)
    what = st.get("what") or "latest"
    run = st.get("run")
    if what == "run" and run not in plan.runs and run not in mg.runs:
        what, run = "latest", None
    o = mg.outlook(plan)
    rows = o.get("rows") or []
    sel = plan.index_of(st.get("vt")) or 0
    res, spec, err, note = None, None, "", ""
    if not home_ok and st.get("lat") is None:
        lines = MS.message_lines(map_w, map_h, f"Future radar covers the lower 48 states: the HRRR model's grid "
                                               f"doesn't reach {hname}.", "warn")
    elif not plan.hours:
        if mg.list_error:
            err = mg.list_error
            lines = MS.message_lines(map_w, map_h, f"Future radar: {err}", "warn")
        else:
            lines = MS.message_lines(map_w, map_h, "Looking for the HRRR model's latest runs…", "dim")
    else:
        vt = plan.hours[sel]
        want = (plan.sig, vt, what, run, mg.home_key)   # a new home: every hour's numbers again
        if st.get("_queued") != want or woke:
            st["_queued"] = want
            mg.preload(cfg, plan, first=vt, view=what)
        stats = mg.stats_copy()
        keys = shown_keys(mg, plan, stats, what, run, vt)
        dragging = st.get("drag") is not None
        if not keys and what == "run" and run is not None:
            # a run picked that doesn't reach this hour: said in words, never a map with no
            # rain on it (it would read as dry)
            r = mg.runs.get(run)
            last = r.last_valid() if r is not None else None
            F = v.fmt
            lr, ud = ("← →", "↑ ↓") if not v.ascii else ("Left and Right", "Up and Down")
            lines = MS.message_lines(map_w, map_h, f"The {run_text(F, run)} doesn't reach {day_hour(F, vt, long=True)}" +
                                     (f": its last hour is {day_hour(F, last, long=True)}" if last else "") +
                                     f". {lr} step to its hours, {ud} pick another scenario.", "dim")
            note = f"this run ends {day_hour(F, last)}" if last else "this run doesn't reach this hour"
        else:
            spec = make_spec(v, m, st, map_w, map_h, what, run, vt, keys)
            res = mg.get(spec, start=not dragging)
            err = mg.error_for(spec) or ""
        if spec is None:
            pass                               # the words above
        elif res is None:
            lines = MS.message_lines(map_w, map_h, f"Future radar: {err}" if err else "Drawing the future radar…",
                                     "warn" if err else "dim")
        else:
            lines = picture(v, spec, res, map_w, map_h)
            if res.spec.key() != spec.key():
                note = err or "drawing…"
            elif not dragging:
                # the next hour (and the one before), and the scenarios either side, ahead of time
                for k in (1, 2) if st.get("playing") else (1, -1):
                    nxt = (sel + k) % len(plan.hours)
                    if nxt != sel:
                        nvt = plan.hours[nxt]
                        nkeys = shown_keys(mg, plan, stats, what, run, nvt)
                        mg.prefetch(make_spec(v, m, st, map_w, map_h, what, run, nvt, nkeys))
                if not st.get("playing"):
                    order = view_order(plan)
                    cur = ("run", run) if what == "run" else what
                    i = order.index(cur) if cur in order else 0
                    for j in {(i + 1) % len(order), (i - 1) % len(order)} - {i}:
                        other = order[j]
                        w2, r2 = ("run", other[1]) if isinstance(other, tuple) else (other, None)
                        mg.prefetch(make_spec(v, m, st, map_w, map_h, w2, r2, vt,
                                              shown_keys(mg, plan, stats, w2, r2, vt)))
    st["_plan"], st["_sel"], st["_what"] = plan, sel, what
    st["_mk"] = (map_w, map_h)
    st["_center"] = (lat, lon)
    st["_view"] = spec.view() if spec is not None else None
    st["_res"] = res if res is not None and spec is not None and res.spec.key() == spec.key() else None
    tl, tl_hits = time_row(v, st, plan, sel, rows, map_w, off + map_h, note, "warn" if err and note == err else "dim")
    hits += tl_hits
    L = list(top) + list(lines)
    L.append(tl)
    L.append(legend_row(v, what, map_w, radius))
    out = {"lines": L, "fixed": True, "map_rect": (0, off, map_w, map_h), "toolbar_hits": hits, "scen": res}
    if side_w:
        ctx = {"plan": plan, "outlook": o, "rows": rows, "what": what, "run": run, "sel": sel, "mg": mg,
               "res": st["_res"], "center": (lat, lon), "error": err or mg.list_error, "home_ok": home_ok}
        out["side"], out["side_w"] = sidebar(v, m, st, ctx, side_w, H), side_w
        if not on(cfg, "scen_hover"):
            st["hover"] = None
    return out


def fetch_now(mg, cfg, plan, hours=SC.WINDOW_H, workers=6):
    """Every scenario of the outlook's hours, and the latest run's every hour, fetched now (for
    printing): [(cycle, f)] that failed."""
    keys = []
    for vt in plan.hours:
        keys.append(plan.members[vt][0])
    for vt in plan.window(hours):
        keys.extend(plan.members[vt])
    keys = list(dict.fromkeys(keys))

    def one(key):
        try:
            codes = mg._load(key)
            mg._stat(key, codes)
            return None
        except ApiError:
            return key
    from .radar import pmap
    return [k for k in pmap(one, keys, workers) if k is not None]


def print_scenarios(m, v, W, st):
    """--scenarios: the outlook for home, its hours, and the latest run's map at the wettest hour
    (text), fetched now."""
    mg, F, cfg = v.scen, v.fmt, v.cfg
    hlat, hlon, hname = MS.home_of(m)
    if not hrrr.in_grid(hlat, hlon):
        return {"lines": [[("  Future radar covers the lower 48 states (the HRRR model's grid).", "warn")]]}
    radius = SC.radius_of(cfg)
    try:
        mg.set_home(hlat, hlon, radius)
        mg.list_now(cfg)
    except ApiError as e:
        return {"lines": [[(f"  Future radar: {e}", "warn")]]}
    plan = mg.plan(cfg)
    if not plan.hours:
        return {"lines": [[("  No HRRR run is out right now.", "warn")]]}
    fetch_now(mg, cfg, plan)
    o = mg.outlook(plan)
    rows = o.get("rows") or []
    win = rows[:SC.WINDOW_H]
    sel = 0
    if win and any(r[2] for r in win):
        sel = max(range(len(win)), key=lambda i: (win[i][3] / float(win[i][2]) if win[i][2] else 0, -i))
    vt = plan.hours[sel]
    keys = [plan.members[vt][0]]
    cols, rows_n = min(W, 100), 30
    st["vt"], st["what"] = vt, "latest"
    spec = make_spec(v, m, st, cols, rows_n, "latest", None, vt, keys)
    out = []
    try:
        res = mg.build(spec, cfg, patient=True)
        st["_res"] = res
        out += list(SC.text_lines(res, cols, rows_n))
    except ApiError as e:
        out.append([(f"  Future radar map: {e}", "warn")])
    out.append(legend_row(v, "latest", cols, radius))
    out.append([("  " + when_title(F, vt) + "   latest " + run_text(F, keys[0][0]), "value")])
    out.append([])
    title, tstyle, text = headline(o, F, hname)
    out.append([(f"  Outlook for {hname}, the next {SC.WINDOW_H} hours: ", "title"), (title, tstyle)])
    for ln in wrap(text, min(W, 100) - 2, "text", 2):
        out.append(ln)
    for g in o.get("groups") or []:
        when = group_when(o, F, g)
        out.append([("    " + SC.KIND_TITLES[g["kind"]].ljust(14), SC.KIND_STYLES.get(g["kind"], "value")),
                    (when.ljust(26), "text"), (f"{len(g['runs'])} of {o['n']} runs", "dim")])
    lt = later_text(o, F)
    if lt:
        out.append([("  " + lt, "dim")])
    out.append([])
    out.append([(f"  Hour by hour at {hname} (runs bringing rain within {F.dist(radius)})", "title")])
    for r in rows[:SC.WINDOW_H]:
        words, style = hour_words(r)
        out.append([("  " + day_hour(F, r[0]).ljust(14), "text"), (words, style)])
    out.append([])
    out.append([("  Simulated radar from NOAA's HRRR model (NOAA Open Data on AWS): a forecast, not an observation.",
                 "dim")])
    st["_plan"], st["_sel"], st["_outlook"] = plan, sel, o
    return {"lines": out}


# ----------------------------------------------------------------------------
# keys and the mouse
# ----------------------------------------------------------------------------

def view_order(plan):
    return [k for k, _n in SC.VIEWS] + [("run", c) for c in (plan.runs if plan is not None else [])]


class ScenariosScreen:
    """Mixed into App: everything the Scenarios screen does with keys and the mouse."""

    def scen_key(self, k):
        st = self.scen_state
        if k == KEY_ESC and st.get("playing"):
            st["playing"] = False
            return True
        if not isinstance(k, str):
            return False
        if k == "I":
            self.open_info("scenarios")
            return True
        action = {KEY_RIGHT: "time:next", KEY_LEFT: "time:back", KEY_SRIGHT: "time:jump+", KEY_SLEFT: "time:jump-",
                  KEY_HOME: "time:begin", KEY_END: "time:end", " ": "time:play", "+": "zoom:in", "=": "zoom:in",
                  "-": "zoom:out", "_": "zoom:out", "c": "center:home", KEY_DOWN: "view:next", KEY_UP: "view:prev",
                  "v": "view:next", "V": "view:prev", "t": "colors:toggle"}.get(k)
        if action is None and k in LAYER_KEYS:
            action = "layer:" + LAYER_KEYS[k]
        if action is None:
            action = ROW_KEYS.get(k)
        if action is None:
            return False
        self.scen_action(action)
        return True

    def scen_action(self, action):
        st = self.scen_state
        kind, _s, arg = str(action).partition(":")
        if kind == "time":
            self.scen_step(arg)
        elif kind == "t":
            plan = st.get("_plan")
            try:
                i = int(arg)
            except ValueError:
                return True
            if plan is not None and 0 <= i < len(plan.hours):
                st["vt"], st["playing"] = plan.hours[i], False
        elif kind == "view":
            self.scen_view(arg)
        elif kind == "run":
            try:
                st["what"], st["run"] = "run", int(arg)
            except ValueError:
                pass
        elif kind == "group":
            self.scen_group(arg)
        elif kind == "info":
            self.open_info("scenarios")
        elif kind == "outlook":
            self.scen_outlook_step(arg)
        elif kind == "show":
            self.scen_show_step(arg)
        elif kind == "runs":
            self.scen_runs_step(arg)
        elif kind == "area":
            self.scen_area_step(arg)
        elif kind == "colors":
            new = arg if arg in ("type", "radar") else ("radar" if colors_of(self.cfg) == "type" else "type")
            with self.store.cfg_lock:
                self.cfg["scen_colors"] = new
            self.save_cfg("scen_colors")
            self.flash("Colors: " + ("precipitation type" if new == "type" else "radar (dBZ)"))
        elif kind == "zoom":
            self.scen_zoom(arg)
        elif kind == "view_area":
            if arg == "all":
                st["span"] = SC.COUNTRY
                st["lat"], st["lon"] = SC.COUNTRY_CENTER
            else:
                st["span"] = SC.LOCAL if arg == "local" else SC.REGION
                st["lat"] = st["lon"] = None
            st["hover"] = None
        elif kind == "center":
            st["lat"] = st["lon"] = None
            st["hover"] = None
        elif kind == "layer":
            key = "scen_" + arg
            if key in self.cfg:
                with self.store.cfg_lock:
                    self.cfg[key] = "off" if on(self.cfg, key) else "on"
                self.save_cfg(key)
                self.flash(f"{dict(LAYER_NAMES).get(arg, arg)} {'on' if on(self.cfg, key) else 'off'}")
        elif kind == "fold":
            shut = rolled(self.cfg)
            shut ^= {arg}
            with self.store.cfg_lock:
                self.cfg["scen_rolled"] = ",".join(sid for sid, _t in SECTIONS if sid in shut)
            self.save_cfg("scen_rolled")
        return True

    def scen_view(self, arg):
        st = self.scen_state
        plan = st.get("_plan")
        order = view_order(plan)
        cur = st.get("what")
        cur = ("run", st.get("run")) if cur == "run" else cur
        if arg in ("next", "prev"):
            i = order.index(cur) if cur in order else 0
            new = order[(i + (1 if arg == "next" else -1)) % len(order)]
        elif arg in dict(SC.VIEWS):
            new = arg
        else:
            return
        if isinstance(new, tuple):
            st["what"], st["run"] = "run", new[1]
        else:
            st["what"], st["run"] = new, None

    # -- a key for each row of the toolbox: lowercase steps forward, Shift back ---------------
    def scen_outlook_step(self, way):
        """g / G: the next (previous) line of the outlook, the way a click on it shows it."""
        st = self.scen_state
        plan = st.get("_plan")
        o = {}
        if plan is not None and self.scen is not None:
            o = self.scen.outlook(plan) or {}
        groups = o.get("groups") or []
        if not groups:
            self.flash("No outlook yet")
            return
        cur = next((i for i, g in enumerate(groups) if st.get("what") == "run" and st.get("run") == g["rep"]),
                   None)
        step = -1 if way == "prev" else 1
        i = (cur + step) % len(groups) if cur is not None else (0 if step > 0 else len(groups) - 1)
        self.scen_group(str(i))
        g = groups[i]
        when = group_when_short(o, self.fmt, g)
        n = len(g["runs"])
        self.flash(f"Outlook {i + 1} of {len(groups)}: {SC.KIND_TITLES[g['kind']]}"
                   + (f", {when}" if when else "") + f" ({n} run{'s' if n != 1 else ''})")

    def scen_show_step(self, way):
        """w / W: the next (previous) of Show's maps (Latest … Worst)."""
        st = self.scen_state
        order = [k for k, _n in SC.VIEWS]
        cur = st.get("what")
        step = -1 if way == "prev" else 1
        if cur in order:
            new = order[(order.index(cur) + step) % len(order)]
        else:
            new = order[0] if step > 0 else order[-1]
        st["what"], st["run"] = new, None

    def scen_runs_step(self, way):
        """e / E: the next older (newer) run, one at a time."""
        st = self.scen_state
        plan = st.get("_plan")
        runs = list(plan.runs) if plan is not None else []
        if not runs:
            self.flash("No runs yet")
            return
        step = -1 if way == "prev" else 1
        cur = st.get("run") if st.get("what") == "run" else None
        if cur in runs:
            new = runs[(runs.index(cur) + step) % len(runs)]
        else:
            new = runs[0] if step > 0 else runs[-1]
        st["what"], st["run"] = "run", new

    def scen_area_step(self, way):
        """a: Area > View's next choice: Local, Region, Country."""
        st = self.scen_state
        at_home = st.get("lat") is None
        span = st.get("span") or SC.REGION
        cur = "local" if span == SC.LOCAL and at_home else "region" if span == SC.REGION and at_home else \
            "all" if span == SC.COUNTRY and not at_home else None
        step = -1 if way == "prev" else 1
        if cur in AREAS:
            new = AREAS[(AREAS.index(cur) + step) % len(AREAS)]
        else:
            new = AREAS[0] if step > 0 else AREAS[-1]
        self.scen_action("view_area:" + new)

    def scen_group(self, arg):
        """A group of the outlook: its newest run, at the hour that run's rain starts."""
        st = self.scen_state
        plan = st.get("_plan")
        o = None
        if plan is not None and self.scen is not None:
            o = self.scen.outlook(plan)
        try:
            g = (o or {}).get("groups", [])[int(arg)]
        except (ValueError, IndexError):
            return
        st["what"], st["run"], st["playing"] = "run", g["rep"], False
        start = g.get("rep_first") or g.get("first")
        if start is not None:
            st["vt"] = start

    def scen_step(self, arg):
        st = self.scen_state
        plan = st.get("_plan")
        hours = plan.hours if plan is not None else []
        if arg == "play":
            st["playing"] = not st.get("playing") and len(hours) > 1
            st["tick"] = time.time()
            return
        st["playing"] = False
        if not hours:
            return
        n = len(hours)
        sel = min(st.get("_sel") or 0, n - 1)
        if arg == "next":
            sel = min(n - 1, sel + 1)
        elif arg == "back":
            sel = max(0, sel - 1)
        elif arg == "begin":
            sel = 0
        elif arg == "end":
            sel = n - 1
        elif arg in ("jump+", "jump-"):
            want = hours[sel] + (1 if arg == "jump+" else -1) * SHIFT_HOURS * 3600
            sel = plan.index_of(want)
        st["vt"] = hours[sel]
        st["_sel"] = sel

    def scen_zoom(self, way, at=None):
        from .radar import inv_merc, merc
        st = self.scen_state
        spans = SC.spans_for()
        cur = st.get("span") or SC.REGION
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
    def scen_next_at(self):
        st = self.scen_state
        if self.screen_name() != "scenarios" or not st.get("playing") or self.local8s is not None:
            return None
        plan = st.get("_plan")
        if plan is None or len(plan.hours) < 2:
            return None
        last = (st.get("_sel") or 0) >= len(plan.hours) - 1
        return (st.get("tick") or 0.0) + (END_HOLD_S if last else STEP_S)

    def scen_animate(self, now):
        """The hours playing: the next once it's drawn (a slow download holds the loop back)."""
        due = self.scen_next_at()
        if due is None or now < due:
            return False
        st = self.scen_state
        plan = st["_plan"]
        sel = st.get("_sel") or 0
        nxt = 0 if sel >= len(plan.hours) - 1 else sel + 1
        mk = st.get("_mk")
        if mk is not None and self.scen is not None and self.model is not None:
            cols, rows = mk
            nvt = plan.hours[nxt]
            what, run = st.get("what") or "latest", st.get("run")
            keys = shown_keys(self.scen, plan, self.scen.stats_copy(), what, run, nvt)
            spec = make_spec(self, self.model, st, cols, rows, what, run, nvt, keys)
            if not self.scen.ready(spec):
                self.scen.prefetch(spec)
                st["tick"] = now - (END_HOLD_S if sel >= len(plan.hours) - 1 else STEP_S) + 0.2
                return False
        st["vt"], st["_sel"], st["tick"] = plan.hours[nxt], nxt, now
        return True

    # -- saving ---------------------------------------------------------------------------
    def persist_scen(self):
        st = self.scen_state
        what = st.get("what")
        vals = {"scen_view": what if what in dict(SC.VIEWS) else None, "scen_span": st.get("span")}
        changed = [k for k, val in vals.items() if val is not None and self.cfg.get(k) != val]
        if not changed:
            return
        with self.store.cfg_lock:
            for k in changed:
                self.cfg[k] = vals[k]
        self.store.persist()
        self.settings.adopt(*changed)

    # -- the mouse ----------------------------------------------------------------------------
    def scen_hit(self, ev):
        lay = self.layout
        top, rect, view = lay.get("body_top"), lay.get("map_rect"), self.scen_state.get("_view")
        if top is None or rect is None or view is None:
            return None
        mx, my, mw, mh = rect
        cx, cy = ev.x - mx, ev.y - top - my
        if not (0 <= cx < mw and 0 <= cy < mh):
            return None
        px, py = (cx + 0.5) / mw * view.w, (cy + 0.5) / mh * view.h
        return view.from_px(px, py), (view, px, py)

    def scen_mouse(self, ev):
        st = self.scen_state
        if ev.kind == "move":
            if st.get("drag"):
                return True
            hit = self.scen_hit(ev)
            new = (round(hit[0][0], 4), round(hit[0][1], 4)) if hit and on(self.cfg, "scen_hover") else None
            if new != st.get("hover"):
                st["hover"] = new
                return True
            return None
        if ev.kind in ("wheel_up", "wheel_down"):
            now = time.time()
            last = st.get("wheel_at")
            if last is not None and last[1] == ev.kind and 0 <= now - last[0] < WHEEL_GAP:
                return None
            st["wheel_at"] = (now, ev.kind)
            hit = self.scen_hit(ev)
            self.scen_zoom("in" if ev.kind == "wheel_up" else "out", hit[1] if hit else None)
            return True
        if st.get("drag") and ev.kind in ("drag", "release"):
            return self.scen_drag(ev)
        if ev.kind != "press":
            return True
        lay = self.layout
        top = lay.get("body_top") or 0
        for row, x0, x1, action in lay.get("toolbar_hits") or []:
            if ev.y - top == row and x0 <= ev.x < x1:
                self.click_blink(ev.y, x0, x1)
                self.scen_action(action)
                return True
        hit = self.scen_hit(ev)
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
            self.scen_zoom("in" if ev.button == 0 else "out", at)
            return True
        if ev.button == 0:
            view = at[0]
            st["drag"] = (ev.x, ev.y, view, view.cx, view.cy, False, lat, lon)
        elif ev.button == 2:
            st["lat"], st["lon"] = lat, lon
            st["hover"] = None
            self.flash("Map centered there (c returns home)")
        return True

    def scen_drag(self, ev):
        from .radar import inv_merc
        st = self.scen_state
        x0, y0, view, cx, cy, moved, plat, plon = st["drag"]
        if ev.kind == "release":
            st["drag"] = None
            if not moved:
                st["hover"] = (round(plat, 4), round(plon, 4))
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

    def scen_side_click(self, ev):
        lay = self.layout
        line = ev.y - lay["body_top"] + self.fscroll[self.idx]
        rel = ev.x - lay["side_x"]
        for row, x0, x1, action in self.scen_state.get("_side_hits") or []:
            if row == line and x0 <= rel < x1:
                self.click_blink(ev.y, lay["side_x"] + x0, lay["side_x"] + x1)
                self.scen_action(action)
                return True
        return True


def speech_lines(m, v):
    """What the read-aloud says of the screen: the outlook for home and the map's hour."""
    st = getattr(v, "scen_state", None) or {}
    mg = getattr(v, "scen", None)
    plan = st.get("_plan")
    F = v.fmt
    _lat, _lon, hname = MS.home_of(m)
    if mg is None or plan is None or not plan.hours:
        return ["Future radar is still loading."]
    o = mg.outlook(plan)
    title, _s, text = headline(o, F, hname)
    out = [f"Future radar, simulated by NOAA's HRRR model. Outlook for the next {SC.WINDOW_H} hours: {title}."]
    if text:
        out.append(text)
    for g in o.get("groups") or []:
        if g["kind"] == "dry":
            out.append(f"{len(g['runs'])} of {o['n']} runs stay dry.")
        else:
            out.append(f"{len(g['runs'])} of {o['n']} runs: {SC.KIND_WORDS[g['kind']]}, starting "
                       f"{group_when(o, F, g)}.")
    lt = later_text(o, F)
    if lt:
        out.append(lt)
    sel = st.get("_sel") or 0
    if 0 <= sel < len(plan.hours):
        vt = plan.hours[sel]
        rows = o.get("rows") or []
        words = hour_words(rows[sel])[0] if sel < len(rows) else ""
        what = st.get("_what") or "latest"
        name = SC.VIEW_NAMES.get(what, "one run") if what != "run" else run_text(F, st.get("run"))
        line = f"The map shows {name.lower() if what != 'run' else 'the ' + name} for {day_hour(F, vt, long=True)}"
        if words and words != "…":
            n_known = words.split(" ")[0]
            line += f"; at home, {n_known.replace('/', ' of ')} runs bring " + \
                ("no rain" if words.endswith("dry") else words.split(" ", 1)[1])
        out.append(line + ".")
    return out


SPEECH_TITLE = "Future radar"
