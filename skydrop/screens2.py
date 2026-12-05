"""Radar and live station feed screens."""

import math
import time

from . import gfx, ui
from .columns import bar_chart
from .fmt import wind_text
from .model import build_station_history
from .radar import summary_lines
from .text import (clip, fit_columns, kv_grid, restyle, seglen, table_header, table_row, table_width,
                   unit_cols, wrap, labeled_wrap)
from .theme import temp_style, wind_style
from .util import num
from .wxmath import compass, comfort


# ----------------------------------------------------------------------------
# 4 Radar
# ----------------------------------------------------------------------------

LAYER_NAMES = {"reflectivity": "Radar reflectivity", "type": "Precipitation type", "satellite": "Infrared satellite",
               "radar+sat": "Radar + satellite"}
BASEMAP_NAMES = {"classic": "Classic (Census map lines)", "imagery": "USGS satellite imagery", "topo": "USGS topo",
                 "osm": "OpenStreetMap", "plain": "Plain", "custom": "Custom map (your tile address)"}
def radar_units(v):
    """The radar's units (Settings > Radar > Units): speed, distance, echo tops, rain."""
    cfg, imp = v.cfg, v.fmt.imp
    pick = {}
    for k, auto, ok in (("speed", "kt+mph" if imp else "m/s", ("kt", "mph", "m/s", "km/h")),
                        ("dist", "mi" if imp else "km", ("mi", "km", "nm")), ("tops", "kft" if imp else "km", ("kft", "km")),
                        ("rain", "in" if imp else "mm", ("in", "mm"))):
        val = str(cfg.get(f"radar_unit_{k}") or "auto")
        pick[k] = val if val in ok else auto
    return pick


def fmt_speed(ms, unit):
    ms = abs(ms)
    if unit == "kt+mph":
        return f"{ms * 1.94384:.0f} kt ({ms * 2.23694:.0f} mph)"
    if unit == "kt":
        return f"{ms * 1.94384:.0f} kt"
    if unit == "mph":
        return f"{ms * 2.23694:.0f} mph"
    if unit == "km/h":
        return f"{ms * 3.6:.0f} km/h"
    return f"{ms:.1f} m/s"


def fmt_dist(mi, unit):
    if mi is None:
        return "--"
    if unit == "km":
        val, u = mi * 1.609344, "km"
    elif unit == "nm":
        val, u = mi / 1.150779, "nm"
    else:
        val, u = mi, "mi"
    return f"{val:.1f} {u}" if val < 10 else f"{val:.0f} {u}"


def fmt_tops(kft, unit):
    return f"{kft:.0f},000 ft" if unit == "kft" else f"{kft / 3.28084:.1f} km"


def fmt_rain(inches, unit, rate=False):
    if unit == "mm":
        return f"{inches * 25.4:.1f} mm" + ("/hr" if rate else "")
    return f"{inches:.2f} in" + ("/hr" if rate else "")


FAMILY = {"ref": "ref", "ref8": "ref", "tref": "ref", "tzl": "ref", "cr": "ref", "l2ref": "ref",
          "vel": "vel", "vel8": "vel", "tvel": "vel", "srv": "vel", "l2vel": "vel", "sw": "sw", "l2sw": "sw",
          "cc": "cc", "l2rho": "cc", "zdr": "zdr", "l2zdr": "zdr", "kdp": "kdp", "l2phi": "phi", "l2cfp": "cfp",
          "hc": "hc", "hhc": "hc", "et": "et", "et8": "et", "vil": "vil", "vil8": "vil", "rate": "rate",
          "p1h": "acc", "p3h": "acc", "p24": "acc", "pst": "acc"}


def describe_value(prod, l3, level, value, label, F, units=None):
    """(main text, note) for an inspected radar value."""
    from . import nexrad, palettes
    if level is None:
        return label or "no data", ""
    if value is None:
        return (label or "nothing detected").capitalize(), ""
    units = units or {"speed": "kt+mph" if F.imp else "m/s", "tops": "kft" if F.imp else "km",
                      "rain": "in" if F.imp else "mm"}
    fam = FAMILY.get(prod.key, prod.key)
    if fam == "ref":
        word = ("weak echo, often not precipitation" if value < 5 else "very light" if value < 20 else
                "light" if value < 30 else "moderate" if value < 40 else "heavy" if value < 50 else
                "very heavy, likely a thunderstorm" if value < 60 else "intense, hail likely")
        return f"{value:.1f} dBZ", word
    if fam == "vel":
        ms = palettes.canonical(l3.code, value)
        way = "away from" if ms > 0 else "toward" if ms < 0 else "across"
        return fmt_speed(ms, units["speed"]), f"moving {way} the radar" + (" (storm-relative)" if prod.key == "srv"
                                                                            else "")
    if fam == "sw":
        return fmt_speed(palettes.canonical(l3.code, value), units["speed"]), "spread of speeds in the beam"
    if fam == "cc":
        note = ("rain or snow" if value >= 0.97 else "mixed or melting precipitation, hail" if value >= 0.85
                else "non-weather targets or debris" if value >= 0.5 else "noise or clutter")
        return f"{value:.3f}", note
    if fam == "zdr":
        return f"{value:+.1f} dB", ("big drops" if value >= 3 else "rain" if value >= 0.5 else
                                     "hail, graupel or snow" if value > -0.5 else "vertically shaped targets")
    if fam == "kdp":
        return f"{value:.2f}°/km", "heavy rain" if value >= 1.5 else ""
    if fam == "phi":
        return f"{value:.0f}°", "differential phase"
    if fam == "cfp":
        return f"{value:.1f} dB", "power the clutter filter removed"
    if fam == "hc":
        return nexrad.HC_CLASSES.get(int(value), ("", "unknown"))[1], ""
    if fam == "et":
        return fmt_tops(value, units["tops"]), "echo top"
    if fam == "vil":
        return f"{value:.0f} kg/m²", "vertically integrated liquid"
    if fam == "rate":
        return fmt_rain(value, units["rain"], rate=True), "rain rate"
    if fam == "acc":
        return fmt_rain(value, units["rain"]), {"p1h": "in the last hour", "p3h": "in the last 3 hours",
                                                 "p24": "in the 24 hours to 12Z"}.get(prod.key, "storm total")
    return f"{value:.2f}", ""


def warnings_at(res, px, py):
    """The warnings drawn under a point of the shown frame (pixels), newest first."""
    hits = res.warn_hits or {}
    t = None
    if res.frames:
        t = int(res.frames[max(0, min(len(res.frames) - 1, getattr(res, "shown", len(res.frames) - 1)))][0])
    out = []
    for pts, w in list(hits.get(t, [])) + list(hits.get(None, [])):
        if len(pts) > 2 and _inside(px, py, pts) and w not in out:
            out.append(w)
    return out


def _inside(x, y, pts):
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def inspect_lines(res, point, F, width, v):
    """Readout for the inspected point: value, position from the radar, beam height."""
    from . import nexrad
    from .util import bearing_deg, distance_mi
    from .wxmath import compass
    out = []
    lat, lon = point
    units = radar_units(v)
    loc_home = res.view.home
    d_home = distance_mi(loc_home[0], loc_home[1], lat, lon)
    where_home = f"{fmt_dist(d_home, units['dist'])} {compass(bearing_deg(loc_home[0], loc_home[1], lat, lon))} " \
        "of home" if d_home and d_home >= 0.1 else "at home"
    l3 = res.l3_at(getattr(res, "shown", len(res.frames) - 1)) if res.l3_frames else None
    if l3 is not None and res.product is not None:
        x, y = nexrad.to_xy(l3.lat, l3.lon, lat, lon)
        level, value, label = l3.value_at(x, y)
        main, note = describe_value(res.product, l3, level, value, label, F, units)
        out.append(clip([("  ", "text"), (main, "value"), (f"  {note}" if note else "", "dim")], width))
        rng_km = math.hypot(x, y)
        az = (math.degrees(math.atan2(x, y)) + 360) % 360
        site = (res.site or {}).get("id") or res.view.site
        line = f"{fmt_dist(rng_km / 1.609344, units['dist'])} {compass(az)} of {site}"
        if l3.elevation:
            hb = nexrad.beam_height_km(nexrad.slant_range(rng_km, l3.elevation), l3.elevation,
                                       (l3.height_ft or 0) * 0.3048)
            line += f", beam {hb:.1f} km up" if units["tops"] == "km" else f", beam {hb * 3280.84:,.0f} ft up"
        out.append(clip([("  " + line, "dim")], width))
    elif getattr(res, "grids", None):        # the mosaic, read back to dBZ on its own grid
        from .radar import intensity_word, level_dbz
        grids = res.grids
        g = grids[max(0, min(len(grids) - 1, getattr(res, "shown", len(grids) - 1)))]
        dbz = level_dbz(g.level_at(lat, lon))
        if dbz is not None and dbz >= res.view.min_dbz:
            out.append([("  ", "dim"), (f"{dbz:.1f} dBZ", "value"), (f"  {intensity_word(dbz)}", "dim")])
        else:
            out.append([("  no precipitation here", "dim")])
    elif res.frames:
        img = res.frames[getattr(res, "shown", -1)][1]
        px, py = res.view.to_px(lat, lon)
        if 0 <= px < img.size[0] and 0 <= py < img.size[1]:
            from .radar import color_dbz, intensity_word
            rgb = img.getpixel((int(px), int(py)))[:3]
            sat = max(rgb) - min(rgb)
            if sat > 80:
                dbz = color_dbz(rgb)
                out.append([("  about ", "dim"), (f"{dbz:.0f} dBZ", "value"), (f"  {intensity_word(dbz)}", "dim")])
            else:
                out.append([("  no precipitation here", "dim")])
    out.append(clip([(f"  {lat:.3f}, {lon:.3f} · {where_home}", "faint")], width))
    from .placefile import hover_at
    px, py = res.view.to_px(lat, lon)
    tol = 6.0
    for _gx, _gy, gw, gh, pres in (getattr(v, "layout", None) or {}).get("panes") or []:
        if pres is res and gw and gh:   # half a cell either way: where the pointer could really be
            tol = 0.6 * max(res.view.w / gw, res.view.h / gh)
    note = hover_at(res, px, py, tol)
    if note:
        lines = [ln.strip() for ln in str(note).split("\n") if ln.strip()][:6]
        for i, ln in enumerate(lines):
            out.append(clip([("  ▸ " if i == 0 else "    ", "accent"), (ln, "text" if i else "value")], width))
    from .radar import THREAT_NAMES, threat_of
    for w in warnings_at(res, px, py)[:3]:
        threat = threat_of(w)
        tag = f" · {THREAT_NAMES[threat]}" if threat != "base" else ""
        until = f" until {rtime(v, w['expire'], res.view.site)}" if w.get("expire") else ""
        rgb = tuple(w.get("rgb") or (255, 255, 255))
        out.append(clip([("  ■ ", ("rgb", rgb, None, "b")), (str(w.get("name") or "Warning"), "value"),
                         (tag + until, "dim")], width))
    return out


