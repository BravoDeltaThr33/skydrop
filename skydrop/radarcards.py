"""Cards over the Radar screen (and Settings > Radar): radar sites, layers, alerts, placefiles,
markers, the radar data behind the picture, keys, color tables, warning colors and the GPS.

Each card is a list: the arrows, the wheel or a click pick a row, enter (or a second click)
does its main thing, letters do the rest, / finds, esc closes. What a card changes is saved
at once."""

import os
import re
import threading
import time

from . import nexrad, palettes
from .config import on
from .term import (KEY_BACKSPACE, KEY_BTAB, KEY_DOWN, KEY_END, KEY_ENTER, KEY_ESC, KEY_HOME, KEY_LEFT, KEY_NPAGE,
                   KEY_PPAGE, KEY_RIGHT, KEY_UP, Paste)
from .text import corners, wrap

ENTER_KEYS = (KEY_ENTER, "\r", "\n")


def _rgb_hex(c):
    return "#%02x%02x%02x" % tuple(int(x) for x in c[:3])


def dist_text(app, miles):
    """A distance in the radar's unit (Settings > Radar > Units)."""
    if miles is None:
        return "--"
    unit = str(app.cfg.get("radar_unit_dist") or "auto")
    if unit == "km" or (unit == "auto" and not app.fmt.imp):
        return f"{miles * 1.609344:.0f} km"
    if unit == "nm":
        return f"{miles / 1.150779:.0f} nm"
    return f"{miles:.0f} mi"


def time_text(app, t, date=False):
    """A time as radar times are shown (Settings > Radar > Time)."""
    from . import ui
    from .radar import clock_text
    if not t:
        return "--"
    zone = ui.radar_zone(app)
    out = clock_text(t, zone, ui.radar_clock(app))
    if date == "auto":
        date = abs(t - time.time()) > 16 * 3600
    if date:
        import datetime as _dt
        from .radar import zone as _zone
        d = _dt.datetime.fromtimestamp(t, _zone(zone)) if zone else _dt.datetime.fromtimestamp(t)
        out = d.strftime("%b %d ").replace(" 0", " ") + out
    return out


def compass16(deg):
    if deg is None:
        return ""
    return ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW",
            "NNW"][int((deg % 360) / 22.5 + 0.5) % 16]