def storm_rows(res, F, width):
    """The storm-cell table for the sidebar: most threatening first."""
    from .wxmath import compass
    rows = []
    for c in (res.cells or [])[:12]:
        hail = c.get("hail") or {}
        flags = []
        if c.get("tvs_flag"):
            flags.append(("TVS ", "bad"))
        if c.get("meso_rank"):
            flags.append(("MESO ", "warn"))
        if (hail.get("posh") or 0) >= 50:
            size = hail.get("size") or 0
            flags.append((f'hail {size:.2f}" ' if size else "hail ", "warn"))
        elif (hail.get("poh") or 0) >= 50:
            flags.append(("hail? ", "dim"))
        where = f"{F.dist(c.get('dist'))} {compass(c.get('bearing'))}" if c.get("dist") is not None else ""
        dbz = f"{c['dbz']:.0f}dBZ" if c.get("dbz") is not None else ""
        mv = f"→{compass(c['toward'])} {F.speed_mph(c['speed_mph'])}" if c.get("toward") is not None and \
            c.get("speed_mph") else ""
        line = [("  " + (c.get("id") or "--").ljust(3), "accent"), ((where + " ").ljust(11), "text"),
                (dbz.ljust(6), "value")]
        sub = []
        if mv:
            sub.append((mv.replace(" mph", "") + " ", "dim"))
        if c.get("top") is not None:
            sub.append((f"{c['top']:.0f}k ft " if F.imp else f"{c['top'] / 3.28084:.0f} km ", "dim"))
        eta = [(f"reaches you ~{F.time(c['eta']['t'])}", "bad")] if c.get("eta") else []
        one = line + sub + flags + eta
        if seglen(one) <= width:              # one line per cell when it fits
            rows.append(one)
            continue
        rows.append(clip(line + flags, width))
        rest = sub + eta
        if rest:
            rows.append(clip([("     ", "text")] + rest, width))
    return rows


def rtime(v, t, site=None, date=False):
    """A radar time in the zone and clock of Settings > Radar > Time."""
    from .radar import clock_text, zone
    tzname = ui.radar_zone(v, site)
    out = clock_text(t, tzname, ui.radar_clock(v))
    if date:
        import datetime as _dt
        d = _dt.datetime.fromtimestamp(t, zone(tzname)) if tzname else _dt.datetime.fromtimestamp(t)
        out = d.strftime("%Y-%m-%d ") + out
    return out


def site_hover_lines(v, sid, width):
    """Hover text for the radar site icon under the mouse (Settings > Radar > Map > Radar site
    hover text): its id and place, what kind of radar, and how far from home."""
    from .config import on
    from .util import distance_mi
    if not sid or not on(v.cfg, "radar_site_hover"):
        return []
    radar = getattr(v, "radar", None)
    info = radar.site_info(sid) if radar is not None else {"id": sid, "name": sid}
    loc = (getattr(v, "model", None) or {}).get("loc") or {}
    d = distance_mi(loc["lat"], loc["lon"], info["lat"], info["lon"]) \
        if loc.get("lat") is not None and info.get("lat") is not None else None
    units = radar_units(v)
    name = str(info.get("name") or "").title()
    bits = [info.get("type") or "WSR-88D", f"{fmt_dist(d, units['dist'])} from home" if d is not None else "",
            "click to show it"]
    return [clip([("  ", "text"), (sid, "accent"), (f"  {name}" if name and name.upper() != sid else "", "value")],
                 width),
            clip([("  " + " · ".join(b for b in bits if b), "dim")], width)]


def hover_box(v, st, F):
    """(pane, (lat, lon, lines, bg, edge)) for the box of words by the mouse (Settings >
    Radar > Hover text), once the mouse has rested a moment; (None, None) otherwise."""
    where = str(v.cfg.get("radar_hover_where") or "sidebar")
    hover, k = st.get("hover"), st.get("hover_pane")
    if where not in ("box", "both") or hover is None or k is None or st.get("drag") or st.get("rdrag") or \
            time.time() - (st.get("hover_t") or 0) < 0.3:
        return None, None
    prev = (getattr(v, "layout", None) or {}).get("panes") or []
    if k >= len(prev) or prev[k][4] is None:
        return None, None
    width = max(20, min(80, int(num(v.cfg.get("radar_hover_wrap")) or 40)))
    th = v.theme

    def rgb(sty):
        if isinstance(sty, tuple) and sty and sty[0] == "rgb":
            return tuple(sty[1])
        try:
            return tuple(th.rgb(sty))
        except Exception:   # a role with no color of its own
            return tuple(th.rgb("text"))

    lines = []
    for ln in (site_hover_lines(v, st.get("hover_site"), width + 2) + inspect_lines(prev[k][4], hover, F, width + 2,
                                                                                      v))[:8]:
        row = []
        for text, sty in ln:
            text = text if row else text.lstrip()
            if text:
                row.append((text, rgb(sty), sty in ("value", "accent")))
        if row:
            lines.append(row)
    if not lines:
        return None, None
    return k, (hover[0], hover[1], lines, tuple(th.rgb("bg")), tuple(th.rgb("faint")))


def pane_layout(v, map_w, map_h):
    """(panes, dividers): each pane's block (x, y, w, h) on the map area, title row included
    when there are several; dividers as (kind, x0, y0, x1, y1), kind x or y (what it moves)."""
    from .config import on
    st, cfg = v.radar_state, v.cfg
    n = st.get("panes") or 1
    stacked = n == 2 and on(cfg, "radar_pane_stack")
    if n == 4 and (map_w < 60 or map_h < 16):
        n = 2
    if n == 2 and not stacked and map_w < 50:
        n = 1
    if n == 2 and stacked and map_h < 14:
        n = 1

    def frac(key):
        try:
            return max(20, min(80, int(float(cfg.get(key) or 50)))) / 100.0
        except (TypeError, ValueError):
            return 0.5
    sx, sy = frac("radar_split"), frac("radar_split_y")
    if n == 1:
        return [(0, 0, map_w, map_h)], []
    pw = max(12, min(map_w - 13, int(round((map_w - 1) * sx))))
    ph = max(6, min(map_h - 7, int(round((map_h - 1) * sy))))
    if n == 2 and not stacked:
        return [(0, 0, pw, map_h), (pw + 1, 0, map_w - pw - 1, map_h)], [("x", pw, 0, pw, map_h - 1)]
    if n == 2:
        return [(0, 0, map_w, ph), (0, ph + 1, map_w, map_h - ph - 1)], [("y", 0, ph, map_w - 1, ph)]
    return ([(0, 0, pw, ph), (pw + 1, 0, map_w - pw - 1, ph), (0, ph + 1, pw, map_h - ph - 1),
             (pw + 1, ph + 1, map_w - pw - 1, map_h - ph - 1)],
            [("x", pw, 0, pw, map_h - 1), ("y", 0, ph, map_w - 1, ph)])


def radar_pane_views(v, m, W, H):
    """The Radar screen's map in each pane as it'd be drawn at this size (W x H: the screen's
    body), for the startup preload. [] before the location is known."""
    side_w = 0 if W < 90 else max(34, min(46, W // 4))
    map_w = W - side_w - (1 if side_w else 0)
    map_h = max(6, H - 2 - (0 if side_w else 2))
    blocks, _dividers = pane_layout(v, map_w, map_h)
    titled = len(blocks) > 1
    out = []
    for k, (_bx, _by, bw, bh) in enumerate(blocks):
        view = ui.radar_view(v, m, bw, bh - (1 if titled else 0), pane=k)
        if view is not None:
            out.append(view)
    return out


def render_radar(m, v, W, H, printing=False):
    from . import nexrad
    from .config import on
    F = v.fmt
    st = v.radar_state
    loc = m.get("loc") or {}
    if loc.get("lat") is None:
        return {"lines": [[("  Waiting for the location lookup.", "dim")]] + ui.error_lines(m, ("loc",), W)}
    if printing:
        cols, rows = min(W, 100), 30
        lines, res = ui.radar_block(v, m, cols, rows, slot="radar")
        out = list(lines)
        if res:
            out.append([])
            out.append(clip([("  ", "text")] + ui.radar_legend(cols - 2, v.ascii, res)[0], cols))
            for txt, sty in summary_lines(res, F):
                out += wrap(txt, W, sty, 2)
        return {"lines": out}
    side_w = 0 if W < 90 else max(34, min(46, W // 4))
    map_w = W - side_w - (1 if side_w else 0)
    tb_lines, tb_hits = [], []
    if not side_w:
        # no room for the toolbox: a compact button bar above the map
        cur = ui.pane_value(v, st.get("pane") or 0, "product")
        cat = nexrad.category_of(cur)
        items = [(c[0], "sel" if c is cat else "opt", f"product:{c[2][0]}") for c in nexrad.CATEGORIES]
        items += [(("❚❚" if not v.ascii else "||") if st.get("playing") else ("▶" if not v.ascii else ">"),
                   "sel" if st.get("playing") else "act", "time:play"),
                  (f"{st.get('panes') or 1} pane", "act", "panes:cycle"), ("Guide", "act", "guide")]
        tb_lines, tb_hits = ui.buttons(items, map_w, indent=1, ascii_only=v.ascii)
        tb_lines = tb_lines[:2]
        tb_hits = [h for h in tb_hits if h[0] < 2]
    off = len(tb_lines)
    map_h = max(6, H - 2 - off)
    blocks, dividers = pane_layout(v, map_w, map_h)
    npanes = len(blocks)
    active = min(st.get("pane") or 0, npanes - 1)
    titled = npanes > 1
    frame = st.get("frame")
    inspect = st.get("inspect")
    hover = st.get("hover")
    how = str(v.cfg.get("radar_cursor") or "ctrl")
    show_cursor = hover is not None and npanes > 1 and (how == "always" or (how == "ctrl" and st.get("ctrl")))
    crosshair = on(v.cfg, "radar_crosshair")
    hbox_pane, hbox = hover_box(v, st, F)
    grid = [[(" ", "text")] * map_w for _ in range(map_h)]
    panes, results = [], []
    t_main = None
    hits = list(tb_hits)
    for k, (bx, by, bw, bh) in enumerate(blocks):
        gx, gy, gw, gh = bx, by + (1 if titled else 0), bw, bh - (1 if titled else 0)
        slot = "radar" if k == 0 else f"radar{k + 1}"
        lines, res = ui.radar_block(v, m, gw, gh, slot=slot, frame=frame if k == 0 else None,
                                    inspect=inspect, at_time=t_main if k else None, pane=k,
                                    cursor=hover if show_cursor and k != st.get("hover_pane") else None,
                                    crosshair=crosshair, hover_box=hbox if k == hbox_pane else None)
        if k == 0 and res and res.frames:
            t_main = res.frames[getattr(res, "shown", -1)][0]
        panes.append((gx, gy, gw, gh, res))
        results.append(res)
        for r, ln in enumerate(lines[:gh]):
            cells = []
            for text, sty in ln:
                cells += [(ch, sty) for ch in text]
            cells = (cells + [(" ", "text")] * gw)[:gw]
            grid[gy + r][gx:gx + gw] = cells
        if titled:
            prod = nexrad.PRODUCT_BY_KEY.get(ui.pane_value(v, k, "product")) or nexrad.PRODUCTS[0]
            el = (res.scan or {}).get("elevation") if res is not None and res.view.source == "site" else None
            site = res.view.site if res is not None and res.view.source == "site" else ""
            on_ = k == active
            title = f" {k + 1} {'▸ ' if on_ and not v.ascii else '> ' if on_ else ''}{site + ' ' if site else ''}" \
                    f"{prod.name if res is None or res.view.source == 'site' else 'Mosaic'}" + \
                    (f" {el:.1f}°" if el else "") + " "
            row = [(ch, "tabon" if on_ else "tab") for ch in title[:bw]]
            row += [(" ", "tabon" if on_ else "tab")] * (bw - len(row))
            grid[by][bx:bx + bw] = row
            hits.append((off + by, bx, bx + bw, f"pane:{k}"))
    sep_v, sep_h = ("│", "─") if not v.ascii else ("|", "-")
    for kind, x0, y0, x1, y1 in dividers:
        if kind == "x":
            for r in range(y0, y1 + 1):
                grid[r][x0] = (sep_v, "accent" if st.get("split_drag") == "x" else "faint")
        else:
            for c in range(x0, x1 + 1):
                if grid[y0][c][0] not in (sep_v,):
                    grid[y0][c] = (sep_h, "accent" if st.get("split_drag") == "y" else "faint")
    L = list(tb_lines) + ui._grid_to_lines(grid)
    main_res = results[0] if results else None
    act_res = results[active] if active < len(results) else main_res
    tl, tl_hits = timeline_line(v, main_res, map_w, off + map_h)
    hits += tl_hits
    L.append(tl)
    legend = []
    if act_res is not None and act_res.view.shows("legend"):
        legend = ui.radar_legend(map_w - 2, v.ascii, act_res, F.imp)[0]
    L.append(clip([("  ", "text")] + legend, map_w))
    side = []
    if side_w:
        side = radar_sidebar(m, v, act_res, side_w, inspect, F, loc, H, main_res, results)
    out = {"lines": L, "fixed": True, "radar": main_res, "map_rect": (0, off, map_w, map_h),
           "panes": [(gx, gy + off, gw, gh, r_) for gx, gy, gw, gh, r_ in panes], "toolbar_hits": hits,
           "dividers": [(kd, x0, y0 + off, x1, y1 + off) for kd, x0, y0, x1, y1 in dividers]}
    if side:
        out["side"], out["side_w"] = side, side_w
    return out


def timeline_line(v, res, width, row):
    """Under the map: the loop's buttons and slider, the frame's time, Live or Archive, and
    on the right where the mouse is and the clock. Returns (line, hits)."""
    st = v.radar_state
    asc = v.ascii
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
            (("❚❚" if not asc else "||") if play else ("▶" if not asc else ">"), "sel" if play else "act", "time:play"),
            ("▶" if not asc else ">", "act", "time:next"), ("▶|" if not asc else ">|", "act", "time:end"))
    for k, (label, kind, action) in enumerate(keys):
        if k:
            add(" ", "text")
        (text, style), = ui.control(label, kind, asc)
        add(text, style, action)
    add("  ", "text")
    frames = res.frames if res is not None else []
    if frames:
        n = len(frames)
        idx = getattr(res, "shown", n - 1)
        sw = max(10, min(36, width // 5))
        t0, t1 = frames[0][0], frames[-1][0]
        span = max(1.0, t1 - t0)
        cells = {}
        for i, (t, _img) in enumerate(frames):
            c = int(round((t - t0) / span * (sw - 1))) if n > 1 else sw - 1
            cells.setdefault(c, []).append(i)
        for c in range(sw):
            here = cells.get(c)
            nearest = min(range(n), key=lambda i: abs((frames[i][0] - t0) / span * (sw - 1) - c))
            if here and idx in here:
                ch, sty = ("●" if not asc else "O"), "accent"
            elif here:
                ch, sty = ("•" if not asc else "+"), "dim"
            else:
                ch, sty = ("─" if not asc else "-"), "faint"
            add(ch, sty, f"frame:{nearest}")
        t = frames[idx][0]
        site = res.view.site if res.view.source == "site" else None
        archive = res.view.end is not None or bool(res.file)
        add("  " + rtime(v, t, site, date=archive), "value")
        if getattr(res, "empty", False):
            why = str(res.notes[-1]) if res.notes else "no radar scans"
            add("  " + (why if len(why) <= 48 else why[:47] + "…"), "warn")
        elif not archive:
            age = int((time.time() - t) / 60)
            add(f"  {age} min ago" if age > 1 else "  latest", "dim")
        if res.file:
            add("   FILE", "accent", "file:close")
        else:
            add("   ARCHIVE" if archive else "   LIVE", "warn" if archive else "good", "archive:toggle")
        if res.preview:
            add("  …", "dim")
    elif v.radar is not None and v.radar.busy():
        add(v.radar.status or "Loading radar…", "dim")
    # right: where the mouse is (or the map's center) and the clock
    pt = st.get("hover")
    if pt is None and res is not None:
        pt = (res.view.lat, res.view.lon)
    right = []
    if pt is not None and pt[0] is not None:
        ns, ew = ("N" if pt[0] >= 0 else "S"), ("E" if pt[1] >= 0 else "W")
        right.append((f"{abs(pt[0]):.3f}°{ns} {abs(pt[1]):.3f}°{ew}", "dim" if st.get("hover") is None else "text"))
    right.append(("  " + rtime(v, time.time(), res.view.site if res is not None else None) + " ", "label"))
    rlen = sum(len(t) for t, _s in right)
    if x + rlen + 2 <= width:
        segs.append((" " * (width - x - rlen), "text"))
        segs += right
    return clip(segs, width), [h for h in hits if h[2] <= width]


TOOL_CAP = 9                        # the toolbox's caption column: "Level 3" and two spaces (and the keys)
KEY_SHORT = {"Space": "Spc", "Shift+←": "S-←", "Shift+→": "S-→"}
ASCII_KEYS = {"↑": "up", "↓": "dn", "←": "lt", "→": "rt", "S-←": "S-lt", "S-→": "S-rt"}


def row_key(v, *actions):
    """The keys of these radar actions as the toolbox shows them, after a row's caption or a
    control's label: 'b', '[ ]', 'Spc' (the layout in use, your own keys too; '' for none)."""
    from .radarapp import key_name
    keys_of = getattr(v, "keys_of", None)
    if keys_of is None:
        return ""
    out = []
    for action in actions:
        ks = sorted((key_name(k) for k in keys_of(action)), key=lambda n: (len(n) > 1, n))
        if ks:
            k = KEY_SHORT.get(ks[0], ks[0])
            out.append(ASCII_KEYS.get(k, k) if getattr(v, "ascii", False) else k)
    if out in (["]", "["], [".", ","]):
        out.reverse()                  # a pair of keys as they sit on the keyboard: [ ] (WASD's tilt)
    return " ".join(out)


# each toolbox row's key(s): what the caption column shows
ROW_ACTIONS = {"source": ("source:toggle",), "radar": ("site:next", "site:prev"), "layer": ("layer:next",),
               "tilt": ("tilt:up", "tilt:down"),
               "view": ("archive",), "when": ("atime:back", "atime:fwd"), "play": ("time:play",),
               "length": ("loop:-", "loop:+"), "speed": ("speed:-", "speed:+"), "pause": ("delay:-", "delay:+"),
               "frames": ("frames:cycle",), "style": ("basemap:next", "basemap:prev"), "opacity": ("opacity:cycle",),
               "turn": ("rotate:left", "rotate:right"), "panes": ("panes:cycle",)}


def loop_text(minutes):
    """A loop's length, short: 30 min, 2 h."""
    m = float(minutes)
    return f"{m:g} min" if m < 120 else f"{m / 60.0:g} h"


def toolbox(v, m, res, sw, loc, compact=False):
    """The radar toolbox for the active pane, as cards: Radar (which radar, or the national
    mosaic), Product, Elevation, Loop, Map, Layers and Tools. A card's title bar has an arrow:
    a click on the bar rolls the card up into it (a short summary shows there instead) and
    down again; the cards rolled up are kept in radar_rolled. In a card the captions share a
    column and the controls after them line up. Choices are chips (the chosen one filled in
    the accent color), switches are check boxes, one-shot keys are keycaps. Returns (lines,
    hits) with hits (row, x0, x1, action)."""
    from . import nexrad
    from .config import on
    from .radarapp import when_text
    st = v.radar_state
    cfg = v.cfg
    out, hits = [], []
    asc = v.ascii
    width = sw - 1                      # the last column holds the scroll arrows
    rk = {name: row_key(v, *acts) for name, acts in ROW_ACTIONS.items()}
    keyw = max(1, min(5, max(len(k) for k in rk.values())))

    def K(*actions):
        return row_key(v, *actions)
    # a narrow sidebar puts captions in line, before the controls; a wide one in a column, each
    # with the key that steps through its row
    cw = TOOL_CAP + keyw if width >= 40 else 0
    pane = min(st.get("pane") or 0, (st.get("panes") or 1) - 1)
    many = (st.get("panes") or 1) > 1
    shut = ui.rolled_sections(cfg)

    def head(sid, title, note="", summary="", keys=""):
        """A card's title bar, a click on which rolls the card up or down: True when it's rolled up
        (the card's lines are then left out). keys: the keys that work across the card."""
        rolled = sid in shut
        hits.append((len(out), 0, sw, f"fold:{sid}"))
        out.append(ui.section(title, sw, summary if rolled else note, roll=rolled, keys=keys))
        return rolled

    def row(caption, items, full=False, keep=False, pad=0, even=False, key="", fit_keys=False, **kw):
        """Controls after a caption in the caption column (full: across the card, no caption); rows
        they wrap onto start under the first control. With no caption column the caption goes
        before the controls (`pad` wide, so a few rows of them line up), or for a grid of them
        on a line of its own (keep) or not at all. even: when they wrap, the same number of
        controls on each row (two and two, not three and a lone one). key: the key that steps
        through the row, after the caption. fit_keys: the controls' own keys (each item's fourth
        part) only where they take no more lines than the controls alone."""
        indent = 2 if full or not cw else 2 + cw
        if fit_keys:
            bare = [tuple(it[:3]) for it in items]
            if len(ui.buttons(items, width, indent=indent, ascii_only=asc, **kw)[0]) > \
                    len(ui.buttons(bare, width, indent=indent, ascii_only=asc, **kw)[0]):
                items = bare
        if caption and not cw:
            if not kw.get("grid"):
                if not pad and ui.caption_alone(caption, key, items, width, indent, asc):
                    out.append(ui.caption_line(caption, key, indent))   # its key would push a control on
                else:
                    items = [(caption.ljust(pad), "lbl", None)] + \
                        ([(key.ljust(keyw) if pad else key, "key", None)] if key else []) + list(items)
            elif keep or key:                # a grid's caption on a line of its own (and its key)
                out.append([("  ", "text"), (caption, "btnlbl")] + ([(" " + key, "keyhint")] if key else []))
        lines, hh = ui.buttons(items, width, indent=indent, ascii_only=asc, **kw)
        if even and len(lines) > 1:
            per = -(-len(items) // len(lines))
            lines, hh = [], []
            for i in range(0, len(items), per):
                part, ph = ui.buttons(items[i:i + per], width, indent=indent, ascii_only=asc, **kw)
                hh += [(len(lines) + r, x0, x1, a) for r, x0, x1, a in ph]
                lines += part
        lines = lines or [[(" " * indent, "text")]]
        if caption and cw and not full:
            lines[0] = [("  ", "text")] + ui.caption_cell(caption, key, cw - keyw - 2, keyw) + lines[0][1:]
        base = len(out)
        out.extend(lines)
        hits.extend((base + r, x0, x1, a) for r, x0, x1, a in hh)

    def text(caption, segs):
        """Facts after a caption, in the controls' column: the last ones are left off, not cut,
        when they don't fit."""
        line = [("  ", "text"), (caption.ljust(cw) if cw else caption + " " if caption else "", "btnlbl")]
        for k, seg in enumerate(segs):
            if k and seglen(line) + len(seg[0]) > width:
                break
            line.append(seg)
        out.append(clip(line, width))

    def pane_note(*bits):
        return " · ".join(x for x in ((f"pane {pane + 1}" if many else ""),) + bits if x)

    left, right = ("◀", "▶") if not asc else ("<", ">")
    minus = "−" if not asc else "-"
    site_mode = ui.radar_source(v, m) == "site"
    smooth = ui.pane_value(v, pane, "smooth")
    avail, site, name, info, scan = None, "--", "", {}, {}
    if site_mode:
        site = (res.view.site if res is not None and res.view.source == "site" else None) or \
            ui.radar_site(v, m, st.get("lat") or loc["lat"], st.get("lon") or loc["lon"]) or "--"
        info = (res.site if res is not None and res.site else None) or {}
        name = (info.get("name") or "").title()
        scan = (res.scan if res is not None and res.view.source == "site" else None) or {}
        if v.radar is not None and site != "--":
            avail = v.radar.site_products(site, end=res.view.end if res is not None else None)

    # -- Radar: which radar, or the national mosaic
    if not head("radar", "Radar", "", (f"{site}  {name}" if name else site) if site_mode else "national mosaic"):
        row("Source", [("Site radar" if cw else "Site", "sel" if site_mode else "opt", "source:site"),
                       ("Mosaic", "opt" if site_mode else "sel", "source:mosaic")], key=rk["source"], pad=6)
        if site_mode:
            home = str(cfg.get("radar_home_site") or "").strip().upper()
            row("Radar", [(left, "act", "site:prev"), (site, "val", "site:menu"), (right, "act", "site:next")],
                key=rk["radar"], pad=6)
            tdwr = info.get("type") == "TDWR"
            after = ([("  " + name, "label")] if name else []) + ([("  TDWR", "dim")] if tdwr else [])
            if after and seglen(out[-1]) + seglen(after) <= width:
                out[-1] = out[-1] + after       # the radar's name after its arrows, when there's room
            elif after:
                text("", [(name or "TDWR", "label")] + ([("  TDWR", "dim")] if tdwr and name else []))
            row("", [("Auto", "off" if st.get("site") else "on", "site:auto", K("site:auto")),
                     ("Home", "sel" if home and site == home else "opt", "site:home", K("site:home")),
                     ("Sites…", "act", "site:menu", K("card:sites")),
                     ("Data…", "act", "card:data", K("card:data"))], even=True)
            if scan.get("time"):
                age = max(0, int((time.time() - scan["time"]) / 60))
                dot = "good" if age < 5 else "warn" if age < 30 else "bad"
                archive = res.view.end is not None or bool(res.file)
                text("Scan", [("● " if not asc else "* ", "dim" if archive else dot),
                              (rtime(v, scan["time"], site, date=archive), "value")] +
                     ([] if archive else [(f"  {age} min ago" if age else "  just now", "dim")]))
            if scan.get("vcp"):
                precip = scan.get("mode") == "precip"
                l2 = res.l2 if res is not None else {}
                text("VCP", [(str(scan["vcp"]), "value"),
                             (" · precipitation mode" if precip else " · clear air mode", "good" if precip else "dim")] +
                     ([(" · live", "good")] if l2 and l2.get("live") else []))
            if not compact and (scan.get("vol_num") or scan.get("seq")):
                bits = []
                if scan.get("vol_num"):
                    bits.append(f"volume {scan['vol_num']}")
                if scan.get("el_num"):
                    bits.append(f"elevation #{scan['el_num']}")
                if scan.get("seq"):
                    bits.append(f"seq {scan['seq']}")
                if scan.get("gen") and scan.get("time") and abs(scan["gen"] - scan["time"]) > 30:
                    bits.append(f"made {rtime(v, scan['gen'], site)}")
                text("", [(" · ".join(bits), "faint")])
        else:
            row("", [("NOAA MRMS national mosaic" if width >= 46 else "NOAA MRMS mosaic", "lbl", None),
                     ("Data…", "act", "card:data", K("card:data"))], fit_keys=True)
        if st.get("file"):
            text("File", [(str(st["file"]).replace("\\", "/").rsplit("/", 1)[-1], "value"), ("  Esc goes back", "dim")])

    # -- Product (and the Elevation card for the products that have tilts)
    if site_mode:
        cur = ui.pane_value(v, pane, "product")
        cat = nexrad.category_of(cur)
        prod = nexrad.PRODUCT_BY_KEY[cur]

        def has(key):
            p = nexrad.PRODUCT_BY_KEY[key]
            if avail is None or p.level2:
                return True
            return any(a in avail for ids in p.tilts for a in ids)

        if not head("product", "Product", pane_note(), pane_note(prod.name), keys=K("product:next", "product:prev")):
            chips = []
            for c in nexrad.CATEGORIES:
                pick = cur if cur in c[2] else next((k for k in c[2] if has(k)), c[2][0])
                kind = "sel" if c is cat else ("opt" if any(has(k) for k in c[2]) else "na")
                chips.append((c[0], kind, f"product:{pick}"))
            row("Level 3", chips, grid=4)       # base, dual-pol, derived: a row each
            if len(cat[2]) > 1 and not prod.level2:
                row("↳" if not asc else ">", [(nexrad.VARIANT_NAMES.get(k, k), "sel" if k == cur else
                                               ("opt" if has(k) else "na"), f"product:{k}") for k in cat[2]])
            row("Level 2", [(nexrad.PRODUCT_BY_KEY[k].moment, "sel" if k == cur else "opt", f"product:{k}")
                            for k in nexrad.L2_PRODUCTS], keep=True, grid=4)
            el = (res.scan or {}).get("elevation") if res is not None and res.view.source == "site" else None
            text("", [(prod.name, "value")] + ([(f"  {el:.1f}° scan", "dim")] if el else []))
        tilt = ui.pane_value(v, pane, "tilt")
        if prod.level2:
            angles = list((res.l2 or {}).get("angles") or []) if res is not None and res.view.product == cur else []
            near = min(angles, key=lambda a: abs(a - tilt / 10.0)) if angles else tilt / 10.0
            if not head("tilt", "Elevation", pane_note("degrees"), pane_note(f"{near:.1f}°"),
                        keys="" if cw else rk["tilt"]):
                if angles:
                    row("Tilt", [(f"{a:.1f}", "sel" if a == near else "opt", f"tilt:{int(round(a * 10))}")
                                 for a in angles], grid=5, key=rk["tilt"] if cw else "")
                else:
                    text("Tilt", [(f"{tilt / 10.0:.1f}°  ", "value"), ("the volume's angles show once it loads", "dim")])
        elif len(prod.tilts) > 1:
            cur_t = min(tilt, len(prod.tilts) - 1)
            if not head("tilt", "Elevation", pane_note("degrees"), pane_note(nexrad.tilt_label(prod, cur_t)),
                        keys="" if cw else rk["tilt"]):
                def tilt_has(k):
                    return avail is None or any(a in avail for a in prod.tilts[k])
                row("Tilt", [(nexrad.tilt_label(prod, k).rstrip("°"),
                              "sel" if k == cur_t else ("opt" if tilt_has(k) else "na"), f"tilt:{k}")
                             for k in nexrad.SLOT_ORDER if k < len(prod.tilts)], grid=5, key=rk["tilt"] if cw else "")
    else:
        layer = st.get("layer") or "reflectivity"
        layers = (("reflectivity", "Reflectivity"), ("type", "Precip type"), ("radar+sat", "Radar+sat"),
                  ("satellite", "Satellite"))
        if not head("product", "Product", "", dict(layers).get(layer, layer), keys="" if cw else rk["layer"]):
            row("Layer", [(lab, "sel" if layer == key else "opt", f"layer:{key}") for key, lab in layers], grid=2,
                key=rk["layer"] if cw else "")

    # -- Loop: now or the archive, the loop's buttons, length and speed
    play = st.get("playing")
    n_fr = st.get("nframes") or 0
    at_end = st.get("frame") is None or st.get("frame") >= n_fr - 1
    archive = bool(st.get("archive"))
    when = when_text(st.get("atime")) + "Z" if archive and st.get("atime") else ""
    if not head("loop", "Loop", "looping" if play else "latest scan" if at_end and not archive else "looking back",
                ("Archive " + when if archive else "Live") + (" · looping" if play else ""),
                keys=K("time:back", "time:next")):
        row("View", [("Live", "opt" if archive else "sel", "archive:off"),
                     ("Archive", "sel" if archive else "opt", "archive:on")], key=rk["view"], pad=6)
        if archive:
            row("When", [(when or "--", "val", "archive:set"), ("Set…", "act", "archive:set", K("archive:set")),
                         ("Now", "act", "archive:now", K("archive:now"))], key=rk["when"])
            # earlier on the left, later on the right, each with its key
            row("", [("−1d" if not asc else "-1d", "act", "archive:-1d", K("archive:-1d")),
                     ("+1d", "act", "archive:+1d", K("archive:+1d")),
                     ("−1h" if not asc else "-1h", "act", "archive:-1h", K("atime:back")),
                     ("+1h", "act", "archive:+1h", K("atime:fwd")),
                     ("−10m" if not asc else "-10m", "act", "archive:-10m", K("archive:-10m")),
                     ("+10m", "act", "archive:+10m", K("archive:+10m"))], grid=2)
        row("Play", [("|◀" if not asc else "|<", "act", "time:begin"), (left, "act", "time:back"),
                     (("❚❚" if not asc else "||") if play else right, "sel" if play else "act", "time:play"),
                     (right, "act", "time:next"), ("▶|" if not asc else ">|", "act", "time:end")], key=rk["play"])
        speed = cfg.get("radar_loop_speed") or 5
        delay = (cfg.get("radar_loop_delay") if cfg.get("radar_loop_delay") is not None else 2500)
        for cap, kind, val, key in (("Length", "loop", loop_text(cfg.get("radar_loop_min") or 30), rk["length"]),
                                    ("Speed", "speed", f"{float(speed):g}", rk["speed"]),
                                    ("Pause", "delay", f"{float(delay) / 1000:g} s", rk["pause"]),
                                    ("Frames", "frames", str(cfg.get("radar_frames") or 20), rk["frames"])):
            row(cap, [(minus, "act", f"{kind}:-"), (val.center(6), "val", None), ("+", "act", f"{kind}:+")], pad=6,
                key=key)

    # -- Map: how the map and the radar on it are drawn, and the panes
    base = ui.pane_value(v, pane, "basemap")
    op = int(cfg.get("radar_opacity") or 90)
    rot = float(st.get("rot") or 0.0)
    panes = st.get("panes") or 1
    stacked = panes == 2 and on(cfg, "radar_pane_stack")
    if not head("map", "Map", pane_note(), " · ".join([BASEMAP_SHORT.get(base, base), f"{op}%"] +
                                                      ([f"{rot:.0f}°"] if rot else []) +
                                                      ([f"{panes} panes"] if panes > 1 else [])),
                keys=K("pane:next") if many else ""):
        row("Style", [(left, "act", "pbase:prev"), (BASEMAP_SHORT.get(base, base), "val", None),
                      (right, "act", "pbase:next")], key=rk["style"], pad=7)
        row("Opacity", [(minus, "act", "opacity:-"), (f"{op}%".center(6), "val", None), ("+", "act", "opacity:+"),
                        ("Smooth", "on" if smooth else "off", "toggle:smooth", K("toggle:smooth"))], pad=7,
            key=rk["opacity"])
        row("Turn", [("↺" if not asc else "<", "act", "rotate:left"), (f"{rot:.0f}°".center(6), "val", None),
                     ("↻" if not asc else ">", "act", "rotate:right"),
                     ("North up", "act" if rot else "dis", "rotate:north", K("rotate:north"))], pad=7, key=rk["turn"])
        row("Panes", [("1", "sel" if panes == 1 else "opt", "panes:1"), ("2", "sel" if panes == 2 and not stacked else "opt",
                                                                       "panes:2"),
                      ("2↕" if not asc else "2v", "sel" if stacked else "opt", "panes:2s"),
                      ("4", "sel" if panes == 4 else "opt", "panes:4")], key=rk["panes"], pad=7)

    # -- Layers: what's drawn over the radar, and the cards that list them
    lay = [("Tracks", "cells"), ("Past", "past"), ("Forecast", "fcst"), ("Warnings", "warnings"),
           ("Cities", "labels"), ("Temps", "temps"), ("Range", "range"), ("Sites", "sites"), ("Markers", "markers"),
           ("Placefiles", "placefiles")]
    lay = [(lab, key) for lab, key in lay if site_mode or key not in ("cells", "range", "past", "fcst")]
    n_on = sum(1 for _lab, key in lay if st.get(key, True))
    if not head("layers", "Layers", "", f"{n_on} of {len(lay)} on"):
        lkey = {"past": "tracks:cycle", "fcst": "tracks:cycle"}
        row("", [(lab, "on" if st.get(key, True) else "off", f"toggle:{key}", K(lkey.get(key, f"toggle:{key}")))
                 for lab, key in lay], full=True, grid=3)
        row("", [("Layers…", "act", "card:layers", K("card:layers")),
                 ("Placefiles…", "act", "card:placefiles", K("card:placefiles")),
                 ("Markers…", "act", "card:markers", K("card:markers"))], full=True)

    # -- Tools
    tools_on = [n_ for n_, ok in (("Inspect", st.get("inspect_on")), ("Crosshair", on(cfg, "radar_crosshair")),
                                  ("Follow GPS", on(cfg, "radar_follow_gps"))) if ok]
    if not head("tools", "Tools", "", " · ".join(tools_on)):
        row("", [("Inspect", "on" if st.get("inspect_on") else "off", "inspect", K("inspect")),
                 ("Crosshair", "on" if on(cfg, "radar_crosshair") else "off", "toggle:crosshair", K("toggle:crosshair")),
                 ("Follow GPS", "on" if on(cfg, "radar_follow_gps") else "off", "gps:follow", K("gps:follow"))],
            full=True, grid=3)
        row("", [("Copy lat/lon", "act", "copy", K("copy")), ("Open file…", "act", "open", K("open")),
                 ("Guide", "act", "guide", K("guide")), ("Info…", "act", "info", K("info"))], full=True, even=True)
    return out, hits


BASEMAP_SHORT = {"classic": "Classic", "imagery": "Imagery", "topo": "Topo", "osm": "OpenStreetMap", "plain": "Plain",
                 "custom": "Custom"}


def radar_sidebar(m, v, res, side_w, inspect, F, loc, height=None, main_res=None, results=None):
    """The radar's sidebar as cards `side_w` wide: the toolbox, then what's under the
    cursor, storm cells, alerts in view and the nowcast, each of them rolling up into its
    title bar like the toolbox's. Its click targets go in st["_side_hits"] as (row, x0, x1,
    action), rows and columns those of the cards."""
    st = v.radar_state
    span = st.get("span") or 120
    sw = side_w - 2                     # built two cells narrower: the cards' edges take them
    side, hits = toolbox(v, m, res, sw, loc, compact=bool(height) and height < 56)
    site_mode = res is not None and res.view.source == "site"
    shut = ui.rolled_sections(v.cfg)

    def head(sid, title, note="", summary=None, keys=""):
        """A card's title bar (see toolbox): True when the card is rolled up."""
        rolled = sid in shut
        hits.append((len(side), 0, sw, f"fold:{sid}"))
        side.append(ui.section(title, sw, (note if summary is None else summary) if rolled else note, roll=rolled,
                               keys=keys))
        return rolled

    if inspect is not None and res is not None:
        if not head("inspect", "Inspect", "x or Esc to stop" if st.get("inspect_on") else "click the map", ""):
            side.extend(inspect_lines(res, inspect, F, sw, v))
    hover = st.get("hover")
    hres = res
    if results and st.get("hover_pane") is not None and st["hover_pane"] < len(results):
        hres = results[st["hover_pane"]] or res
    if hover is not None and hres is not None and hover != inspect and \
            str(v.cfg.get("radar_hover_where") or "sidebar") in ("sidebar", "both"):
        if not head("mouse", "Under the mouse"):
            side.extend(site_hover_lines(v, st.get("hover_site"), sw) + inspect_lines(hres, hover, F, sw, v))
    cells_at = cells_rows = None
    if site_mode and res.view.cells:
        note = f"{len(res.cells)} tracked" if res.cells else ""
        if res.tvs:
            note += (" · " if note else "") + f"{len(res.tvs)} TVS"
        if not head("cells", "Storm cells", f"{len(res.cells)} tracked" if res.cells else "", note or "none"):
            if res.cells:
                cells_rows = storm_rows(res, F, sw)
                cells_at = len(side)
                side += cells_rows
            else:
                side.append([("  No storm cells tracked.", "good")])
            if res.tvs:
                side.append(clip([("  ▼ ", "bad"), (f"{len(res.tvs)} tornado vortex signature"
                                                      f"{'s' if len(res.tvs) != 1 else ''}", "bad")], sw))
            if res.meso:
                strong = [x for x in res.meso if "weak" not in x["kind"]]
                side.append(clip([("  ◎ ", "warn"), (f"{len(res.meso)} mesocyclone detection"
                                                      f"{'s' if len(res.meso) != 1 else ''}"
                                                      + (f" ({len(strong)} strong)" if strong else ""), "warn")], sw))
    # alerts in view: click one to go there
    from .alerts import rings_center, threat_text
    area = [a for a in m.get("area_alerts") or [] if a.get("rings") and a.get("dist") is not None
            and a["dist"] <= span * 0.75]
    warns = area or [w for w in m.get("sbw") or [] if w.get("dist") is not None and w["dist"] <= span * 0.7]
    # where each goes, for the key that steps through them (it works with the card rolled up too)
    gos = []
    for w in warns:
        c = rings_center(w["rings"]) if w.get("rings") else None
        if c:
            name = (w.get("event") if area else w.get("name")) or "Alert"
            where = "covers you" if (w.get("in_zip") or w.get("inside")) else \
                f"{F.dist(w['dist'])} {compass(w.get('bearing'))}"
            gos.append((f"go:{c[0]:.4f},{c[1]:.4f}", f"{name}, {where}"))
    st["_alert_gos"] = gos
    if not head("alerts", "Alerts in view", "click to go" if warns else "", f"{len(warns)} in view" if warns else "none",
                keys=row_key(v, "alert:next") if gos else ""):
        if warns:
            for w in warns[:8]:
                if area:
                    rgb, name, tag = w["rgb"], w["event"].replace(" Warning", ""), threat_text(w)
                    c = rings_center(w["rings"])
                    inside = w.get("in_zip") or w.get("inside")
                    exp = w.get("end")
                else:
                    from .radar import warning_style
                    rgb, _f, _x, tag = warning_style(w)
                    name = w["name"].replace(" Warning", "")
                    c = rings_center(w["rings"]) if w.get("rings") else None
                    inside = w.get("inside")
                    exp = w.get("expire")
                where = "covers you" if inside else f"{F.dist(w['dist'])} {compass(w.get('bearing'))}"
                line = clip([("  ▌", ("rgb", rgb, None, "b")), (name, "value"), (f"  {where}", "bad" if inside else "dim")],
                            sw)
                if c:
                    hits.append((len(side), 0, sw, f"go:{c[0]:.4f},{c[1]:.4f}"))
                side.append(line)
                sub = (f"until {F.time(exp)}" if exp else "") + (f" · {tag}" if tag else "")
                if sub:
                    side.append(clip([("    " + sub, "bad" if "OBSERVED" in tag or "EMERGENCY" in tag else "faint")], sw))
        else:
            side.append([("  none", "good")])
        lines, hh = ui.buttons([("All alerts…", "act", "card:alerts", row_key(v, "card:alerts"))], sw - 1,
                               ascii_only=v.ascii)
        hits.extend((len(side) + r, x0, x1, a) for r, x0, x1, a in hh)
        side.extend(lines)
    if not head("nowcast", "Nowcast", "estimate", ""):
        if res and res.analysis:
            for txt, sty in summary_lines(res, F):
                side += wrap(txt, sw, sty, 2)
        elif v.radar is not None and v.radar.busy():
            side.append([("  " + (v.radar.status or "Loading radar…"), "dim")])
        elif v.radar is None:
            side.append([("  The radar needs Pillow.", "warn")])
        elif site_mode and res.product is not None and res.product.key not in ("ref", "cr"):
            side.append([("  Shown with reflectivity (REF).", "dim")])
        else:
            side.append([("  " + (v.radar.last_error or "No radar data yet."), "warn" if v.radar.last_error else "dim")])
        if res and res.notes:
            side.append([])
            for n_ in res.notes[:3]:
                side += wrap(n_, sw, "warn", 2)
    over = len(side) + sum(isinstance(ln, ui.Head) for ln in side) - (height or 10 ** 6)
    if over > 0 and cells_rows and len(cells_rows) > 3:
        # the most threatening cells (they're sorted that way) and a count of the rest
        keep = max(3, len(cells_rows) - over - 1)
        if keep < len(cells_rows):
            more = [clip([(f"  + {len(cells_rows) - keep} more on the map", "dim")], sw)]
            side = side[:cells_at + keep] + more + side[cells_at + len(cells_rows):]
            hits = [(r if r < cells_at else r - (len(cells_rows) - keep - 1), x0, x1, a) for r, x0, x1, a in hits]
    # as cards: a row moves down by the cards above it; a button keeps its column (it loses
    # its two-cell indent and the card's edge puts two cells back)
    side, where = ui.cardify(side, side_w, v.ascii)
    st["_side_hits"] = [(where[r], x0, x1, a) for r, x0, x1, a in hits if r < len(where)]
    return side


# ----------------------------------------------------------------------------
# 5 Stations
# ----------------------------------------------------------------------------

STATION_COLS = [
    ("flag", "", 2, "l", 0),
    ("dist", "Dist", 7, "r", 0),
    ("id", "Station", 8, "l", 1),
    ("name", "Name", 22, "l", 0),
    ("net", "Type", 6, "l", 3),
    ("temp", "Temp", 4, "r", 0),
    ("dew", "Dew", 4, "r", 4),
    ("rh", "Hum", 4, "r", 2),
    ("wind", "Wind {wind}", 10, "l", 1),
    ("gust", "Gust", 4, "r", 5),
    ("press", "{press}", 6, "r", 6),
    ("pcp", "Pcp {precip}", 6, "r", 5),
    ("age", "Age", 4, "r", 2),
]

FILTERS = ["weather", "all", "zip"]
SORTS = ["distance", "temp", "name", "age"]


def station_rows(m, v):
    st = m.get("stations") or {}
    lst = list(st.get("list") or [])
    f = v.sel.get("st_filter", "weather")
    if f == "weather":
        lst = [s for s in lst if s.get("has_met")]
    elif f == "zip":
        lst = [s for s in lst if s.get("in_zip")]
    srt = v.sel.get("st_sort", "distance")
    if srt == "temp":
        lst.sort(key=lambda s: -((s.get("obs") or {}).get("temp") if (s.get("obs") or {}).get("temp") is not None else -999))
    elif srt == "name":
        lst.sort(key=lambda s: s["name"].lower())
    elif srt == "age":
        lst.sort(key=lambda s: s["age"] if s.get("age") is not None else 9e9)
    else:
        lst.sort(key=lambda s: (not s.get("has_met"), s["dist"]))
    return lst


def sky_weather(o):
    """A report's sky and weather in words, each said once: "Overcast; light rain; mist"
    (its description or sky first, then any weather that doesn't already say)."""
    parts = []
    for text in [o.get("sky") or o.get("desc")] + (o.get("wx") or "").split("; "):
        text = (text or "").strip()
        if text and not any(text.lower() in p.lower() for p in parts):
            parts.append(text)
    return "; ".join(parts)


def station_detail(s, m, v, W):
    F = v.fmt
    o = s.get("obs") or {}
    L = []
    flags = []
    if s.get("primary"):
        flags.append(("★ used for current conditions", "accent"))
    if s.get("in_zip"):
        flags.append(("✓ inside your ZIP code", "good"))
    L.append([("  " + s["name"], "value")])
    L.append(clip([("  ", "text"), (f"{s['id']}  ·  {s['net_long']}", "dim")], W))
    if flags:
        L.append([("  ", "text")] + [x for f in flags for x in (f, ("   ", "text"))])
    L.append(clip([("  ", "text"), (f"{F.dist(s['dist'], digits=1)} {compass(s.get('bearing'))} of the ZIP center"
                                     + (f", elevation {F.height(s['elev'])}" if s.get("elev") is not None else ""), "dim")], W))
    L.append([])
    if not s.get("has_met"):
        L += wrap("This site doesn't report weather (it's probably a river or lake gauge, or it hasn't reported "
                  "recently).", W, "dim", 2)
    pairs = [
        ("Observed", f"{F.time(o.get('t'))}  ({F.age(o.get('t'))} ago)" if o.get("t") else "--",
         "warn" if s.get("stale") else "value"),
        ("Temperature", F.t(o.get("temp"), True), temp_style(o.get("temp"))) if o.get("temp") is not None else None,
        ("Feels like", F.t(o.get("feels"), True), temp_style(o.get("feels"))) if o.get("feels") is not None else None,
        ("Dew point", [(F.t(o.get("dew"), True), "value"), ("  " + comfort(o.get("dew"))[0], comfort(o.get("dew"))[1])])
        if o.get("dew") is not None else None,
        ("Humidity", F.pct(o.get("rh"))) if o.get("rh") is not None else None,
        ("Wind", wind_text(F, o.get("wind_deg"), o.get("wind")), wind_style(o.get("wind"))) if o.get("wind") is not None else None,
        ("Gusts", F.wind(o.get("gust"))) if o.get("gust") else None,
        ("Peak gust today", F.wind(o.get("max_gust"))) if o.get("max_gust") else None,
        ("Pressure", F.press(o.get("press"))) if o.get("press") is not None else None,
        ("Visibility", F.vis(o.get("vis"))) if o.get("vis") is not None else None,
        ("Precip, 1 hr", F.precip(o.get("p1"))) if o.get("p1") is not None else None,
        ("Precip today", F.precip(o.get("pday"))) if o.get("pday") is not None else None,
        ("High / low today", f"{F.t(o.get('hi'))} / {F.t(o.get('lo'))}") if o.get("hi") is not None else None,
        ("Snow depth", F.precip(o.get("snowd"))) if o.get("snowd") else None,
        ("Sky / weather", sky_weather(o)) if sky_weather(o) else None,
        ("Data from", "NWS API" if s.get("src") == "NWS" else "Iowa Environmental Mesonet"),
    ]
    L += kv_grid([p for p in pairs if p], W, label_w=17, max_cols=1 if W < 70 else 2)
    if o.get("raw"):
        L.append([])
        L += labeled_wrap("Raw report", o["raw"], W, lw=12, style="dim")
    hist = m.get("_hist", {}).get(s["id"])
    if hist is not None:
        now = time.time()
        start, end = last_day(now)
        n = sum(1 for r in hist if r.get("t") is not None and start <= r["t"] < end)
        L.append(ui.section("Last 24 hours", note=f"{n} report{'' if n == 1 else 's'}"))
        L += last_day_charts(hist, F, W, now, v, s.get("id") or "")
        L.append([])
        for r in hist[:8]:
            L.append(clip([("  " + F.time(r["t"]).rjust(8), "label"), (F.t(r["temp"]).rjust(5), temp_style(r["temp"])),
                           ("  " + wind_text(F, r["wind_deg"], r["wind"], True).ljust(12), "text"),
                           ("  " + (r["desc"] or ""), "dim")], W))
    elif s.get("src") == "NWS" or s.get("id"):
        L.append([])
        L.append([("  Loading the last 24 hours…", "dim")])
    return L


def last_day(now):
    """The 24 hours the Stations chart shows, (start, end): to the next ten-minute mark
    after `now`, so its hour bars move on as the reports come in (they're asked for every
    ten minutes), not at every redraw, and the last one always holds the last hour."""
    end = (int(now) // 600 + 1) * 600
    return end - 86400, end


def last_day_charts(hist, F, width, now, v=None, sid=""):
    """A station's last 24 hours as solid bar charts, an hour a bar, the last one ending
    now (last_day): the temperature, the strongest wind and the pressure, the times along
    the bottom where they fall, the ranges in a line under them. An hour without reports
    stays empty. Where the terminal draws pictures, each chart's bars are one, every bar
    outlined in a darker shade of its color; elsewhere they're text, a sliver apart."""
    start, end = last_day(now)
    bins = [[] for _ in range(24)]
    for r in hist:
        t = r.get("t")
        if t is not None and start <= t < end:
            bins[int((t - start) // 3600)].append(r)

    def each(key, pick):
        out = []
        for rows in bins:
            xs = [r[key] for r in rows if r.get(key) is not None]
            out.append(pick(xs) if xs else None)
        return out

    def mean(xs):
        return sum(xs) / len(xs)

    temps, winds, press = each("temp", mean), each("wind", max), each("press", mean)
    charts = [(name, vals) for name, vals in (("Temp", temps), ("Wind", winds), ("Press", press))
              if sum(1 for x in vals if x is not None) >= 2]
    if not charts:
        return []
    w = width - 2
    gutter = 7
    slot = max(1, (w - gutter) // len(bins))
    pictures = v is not None and v.images.pixels and gfx.HAVE_PIL

    def times():
        """The line under the last chart: the times where they fall, Now at the end."""
        row, at = [(" " * gutter, "text")], 0
        for c, text in ui.span_labels(start, end, F, slot):
            row += [(" " * (c - at), "text"), (text, "dim")]
            at = c + len(text)
        return row

    def bars(name, vals, height, lo, hi, style, tops, last):
        plot = None
        if pictures:
            from .charts import bars_image
            colors = [v.theme.spec(style(x) if callable(style) else style[i] if isinstance(style, list) else style)[0]
                      if x is not None else (0, 0, 0) for i, x in enumerate(vals)]
            back = v.theme.rgb("card_bg")
            # a value whose bar stays under the picture's top can't have its text over the
            # picture (the row over it is the bar's own): the picture draws that text
            span = (hi - lo) or 1.0
            inside = tuple((i, text, colors[i]) for i, text in enumerate(tops or [])
                           if text and vals[i] is not None
                           and math.ceil(max(0.0, min(1.0, (vals[i] - lo) / span)) * height - 1e-9) < height)
            key = f"sthist:{sid}:{name}:{end}:{hash(tuple(vals))}:{hash(inside)}:{v.theme.name}:{back}"
            plot = v.images.block(f"sthist{name}", key, slot * len(bins), height,
                                  lambda mode, pw, ph: bars_image(vals, lo, hi, colors, pw, ph, back,
                                                                  cols=slot * len(bins), rows=height, tops=inside)
                                  if mode == "pixels" else None, back=back)
        lines = bar_chart(vals, w, height, lo=lo, hi=hi, style=style, tops=tops, gutter=gutter, title=name,
                          base=last, plot=plot)
        return lines + [times()] if last and lines else lines
    out, notes = [], []
    for k, (name, vals) in enumerate(charts):
        last = k == len(charts) - 1
        nums = [x for x in vals if x is not None]
        if out:
            out.append([])                      # a row between the charts
        if name == "Temp":
            shown = [F.tv(x) for x in vals]
            hi = max(x for x in shown if x is not None)
            span = max(hi - min(x for x in shown if x is not None), 8.0 if F.imp else 5.0)
            i_hi, i_lo = shown.index(hi), shown.index(min(x for x in shown if x is not None))
            out += bars(name, shown, 5, hi - span * 1.25, hi, [temp_style(x) for x in vals],
                        [F.t(x) if i in (i_hi, i_lo) else "" for i, x in enumerate(vals)], last)
            notes.append(f"{F.t(min(nums))} to {F.t(max(nums))}")
        elif name == "Wind":
            top = max(nums)
            i_hi = vals.index(top)
            out += bars(name, vals, 4, 0, max(5.0, top),
                        lambda x: wind_style(x) if wind_style(x) != "text" else "label",
                        [F.wind(x) if i == i_hi and x else "" for i, x in enumerate(vals)], last)
            notes.append(f"wind up to {F.wind(top)}")
        else:
            hi = max(nums)
            span = max(hi - min(nums), 3.0)
            # the bars stand on a floor under the day's lowest, so their heights alone say
            # little: the highest and the lowest carry their values, as the temperature's do
            i_hi, i_lo = vals.index(hi), vals.index(min(nums))
            out += bars(name, vals, 4, hi - span * 1.25, hi, "accent",
                        [F.press(x) if i in (i_hi, i_lo) else "" for i, x in enumerate(vals)], last)
            first_p = next(x for x in vals if x is not None)
            notes.append(f"pressure {F.press_delta(nums[-1] - first_p)}")
    out = [[("  ", "text")] + ln if ln else [] for ln in out]
    return out + wrap(" · ".join(notes), width, "dim", 2)


def render_stations(m, v, W, H, printing=False):
    F = v.fmt
    st = m.get("stations") or {}
    zc = m.get("zcta") or {}
    loc = m.get("loc") or {}
    if not st.get("list"):
        notes, off = m.get("notes") or {}, m.get("off") or {}
        why = notes.get("stations") or off.get("stations")
        if why:
            L = [[("  Not available here: ", "dim"), (why.rstrip(".") + ".", "text")]]
        elif m["errors"].get("stations"):
            L = [[("  The station feed isn't available right now.", "dim")]]
        elif st.get("list") is not None and st.get("radius"):
            L = [[(f"  No weather stations reported within {F.dist(st.get('radius'))}. "
                   "Raise the radius with + on this screen.", "dim")]]
        else:
            L = [[("  Gathering the live station feed…", "dim")]]
        L += ui.error_lines(m, ("stations", "iem_currents"), W)
        return {"lines": L}
    wide = W >= 140 and not printing
    side_w = max(48, min(64, W // 3)) if wide else 0
    main_w = W - side_w - 1 if side_w else W
    rows = station_rows(m, v)
    sel = max(0, min(v.sel.get("stations", 0), len(rows) - 1)) if rows else 0
    zipc = loc.get("zip") or ""
    cw = main_w - 2                  # lines are built with the usual indent; the cards' edges take it
    L = [ui.section("Live station feed",
                    note=f"{len(st['list'])} sites within {F.dist(st.get('radius'))} of "
                         f"{('ZIP ' if zipc.isdigit() else '') + zipc if zipc else 'your location'}" +
                         (f", {st.get('in_zip')} inside the ZIP" if zc.get("rings") else ""))]
    sm = st.get("summary") or {}
    if sm.get("n"):
        line = [("  ", "text"), (f"{sm['n']} reporting now: ", "label"),
                (F.t(sm["min"]), temp_style(sm["min"])), (" to ", "dim"), (F.t(sm["max"]), temp_style(sm["max"])),
                (f", average {F.t(sm['avg'])}", "dim")]
        if sm.get("warm"):
            line += [("   warmest ", "label"), (f"{sm['warm']['name'][:18]}", "text")]
        if sm.get("windiest"):
            wo = sm["windiest"]["obs"]
            line += [("   windiest ", "label"), (f"{sm['windiest']['name'][:18]} {F.wind(wo.get('gust') or wo.get('wind'))}", "text")]
        L.append(clip(line, cw))
    nets = st.get("nets") or {}
    if nets:
        L.append(clip([("  ", "text"), ("Networks: " + ", ".join(f"{k} {n}" for k, n in sorted(nets.items(), key=lambda x: -x[1])), "dim"),
                       (f"   updated {F.age(st.get('ts'))} ago" if st.get("ts") else "", "dim")], cw))
    L.append(clip([("  ", "text"), ("f", "accent"), (f" filter: {v.sel.get('st_filter', 'weather')}   ", "dim"),
                   ("o", "accent"), (f" sort: {v.sel.get('st_sort', 'distance')}   ", "dim"),
                   ("+/-", "accent"), (" radius   ", "dim"), ("Enter", "accent"), (" use for current conditions   ", "dim"),
                   ("★", "accent"), (" current  ", "dim"), ("✓", "good"), (" in ZIP", "dim")], cw))
    # the table in a card of its own; its rows keep the column the ▸ marker goes in
    L.append(ui.section("Stations", note=f"{len(rows)} shown · ↑ ↓ pick one" if not printing else "", indent=0))
    cols = fit_columns(unit_cols(STATION_COLS, F), main_w - 4, "name", 34)
    L.append(table_header(cols))
    L.append([("  " + "─" * table_width(cols), "faint")])
    sticky = len(L)
    cursor = None
    rowmap = {}
    if not rows:
        L.append([("  No stations match this filter. Press f to change it.", "dim")])
    for i, s in enumerate(rows):
        o = s.get("obs") or {}
        flag = "★" if s.get("primary") else "✓" if s.get("in_zip") else " "
        dim = s.get("stale") or not s.get("has_met")
        pcp = o.get("pday") if o.get("pday") is not None else o.get("p1")
        cells = {
            "flag": (flag, "accent" if s.get("primary") else "good"),
            "dist": (f"{F.dist(s['dist'], False, 1)} {compass(s.get('bearing'))}", "dim"),
            "id": (s["id"], "label"),
            "name": (s["name"], "dim" if dim else "text"),
            "net": (s["net"], "dim"),
            "temp": (F.t(o.get("temp")), "dim" if dim else temp_style(o.get("temp"))),
            "dew": (F.t(o.get("dew")), comfort(o.get("dew"))[1] if not dim else "dim"),
            "rh": (F.pct(o.get("rh")), "text" if not dim else "dim"),
            "wind": (wind_text(F, o.get("wind_deg"), o.get("wind"), False), wind_style(o.get("wind")) if not dim else "dim"),
            "gust": (F.wind(o.get("gust"), False) if o.get("gust") else "", wind_style(o.get("gust"))),
            "press": (F.press(o.get("press"), False), "text" if not dim else "dim"),
            "pcp": (F.precip(pcp, False) if pcp is not None else "", "rain" if pcp else "dim"),
            "age": (F.age(o.get("t")) if o.get("t") else "--", "warn" if s.get("stale") else "dim"),
        }
        chosen = i == sel and not printing
        line = table_row(cols, cells, prefix=("▸ " if chosen else "  ", "accent"))
        if chosen:
            line = [line[0]] + restyle(line[1:], "sel")
            cursor = len(L)
        else:
            line = ui.zebra(line, main_w - 4, len(rowmap))
        rowmap[len(L)] = i
        L.append(line)
    feed = [s_ for s_ in st["list"] if (s_.get("obs") or {}).get("t") and s_.get("has_met")]
    feed.sort(key=lambda s_: -s_["obs"]["t"])
    room = H - len(L) - 6
    if feed and room >= 4 and not printing:
        L.append(ui.section("Latest reports", note="newest first, refreshed every few minutes while this screen is open"))
        for k, s_ in enumerate(feed[:room]):
            o = s_["obs"]
            L.append(ui.zebra(clip([("  " + F.time(o["t"]).rjust(8), "label"), ("  " + s_["id"].ljust(7), "accent"),
                                    (" " + s_["name"][:26].ljust(27), "text"), (F.t(o.get("temp")).rjust(4), temp_style(o.get("temp"))),
                                    ("  " + wind_text(F, o.get("wind_deg"), o.get("wind"), True).ljust(12),
                                     wind_style(o.get("wind"))),
                                    (f"  {F.pct(o.get('rh'))} RH" if o.get("rh") is not None else "", "dim"),
                                    (f"  {s_['net']}", "dim")], cw), cw, k))
    nets = {}
    for s_ in st["list"]:
        if s_.get("net") and s_.get("net_long"):
            nets.setdefault(s_["net"], [s_["net_long"], 0])[1] += 1
    L.append(ui.section("Station networks", note="who runs the stations on this list"))
    if nets and not printing and H - len(L) - 6 >= min(len(nets), 4) + 2:
        for net, (long_, n) in sorted(nets.items(), key=lambda x: -x[1][1])[:max(1, H - len(L) - 6)]:
            L.append(clip([("  " + net.ljust(9), "accent"), (f"{n:>3}  ", "label"), (long_, "text")], cw))
        L.append([])
    L += wrap("Sources: NWS API (airport ASOS/AWOS, citizen CWOP stations, MesoWest partners) and the Iowa "
              "Environmental Mesonet (state DOT road sensors, co-op observers, river gauges, soil and climate "
              "networks). Stations inside the ZIP use the Census ZIP Code Tabulation Area outline.", cw, "dim")
    errs = ui.error_lines(m, ("stations", "iem_currents", "zcta"), main_w)
    out = ui.recard({"lines": L, "sticky": sticky, "cursor": cursor, "rowmap": rowmap}, main_w, v.ascii)
    out["lines"] += errs
    if rows and not printing:
        s = rows[sel]
        if s.get("id") and v.store is not None:
            v.store.request_history(s["id"])
            raw = v.store.get(f"hist:{s['id']}")
            if raw is not None:
                m.setdefault("_hist", {})[s["id"]] = build_station_history(raw)
        title = f"{s['id']}  {s['name']}"
        if side_w:
            sw = side_w - 2
            det = [ui.section("Selected station", sw)] + station_detail(s, m, v, sw)
            mh = min(16, side_w // 3, H - len(det) - 5)     # the map takes what the details leave
            if v.radar is not None and v.gmode != "ascii" and mh >= 8:
                span = max(15, int((st.get("radius") or 10) * 2.5))
                lines, _res = ui.radar_block(v, m, side_w - 4, mh, slot="stationmap", mini=True, span=span)
                det = [ui.section("Station map", sw, f"{F.dist(span)} across")] + [[("  ", "text")] + ln for ln in lines] + det
            out["side"], out["side_w"] = ui.cardify(det, side_w, v.ascii)[0], side_w
        else:
            out["footer_title"] = title
            out["footer"] = station_detail(s, m, v, W - 2)
    return out