class ListCard:
    """A list in a box: rows to pick, a few lines about the picked row, its keys, and a line
    to type into when a card asks for something."""

    title = ""
    width = 80
    find_ok = True            # / finds

    def __init__(self, app, holder="app"):
        self.app = app
        self.holder = holder
        self.cursor = 0
        self.offset = 0
        self.find = ""
        self.finding = False
        self.edit = None          # {"label", "text", "done"}: a line being typed
        self.note = ""
        self.box = None           # (top, left, height, width) from the last draw
        self.hits = []            # (y, x0, x1, action) from the last draw
        self.buttons = set()      # (y, x0, x1) of those that are the keys along the foot: they blink
        self.last_click = None
        self.armed = None         # a key pressed once that wants pressing again (remove)

    # -- what a card fills in ------------------------------------------------------------
    def rows(self):
        """[{"cells": [(text, style)], "find": text, ...}] (the card's own fields ride along)."""
        return []

    def head(self):
        """Column headings over the rows, or None."""
        return None

    def detail(self, row):
        """Lines about the picked row: [[(text, style)]] or plain strings (wrapped)."""
        return []

    def keys(self, row):
        """The keys for the picked row: [(label, what, key sent by a click)]."""
        return []

    def enter(self, row):
        pass

    def act(self, k, row):
        """A key the list didn't take: True if the card used it."""
        return False

    def empty_text(self):
        return "Nothing to list."

    # -- the holder -------------------------------------------------------------------------
    def close(self):
        if self.holder == "settings":
            self.app.settings.card = None
        else:
            self.app.card = None
        self.app.settings.bump()

    def bump(self):
        self.app.settings.bump()

    def save(self, *keys):
        """Config keys this card changed: saved now (Settings shows the new values)."""
        self.app.save_cfg(*keys)

    def ask(self, label, text, done):
        self.edit = {"label": label, "text": str(text or ""), "done": done}

    def visible(self):
        rows = self.rows()
        if self.find:
            want = self.find.lower()
            rows = [r for r in rows if want in str(r.get("find") or "").lower()]
        return rows

    def picked(self):
        rows = self.visible()
        if not rows:
            return None
        self.cursor = max(0, min(len(rows) - 1, self.cursor))
        return rows[self.cursor]

    def move(self, n):
        rows = self.visible()
        self.cursor = max(0, min(max(0, len(rows) - 1), self.cursor + n))

    # -- keys ---------------------------------------------------------------------------------
    def key(self, k):
        if self.edit is not None:
            self._edit_key(k)
            self.bump()
            return True
        if isinstance(k, Paste):
            if self.finding:
                self.find += k.text.replace("\n", " ")
                self.cursor = 0
            self.bump()
            return True
        if self.finding:
            if k == KEY_ESC:
                self.finding, self.find = False, ""
            elif k in ENTER_KEYS:
                self.finding = False
            elif k == KEY_BACKSPACE or k in ("\x7f", "\x08"):
                self.find = self.find[:-1]
            elif isinstance(k, str) and len(k) == 1 and k.isprintable():
                self.find += k
                self.cursor = 0
            elif k in (KEY_UP, KEY_DOWN):
                self.move(-1 if k == KEY_UP else 1)
            self.bump()
            return True
        if not isinstance(k, str):
            return True
        if k != self.armed:
            self.armed = None
        moves = {KEY_DOWN: 1, "j": 1, KEY_UP: -1, "k": -1, KEY_NPAGE: 10, KEY_PPAGE: -10, KEY_HOME: -10 ** 6,
                 "g": -10 ** 6, KEY_END: 10 ** 6, "G": 10 ** 6, "\t": 1, KEY_BTAB: -1}
        if k in moves:
            self.move(moves[k])
            self.note = ""
            self.bump()
            return True
        if k == KEY_ESC:
            if self.find:
                self.find = ""
            else:
                self.close()
                return True
            self.bump()
            return True
        if k in ("q", "Q", KEY_BACKSPACE):
            self.close()
            return True
        if k == "/" and self.find_ok:
            self.finding, self.find = True, ""
            self.bump()
            return True
        row = self.picked()
        self.note = ""
        if k in ENTER_KEYS:
            if row is not None:
                self.enter(row)
        elif not self.act(k, row) and k not in (KEY_LEFT, KEY_RIGHT):
            pass
        self.bump()
        return True

    def _edit_key(self, k):
        e = self.edit
        if isinstance(k, Paste):
            e["text"] += k.text.replace("\n", " ").replace("\r", "")
        elif k == KEY_ESC:
            self.edit = None
        elif k in ENTER_KEYS:
            self.edit = None
            e["done"](e["text"].strip())
        elif k == KEY_BACKSPACE or k in ("\x7f", "\x08"):
            e["text"] = e["text"][:-1]
        elif k == "\x15":
            e["text"] = ""
        elif isinstance(k, str) and len(k) == 1 and k.isprintable():
            e["text"] += k

    def press_twice(self, k, what):
        """True on the second press of k (a removal asks once)."""
        if self.armed == k:
            self.armed = None
            return True
        self.armed = k
        self.note = f"Press {k} again to {what}."
        return False

    # -- the mouse ------------------------------------------------------------------------------
    def mouse(self, ev):
        if ev.kind in ("wheel_up", "wheel_down"):
            self.move(-3 if ev.kind == "wheel_up" else 3)
            self.bump()
            return True
        if ev.kind == "move":
            return None
        if ev.kind != "press" or ev.button != 0 or self.box is None:
            return True
        top, left, height, width = self.box
        if not (top <= ev.y < top + height and left <= ev.x < left + width):
            self.close()                   # a click outside closes the card
            return True
        for y, x0, x1, action in self.hits:
            if ev.y == y and x0 <= ev.x < x1:
                if (y, x0, x1) in self.buttons and hasattr(self.app, "click_blink"):
                    self.app.click_blink(y, x0, x1, self)      # a key along the foot blinks once
                action()
                break
        self.bump()
        return True

    def click_row(self, index):
        again = self.last_click == index and self.cursor == index
        self.last_click = index
        self.cursor = index
        self.note = ""
        if again:
            self.key(KEY_ENTER)

    # -- drawing --------------------------------------------------------------------------------
    def left_at(self, width, box_width):
        """The card's left edge: over the map and clear of the sidebar when it fits there,
        else in the middle of the screen."""
        side = (getattr(self.app, "layout", None) or {}).get("side_x") if self.holder == "app" else None
        if side and box_width + 2 <= side < width:
            return (side - box_width) // 2
        return max(0, (width - box_width) // 2)

    def draw(self, canvas, height, width):
        app = self.app
        th = app.theme
        asc = app.ascii
        hilite = th.rgb("hilite")
        seldim = ("rgb", th.rgb("dim"), hilite, "")
        selbar = ("rgb", th.rgb("title"), hilite, "b")
        border = "box"
        box_width = max(30, min(self.width, width - 2))
        inner = box_width - 4
        rows = self.visible()
        n = len(rows)
        self.cursor = max(0, min(n - 1, self.cursor)) if n else 0
        row = rows[self.cursor] if n else None

        def sel(style):
            if isinstance(style, tuple) and style and style[0] == "rgb":
                return ("rgb", style[1], hilite, style[3] if len(style) > 3 else "")
            return seldim if style in ("dim", "faint", "label", "btndis", "chipna", "box") else "sel"

        def pad(line, style):
            used = sum(len(t) for t, _s in line)
            if used < inner:
                line.append((" " * (inner - used), style))
            return line

        lines = []
        for i, r in enumerate(rows):
            chosen = i == self.cursor
            cells = [(t, sel(s)) for t, s in r["cells"]] if chosen else list(r["cells"])
            line = [("▌" if chosen else " ", selbar if chosen else "text")] + cells
            lines.append(pad(line, "sel" if chosen else "text"))
        if not lines:
            lines = [[("  " + (self.empty_text() if not self.find else f"Nothing matches “{self.find}”."), "dim")]]
        head = self.head()
        heads = [[(" ", "text")] + head] if head else []
        about = []
        for item in (self.detail(row) if row is not None else []):
            if isinstance(item, str):
                about += wrap(item, inner, "dim", 0)
            else:
                about.append(item)
        keys, line = [], []
        pairs = self.keys(row) if row is not None else []
        pairs = list(pairs) + ([("/", "find", "/")] if self.find_ok else []) + [("esc", "close", KEY_ESC)]
        key_spots = []
        for label, what, send in pairs:
            piece = len(label) + 1 + len(what) + (3 if line else 0)
            if line and sum(len(t) for t, _ in line) + piece > inner:
                keys.append(line)
                line = []
            if line:
                line.append(("   ", "dim"))
            x = sum(len(t) for t, _ in line)
            key_spots.append((len(keys), x, x + len(label) + 1 + len(what), send))
            line += [(label, "accent"), (" " + what, "dim")]
        keys.append(line)
        if self.edit is not None:
            text = self.edit["text"]
            label = self.edit["label"]
            room = max(4, inner - len(label) - 2)
            shown = text[-room:]
            keys = [[(label, "accent"), (" " + shown, "input"), (" ", "input")],
                    [("enter", "accent"), (" takes it   ", "dim"), ("esc", "accent"), (" gives up", "dim")]]
            key_spots = []
        elif self.finding:
            keys = [[("Find: ", "accent"), (self.find, "input"), (" ", "input")],
                    [("enter", "accent"), (" keeps it   ", "dim"), ("esc", "accent"), (" clears it", "dim")]]
            key_spots = []
        rule = [("─" * inner if not asc else "-" * inner, border)]
        room = height - 1 - 2
        tails = ([rule] + about + keys, [rule] + about[:3] + keys, [rule] + about[:1] + keys, about[:1] + keys,
                 keys, keys[-1:], [])
        avail = room - len(heads)
        tail = next((t for t in tails if min(len(lines), 3) + len(t) <= avail), [])
        view = max(1, min(avail - len(tail), len(lines)))
        offset = self.offset
        if self.cursor < offset:
            offset = self.cursor
        elif self.cursor >= offset + view:
            offset = self.cursor - view + 1
        offset = self.offset = max(0, min(offset, max(0, len(lines) - view)))
        box_height = len(heads) + view + len(tail) + 2
        top = max(0, (height - 1 - box_height) // 2)
        left = self.left_at(width, box_width)
        h_, v_ = ("-", "|") if asc else ("─", "│")
        tl, tr, bl, br = corners(asc)
        for r in range(box_height):
            canvas.put(top + r, left, [(" " * box_width, "text")])
        canvas.put(top, left, [(tl + h_ * (box_width - 2) + tr, border)])
        canvas.put(top + box_height - 1, left, [(bl + h_ * (box_width - 2) + br, border)])
        for r in range(1, box_height - 1):
            canvas.put(top + r, left, [(v_, border)])
            canvas.put(top + r, left + box_width - 1, [(v_, border)])
        title = f" {self.title} "
        if self.find and not self.finding:
            title += f"· “{self.find}” "
        canvas.put(top, left + 2, [(title[:max(0, box_width - 4)], "title")])
        note = self.note or self.status_text(n)
        if note:
            note = f" {note} "[:max(0, box_width - 6)]
            canvas.put(top + box_height - 1, left + box_width - 2 - len(note),
                       [(note, "accent" if self.note else "dim")])
        y = top + 1
        for ln in heads:
            canvas.put(y, left + 2, ln, inner)
            y += 1
        self.hits = []
        self.buttons = set()
        for r in range(view):
            index = offset + r
            if index < len(lines):
                canvas.put(y + r, left + 2, lines[index], inner)
                if n:
                    self.hits.append((y + r, left + 1, left + box_width - 1, lambda i=index: self.click_row(i)))
        total = len(lines)
        if total > view >= 3:
            span = max(1, int(view * view / total))
            pos = int(offset * (view - span) / max(1, total - view))
            for r in range(view):
                mark = ("#" if asc else "█") if pos <= r < pos + span else (":" if asc else "░")
                canvas.put(y + r, left + box_width - 2, [(mark, border)])
        ty = y + view
        for r, ln in enumerate(tail):
            canvas.put(ty + r, left + 2, ln, inner)
        # the keys line(s) at the foot are buttons too
        first_key = ty + len(tail) - len(keys) if tail and tail[-len(keys):] == keys else None
        if first_key is not None:
            for kl, x0, x1, send in key_spots:
                if send is not None:
                    self.hits.append((first_key + kl, left + 2 + x0, left + 2 + x1,
                                      lambda s=send: self.key(s)))
                    self.buttons.add((first_key + kl, left + 2 + x0, left + 2 + x1))
        if self.edit is not None or self.finding:
            ey = ty + len(tail) - 2
            text = (self.edit["text"] if self.edit is not None else self.find)
            label = (self.edit["label"] if self.edit is not None else "Find:")
            room = max(4, inner - len(label) - 2)
            if 0 <= ey < height:
                canvas.cursor = (ey, left + 2 + len(label) + (1 if self.edit is not None else 1) +
                                 min(len(text), room) - (0 if self.edit is not None else 1))
        self.box = (top, left, box_height, box_width)

    def status_text(self, n):
        return f"{n} shown" if self.find else ""


# ============================================================================================
# Radar sites
# ============================================================================================

class SitesCard(ListCard):
    title = "Radar sites"
    width = 84

    def __init__(self, app, holder="app"):
        super().__init__(app, holder)
        self.starred_only = False
        self.placed = False

    def presets(self):
        return [x.strip().upper() for x in str(self.app.cfg.get("radar_presets") or "").split(",") if x.strip()]

    def shown_site(self):
        app = self.app
        st = app.radar_state
        last = getattr(app, "last_radar", None)
        return st.get("site") or st.get("auto_site") or (last.view.site if last is not None and last.view.site
                                                         else None)

    def rows(self):
        app = self.app
        if app.radar is None:
            return []
        sites = app.radar.sites(block=False)
        lat, lon = app.radar_center()
        if lat is None or not sites:
            return []
        near = nexrad.nearest_sites(sites, lat, lon, n=len(sites), kind=None)
        stars = self.presets()
        # your starred radars first (nearest first), then every other one
        near = [s for s in near if s["id"] in stars] + [s for s in near if s["id"] not in stars]
        home = str(app.cfg.get("radar_home_site") or "").strip().upper()
        shown = self.shown_site()
        out = []
        for s in near:
            sid = s["id"]
            if self.starred_only and sid not in stars:
                continue
            tdwr = s.get("type") == "TDWR"
            name = str(s.get("name") or sid).title()
            marks = ("⌂" if sid == home else " ") + ("●" if sid == shown else " ")
            cells = [("★ " if sid in stars else "  ", "accent"), (f"{sid:<5}", "value"),
                     (f"{'TDWR' if tdwr else '88D':<5}", "dim"), (f"{name[:34]:<35}", "text"),
                     (f"{dist_text(app, s['dist']):>8}", "text"), (" " + marks, "accent")]
            out.append({"cells": cells, "find": f"{sid} {name} {'tdwr' if tdwr else 'wsr-88d nexrad'}", "site": s})
        if not self.placed and out:
            self.placed = True
            self.cursor = next((i for i, r in enumerate(out) if r["site"]["id"] == shown), 0)
        return out

    def head(self):
        return [("  ID   Kind Name", "label"), (" " * 26, "label"), ("Distance", "label"), ("  ⌂ home ● shown", "dim")]

    def empty_text(self):
        if self.starred_only:
            return "No starred radars: * stars the one picked."
        return "The radar list is still loading…"

    def detail(self, row):
        s = row["site"]
        from .util import bearing_deg
        app = self.app
        lat, lon = app.radar_center()
        b = bearing_deg(lat, lon, s["lat"], s["lon"]) if lat is not None else None
        elev = s.get("elev_m")
        bits = [f"{s['id']} · {'TDWR (airport radar)' if s.get('type') == 'TDWR' else 'WSR-88D (NEXRAD)'} · "
                f"{str(s.get('name') or '').title()}",
                f"{s['lat']:.3f}, {s['lon']:.3f}" + (f" · {elev * 3.28084:,.0f} ft up" if elev is not None else "")
                + (f" · {s['tz']}" if s.get("tz") else "") +
                f" · {dist_text(app, s['dist'])} {compass16(b)} of the map's center"]
        return [[(bits[0], "value")], [(bits[1], "dim")]]

    def keys(self, row):
        sid = row["site"]["id"]
        stars = self.presets()
        home = str(self.app.cfg.get("radar_home_site") or "").strip().upper()
        return [("enter", "show it", KEY_ENTER), ("c", "show it and center the map", "c"),
                ("*", "unstar" if sid in stars else "star", "*"),
                ("h", "not the home radar" if sid == home else "home radar", "h"),
                ("s", "every radar" if self.starred_only else "starred only", "s"), ("a", "Auto", "a")]

    def enter(self, row):
        app = self.app
        app.radar_site_step(row["site"]["id"], (app.model or {}).get("loc") or {})
        app.radar_state["frame"] = None
        if self.holder == "app":
            self.close()

    def act(self, k, row):
        app = self.app
        cfg = app.cfg
        if k == "s":
            self.starred_only = not self.starred_only
            self.cursor = 0
            return True
        if k == "a":
            app.radar_state["site"] = None
            app.radar_state["auto_site"] = None
            app.flash("Radar: Auto (the one nearest the map center)")
            self.close()
            return True
        if row is None:
            return False
        sid = row["site"]["id"]
        if k == "c":
            app.radar_state["lat"], app.radar_state["lon"] = row["site"]["lat"], row["site"]["lon"]
            self.enter(row)
            return True
        if k == "*":
            stars = self.presets()
            stars = [x for x in stars if x != sid] if sid in stars else stars + [sid]
            cfg["radar_presets"] = ",".join(stars)
            self.save("radar_presets")
            self.note = f"{sid} {'starred' if sid in stars else 'unstarred'}"
            # the starred ones head the list: the cursor goes with the radar
            self.cursor = next((i for i, r in enumerate(self.visible()) if r["site"]["id"] == sid), self.cursor)
            return True
        if k == "h":
            home = str(cfg.get("radar_home_site") or "").strip().upper()
            cfg["radar_home_site"] = "" if home == sid else sid
            self.save("radar_home_site")
            self.note = f"Home radar: {cfg['radar_home_site'] or 'the one nearest home'}"
            return True
        return False


# ============================================================================================
# Layers
# ============================================================================================

FIXED_LAYERS = ("legend", "map")
SWITCHES = {"labels": ("st", "labels"), "tracks": ("st", "cells"), "range": ("st", "range"), "sites": ("st", "sites"),
            "markers": ("st", "markers"), "wire": ("cfg", "radar_wireframe"), "watches": ("cfg", "radar_watches")}
LAYER_HELP = {
    "radar": "The radar colors themselves. Layers above it draw over the echoes.",
    "wire": "Thin outlines around each radar bin once a bin is 6 pixels or more across (site radar, pictures).",
    "watches": "Tornado and severe thunderstorm watches, with each one's motion.",
    "home": "The orange marker and the rings around it (the radar shown on site radar, home on the mosaic) "
            "and your ZIP code's outline.",
    "labels": "City names and station temperatures (the toolbox has a switch for each).",
    "range": "Rings every 50 km (about 30 miles) around the radar shown.",
    "tracks": "Storm tracks, hail, mesocyclone and tornado vortex symbols from the radar's own algorithms.",
    "sites": "Every radar site; click one to show it.",
    "markers": "Your markers (the Markers card).",
    "legend": "The color legend under the map.",
    "map": "The map: it is always at the bottom.",
}


class LayersCard(ListCard):
    title = "Layers"
    width = 76
    find_ok = False

    def entries(self):
        from . import placefile
        return placefile.entries(self.app.cfg)

    def order(self):
        """Every layer, top first, then the legend and the map."""
        from .radar import layer_order
        cfg = self.app.cfg
        saved = [x.strip() for x in str(cfg.get("radar_layer_order") or "").split(",") if x.strip()]
        keys = layer_order(saved, [e["url"] for e in self.entries()], on(cfg, "radar_labels_above"))
        return list(reversed(keys)) + list(FIXED_LAYERS)

    def name(self, key):
        from .radar import layer_name
        if key.startswith("pf:"):
            e = next((e for e in self.entries() if e["url"] == key[3:]), None)
            title = (e or {}).get("title") or ""
            if not title:
                title = layer_name(key, self.app.model or {})
            return "Placefile: " + (title if len(title) <= 40 else "…" + title[-39:])
        return layer_name(key)

    def switch(self, key):
        """(on, what it is) of the layer's own switch, or None when it has none."""
        app = self.app
        st, cfg = app.radar_state, app.cfg
        if key.startswith("warn:"):
            want = [x.strip().upper() for x in str(cfg.get("radar_warn_types") or "").split(",")]
            return (key[5:] in want) and bool(st.get("warnings", True)), "type"
        if key.startswith("pf:"):
            e = next((e for e in self.entries() if e["url"] == key[3:]), None)
            return bool(e and e["on"]) and bool(st.get("placefiles")), "pf"
        sw = SWITCHES.get(key)
        if sw is None:
            return None
        where, k = sw
        if where == "st":
            return bool(st.get(k)), "st"
        return on(cfg, k), "cfg"

    def panes_of(self, key):
        d = self.app.cfg.get("radar_layer_panes")
        return str(d.get(key, "1234")) if isinstance(d, dict) else "1234"

    def rows(self):
        n = self.app.radar_state.get("panes") or 1
        out = []
        for key in self.order():
            sw = self.switch(key)
            if sw is None:
                state = [("  —  ", "faint")]
            else:
                state = [(" on  ", "good") if sw[0] else (" off ", "dim")]
            panes = self.panes_of(key)
            chips = []
            for p in range(4):
                shown = str(p + 1) in panes
                chips.append((f" {p + 1}", ("good" if shown else "faint") if p < n else "faint"))
            fixed = key in FIXED_LAYERS
            name = self.name(key)
            cells = [("  " if fixed else "↕ ", "faint"), (f"{name[:44]:<45}", "text" if not fixed else "dim")] + \
                state + [(" ", "text")] + chips
            out.append({"cells": cells, "key": key})
        return out

    def head(self):
        return [("   Layer (the top one draws over the rest)", "label"), (" " * 4, "label"), ("Switch", "label"),
                ("  Panes", "label")]

    def detail(self, row):
        key = row["key"]
        if key.startswith("warn:"):
            text = (f"{self.name(key)}: outlines in their impact colors (the Warning colors card). Switching it here "
                    "changes Settings > Radar > Warnings.")
        elif key.startswith("pf:"):
            text = f"{key[3:]}  (the Placefiles card adds, removes and orders placefiles)"
        else:
            text = LAYER_HELP.get(key, "")
        n = self.app.radar_state.get("panes") or 1
        if n > 1:
            text += f" 1 to {n} show or hide it in that pane."
        return [text]

    def keys(self, row):
        key = row["key"]
        out = []
        if key not in FIXED_LAYERS or key == "legend":
            out.append(("enter", "on / off" if self.switch(key) is not None else "every pane on / off", KEY_ENTER))
        out.append(("1-4", "in a pane", None))
        if key not in FIXED_LAYERS:
            out += [("K J", "up / down", None), ("t b", "top / bottom", None)]
        out.append(("R", "the standard order", "R"))
        return out

    # -- changes --------------------------------------------------------------------------------
    def save_order(self, keys):
        """keys: the movable layers, top first."""
        cfg = self.app.cfg
        cfg["radar_layer_order"] = ",".join(keys)
        changed = ["radar_layer_order"]
        if "labels" in keys and "radar" in keys:
            above = keys.index("labels") < keys.index("radar")
            if above != on(cfg, "radar_labels_above"):
                cfg["radar_labels_above"] = "on" if above else "off"
                changed.append("radar_labels_above")
        self.save(*changed)

    def toggle(self, key):
        app = self.app
        st, cfg = app.radar_state, app.cfg
        sw = self.switch(key)
        if sw is None:
            panes = self.panes_of(key)
            self.set_panes(key, "" if panes else "1234")
            self.note = f"{self.name(key)}: {'hidden' if panes else 'shown'} in every pane"
            return
        now_on, kind = sw
        if kind == "type":
            want = [x.strip().upper() for x in str(cfg.get("radar_warn_types") or "").split(",") if x.strip()]
            phen = key[5:]
            want = [x for x in want if x != phen] if now_on else want + [phen]
            cfg["radar_warn_types"] = ",".join(want)
            if not now_on:
                st["warnings"] = True
            self.save("radar_warn_types")
        elif kind == "pf":
            lst = [dict(e) for e in self.entries()]
            for e in lst:
                if e["url"] == key[3:]:
                    e["on"] = not now_on
            if not now_on:
                st["placefiles"] = True
            cfg["placefile_list"] = lst
            cfg["placefiles"] = ""
            self.save("placefile_list", "placefiles")
            app.store.version += 1
            _load_placefiles(app)
        elif kind == "st":
            k = SWITCHES[key][1]
            st[k] = not now_on
        else:
            k = SWITCHES[key][1]
            cfg[k] = "off" if now_on else "on"
            self.save(k)
        self.note = f"{self.name(key)} {'off' if now_on else 'on'}"

    def set_panes(self, key, panes):
        cfg = self.app.cfg
        d = dict(cfg.get("radar_layer_panes") or {}) if isinstance(cfg.get("radar_layer_panes"), dict) else {}
        panes = "".join(sorted(set(panes)))
        if panes == "1234":
            d.pop(key, None)
        else:
            d[key] = panes
        cfg["radar_layer_panes"] = d
        self.save("radar_layer_panes")

    def enter(self, row):
        if row["key"] != "map":
            self.toggle(row["key"])

    def act(self, k, row):
        if row is None:
            return False
        key = row["key"]
        cfg = self.app.cfg
        if k in "1234" and len(k) == 1:
            panes = self.panes_of(key)
            panes = panes.replace(k, "") if k in panes else panes + k
            self.set_panes(key, panes)
            self.note = f"{self.name(key)}: {'shown' if k in panes else 'hidden'} in pane {k}"
            return True
        if k == "R":
            if not self.press_twice("R", "put back the standard order and every pane"):
                return True
            cfg["radar_layer_order"] = ""
            cfg["radar_layer_panes"] = {}
            cfg["radar_labels_above"] = "on"
            self.save("radar_layer_order", "radar_layer_panes", "radar_labels_above")
            self.note = "The standard order, every layer in every pane"
            return True
        if key in FIXED_LAYERS:
            return False
        movable = [x for x in self.order() if x not in FIXED_LAYERS]
        i = movable.index(key)
        if k in ("K", "J", "t", "b"):
            j = {"K": i - 1, "J": i + 1, "t": 0, "b": len(movable) - 1}[k]
            j = max(0, min(len(movable) - 1, j))
            if j != i:
                movable.insert(j, movable.pop(i))
                self.save_order(movable)
                self.cursor = j
            return True
        return False


# ============================================================================================
# Alerts
# ============================================================================================

def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(t))


class AlertsCard(ListCard):
    """Every storm-based warning in the country, nearest the map's center first, from the
    Iowa Environmental Mesonet: active ones, or (with active only off) the last six hours'.
    enter goes to one (or shows its text: Settings > Radar > Warnings); v shows the text,
    with every update after it."""

    title = "Alerts"
    width = 112

    def __init__(self, app, holder="app"):
        super().__init__(app, holder)
        self.items = None
        self.err = ""
        self.loaded = 0.0
        self.loading = False
        self.events = {}          # event id -> IEM event JSON (text, updates, counties)
        self.asked = set()
        self.text = None          # the full text being read: {"id", "parts", "i", "offset"}
        self.fetch()

    # -- data -----------------------------------------------------------------------------------
    def fetch(self):
        if self.loading:
            return
        self.loading = True
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        from . import sources as S
        from .errlog import LOG
        from .model import build_sbw
        from .net import ApiError
        app = self.app
        try:
            cfg = app.cfg
            st = app.radar_state
            end = st.get("atime") if st.get("archive") else None
            active = on(cfg, "radar_alert_active")
            if not S.enabled(cfg, "iem"):
                raise ApiError(0, "the Iowa Environmental Mesonet source is off (Settings > Data sources)")
            base = S.url(cfg, "iem")
            http = app.store.http
            if active and end is None:
                j = app.store.get("iem_sbw") or http.get_json(f"{base}/geojson/sbw.geojson", ttl=60, min_age=30)
            elif active:
                j = http.get_json(f"{base}/geojson/sbw.geojson?ts={_iso(end)}", ttl=86400, disk_ttl=7 * 86400,
                                  min_age=60)
            else:
                e = end or time.time()
                j = http.get_json(f"{base}/api/1/vtec/sbw_interval.geojson?begints={_iso(e - 6 * 3600)}&endts="
                                  f"{_iso(e)}", ttl=120 if end is None else 86400, min_age=60)
                for f in (j or {}).get("features") or []:
                    p = f.get("properties") or {}
                    for a, b in (("utc_expire", "expire_utc"), ("utc_issue", "issue"),
                                 ("utc_polygon_begin", "polygon_begin"), ("utc_polygon_end", "polygon_end")):
                        if p.get(a) and not p.get(b):
                            p[b] = p[a]
            loc = (app.model or {}).get("loc") or {}
            ws = build_sbw(j, {"lat": loc.get("lat") or 39.0, "lon": loc.get("lon") or -96.0}, radius_mi=10 ** 6,
                           now=end or time.time(), keep_expired=not active)
            self.items = [w for w in ws if w.get("sig") == "W"]
            self.err = ""
            LOG.resolve("radar-alerts")
        except ApiError as e:
            self.err = str(e)
            LOG.report("radar-alerts", "Alerts card", self.err)
        except Exception as e:  # a bad answer mustn't take the app down
            self.err = f"{type(e).__name__}: {e}"
            LOG.report("radar-alerts", "Alerts card", self.err)
        finally:
            self.loaded = time.time()
            self.loading = False
            app.settings.bump()

    def event(self, w):
        """The warning's text, updates and counties (fetched once, in the background)."""
        wid = w.get("id")
        if wid in self.events:
            return self.events[wid]
        if wid not in self.asked:
            self.asked.add(wid)
            threading.Thread(target=self._fetch_event, args=(w,), daemon=True).start()
        return None

    def _fetch_event(self, w):
        from . import sources as S
        from .net import ApiError
        app = self.app
        try:
            base = S.url(app.cfg, "iem")
            year = w.get("year") or time.gmtime(w.get("issue") or time.time()).tm_year
            url = (f"{base}/json/vtec_event.py?year={year}&wfo={w.get('wfo')}&phenomena={w.get('phen')}"
                   f"&significance={w.get('sig')}&etn={w.get('eventid')}")
            j = app.store.http.get_json(url, ttl=120, disk_ttl=0, min_age=30)
            self.events[w["id"]] = j if isinstance(j, dict) else {}
        except ApiError as e:
            self.events[w["id"]] = {"error": str(e)}
        except Exception as e:  # a bad answer mustn't take the app down
            self.events[w["id"]] = {"error": f"{type(e).__name__}: {e}"}
        app.settings.bump()

    # -- the list -------------------------------------------------------------------------------
    def rows(self):
        from .radar import THREAT_NAMES, threat_of
        from .util import distance_mi
        app = self.app
        if self.items is None:
            return []
        if time.time() - self.loaded > 90 and not self.loading:
            self.fetch()
        lat, lon = app.radar_center()
        out = []
        for w in self.items:
            bb = w.get("bbox")
            clat, clon = ((bb[1] + bb[3]) / 2, (bb[0] + bb[2]) / 2) if bb else (None, None)
            d = distance_mi(lat, lon, clat, clon) if lat is not None and clat is not None else None
            threat = threat_of(w)
            tag = THREAT_NAMES.get(threat, "") if threat != "base" else ""
            tor = str(w.get("tornado") or "").title()
            ev = self.events.get(w.get("id")) or {}
            states = sorted({u.get("ugc", "")[:2] for u in ev.get("ugcs") or [] if u.get("ugc")})
            name = str(w.get("name") or "").replace(" Warning", "")
            rgb = tuple(w.get("rgb") or (255, 255, 255))
            over = w.get("expire") is not None and w["expire"] < (app.radar_state.get("atime") or time.time()) \
                if app.radar_state.get("archive") else (w.get("expire") or 9e18) < time.time()
            cells = [("■ ", ("rgb", rgb, None, "")), (f"{name[:20]:<21}", "dim" if over else "value"),
                     (f"{(tag or tor)[:16]:<17}", "accent" if tag else "dim"),
                     (f"{str(w.get('wfo') or ''):<4}", "text"), (f"{str(w.get('eventid') or ''):>5} ", "dim"),
                     (f"{time_text(app, w.get('issue'), 'auto'):>15}", "text"), (" – ", "dim"),
                     (f"{time_text(app, w.get('expire'), 'auto'):<15}", "dim" if over else "text"),
                     (f"{dist_text(app, d):>9}", "text"), (" " + ",".join(states)[:8], "dim")]
            out.append({"cells": cells, "w": w, "dist": d, "find": f"{name} {tag} {tor} {w.get('wfo')} "
                                                                   f"{w.get('eventid')} {' '.join(states)}",
                        "center": (clat, clon)})
        out.sort(key=lambda r: r["dist"] if r["dist"] is not None else 9e9)
        return out

    def head(self):
        if self.text is not None:
            return None
        return [("  Warning              Impact / tornado Office ETN          Issued   Ends                Away"
                 "  State", "label")]

    def empty_text(self):
        if self.items is None:
            return self.err or "Loading the warnings…"
        if self.err:
            return f"The warnings didn't load: {self.err}"
        when = "then" if self.app.radar_state.get("archive") else "now"
        return (f"No warnings in effect {when} anywhere in the country." if on(self.app.cfg, "radar_alert_active")
                else "No warnings in the six hours before " + ("then." if when == "then" else "now."))

    def status_text(self, n):
        active = on(self.app.cfg, "radar_alert_active")
        return (f"{n} " + ("in effect" if active else "in the last 6 hours") +
                (" · archive" if self.app.radar_state.get("archive") else ""))

    def detail(self, row):
        w = row["w"]
        ev = self.event(w)
        out = []
        bits = []
        for k, label in (("wind", "wind"), ("hail", "hail")):
            if w.get(k):
                bits.append(f"{label} {w[k]:g}" + (" mph" if k == "wind" else " in"))
        if w.get("tornado"):
            bits.append(f"tornado {str(w['tornado']).lower()}")
        if w.get("damage"):
            bits.append(f"damage threat {str(w['damage']).lower()}")
        head = f"{w.get('name')} {w.get('eventid')} from {w.get('wfo')}" + (f" · {', '.join(bits)}" if bits else "")
        out.append([(head, "value")])
        if ev is None:
            out.append([("Counties: loading…", "dim")])
        elif ev.get("error"):
            out.append([(f"Counties: {ev['error']}", "dim")])
        else:
            names = [f"{u.get('name')} {u.get('ugc', '')[:2]}" for u in ev.get("ugcs") or []]
            out.append("Counties: " + (", ".join(names) or "--"))
        return out

    def keys(self, row):
        how = str(self.app.cfg.get("radar_alert_action") or "go")
        return [("enter", "go there" if how == "go" else "full text", KEY_ENTER),
                ("v" if how == "go" else "g", "full text" if how == "go" else "go there", "v" if how == "go" else "g"),
                ("a", "last 6 hours too" if on(self.app.cfg, "radar_alert_active") else "active only", "a"),
                ("r", "reload", "r")]

    def go(self, row):
        clat, clon = row["center"]
        if clat is None:
            return
        app = self.app
        app.radar_action(f"go:{clat},{clon}")
        span = app.radar_state.get("span") or 120
        if span > 170:
            app.radar_state["span"] = 120
        app.flash(f"{row['w'].get('name')} {row['w'].get('eventid')} from {row['w'].get('wfo')} "
                  "(c returns home)")
        if self.holder == "app":
            self.close()

    def enter(self, row):
        if self.text is not None:
            return
        if str(self.app.cfg.get("radar_alert_action") or "go") == "view":
            self.open_text(row)
        else:
            self.go(row)

    def act(self, k, row):
        cfg = self.app.cfg
        if k == "a":
            cfg["radar_alert_active"] = "off" if on(cfg, "radar_alert_active") else "on"
            self.save("radar_alert_active")
            self.items = None
            self.cursor = 0
            self.fetch()
            return True
        if k == "r":
            self.items = None
            self.events.clear()
            self.asked.clear()
            self.fetch()
            return True
        if row is None:
            return False
        if k == "v":
            self.open_text(row)
            return True
        if k == "g":
            self.go(row)
            return True
        return False

    # -- the full text ------------------------------------------------------------------------
    def open_text(self, row):
        self.text = {"w": row["w"], "row": row, "i": 0, "offset": 0}

    def show_opened(self, w):
        """An opened warning text (Open file): its texts in the reader, the warning first."""
        parts = list(w.get("parts") or [])
        self.events[w["id"]] = {"report": {"valid": parts[0][0], "text": parts[0][1]} if parts else {},
                                "svs": [{"valid": v, "text": t} for v, t in parts[1:]], "ugcs": []}
        bb = w.get("bbox")
        center = ((bb[1] + bb[3]) / 2, (bb[0] + bb[2]) / 2) if bb else (None, None)
        self.open_text({"w": w, "center": center})

    def text_parts(self):
        w = self.text["w"]
        ev = self.event(w)
        if ev is None:
            return None
        if ev.get("error"):
            return [("", f"The text didn't load: {ev['error']}")]
        parts = []
        rep = ev.get("report") or {}
        if rep.get("text"):
            parts.append((rep.get("valid") or "", rep["text"]))
        for s in ev.get("svs") or []:
            if s.get("text"):
                parts.append((s.get("valid") or "", s["text"]))
        return parts or [("", "No text for this warning.")]

    def key(self, k):
        if self.text is None:
            return super().key(k)
        t = self.text
        if k in (KEY_ESC, "q", "Q", KEY_BACKSPACE, "v"):
            self.text = None
        elif k in (KEY_DOWN, "j"):
            t["offset"] += 1
        elif k in (KEY_UP, "k"):
            t["offset"] = max(0, t["offset"] - 1)
        elif k in (KEY_NPAGE, " "):
            t["offset"] += 15
        elif k == KEY_PPAGE:
            t["offset"] = max(0, t["offset"] - 15)
        elif k in (KEY_HOME, "g"):
            t["offset"] = 0
        elif k in (KEY_LEFT, KEY_RIGHT, "[", "]"):
            parts = self.text_parts() or []
            t["i"] = max(0, min(len(parts) - 1, t["i"] + (1 if k in (KEY_RIGHT, "]") else -1)))
            t["offset"] = 0
        elif k in ENTER_KEYS or k == "G":
            self.text = None
            self.go(t["row"])
        self.bump()
        return True

    def mouse(self, ev):
        if self.text is not None and ev.kind in ("wheel_up", "wheel_down"):
            self.text["offset"] = max(0, self.text["offset"] + (-3 if ev.kind == "wheel_up" else 3))
            self.bump()
            return True
        return super().mouse(ev)

    def draw(self, canvas, height, width):
        if self.text is None:
            return super().draw(canvas, height, width)
        app = self.app
        asc = app.ascii
        t = self.text
        w = t["w"]
        box_width = max(40, min(84, width - 2))
        inner = box_width - 4
        parts = self.text_parts()
        body = []
        if parts is None:
            body = [[("Loading the text…", "dim")]]
            label = ""
        else:
            t["i"] = max(0, min(len(parts) - 1, t["i"]))
            valid, text = parts[t["i"]]
            lines = text.replace("\r", "").split("\n")
            while lines and (not lines[0].strip() or lines[0].strip().isdigit()):
                lines.pop(0)
            for ln in lines:
                ln = ln.rstrip()
                while len(ln) > inner:
                    body.append([(ln[:inner], "text")])
                    ln = ln[inner:]
                body.append([(ln, "text")])
            label = ("the warning" if t["i"] == 0 else f"update {t['i']}") + f" of {len(parts)}" + \
                (f" · {valid.replace('T', ' ').replace(':00Z', 'Z')}" if valid else "")
        room = max(3, height - 1 - 4)
        view = min(room, len(body))
        t["offset"] = max(0, min(t["offset"], max(0, len(body) - view)))
        box_height = view + 3
        top = max(0, (height - 1 - box_height) // 2)
        left = self.left_at(width, box_width)
        h_, v_ = ("-", "|") if asc else ("─", "│")
        tl, tr, bl, br = corners(asc)
        for r in range(box_height):
            canvas.put(top + r, left, [(" " * box_width, "text")])
        canvas.put(top, left, [(tl + h_ * (box_width - 2) + tr, "box")])
        canvas.put(top + box_height - 1, left, [(bl + h_ * (box_width - 2) + br, "box")])
        for r in range(1, box_height - 1):
            canvas.put(top + r, left, [(v_, "box")])
            canvas.put(top + r, left + box_width - 1, [(v_, "box")])
        title = f" {w.get('name')} {w.get('eventid')} · {w.get('wfo')} · {label} "
        canvas.put(top, left + 2, [(title[:box_width - 4], "title")])
        for r in range(view):
            canvas.put(top + 1 + r, left + 2, body[t["offset"] + r], inner)
        foot = [("← →", "accent"), (" updates   ", "dim"), ("↑ ↓ PgDn", "accent"), (" scroll   ", "dim"),
                ("enter", "accent"), (" go there   ", "dim"), ("esc", "accent"), (" back to the list", "dim")]
        canvas.put(top + box_height - 2, left + 2, foot, inner)
        self.box = (top, left, box_height, box_width)
        self.hits = []
        self.buttons = set()


# ============================================================================================
# Placefiles
# ============================================================================================

def _load_placefiles(app):
    """Fetch the placefiles now (the store's next round would take a while)."""
    store = app.store

    def run():
        try:
            store._placefiles(app.cfg, False)
        except Exception:   # the store reports each placefile's own problem
            pass
        store.version += 1
    threading.Thread(target=run, daemon=True).start()


class PlacefilesCard(ListCard):
    title = "Placefiles"
    width = 92

    def entries(self):
        from . import placefile
        return [dict(e) for e in placefile.entries(self.app.cfg)]

    def put(self, lst, note=""):
        cfg = self.app.cfg
        cfg["placefile_list"] = lst
        cfg["placefiles"] = ""
        self.save("placefile_list", "placefiles")
        self.app.store.version += 1
        _load_placefiles(self.app)
        if note:
            self.note = note

    def rows(self):
        store = self.app.store
        out = []
        for i, e in enumerate(self.entries()):
            pf = store.get("pf:" + e["url"]) or {}
            err = store.err("pf:" + e["url"])
            title = e["title"] or pf.get("title") or e["url"]
            if not e["on"]:
                state, sty = "off", "dim"
            elif err:
                state, sty = "problem", "bad"
            elif pf:
                state, sty = f"{len(pf.get('items') or [])} items", "good"
            else:
                state, sty = "loading…", "dim"
            cells = [("☑ " if e["on"] else "☐ ", "good" if e["on"] else "dim"),
                     (f"{title[:46]:<47}", "text" if e["on"] else "dim"),
                     (f"{'thresholds' if e['thresholds'] else 'no thresholds':<14}", "dim"),
                     (f"{state:<12}", sty)]
            out.append({"cells": cells, "e": e, "i": i, "find": f"{title} {e['url']}", "err": err, "pf": pf})
        return out

    def empty_text(self):
        return "No placefiles yet: a adds one (an address, or a file on this computer)."

    def detail(self, row):
        e, pf = row["e"], row["pf"]
        out = [[(e["url"], "value")]]
        if row["err"]:
            out.append(f"Problem: {row['err']}")
        elif pf:
            bits = []
            if pf.get("refresh"):
                bits.append(f"refreshes every {pf['refresh']} s")
            if pf.get("threshold") and e["thresholds"]:
                bits.append(f"shows on maps under {pf['threshold']} nm across")
            if pf.get("fetched"):
                bits.append(f"loaded {time_text(self.app, pf['fetched'])}")
            out.append(" · ".join(bits) or "Loaded.")
        return out

    def keys(self, row):
        e = row["e"]
        return [("enter", "off" if e["on"] else "on", KEY_ENTER), ("a", "add", "a"), ("e", "address", "e"),
                ("r", "rename", "r"), ("t", "thresholds " + ("off" if e["thresholds"] else "on"), "t"),
                ("K J", "up / down", None), ("x", "remove", "x"), ("u", "load again", "u")]

    def add(self, text):
        text = text.strip().strip('"').strip("'")
        if not text:
            return
        if not (re.match(r"(?i)https?://\S+$", text) or text.startswith(("/", "~", "file://"))):
            path = os.path.abspath(os.path.expanduser(text))
            if not os.path.isfile(path):
                self.note = "That's not an address (https://...) or a file here."
                return
            text = path
        lst = self.entries()
        if any(e["url"] == text for e in lst):
            self.note = "That placefile is already on the list."
            return
        lst.append({"url": text, "on": True, "thresholds": True, "title": ""})
        self.app.radar_state["placefiles"] = True
        self.put(lst, "Added; it loads in a moment.")
        self.cursor = len(lst) - 1

    def enter(self, row):
        lst = self.entries()
        e = lst[row["i"]]
        e["on"] = not e["on"]
        if e["on"]:
            self.app.radar_state["placefiles"] = True
        self.put(lst, f"{'On' if e['on'] else 'Off'}: {e['title'] or e['url']}"[:60])

    def act(self, k, row):
        if k == "a":
            self.ask("Placefile address or file:", "", self.add)
            return True
        if k == "u":
            _load_placefiles(self.app)
            self.note = "Loading them again…"
            return True
        if row is None:
            return False
        lst = self.entries()
        i = row["i"]
        e = lst[i]
        if k == "e":
            def done(text, i=i):
                text = text.strip()
                if not text:
                    return
                lst2 = self.entries()
                lst2[i]["url"] = text
                self.put(lst2, "Address changed.")
            self.ask("Address:", e["url"], done)
        elif k == "r":
            def done(text, i=i):
                lst2 = self.entries()
                lst2[i]["title"] = text.strip()[:60]
                self.put(lst2, "Renamed." if text.strip() else "Its own title again.")
            self.ask("Name (empty: the placefile's own title):", e["title"], done)
        elif k == "t":
            e["thresholds"] = not e["thresholds"]
            self.put(lst, "Its Threshold lines " + ("count again." if e["thresholds"] else "are ignored: it shows at "
                                                                                          "every zoom."))
        elif k in ("K", "J"):
            j = max(0, min(len(lst) - 1, i + (-1 if k == "K" else 1)))
            if j != i:
                lst.insert(j, lst.pop(i))
                self.put(lst)
                self.cursor = j
        elif k == "x":
            if self.press_twice("x", "remove it"):
                lst.pop(i)
                self.put(lst, "Removed.")
        else:
            return False
        return True


# ============================================================================================
# Markers
# ============================================================================================

MARKER_COLORS = [("", "standard"), ("#f03c78", "pink"), ("#ff4040", "red"), ("#ff9a1f", "orange"),
                 ("#ffe14d", "yellow"), ("#4ddb5c", "green"), ("#38d6e8", "cyan"), ("#4d8bff", "blue"),
                 ("#b36bff", "purple"), ("#ffffff", "white"), ("#202020", "black")]


def marker_key(app):
    """The key that adds a marker at the mouse on the radar map, in the layout in use ('' if none)."""
    from .radarapp import key_name
    keys = sorted(key_name(k) for k in app.keys_of("marker:add")) if hasattr(app, "keys_of") else []
    return keys[0] if keys else ""


class MarkersCard(ListCard):
    title = "Markers"
    width = 88

    def entries(self):
        from .model import marker_entries
        return [dict(m) for m in marker_entries(self.app.cfg)]

    def put(self, lst, note=""):
        cfg = self.app.cfg
        cfg["marker_list"] = lst
        cfg["map_markers"] = ""
        self.save("marker_list", "map_markers")
        self.app.store.version += 1
        if note:
            self.note = note

    def rows(self):
        from .radar import MARKER_CHARS, _hex
        out = []
        for i, m in enumerate(self.entries()):
            rgb = _hex(m.get("color"), (240, 60, 120))
            icon = "image" if m.get("image") else m.get("icon") or "pin"
            color = next((n for c, n in MARKER_COLORS if c and c.lower() == str(m.get("color")).lower()),
                         m.get("color") or "standard")
            cells = [(MARKER_CHARS.get(icon, "⚑") + " ", ("rgb", rgb, None, "b")), (f"{m['name'][:30]:<31}", "value"),
                     (f"{m['lat']:>9.4f}, {m['lon']:<10.4f}", "text"), (f" {icon:<9}", "dim"), (f"{color:<10}", "dim")]
            out.append({"cells": cells, "m": m, "i": i, "find": m["name"]})
        return out

    def empty_text(self):
        k = marker_key(self.app)
        return "No markers yet: a adds one at the mouse (or the map's center)" + \
            (f"; so does {k} on the map." if k else ".")

    def detail(self, row):
        m = row["m"]
        out = [[(m["name"], "value"), (f"   {m['lat']:.5f}, {m['lon']:.5f}", "dim")]]
        if m.get("image"):
            out.append(f"Picture: {m['image']}")
        return out

    def keys(self, row):
        return [("enter", "go there", KEY_ENTER), ("a", "add", "a"), ("r", "rename", "r"), ("e", "move", "e"),
                ("i", "shape", "i"), ("c", "color", "c"), ("p", "picture", "p"), ("K J", "up / down", None),
                ("x", "remove", "x")]

    def enter(self, row):
        m = row["m"]
        app = self.app
        app.radar_state["lat"], app.radar_state["lon"] = m["lat"], m["lon"]
        app.radar_state["markers"] = True
        app.radar_state["frame"] = None
        app.flash(f"{m['name']} (c returns home)")
        if self.holder == "app":
            self.close()

    def act(self, k, row):
        from .radar import MARKER_ICONS
        if k == "a":
            n = len(self.entries())
            self.app.add_marker()
            self.cursor = n
            self.note = "Added: r renames it."
            return True
        if row is None:
            return False
        lst = self.entries()
        i = row["i"]
        m = lst[i]
        if k == "r":
            def done(text, i=i):
                if text:
                    lst2 = self.entries()
                    lst2[i]["name"] = text[:40]
                    self.put(lst2, "Renamed.")
            self.ask("Name:", m["name"], done)
        elif k == "e":
            def done(text, i=i):
                nums = re.findall(r"-?\d+(?:\.\d+)?", text)
                if len(nums) < 2:
                    self.note = "Type it as latitude, longitude: 32.78, -96.80"
                    return
                lat, lon = float(nums[0]), float(nums[1])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    self.note = "That's off the map."
                    return
                lst2 = self.entries()
                lst2[i]["lat"], lst2[i]["lon"] = round(lat, 5), round(lon, 5)
                self.put(lst2, "Moved.")
            self.ask("Latitude, longitude:", f"{m['lat']:.5f}, {m['lon']:.5f}", done)
        elif k == "i":
            icons = list(MARKER_ICONS)
            cur = m.get("icon") if m.get("icon") in icons else "pin"
            m["icon"] = icons[(icons.index(cur) + 1) % len(icons)]
            self.put(lst, f"Shape: {m['icon']}")
        elif k == "c":
            names = [c for c, _n in MARKER_COLORS]
            cur = str(m.get("color") or "").lower()
            j = next((x for x, c in enumerate(names) if c.lower() == cur), -1)
            m["color"] = names[(j + 1) % len(names)]
            self.put(lst, f"Color: {MARKER_COLORS[(j + 1) % len(names)][1]}  (C types your own #rrggbb)")
        elif k == "C":
            def done(text, i=i):
                s = text.strip()
                if s and not re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
                    self.note = "Type a color as #rrggbb."
                    return
                lst2 = self.entries()
                lst2[i]["color"] = ("#" + s.lstrip("#")) if s else ""
                self.put(lst2, "Color set.")
            self.ask("Color (#rrggbb):", m.get("color") or "", done)
        elif k == "p":
            def done(text, i=i):
                path = os.path.expanduser(text.strip().strip('"')) if text.strip() else ""
                if path and not os.path.isfile(path):
                    self.note = "No such file."
                    return
                lst2 = self.entries()
                lst2[i]["image"] = os.path.abspath(path) if path else ""
                self.put(lst2, "Picture set (pictures show in kitty, Ghostty and other picture terminals)."
                         if path else "Its shape again.")
            self.ask("Picture file (PNG; empty: its shape):", m.get("image") or "", done)
        elif k in ("K", "J"):
            j = max(0, min(len(lst) - 1, i + (-1 if k == "K" else 1)))
            if j != i:
                lst.insert(j, lst.pop(i))
                self.put(lst)
                self.cursor = j
        elif k == "x":
            if self.press_twice("x", "remove it"):
                lst.pop(i)
                self.put(lst, "Removed.")
        else:
            return False
        return True


# ============================================================================================
# Radar data
# ============================================================================================

class DataCard(ListCard):
    """The radar files behind each pane's picture: when each was scanned, where it came
    from and how big it was."""

    title = "Radar data"
    width = 100

    def results(self):
        lay = self.app.layout
        out = []
        for k, p in enumerate(lay.get("panes") or []):
            if p[4] is not None:
                out.append((k, p[4]))
        if not out and getattr(self.app, "last_radar", None) is not None:
            out = [(0, self.app.last_radar)]
        return out

    def rows(self):
        app = self.app
        out = []
        multi = len(self.results()) > 1
        for k, res in self.results():
            prod = res.product.name if res.product is not None else "Mosaic"
            for t, kind, ref, size in reversed(res.scans or []):
                name = str(ref).rsplit("/", 1)[-1]
                cells = [(f"{('P' + str(k + 1) + ' ') if multi else ''}", "dim"),
                         (f"{time_text(app, t, date=True):>17}", "text"), ("  ", "text"), (f"{kind:<8}", "dim"),
                         (f"{prod[:24]:<25}", "value"), (f"{name[:34]:<35}", "text"),
                         (f"{size / 1048576:>6.1f} MB" if size else "", "dim")]
                out.append({"cells": cells, "res": res, "ref": str(ref), "t": t, "kind": kind,
                            "find": f"{name} {prod} {kind}"})
        return out

    def empty_text(self):
        if any(res.view.source != "site" for _k, res in self.results()):
            return "The national mosaic comes as pictures, not radar files: pick Site radar to see the files."
        return "No radar files yet."

    def detail(self, row):
        res = row["res"]
        scan = res.scan or {}
        bits = []
        if res.site:
            bits.append(f"{res.site.get('id')} {str(res.site.get('name') or '').title()}")
        if scan.get("vcp"):
            bits.append(f"VCP {scan['vcp']} ({scan.get('mode')})")
        if scan.get("elevation") is not None:
            bits.append(f"elevation {scan['elevation']:.1f}°")
        if res.l2.get("angles"):
            bits.append("elevations " + " ".join(f"{a:.1f}" for a in res.l2["angles"][:14]))
        if res.l2:
            bits.append(f"{res.l2.get('volumes')} volume(s) listed" + (" · live" if res.l2.get("live") else ""))
        return [[(row["ref"][-(self.width - 6):], "value")], " · ".join(bits)]

    def keys(self, row):
        return [("enter", "copy its address", KEY_ENTER), ("o", "open it alone", "o")]

    def enter(self, row):
        from .radarapp import clipboard_ok
        ref = row["ref"]
        if not ref.startswith(("http", "/")) and not ref.startswith("real-time"):
            ref = ref
        if clipboard_ok():
            from . import crt as C
            try:
                self.app.term.write(C.osc52(ref))
                self.app.term.flush()
                self.note = "Copied."
                return
            except Exception:
                pass
        self.note = "This terminal takes no clipboard text: the address is above."

    def act(self, k, row):
        if k == "o" and row is not None:
            ref = row["ref"]
            if not ref.startswith(("http://", "https://", "/")):
                self.note = "A real-time volume isn't one file: wait until it's archived (about 7 minutes)."
                return True
            self.app.open_file(ref)
            if self.holder == "app":
                self.close()
            return True
        return False


# ============================================================================================
# Keys
# ============================================================================================

RESERVED_KEYS = {KEY_ESC, KEY_ENTER, "\r", "\n", "\t", KEY_BTAB, "?", "q", "Q", "\x03", "\x1a", "\x0c", "/"}


class KeysCard(ListCard):
    title = "Radar keys"
    width = 80

    def __init__(self, app, holder="app"):
        super().__init__(app, holder)
        self.capture = None

    def mine(self):
        m = self.app.cfg.get("radar_keymap")
        return dict(m) if isinstance(m, dict) else {}

    def rows(self):
        from .radarapp import RADAR_ACTIONS, key_name
        app = self.app
        layout = str(app.cfg.get("radar_keys") or "skydrop").lower()
        mine = self.mine()
        out = [{"cells": [("  Layout: ", "label"), (" skydrop ", "chipsel" if layout != "wasd" else "chipopt"),
                          (" ", "text"), (" WASD ", "chipsel" if layout == "wasd" else "chipopt"),
                          ("   W A S D pan, Q E turn, 1-0 products" if layout == "wasd" else
                           "   arrows pan, ( ) turn, + - zoom", "dim")],
                "action": None, "find": "layout wasd skydrop"}]
        for action, name, _sky, _wasd in RADAR_ACTIONS:
            keys = [key_name(k) for k in app.keys_of(action)]
            own = action in mine
            cells = [(f"  {name[:40]:<41}", "text"), (f"{'  '.join(keys) or '(none)':<16}", "value" if keys else "faint"),
                     ("yours" if own else "", "accent")]
            out.append({"cells": cells, "action": action, "find": f"{name} {' '.join(keys)}"})
        return out

    def detail(self, row):
        if self.capture is not None:
            from .radarapp import ACTION_NAMES
            return [[("Press the new key for ", "accent"), (ACTION_NAMES.get(self.capture, ""), "value"),
                     (" (esc gives up)", "dim")]]
        if row["action"] is None:
            return ["The WASD layout: W A S D pan, Q E turn the map, = - zoom, [ ] change the elevation, ` and 1 "
                    "to 0 pick Level 3 products, F1 to F7 Level 2, the arrows step the loop, Space plays it, m adds "
                    "a marker, z changes the background. On the Radar screen the number keys then pick products, so "
                    "Tab and the tabs switch screens."]
        return ["Your own key replaces the layout's for that action. A key another action had moves to this one."]

    def keys(self, row):
        if row["action"] is None:
            return [("enter", "the other layout", KEY_ENTER), ("R", "every key back", "R")]
        return [("enter", "set its key", KEY_ENTER), ("x", "no key", "x"), ("u", "the layout's key", "u"),
                ("R", "every key back", "R")]

    def key(self, k):
        if self.capture is None:
            return super().key(k)
        from .radarapp import ACTION_NAMES, key_name
        action = self.capture
        self.capture = None
        if k == KEY_ESC or isinstance(k, Paste) or not isinstance(k, str):
            self.note = "Unchanged."
            self.bump()
            return True
        if k in RESERVED_KEYS or (len(k) == 1 and ord(k) < 32 and k not in ("\t",)):
            self.note = f"{key_name(k)} is skydrop's own: pick another key."
            self.bump()
            return True
        mine = self.mine()
        taken = self.app.radar_keymap().get(k)
        mine[action] = key_name(k)
        msg = f"{ACTION_NAMES[action]}: {key_name(k)}"
        if taken and taken != action:
            others = [x for x in self.app.keys_of(taken) if x != k]
            mine[taken] = key_name(others[0]) if others else ""
            msg += f" ({ACTION_NAMES.get(taken, taken)} " + (f"keeps {key_name(others[0])})" if others else
                                                             "has no key now)")
        self.app.cfg["radar_keymap"] = mine
        self.save("radar_keymap")
        self.note = msg[:70]
        self.bump()
        return True

    def enter(self, row):
        if row["action"] is None:
            cfg = self.app.cfg
            cfg["radar_keys"] = "skydrop" if str(cfg.get("radar_keys") or "skydrop") == "wasd" else "wasd"
            self.save("radar_keys")
            self.note = f"The {cfg['radar_keys'] if cfg['radar_keys'] == 'skydrop' else 'WASD'} layout"
            return
        self.capture = row["action"]

    def act(self, k, row):
        if k == "R":
            if self.press_twice("R", "put back every key"):
                self.app.cfg["radar_keymap"] = {}
                self.save("radar_keymap")
                self.note = "Every key is the layout's again."
            return True
        if row is None or row["action"] is None:
            if k in (KEY_LEFT, KEY_RIGHT) and row is not None:
                self.enter(row)
                return True
            return False
        mine = self.mine()
        if k == "x":
            mine[row["action"]] = ""
        elif k == "u":
            mine.pop(row["action"], None)
        else:
            return False
        self.app.cfg["radar_keymap"] = mine
        self.save("radar_keymap")
        return True


# ============================================================================================
# Color tables
# ============================================================================================

class TablesCard(ListCard):
    title = "Color tables"
    width = 92
    find_ok = False

    def chosen(self):
        t = self.app.cfg.get("radar_tables")
        return dict(t) if isinstance(t, dict) else {}

    def rows(self):
        out = []
        palettes.configure(self.chosen())
        for name, label in palettes.TABLE_NAMES.items():
            kind, where = palettes.source_of(name)
            table = palettes.load(name)
            bar = []
            for _v, c in palettes.legend_stops(table, "class" if name == "hc" else "value", 24)[:24]:
                bar.append(("█", ("rgb", tuple(c[:3]), None, "")))
            src = {"chosen": "yours", "folder": "palettes folder", "built-in": "built-in"}[kind]
            if kind == "chosen" and table.path is None:
                src = "yours (didn't load)"
            cells = [(f"  {label[:30]:<31}", "text"), (f"{src:<20}", "accent" if kind != "built-in" else "dim")] + bar
            out.append({"cells": cells, "name": name, "kind": kind, "where": where, "table": table})
        return out

    def detail(self, row):
        t = row["table"]
        lo, hi = t.span()
        text = f"{row['where'] or 'skydrop’s own table'}"
        units = f" · {t.units}" if t.units else ""
        return [[(text[-(self.width - 6):], "value")],
                f"From {lo:g} to {hi:g}{units}. A table is a GRLevelX-style .pal file (Color: lines), on this "
                "computer or at an address."]

    def keys(self, row):
        return [("enter", "your own file or address", KEY_ENTER), ("x", "skydrop's own again", "x")]

    def enter(self, row):
        name = row["name"]

        def done(text):
            text = text.strip().strip('"')
            tables = self.chosen()
            if not text:
                tables.pop(name, None)
            else:
                if not text.startswith(("https://", "http://")):
                    path = os.path.abspath(os.path.expanduser(text))
                    if not os.path.isfile(path):
                        self.note = "No such file."
                        return
                    text = path
                tables[name] = text
            self.app.cfg["radar_tables"] = tables
            self.save("radar_tables")
            if self.app.radar is not None:
                self.app.radar.invalidate()
            self.note = "Saved: the radar redraws with it."
        self.ask(f"{palettes.TABLE_NAMES[name]} table (file or address):", self.chosen().get(name, ""), done)

    def act(self, k, row):
        if k == "x" and row is not None:
            tables = self.chosen()
            if tables.pop(row["name"], None) is not None:
                self.app.cfg["radar_tables"] = tables
                self.save("radar_tables")
                if self.app.radar is not None:
                    self.app.radar.invalidate()
                self.note = "skydrop's own table again."
            return True
        return False


# ============================================================================================
# Warning colors
# ============================================================================================

class WarnColorsCard(ListCard):
    title = "Warning colors"
    width = 90
    find_ok = False

    def colors(self):
        c = self.app.cfg.get("radar_warn_colors")
        return {k: dict(v) for k, v in c.items() if isinstance(v, dict)} if isinstance(c, dict) else {}

    def rows(self):
        from .radar import SBW_PHEN, THREAT_NAMES, THREATS_OF, warn_look
        from .radar import WARNING_NAMES
        colors = self.colors()
        out = []
        for phen in SBW_PHEN:
            for threat in THREATS_OF.get(phen, ("base",)):
                w = {"phen": phen}
                if threat == "observed":
                    w["tornado"] = "OBSERVED"
                elif threat == "possible":
                    w["tornado"] = "POSSIBLE"
                elif threat == "considerable":
                    w["damage"] = "CONSIDERABLE"
                elif threat == "destructive":
                    w["damage"] = "DESTRUCTIVE"
                elif threat == "catastrophic":
                    w["damage"] = "CATASTROPHIC"
                look = warn_look(w, colors)
                line = tuple(look["line"])
                own = f"{phen}.{threat}" in colors
                sample = [("━━━━", ("rgb", line, None, "b")), (" ", "text")]
                cells = [(f"  {WARNING_NAMES.get(phen, phen)[:22]:<23}", "text"),
                         (f"{THREAT_NAMES[threat]:<17}", "dim")] + sample + \
                    [(f"{_rgb_hex(line)}  width {look['width']}  border {look['bwidth']}  fill {look['fill']:>3}",
                      "text"), ("  yours" if own else "", "accent")]
                out.append({"cells": cells, "key": f"{phen}.{threat}", "look": look})
        return out

    def detail(self, row):
        return ["The outline's color and width, the dark border under it, and how strongly the inside is tinted "
                "(0 to 255). Impact levels come from the warning's own tags."]

    def keys(self, row):
        return [("enter", "color", KEY_ENTER), ("w W", "width", None), ("b B", "border", None),
                ("f F", "fill", None), ("x", "standard", "x")]

    def change(self, key, field, value):
        colors = self.colors()
        mine = colors.setdefault(key, {})
        mine[field] = value
        self.app.cfg["radar_warn_colors"] = colors
        self.save("radar_warn_colors")
        if self.app.radar is not None:
            self.app.radar.invalidate()

    def enter(self, row):
        key = row["key"]

        def done(text):
            s = text.strip()
            if not re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
                self.note = "Type a color as #rrggbb."
                return
            self.change(key, "line", "#" + s.lstrip("#").lower())
        self.ask("Outline color (#rrggbb):", _rgb_hex(row["look"]["line"]), done)

    def act(self, k, row):
        if row is None:
            return False
        key, look = row["key"], row["look"]
        steps = {"w": ("width", -1, 1, 8), "W": ("width", 1, 1, 8), "b": ("bwidth", -1, 0, 6),
                 "B": ("bwidth", 1, 0, 6), "f": ("fill", -10, 0, 255), "F": ("fill", 10, 0, 255)}
        if k in steps:
            field, d, lo, hi = steps[k]
            self.change(key, field, max(lo, min(hi, int(look[field]) + d)))
            return True
        if k == "x":
            colors = self.colors()
            if colors.pop(key, None) is not None:
                self.app.cfg["radar_warn_colors"] = colors
                self.save("radar_warn_colors")
                if self.app.radar is not None:
                    self.app.radar.invalidate()
            return True
        return False


# ============================================================================================
# GPS
# ============================================================================================

GPS_KINDS = ["off", "gpsd", "serial", "windows"]
GPS_NAMES = {"off": "Off", "gpsd": "gpsd (Linux, macOS)", "serial": "A GPS on a serial or USB port (NMEA)",
             "windows": "Windows location"}


class GpsCard(ListCard):
    title = "GPS"
    width = 80
    find_ok = False

    def rows(self):
        cfg = self.app.cfg
        kind = str(cfg.get("gps") or "off")
        rows = [("gps", "Source", GPS_NAMES.get(kind, kind)),
                ("gps_host", "gpsd address", str(cfg.get("gps_host") or "localhost:2947")),
                ("gps_device", "Serial port", str(cfg.get("gps_device") or "(not set)")),
                ("gps_baud", "Baud", str(cfg.get("gps_baud") or 4800)),
                ("radar_follow_gps", "Follow on the map", "on" if on(cfg, "radar_follow_gps") else "off")]
        out = []
        for key, label, val in rows:
            used = key in ("gps", "radar_follow_gps") or (key == "gps_host" and kind == "gpsd") or \
                (key in ("gps_device", "gps_baud") and kind == "serial")
            cells = [(f"  {label:<20}", "text" if used else "dim"), (val, "value" if used else "dim")]
            out.append({"cells": cells, "key": key})
        return out

    def detail(self, row):
        g = getattr(self.app, "gps", None)
        if g is None:
            return [[("Not reading a GPS.", "dim")]]
        fix = g.fix or {}
        if fix.get("lat") is not None:
            age = time.time() - (fix.get("t") or time.time())
            line = f"{fix['lat']:.5f}, {fix['lon']:.5f}"
            if fix.get("sats"):
                line += f" · {fix['sats']} satellites"
            if fix.get("speed") is not None:
                line += f" · {fix['speed']:.0f} mph"
            line += f" · {age:.0f} s ago"
            return [[("Position: ", "label"), (line, "good")]]
        return [[("Waiting for a position: ", "label"), (g.status or "…", "dim")]]

    def keys(self, row):
        if row["key"] in ("gps", "radar_follow_gps"):
            return [("enter ← →", "change", KEY_ENTER)]
        return [("enter", "type it", KEY_ENTER)]

    def enter(self, row):
        self.step(row, 1)

    def step(self, row, d):
        cfg = self.app.cfg
        key = row["key"]
        if key == "gps":
            cur = str(cfg.get("gps") or "off")
            i = GPS_KINDS.index(cur) if cur in GPS_KINDS else 0
            cfg["gps"] = GPS_KINDS[(i + d) % len(GPS_KINDS)]
            self.save("gps")
        elif key == "radar_follow_gps":
            cfg[key] = "off" if on(cfg, key) else "on"
            self.save(key)
        else:
            label = {"gps_host": "gpsd address (host:port):", "gps_device": "Serial port (COM3, /dev/ttyUSB0):",
                     "gps_baud": "Baud (4800, 9600...):"}[key]

            def done(text, key=key):
                text = text.strip()
                if key == "gps_baud":
                    if not text.isdigit() or not 300 <= int(text) <= 921600:
                        self.note = "Type a speed such as 4800 or 9600."
                        return
                    cfg[key] = int(text)
                else:
                    cfg[key] = text
                self.save(key)
            self.ask(label, cfg.get(key) or "", done)

    def act(self, k, row):
        if row is not None and k in (KEY_LEFT, KEY_RIGHT) and row["key"] in ("gps", "radar_follow_gps"):
            self.step(row, -1 if k == KEY_LEFT else 1)
            return True
        return False


TYPE_HELP = {
    "TO": "Tornado Warnings: a tornado is happening or radar shows strong rotation.",
    "SV": "Severe Thunderstorm Warnings: hail an inch across or bigger, or wind of 58 mph or more.",
    "FF": "Flash Flood Warnings: flooding is happening or about to.",
    "EW": "Extreme Wind Warnings: wind of 115 mph or more, as in a hurricane's eyewall.",
    "SQ": "Snow Squall Warnings: a short burst of heavy snow and wind that drops visibility fast.",
    "MA": "Special Marine Warnings: storms with strong wind, hail or waterspouts over water.",
    "DS": "Dust Storm Warnings: blowing dust that cuts visibility to a quarter mile or less.",
}


class TypesCard(ListCard):
    """Which warning types: the ones the full alarm sounds for (Settings > Tornado alarm), or
    the ones drawn on the radar (Settings > Radar > Warnings)."""

    width = 70
    find_ok = False

    def __init__(self, app, holder="app", key="alarm_types"):
        super().__init__(app, holder)
        self.cfg_key = key
        self.title = "Alarm: warning types" if key == "alarm_types" else "Warnings on the radar"

    def chosen(self):
        from .alerts import ALARM_KINDS, alarm_types
        if self.cfg_key == "alarm_types":
            return alarm_types(self.app.cfg)
        raw = str(self.app.cfg.get(self.cfg_key) or "").upper()
        return [k for k in ALARM_KINDS if k in re.split(r"[^A-Z]+", raw)]

    def rows(self):
        from .alerts import ALARM_KIND_NAMES, ALARM_KINDS
        have = self.chosen()
        asc = self.app.ascii
        out = []
        for code in ALARM_KINDS:
            mark = ("[x] " if asc else "■ ") if code in have else ("[ ] " if asc else "□ ")
            out.append({"cells": [("  " + mark, "good" if code in have else "dim"),
                                  (f"{ALARM_KIND_NAMES[code]} warnings", "value" if code in have else "text"),
                                  (f"  {code}", "dim")], "code": code})
        return out

    def detail(self, row):
        what = TYPE_HELP.get(row["code"], "")
        if self.cfg_key == "alarm_types":
            return [what, "The alarm sounds for the types that are on, where Settings > Tornado alarm > Where says."]
        return [what]

    def keys(self, row):
        return [("enter", "on or off", KEY_ENTER), ("a", "all", "a"),
                ("t", "tornado only" if self.cfg_key == "alarm_types" else "none", "t")]

    def put(self, codes):
        from .alerts import ALARM_KINDS
        self.app.cfg[self.cfg_key] = ",".join(k for k in ALARM_KINDS if k in codes)
        self.save(self.cfg_key)
        if self.cfg_key != "alarm_types":
            radar = getattr(self.app, "radar", None)
            if radar is not None:
                radar.invalidate()

    def enter(self, row):
        have = self.chosen()
        code = row["code"]
        if code in have:
            if self.cfg_key == "alarm_types" and len(have) == 1:
                self.note = "The alarm needs one type at least: turn it off with Tornado alarm instead."
                return
            have.remove(code)
        else:
            have.append(code)
        self.put(have)

    def act(self, k, row):
        from .alerts import ALARM_KINDS
        if k == "a":
            self.put(list(ALARM_KINDS))
            return True
        if k == "t":
            self.put(["TO"] if self.cfg_key == "alarm_types" else [])
            return True
        if k in (" ",) and row is not None:
            self.enter(row)
            return True
        return False


class CountyCard(ListCard):
    """The county the alarm listens to (Settings > Tornado alarm > County): every county of a
    state from the NWS, yours first; s picks another state."""

    title = "Alarm: county"
    width = 76

    def __init__(self, app, holder="app"):
        from .alerts import county_code
        super().__init__(app, holder)
        pts = (app.model or {}).get("pts") or {}
        cur = county_code(app.cfg.get("alarm_county"))
        self.state = (cur[0][:2] if cur else str(pts.get("state") or "")).upper() or "TX"
        self.items = None
        self.err = ""
        self.placed = False
        self.load()

    def load(self):
        from . import sources as S
        from .store import nws_headers
        state = self.state
        self.items, self.err = None, ""

        def work():
            try:
                cfg = self.app.cfg
                if not S.enabled(cfg, "nws"):
                    raise ValueError("the National Weather Service source is off (Settings > Data sources)")
                j = self.app.store.http.get_json(f"{S.url(cfg, 'nws')}/zones?type=county&area={state}",
                                                 nws_headers(cfg), ttl=30 * 86400, disk_ttl=90 * 86400)
                items = []
                for f in (j or {}).get("features") or []:
                    p = f.get("properties") or {}
                    zid = str(p.get("id") or "").upper()
                    if re.fullmatch(r"[A-Z]{2}C\d{3}", zid):
                        cwa = p.get("cwa") or [""]
                        items.append({"ugc": zid, "name": str(p.get("name") or zid), "state": state,
                                      "office": str(cwa[0] if isinstance(cwa, list) and cwa else cwa or "")})
                items.sort(key=lambda x: x["name"])
                if state == self.state:
                    self.items = items
            except Exception as e:  # a list that won't load says so on the card
                if state == self.state:
                    self.err = f"Couldn't load the counties: {e}"
                    self.items = []
            self.bump()
        threading.Thread(target=work, daemon=True).start()

    def rows(self):
        from .alerts import county_code, county_label
        if not self.items:
            return []
        pts = (self.app.model or {}).get("pts") or {}
        from .alerts import _ugc_from_url
        mine = _ugc_from_url(pts.get("county"))
        cur = county_code(self.app.cfg.get("alarm_county"))
        cur = cur[0] if cur else None
        out = []
        for c in self.items:
            label = county_label(c["name"], c["state"])
            marks = ("● " if c["ugc"] == cur else "  ") + ("⌂" if c["ugc"] == mine else " ")
            out.append({"cells": [(marks, "accent"), (f" {label[:36]:<37}", "text"), (f"{c['ugc']:<8}", "value"),
                                  (f"NWS {c['office']}" if c["office"] else "", "dim")],
                        "find": f"{label} {c['ugc']}", "county": c, "label": f"{label}, {c['state']}"})
        if not self.placed and out:
            self.placed = True
            self.cursor = next((i for i, r in enumerate(out) if r["county"]["ugc"] in (cur, mine)), 0)
        return out

    def head(self):
        return [(f"  County of {self.state}", "label"), (" " * 22, "label"), ("Zone    Office", "label"),
                ("   ● alarm ⌂ yours", "dim")]

    def empty_text(self):
        return self.err or f"Loading {self.state}'s counties…"

    def detail(self, row):
        return [f"{row['label']}: NWS zone {row['county']['ugc']}. The alarm sounds for a warning that covers it "
                "when Where is county."]

    def keys(self, row):
        return [("enter", "use it", KEY_ENTER), ("s", "another state", "s"), ("y", "yours", "y")]

    def enter(self, row):
        self.app.cfg["alarm_county"] = f"{row['label']} ({row['county']['ugc']})"
        self.save("alarm_county")
        self.close()
        self.app.flash(f"The alarm's county: {row['label']}")

    def act(self, k, row):
        from .statemap import STATES
        if k == "y":
            self.app.cfg["alarm_county"] = ""
            self.save("alarm_county")
            self.close()
            self.app.flash("The alarm's county: yours (from your ZIP code)")
            return True
        if k == "s":
            def done(text):
                st = text.strip().upper()
                if st not in STATES:
                    self.note = "Type a state's two letters, such as TX."
                    return
                self.state, self.placed, self.cursor, self.offset = st, False, 0, 0
                self.load()
            self.ask("State (two letters):", self.state, done)
            return True
        return False


class OfficeCard(ListCard):
    """The NWS office the alarm listens to (Settings > Tornado alarm > NWS office): every
    forecast office, from the Iowa Environmental Mesonet's list, nearest home first."""

    title = "Alarm: NWS office"
    width = 72

    def __init__(self, app, holder="app"):
        super().__init__(app, holder)
        self.items = None
        self.err = ""
        self.placed = False
        self.load()

    def load(self):
        from . import sources as S

        def work():
            try:
                cfg = self.app.cfg
                if not S.enabled(cfg, "iem"):
                    raise ValueError("the Iowa Environmental Mesonet source is off (Settings > Data sources)")
                j = self.app.store.http.get_json(f"{S.url(cfg, 'iem')}/geojson/network/WFO.geojson",
                                                 ttl=30 * 86400, disk_ttl=90 * 86400)
                items = []
                for f in (j or {}).get("features") or []:
                    p = f.get("properties") or {}
                    xy = (f.get("geometry") or {}).get("coordinates") or []
                    oid = str(f.get("id") or p.get("sid") or "").upper()
                    if not re.fullmatch(r"[A-Z]{3,4}", oid):
                        continue
                    items.append({"id": oid, "name": str(p.get("sname") or p.get("name") or oid),
                                  "state": str(p.get("state") or ""),
                                  "lat": xy[1] if len(xy) >= 2 else None, "lon": xy[0] if len(xy) >= 2 else None})
                self.items = items
            except Exception as e:  # a list that won't load says so on the card
                self.err = f"Couldn't load the offices: {e}"
                self.items = []
            self.bump()
        threading.Thread(target=work, daemon=True).start()

    def rows(self):
        from .alerts import office3
        from .util import distance_mi
        if not self.items:
            return []
        m = self.app.model or {}
        loc, pts = m.get("loc") or {}, m.get("pts") or {}
        mine = office3(pts.get("cwa") or pts.get("gridId"))
        cur = office3(self.app.cfg.get("alarm_office"))
        rows = []
        for o in self.items:
            d = distance_mi(loc["lat"], loc["lon"], o["lat"], o["lon"]) \
                if loc.get("lat") is not None and o.get("lat") is not None else None
            rows.append((d if d is not None else 9e9, o))
        rows.sort(key=lambda r: (r[0], r[1]["id"]))
        out = []
        for d, o in rows:
            three = office3(o["id"])
            marks = ("● " if three == cur else "  ") + ("⌂" if three == mine else " ")
            place = f"{o['name']}, {o['state']}".strip(", ")
            out.append({"cells": [(marks, "accent"), (f" {three:<5}", "value"), (f"{place[:40]:<41}", "text"),
                                  (f"{dist_text(self.app, d):>8}" if d < 9e9 else "", "dim")],
                        "find": f"{o['id']} {three} {place}", "office": three, "place": place})
        if not self.placed and out:
            self.placed = True
            self.cursor = next((i for i, r in enumerate(out) if r["office"] in (cur, mine)), 0)
        return out

    def head(self):
        return [("  Office Place", "label"), (" " * 34, "label"), ("Distance", "label"), ("  ● alarm ⌂ yours", "dim")]

    def empty_text(self):
        return self.err or "Loading the NWS offices…"

    def detail(self, row):
        return [f"NWS {row['office']} ({row['place']}). With Where set to office, the alarm sounds for every warning "
                "of the chosen types this office issues."]

    def keys(self, row):
        return [("enter", "use it", KEY_ENTER), ("y", "yours", "y")]

    def enter(self, row):
        self.app.cfg["alarm_office"] = f"{row['office']} ({row['place']})"
        self.save("alarm_office")
        self.close()
        self.app.flash(f"The alarm's office: NWS {row['office']}, {row['place']}")

    def act(self, k, row):
        if k == "y":
            self.app.cfg["alarm_office"] = ""
            self.save("alarm_office")
            self.close()
            self.app.flash("The alarm's office: yours (from your ZIP code)")
            return True
        return False


CARDS = {"sites": SitesCard, "layers": LayersCard, "alerts": AlertsCard, "placefiles": PlacefilesCard,
         "markers": MarkersCard, "data": DataCard, "keys": KeysCard, "tables": TablesCard, "wcolors": WarnColorsCard,
         "gps": GpsCard, "county": CountyCard, "office": OfficeCard}


def make(which, app, holder="app"):
    if which in ("atypes", "wtypes"):
        return TypesCard(app, holder, "alarm_types" if which == "atypes" else "radar_warn_types")
    cls = CARDS.get(which)
    return cls(app, holder) if cls is not None else None
