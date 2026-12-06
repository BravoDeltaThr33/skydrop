"""The Radar screen's controls: keys (skydrop's, the WASD layout or your own), the mouse
(drag to pan, right-drag to turn, wheel and double-click to zoom, dividers between panes),
the loop's clock, the Live and Archive views, panes, markers, copying coordinates and GPS."""

import calendar
import math
import os
import re
import threading
import time

from .config import intval, on
from .term import (KEY_DOWN, KEY_ESC, KEY_F, KEY_LEFT, KEY_NPAGE, KEY_PPAGE, KEY_RIGHT, KEY_SLEFT, KEY_SRIGHT,
                   KEY_UP, Mouse)
from .util import num

# map widths in miles: about 1.4x apart, from a city block or two to the whole country
ZOOMS = [5, 7, 10, 15, 20, 30, 40, 60, 85, 120, 170, 240, 340, 480, 680, 960, 1360, 1920, 2700]
ROT_STEP = 15.0
WHEEL_GAP = 0.03       # seconds: wheel reports closer than this are one notch
FRAME_STEPS = (10, 15, 20, 30, 40, 60)   # what # steps the loop's frames through
KEY_HOLD = 0.05        # seconds a pan, zoom or turn key holds the new picture back (keys in a row: one)

# Every radar action: (action, what it does, skydrop keys, WASD keys). Settings > Radar >
# Keys shows them all and takes your own key for any of them.
RADAR_ACTIONS = [
    ("pan:up", "Pan up", [KEY_UP], ["w"]),
    ("pan:down", "Pan down", [KEY_DOWN], ["s"]),
    ("pan:left", "Pan left", [KEY_LEFT], ["a"]),
    ("pan:right", "Pan right", [KEY_RIGHT], ["d"]),
    ("zoom:in", "Zoom in", ["+", "="], ["=", "+"]),
    ("zoom:out", "Zoom out", ["-", "_"], ["-", "_"]),
    ("rotate:left", "Turn the map left", ["("], ["q"]),
    ("rotate:right", "Turn the map right", [")"], ["e"]),
    ("rotate:north", "North up", ["^"], ["^"]),
    ("center", "Center on home", ["c"], ["c"]),
    ("toggle:crosshair", "Center crosshair", ["C"], ["C"]),
    ("product:next", "Next product", ["p"], ["p"]),
    ("product:prev", "Previous product", ["P"], ["P"]),
    ("tilt:up", "Elevation up", ["e"], ["]"]),
    ("tilt:down", "Elevation down", ["E"], ["["]),
    ("site:next", "Next radar", ["n"], ["n"]),
    ("site:prev", "Previous radar", ["N"], ["N"]),
    ("site:home", "Home radar", ["H"], ["H"]),
    ("card:sites", "Radar sites list", ["S"], ["S"]),
    ("source:toggle", "Site radar / mosaic", ["m"], ["g"]),
    ("site:auto", "Auto radar (the one nearest the map center)", ["g"], ["b"]),
    ("panes:cycle", "1, 2, 2 stacked or 4 panes", ["v"], ["v"]),
    ("pane:next", "Next pane", ["V"], ["V"]),
    ("inspect", "Inspect (crosshair readout)", ["x"], ["x"]),
    ("copy", "Copy the coordinates", ["X"], ["X"]),
    ("marker:add", "Add a marker at the mouse", ["@"], ["m"]),
    ("guide", "Radar guide", ["i"], ["i"]),
    ("info", "Data and technology behind the pictures", ["I"], ["I"]),
    ("time:play", "Play / pause", [" "], [" "]),
    ("time:back", "Step back", [","], [KEY_LEFT]),
    ("time:next", "Step forward", ["."], [KEY_RIGHT]),
    ("time:begin", "First frame", ["<"], [KEY_SLEFT]),
    ("time:end", "Last frame", [">"], [KEY_SRIGHT]),
    ("loop:-", "Shorter loop", ["["], [","]),
    ("loop:+", "Longer loop", ["]"], ["."]),
    ("speed:-", "Slower loop", [";"], [";"]),
    ("speed:+", "Faster loop", ["'"], ["'"]),
    ("delay:-", "Shorter pause at the loop's end", [":"], [":"]),
    ("delay:+", "Longer pause at the loop's end", ['"'], ['"']),
    ("frames:cycle", "Frames in a loop (10 to 60)", ["#"], ["#"]),
    ("archive", "Live / Archive", ["A"], ["A"]),
    ("atime:back", "Archive: an hour earlier", ["{"], ["{"]),
    ("atime:fwd", "Archive: an hour later", ["}"], ["}"]),
    ("archive:-1d", "Archive: a day earlier", [KEY_PPAGE], [KEY_PPAGE]),
    ("archive:+1d", "Archive: a day later", [KEY_NPAGE], [KEY_NPAGE]),
    ("archive:-10m", "Archive: 10 minutes earlier", [], []),
    ("archive:+10m", "Archive: 10 minutes later", [], []),
    ("archive:now", "Archive: now", [], []),
    ("archive:set", "Archive: type a time", [], []),
    ("toggle:cells", "Storm tracks", ["a"], ["k"]),
    ("tracks:cycle", "Past / forecast tracks (both, past, forecast)", ["T"], ["T"]),
    ("toggle:smooth", "Smoothing", ["o"], ["o"]),
    ("opacity:cycle", "Radar opacity (100% down to 30%)", ["%"], ["%"]),
    ("layer:next", "Mosaic layer", ["y"], ["y"]),
    ("basemap:next", "Background", ["b"], ["z"]),
    ("basemap:prev", "Background back", ["B"], ["B"]),
    ("toggle:labels", "City names", ["l"], ["l"]),
    ("toggle:temps", "Temperatures", ["t"], ["t"]),
    ("toggle:warnings", "Warnings", ["w"], ["W"]),
    ("toggle:range", "Range rings", ["d"], ["R"]),
    ("toggle:sites", "Radar sites", ["D"], ["D"]),
    ("toggle:markers", "Markers", ["M"], ["M"]),
    ("toggle:placefiles", "Placefiles", ["F"], ["F"]),
    ("card:layers", "Layers card", ["Y"], ["Y"]),
    ("card:alerts", "Alerts card", ["W"], ["!"]),
    ("alert:next", "Next alert in view", ["!"], ["\\"]),
    ("card:placefiles", "Placefiles card", ["f"], ["f"]),
    ("card:markers", "Markers card", [], []),
    ("card:data", "Radar data card", ["*"], ["*"]),
    ("card:keys", "Keys list", [], []),
    ("card:tables", "Color tables card", [], []),
    ("card:wcolors", "Warning colors card", [], []),
    ("card:gps", "GPS card", [], []),
    ("open", "Open a radar file or warning text", ["O"], ["O"]),
    ("gps:follow", "Follow the GPS", ["G"], ["G"]),
] + [(f"product:{key}", f"{name} ({cat})", [], [k]) for k, (cat, name, key) in zip(
    "`1234567890", [(c[0], c[1], c[2][0]) for c in (
        ("REF", "Reflectivity", ["ref"]), ("VEL", "Velocity", ["vel"]), ("SRM", "Storm-relative velocity", ["srv"]),
        ("SW", "Spectrum width", ["sw"]), ("CC", "Correlation coefficient", ["cc"]),
        ("ZDR", "Differential reflectivity", ["zdr"]), ("KDP", "Specific differential phase", ["kdp"]),
        ("HC", "Hydrometeor classification", ["hc"]), ("VIL", "Vertically integrated liquid", ["vil"]),
        ("ET", "Echo tops", ["et"]), ("ACC", "One-hour precipitation", ["p1h"]))])] + \
    [(f"product:l2{m.lower()}", f"Level 2 {m}", [], [KEY_F[i + 1]])
     for i, m in enumerate(("REF", "VEL", "SW", "ZDR", "PHI", "RHO", "CFP"))]
ACTION_NAMES = {a: name for a, name, _s, _w in RADAR_ACTIONS}

# radar toolbox choices kept in the config file, so the radar comes back as it was left
RADAR_PERSIST = (("product", "radar_product"), ("source", "radar_source"), ("panes", "radar_panes"),
                 ("smooth", "radar_smooth"), ("cells", "radar_cells"), ("labels", "radar_labels"),
                 ("temps", "radar_stations"), ("warnings", "radar_warnings"), ("layer", "radar_layer"),
                 ("span", "radar_span"), ("site", "radar_site"), ("layers", "radar_extra_layers"),
                 ("rot", "radar_rotate"), ("archive", "radar_archive"), ("atime", "radar_archive_time"),
                 ("past", "radar_tracks_past"), ("fcst", "radar_tracks_fcst"))
EXTRA_LAYERS = ("range", "sites", "markers", "placefiles")


def key_name(k):
    """A key as the Keys list shows it."""
    names = {KEY_UP: "↑", KEY_DOWN: "↓", KEY_LEFT: "←", KEY_RIGHT: "→", KEY_SLEFT: "Shift+←",
             KEY_SRIGHT: "Shift+→", KEY_PPAGE: "PgUp", KEY_NPAGE: "PgDn", " ": "Space", "\t": "Tab"}
    if k in names:
        return names[k]
    for n, f in KEY_F.items():
        if f == k:
            return f"F{n}"
    return str(k)


def parse_when(text):
    """'2025-05-16 23:00' (UTC; a T, a Z and seconds are fine too) -> epoch, or None."""
    m = re.match(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]+(\d{1,2}):?(\d{2})(?::(\d{2}))?)?\s*(?:z|utc)?\s*$",
                 str(text or ""), re.I)
    if not m:
        return None
    y, mo, d, hh, mm, ss = (int(x) if x else 0 for x in m.groups())
    try:
        t = calendar.timegm((y, mo, d, hh, mm, ss, 0, 0, 0))
    except (ValueError, OverflowError):
        return None
    if not (y >= 1991 and 1 <= mo <= 12 and 1 <= d <= 31 and hh < 24 and mm < 60):
        return None
    return float(t)


def when_text(t):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(t)) if t else ""


def clipboard_ok(term_name=""):
    """Does this terminal take clipboard text from apps (OSC 52)?"""
    from . import crt as C
    name = (str(term_name or C.TERMINAL.get("name") or "") + " " + os.environ.get("TERM_PROGRAM", "") + " " +
            os.environ.get("TERM", "")).lower()
    if os.environ.get("SKYDROP_WINDOW") or "skydrop" in name:
        return True
    if any(k in name for k in ("kitty", "ghostty", "wezterm", "foot", "alacritty", "contour", "konsole", "iterm")):
        return True
    if os.environ.get("WT_SESSION") or os.environ.get("TMUX"):
        return True
    return False


class RadarScreen:
    """Mixed into App: everything the Radar screen does with keys and the mouse."""

    # -- the loop's clock -----------------------------------------------------------------
    def animate(self, now):
        st = self.radar_state
        if self.screen_name() != "radar" or not st.get("playing") or self.local8s is not None:
            return False
        times = st.get("times") or []
        n = len(times) if times else (st.get("nframes") or 0)
        if n <= 1:
            return False
        due = self.next_frame_at()
        if due is None or now < due:
            return False
        f = st.get("frame")
        f = n - 1 if f is None else min(f, n - 1)
        # each frame is due its time after the last one was due, whenever the loop happened to
        # wake: other wakes (a key, the CRT's glass) can't bring frames early or push them late;
        # after a long sleep the loop goes on from now
        st["tick"] = due if now - due < 1.0 else now
        st["frame"] = 0 if f >= n - 1 else f + 1
        return True

    def next_frame_at(self):
        """When the radar loop's next frame is due (None: it isn't playing)."""
        st = self.radar_state
        if self.screen_name() != "radar" or not st.get("playing") or self.local8s is not None:
            return None
        times = st.get("times") or []
        n = len(times) if times else (st.get("nframes") or 0)
        if n <= 1:
            return None
        f = st.get("frame")
        f = n - 1 if f is None else min(f, n - 1)
        return st.get("tick", 0.0) + self.frame_wait(times, f, n)

    def frame_wait(self, times, f, n=None):
        """Seconds frame f stays up: the radar time to the next frame at the loop speed (minutes
        of radar time a second); the last frame holds for the end pause."""
        cfg = self.cfg
        n = n or len(times)
        if f >= n - 1:
            return max(0.1, intval(cfg, "radar_loop_delay", 0, 15000) / 1000.0)
        speed = max(1.0, min(99.99, num(cfg.get("radar_loop_speed")) or 5.0))
        if len(times) == n and n > 1:
            gap = (times[f + 1] - times[f]) / 60.0 / speed
        else:
            gap = 5.0 / speed
        return max(0.04, min(5.0, gap))

    def screen_name(self):
        from .app import SCREENS
        return SCREENS[self.idx][0]

    # -- saving the toolbox ----------------------------------------------------------------
    def radar_cfg_values(self):
        st = self.radar_state
        out = {}
        for sk, ck in RADAR_PERSIST:
            if sk == "layers":
                out[ck] = ",".join(k for k in EXTRA_LAYERS if st.get(k))
            elif sk == "site":
                out[ck] = st.get("site") or "auto"
            elif sk == "atime":
                out[ck] = when_text(st.get("atime"))
            elif sk == "rot":
                out[ck] = round(float(st.get("rot") or 0.0), 1)
            elif isinstance(st.get(sk), bool):
                out[ck] = "on" if st[sk] else "off"
            else:
                out[ck] = st.get(sk)
        return out

    def persist_radar(self):
        """Save toolbox choices that changed (product, source, panes, layers, zoom, site...)."""
        vals = self.radar_cfg_values()
        changed = [k for k, v in vals.items() if v is not None and self.cfg.get(k) != v]
        if not changed:
            return
        with self.store.cfg_lock:
            for k in changed:
                self.cfg[k] = vals[k]
        self.store.persist()
        self.settings.adopt(*changed)

    def save_cfg(self, *keys):
        """Config keys the radar changed itself (pane choices, splits, lists): saved now."""
        if keys:
            self.store.persist()
            self.settings.adopt(*keys)

    def radar_from_cfg(self):
        """Take the radar settings from the config (at start, and after Settings saves)."""
        from . import nexrad
        cfg, st = self.cfg, self.radar_state
        prod = cfg.get("radar_product") or "ref"
        st["product"] = prod if prod in nexrad.PRODUCT_BY_KEY else "ref"
        p = nexrad.PRODUCT_BY_KEY[st["product"]]
        if p.level2:
            st["tilt"] = st.get("tilt") if (st.get("tilt") or 0) >= 3 else nexrad.L2_TILT
        else:
            st["tilt"] = min(st.get("tilt", 0) or 0, len(p.tilts) - 1)
        st["source"] = cfg.get("radar_source") if cfg.get("radar_source") in ("site", "mosaic") else "site"
        panes = intval(cfg, "radar_panes", 1, 4)
        st["panes"] = panes if panes in (1, 2, 4) else 1
        for sk, ck in (("smooth", "radar_smooth"), ("cells", "radar_cells"), ("labels", "radar_labels"),
                       ("temps", "radar_stations"), ("warnings", "radar_warnings"), ("archive", "radar_archive"),
                       ("past", "radar_tracks_past"), ("fcst", "radar_tracks_fcst")):
            st[sk] = on(cfg, ck)
        st["layer"] = cfg.get("radar_layer") or "reflectivity"
        st["span"] = max(ZOOMS[0], min(ZOOMS[-1], int(num(cfg.get("radar_span")) or 120)))
        site = str(cfg.get("radar_site") or "auto").strip().upper()
        st["site"] = site if re.fullmatch(r"[KTPR][A-Z0-9]{3}", site) else None
        st["rot"] = round((num(cfg.get("radar_rotate")) or 0.0) % 360.0, 1)
        st["atime"] = parse_when(cfg.get("radar_archive_time")) if cfg.get("radar_archive_time") else None
        if st["archive"] and not st["atime"]:
            st["atime"] = float(int(time.time() - 86400) // 3600 * 3600)
        layers = cfg.get("radar_extra_layers")
        if layers is not None:
            want = {x.strip() for x in str(layers).split(",")}
            for k in EXTRA_LAYERS:
                st[k] = k in want
        st["pane"] = min(st.get("pane") or 0, st["panes"] - 1)

    # -- keys -----------------------------------------------------------------------------
    def radar_keymap(self):
        """key -> action for the layout chosen (skydrop or WASD) with your own keys on top."""
        layout = str(self.cfg.get("radar_keys") or "skydrop").lower()
        mine = self.cfg.get("radar_keymap") if isinstance(self.cfg.get("radar_keymap"), dict) else {}
        sig = (layout, tuple(sorted((str(a), str(k)) for a, k in mine.items())))
        cached = getattr(self, "_radar_keymap", None)
        if cached is not None and cached[0] == sig:
            return cached[1]
        out = {}
        for action, _name, sky, wasd in RADAR_ACTIONS:
            if action in mine:
                continue
            for k in (wasd if layout == "wasd" else sky):
                out.setdefault(k, action)
        for action, k in mine.items():
            if action in ACTION_NAMES and k:
                out[_key_from_name(k)] = action
        self._radar_keymap = (sig, out)
        return out

    def radar_avail(self):
        """The product IDs the radar on screen has scans of (None: mosaic, or not known yet)."""
        res = getattr(self, "last_radar", None)
        if self.radar is None or res is None or res.view.source != "site" or not res.view.site:
            return None
        return self.radar.site_products(res.view.site, end=res.view.end)

    def keys_of(self, action):
        """The keys that do an action now (for the guide and the Keys list)."""
        return [k for k, a in self.radar_keymap().items() if a == action]

    def radar_key(self, k):
        st = self.radar_state
        if st.get("inspect_on") and k in (KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN):
            self.move_inspect(k)
            return True
        if k == KEY_ESC and (st.get("inspect") is not None or st.get("inspect_on")):
            st["inspect"], st["inspect_on"] = None, False
            return True
        if k == KEY_ESC and (self.radar_state.get("file") or self.radar_state.get("opened")):
            self.radar_action("file:close")
            return True
        if not isinstance(k, str):
            return False
        action = self.radar_keymap().get(k)
        if action is None:
            return False
        self.radar_action(action)
        return True

    # -- actions --------------------------------------------------------------------------
    def radar_center(self):
        """(lat, lon) of the map's center."""
        st = self.radar_state
        loc = (self.model or {}).get("loc") or {}
        lat = st["lat"] if st.get("lat") is not None else loc.get("lat")
        lon = st["lon"] if st.get("lon") is not None else loc.get("lon")
        return lat, lon

    def active_pane(self):
        st = self.radar_state
        return max(0, min((st.get("panes") or 1) - 1, st.get("pane") or 0))

    def radar_action(self, action):
        """Everything the radar toolbox buttons and keys can do."""
        from . import nexrad, ui
        st = self.radar_state
        loc = (self.model or {}).get("loc") or {}
        kind, _, arg = action.partition(":")
        keep_frame = kind in ("time", "inspect", "guide", "toggle", "opacity", "speed", "frame", "copy", "card",
                              "marker", "delay", "rotate", "pane", "split", "gps", "open", "fold", "info", "tracks")
        pane = self.active_pane()
        if kind == "product":
            keys = [p.key for p in nexrad.PRODUCTS]
            cur = ui.pane_value(self, pane, "product")
            if arg in ("next", "prev"):
                i = keys.index(cur) if cur in keys else 0
                new = keys[(i + (1 if arg == "next" else -1)) % len(keys)]
            else:
                new = arg if arg in nexrad.PRODUCT_BY_KEY else cur
            old_p = nexrad.PRODUCT_BY_KEY.get(cur)
            prod = nexrad.PRODUCT_BY_KEY[new]
            tilt = ui.pane_value(self, pane, "tilt")
            if prod.level2:
                tilt = nexrad.tilt_to_l2(old_p, tilt) if old_p is not None and not old_p.level2 else \
                    (tilt if tilt >= 3 else nexrad.L2_TILT)
            else:
                tilt = nexrad.tilt_from_l2(tilt, prod) if old_p is not None and old_p.level2 else \
                    min(tilt, len(prod.tilts) - 1)
            changed = ui.set_pane_value(self, pane, "product", new) + ui.set_pane_value(self, pane, "tilt", tilt)
            self.save_cfg(*changed)
            st["source"] = "site"
            cat = nexrad.category_of(new)[0]
            self.flash(f"{'Pane ' + str(pane + 1) + ': ' if (st.get('panes') or 1) > 1 else ''}{cat} · {prod.name}"
                       + (" (Level 2: the whole volume, downloads when picked)" if prod.level2 else ""))
        elif kind == "tilt":
            prod = nexrad.PRODUCT_BY_KEY.get(ui.pane_value(self, pane, "product")) or nexrad.PRODUCTS[0]
            cur = ui.pane_value(self, pane, "tilt")
            if prod.level2:
                angles = self.l2_angles(pane)
                if arg in ("up", "down"):
                    if not angles:
                        self.flash("The volume's elevations show once it has loaded")
                        return
                    tenths = [int(round(a * 10)) for a in angles]
                    if arg == "up":
                        new = next((a for a in tenths if a > cur), None)
                    else:
                        new = next((a for a in reversed(tenths) if a < cur), None)
                    if new is None:
                        self.flash("Already at the " + ("highest" if arg == "up" else "lowest") + " elevation")
                        return
                else:
                    new = int(arg or nexrad.L2_TILT)
                self.save_cfg(*ui.set_pane_value(self, pane, "tilt", new))
                self.flash(f"Elevation {new / 10.0:.1f}°")
            else:
                n = len(prod.tilts)
                if n <= 1:
                    self.flash(f"{prod.name} comes from the whole scan; it has no tilts")
                    return
                if arg in ("up", "down"):
                    # in the toolbox's order (X Y Z, the low tilts some radars have, before 0.5°), past
                    # the ones this radar doesn't send when that's known
                    seq = [k for k in nexrad.SLOT_ORDER if k < n]
                    avail = self.radar_avail()
                    if avail:
                        seq = [k for k in seq if k == cur or any(a in avail for a in prod.tilts[k])]
                    i = seq.index(cur) if cur in seq else 0
                    j = i + (1 if arg == "up" else -1)
                    new = seq[j] if 0 <= j < len(seq) else cur
                else:
                    new = int(arg or 0)
                new = max(0, min(n - 1, new))
                if new == cur and arg in ("up", "down"):
                    self.flash("Already at the " + ("highest" if arg == "up" else "lowest") + " tilt")
                    return
                self.save_cfg(*ui.set_pane_value(self, pane, "tilt", new))
                label = nexrad.tilt_label(prod, new)
                low = label in ("X", "Y", "Z")
                self.flash(f"Elevation {label}, a tilt below 0.5° (the scan shows the exact angle)" if low else
                           f"Elevation about {label} (the scan shows the exact angle)")
        elif kind == "site":
            self.radar_site_step(arg, loc)
        elif kind == "source":
            st["source"] = ("mosaic" if st.get("source") == "site" else "site") if arg == "toggle" else arg
            self.flash("Site radar (one radar, Level 3 or Level 2)" if st["source"] == "site" else
                       "National radar mosaic (NOAA MRMS)")
        elif kind == "panes":
            if arg == "cycle":       # 1, 2 side by side, 2 stacked, 4, and 1 again
                n = st.get("panes") or 1
                stacked = n == 2 and on(self.cfg, "radar_pane_stack")
                st["panes"] = 2 if n == 1 or (n == 2 and not stacked) else 4 if n == 2 else 1
                if st["panes"] == 2:
                    self.cfg["radar_pane_stack"] = "off" if n == 1 else "on"
                    self.save_cfg("radar_pane_stack")
            elif arg in ("2s", "2x"):
                st["panes"] = 2
                self.cfg["radar_pane_stack"] = "on" if arg == "2s" else "off"
                self.save_cfg("radar_pane_stack")
            else:
                st["panes"] = int(arg)
                if st["panes"] == 2 and arg == "2":
                    self.cfg["radar_pane_stack"] = "off"
                    self.save_cfg("radar_pane_stack")
            st["pane"] = min(st.get("pane") or 0, st["panes"] - 1)
            stacked = st["panes"] == 2 and on(self.cfg, "radar_pane_stack")
            self.flash(f"{st['panes']} linked pane{'s' if st['panes'] > 1 else ''}" + (", stacked" if stacked else "")
                       + ("; click a pane to work on it" if st["panes"] > 1 else ""))
        elif kind == "pane":
            n = st.get("panes") or 1
            st["pane"] = (pane + 1) % n if arg == "next" else max(0, min(n - 1, int(arg or 0)))
            if n > 1:
                self.flash(f"Pane {st['pane'] + 1}: the toolbox and keys work on it")
            else:
                cyc = [key_name(k) for k in self.keys_of("panes:cycle")]
                self.flash("One pane: " + (f"{cyc[0]} shows 2 or 4" if cyc else "the Panes row shows 2 or 4"))
        elif kind in ("pbase", "basemap"):
            self.step_background(pane, arg)
        elif kind == "inspect":
            st["inspect_on"] = not st.get("inspect_on")
            if st["inspect_on"]:
                if st.get("inspect") is None:
                    lat, lon = self.radar_center()
                    st["inspect"] = (lat, lon) if lat is not None else None
                self.flash("Inspect: arrows move the crosshair, x or Esc stops")
            else:
                st["inspect"] = None
        elif kind == "guide":
            self.guide, self.guide_kind = 0, "radar"
        elif kind == "info":
            self.open_info("radar")
        elif kind == "tracks":
            self.cycle_tracks()
        elif kind == "alert":
            self.next_alert()
        elif kind == "toggle":
            if arg == "crosshair":
                self.cfg["radar_crosshair"] = "off" if on(self.cfg, "radar_crosshair") else "on"
                self.save_cfg("radar_crosshair")
                self.flash(f"Center crosshair {'on' if on(self.cfg, 'radar_crosshair') else 'off'}")
                return
            if arg == "smooth" and (st.get("panes") or 1) > 1 and pane:
                new = not ui.pane_value(self, pane, "smooth")
                self.save_cfg(*ui.set_pane_value(self, pane, "smooth", new))
                self.flash(f"Pane {pane + 1} smoothing {'on' if new else 'off'}")
                return
            st[arg] = not st.get(arg)
            if arg == "smooth" and _plist_has(self.cfg, "radar_pane_smooth"):
                self.save_cfg(*ui.set_pane_value(self, 0, "smooth", st[arg]))
            names = {"cells": "Storm tracks and symbols", "smooth": "Smoothing", "labels": "City names",
                     "temps": "Station temperatures", "warnings": "Warning outlines", "range": "Range rings",
                     "sites": "Radar sites", "markers": "Markers", "placefiles": "Placefiles",
                     "past": "Storm tracks: past positions", "fcst": "Storm tracks: forecast positions"}
            self.flash(f"{names.get(arg, arg)} {'on' if st[arg] else 'off'}")
        elif kind == "layer":
            order = ["reflectivity", "type", "radar+sat", "satellite"]
            cur = st.get("layer") or "reflectivity"
            st["layer"] = order[(order.index(cur) + 1) % len(order)] if arg == "next" else arg
            st["source"] = "mosaic"
            self.flash(f"Mosaic layer: {st['layer']}")
        elif kind == "time":
            n = len(st.get("times") or []) or st.get("nframes") or 1
            cur = st["frame"] if st["frame"] is not None else n - 1
            if arg == "play":
                st["playing"] = not st["playing"]
                st["tick"] = time.time()
            else:
                st["playing"] = False
                st["frame"] = {"begin": 0, "back": max(0, cur - 1), "next": min(n - 1, cur + 1),
                               "end": None}.get(arg, cur)
        elif kind == "frame":
            st["playing"] = False
            st["frame"] = max(0, int(arg or 0))
        elif kind == "archive":
            self.archive_action(arg)
            keep_frame = False
        elif kind == "atime":
            self.archive_action(arg)
        elif kind in ("loop", "speed", "opacity", "delay", "frames"):
            self.step_setting(kind, arg)
            keep_frame = kind not in ("loop", "frames")
        elif kind == "zoom":
            self.zoom(arg)
        elif kind == "rotate":
            if arg == "north":
                st["rot"] = 0.0
                self.flash("North up")
            else:
                d = ROT_STEP if arg == "right" else -ROT_STEP if arg == "left" else float(arg or 0)
                st["rot"] = round((float(st.get("rot") or 0.0) + d) % 360.0, 1)
                self.flash(f"Map turned: {st['rot']:.0f}° at the top" + ("  (^ turns north up)" if st["rot"] else ""))
            if self.radar is not None:
                self.radar.hold(KEY_HOLD)
        elif kind == "pan":
            self.pan(arg)
        elif kind == "center":
            st["lat"], st["lon"] = None, None
            st["site"] = None
            st["auto_site"] = None
            self.flash("Centered on home; the radar follows the map again")
        elif kind == "go":
            try:
                lat, lon = (float(x) for x in arg.split(","))
            except ValueError:
                return
            st["lat"], st["lon"] = lat, lon
            self.flash("Centered on the alert (c returns home)")
        elif kind == "copy":
            self.copy_coords()
        elif kind == "marker":
            self.add_marker(arg)
        elif kind == "card":
            self.open_radar_card(arg)
        elif kind == "open":
            self.ask("Open a radar file or warning text (a path or an address):",
                     self.cfg.get("radar_last_file") or "", self.open_file)
        elif kind == "file":
            if arg == "close":
                was = "the live radar" if st.get("file") else "the map without the opened warnings"
                st["file"], st["file_seen"], st["opened"] = None, None, None
                if self.radar is not None:
                    self.radar.opened = []
                self.flash(f"Back to {was}")
        elif kind == "fold":
            # a sidebar card's arrow: roll it up into its title bar, or down again (kept)
            shut = ui.rolled_sections(self.cfg)
            shut.symmetric_difference_update({arg})
            self.cfg["radar_rolled"] = ",".join(sid for sid, _t in ui.RADAR_SECTIONS if sid in shut)
            self.save_cfg("radar_rolled")
        elif kind == "gps":
            self.cfg["radar_follow_gps"] = "off" if on(self.cfg, "radar_follow_gps") else "on"
            self.save_cfg("radar_follow_gps")
            follow = on(self.cfg, "radar_follow_gps")
            if follow and str(self.cfg.get("gps") or "off") == "off":
                self.flash("Follow GPS is on, but no GPS is set: Settings > Radar > Location (GPS)")
            else:
                self.flash(f"Follow the GPS {'on' if follow else 'off'}")
        if not keep_frame:
            st["frame"] = None  # the view changed: start again from the latest frame

    def step_setting(self, kind, arg):
        key, lo, hi, step = {"loop": ("radar_loop_min", 1, 2880, None), "speed": ("radar_loop_speed", 1, 99.99, None),
                             "opacity": ("radar_opacity", 30, 100, 10), "delay": ("radar_loop_delay", 0, 15000, 500),
                             "frames": ("radar_frames", 2, 60, 2)}[kind]
        cur = num(self.cfg.get(key))
        cur = lo if cur is None else cur
        up = arg == "+"
        if arg == "cycle" and kind == "opacity":     # % : 100, 90 … 30, then 100 again
            val = cur - step if cur - step >= lo else hi
        elif arg == "cycle":                         # # : 10, 15, 20, 30, 40, 60 frames, then 10 again
            val = next((x for x in FRAME_STEPS if x > cur), FRAME_STEPS[0])
        elif kind == "loop":   # 5, 10, 15, 20, 30, 45, 60, 90 minutes, 2, 3, 4, 6, 8, 12, 18, 24, 36, 48 hours
            steps = [1, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720, 1080, 1440, 2160, 2880]
            val = next((s for s in steps if s > cur), hi) if up else next((s for s in reversed(steps) if s < cur), lo)
        elif kind == "speed":
            steps = [1, 2, 3, 5, 7.5, 10, 15, 20, 30, 45, 60, 99.99]
            val = next((s for s in steps if s > cur + 1e-6), hi) if up else \
                next((s for s in reversed(steps) if s < cur - 1e-6), lo)
        else:
            val = cur + (step if up else -step)
        val = max(lo, min(hi, val))
        self.cfg[key] = int(val) if float(val).is_integer() else val
        self.save_cfg(key)
        if kind == "loop":
            msg = f"Loop: the last {fmt_minutes(self.cfg[key])}"
        elif kind == "speed":
            msg = f"Loop speed: {self.cfg[key]:g} minutes of radar time a second"
        elif kind == "delay":
            msg = f"Pause at the loop's end: {self.cfg[key] / 1000:g} s"
        elif kind == "frames":
            msg = f"Up to {self.cfg[key]} frames in a loop"
        else:
            msg = f"Radar opacity: {self.cfg[key]}%"
        self.flash(msg)

    def step_background(self, pane, arg):
        """The Map card's Style row (◀ ▶) and b / B: the active pane's background, the next or the
        one before. One pane's background is the Background setting itself; with more panes, or
        once a pane has its own, the pane's own."""
        from . import ui
        order = ["classic", "imagery", "topo", "plain", "osm", "custom"]
        if not str(self.cfg.get("radar_map_url") or "").strip():
            order.remove("custom")              # no address for a background of your own
        cur = ui.pane_value(self, pane, "basemap")
        step = -1 if arg == "prev" else 1
        new = order[(order.index(cur) + step) % len(order)] if cur in order else order[0]
        own = (ui._plist(self.cfg, "radar_pane_basemaps", 4)[pane] if pane < 4 else "")
        if pane == 0 and not own:
            self.cfg["radar_basemap"] = new
            self.save_cfg("radar_basemap")
        else:
            self.save_cfg(*ui.set_pane_value(self, pane, "basemap", new))
        from .screens2 import BASEMAP_SHORT
        name = BASEMAP_SHORT.get(new, new)
        self.flash(f"Pane {pane + 1} background: {name}" if (self.radar_state.get("panes") or 1) > 1
                   else f"Background: {name}")

    def cycle_tracks(self):
        """T: the storm tracks' past and forecast parts: both, the past only, the forecast only."""
        st = self.radar_state
        past, fcst = st.get("past", True), st.get("fcst", True)
        past, fcst = (True, False) if past and fcst else (False, True) if past else (True, True)
        st["past"], st["fcst"] = past, fcst
        if not st.get("cells", True):
            st["cells"] = True
        self.flash("Storm tracks: " + ("past and forecast" if past and fcst else "past only" if past
                                       else "forecast only"))

    def next_alert(self):
        """! : the next alert in view (as listed on the Alerts in view card), the map on it."""
        st = self.radar_state
        gos = st.get("_alert_gos") or []
        if not gos:
            self.flash("No alerts in view")
            return
        at = st.get("_alert_at")
        i = next((k for k, g in enumerate(gos) if g[0] == at), -1)
        i = (i + 1) % len(gos)
        action, name = gos[i]
        self.radar_action(action)
        st["_alert_at"] = action
        self.flash(f"Alert {i + 1} of {len(gos)}: {name}" + ("  (c returns home)" if i == 0 else ""))

    def archive_action(self, arg):
        st = self.radar_state
        now = time.time()
        if arg in ("", "toggle", "on", "off", "live"):
            want = (not st.get("archive")) if arg in ("", "toggle") else arg == "on"
            st["archive"] = want
            if want and not st.get("atime"):
                st["atime"] = float(int(now - 86400) // 3600 * 3600)
            self.flash(("Archive view: the loop ends at " + when_text(st["atime"]) + " UTC; { } move it an hour")
                       if want else "Live view")
            return
        if arg == "set":
            self.ask("Archive time, UTC (YYYY-MM-DD HH:MM):", when_text(st.get("atime") or now - 86400),
                     self.set_archive_time)
            return
        if arg == "now":
            st["atime"] = float(int(now) // 300 * 300)
        else:
            d = {"back": -3600, "fwd": 3600, "-1d": -86400, "+1d": 86400, "-1h": -3600, "+1h": 3600,
                 "-10m": -600, "+10m": 600}.get(arg)
            if d is None:
                return
            if d > 0 and not st.get("archive"):     # live already ends now: nothing later to go to
                self.flash("Live view: nothing is later than now (A opens the archive)")
                return
            st["atime"] = float(min(now, (st.get("atime") or now) + d))
        st["archive"] = True
        st["frame"] = None
        if self.radar is not None:
            self.radar.hold(0.4)
        self.flash(f"Archive: the loop ends at {when_text(st['atime'])} UTC")

    def set_archive_time(self, text):
        t = parse_when(text)
        if t is None:
            self.flash("That isn't a time: type it as 2025-05-16 23:00 (UTC)")
            return
        if t > time.time():
            self.flash("That's in the future: the archive ends now")
            return
        st = self.radar_state
        st["atime"], st["archive"], st["frame"] = t, True, None
        self.persist_radar()
        self.flash(f"Archive: the loop ends at {when_text(t)} UTC")

    def zoom(self, arg, at=None):
        """One step in or out (about 1.4x); at=(view, px, py) keeps that point where it is."""
        st = self.radar_state
        span = st["span"]
        if arg == "in":
            smaller = [z for z in ZOOMS if z < span - 0.5]
            new = smaller[-1] if smaller else span
        else:
            bigger = [z for z in ZOOMS if z > span + 0.5]
            new = bigger[0] if bigger else span
        if new == span:
            return
        if at is not None:
            from .radar import inv_merc
            view, px, py = at
            mx, my = view.px_to_merc(px, py)
            f = new / float(span)
            lat, lon = inv_merc(mx + (view.cx - mx) * f, my + (view.cy - my) * f)
            st["lat"], st["lon"] = lat, lon
            if arg == "in" and self.radar is not None and self.auto_site():
                # zooming in on a place: the radar nearest it gets its newest scan here meanwhile
                self.radar.warm_at(view, *inv_merc(mx, my))
        st["span"] = new
        if self.radar is not None:
            self.radar.hold(KEY_HOLD)

    def auto_site(self):
        """True when the radar shown follows the map (Auto), rather than one chosen."""
        st = self.radar_state
        return not st.get("site") and str(self.cfg.get("radar_site") or "auto").strip().upper() in ("", "AUTO")

    def pan(self, way):
        st = self.radar_state
        lat, lon = self.radar_center()
        if lat is None:
            return
        rot = math.radians(float(st.get("rot") or 0.0))
        dx, dy = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}[way]
        # up the screen is the map's bearing when it's turned
        ex, ny = dx * math.cos(rot) + dy * math.sin(rot), -dx * math.sin(rot) + dy * math.cos(rot)
        step_mi = st["span"] / 4
        st["lat"] = lat + ny * step_mi / 69.0
        st["lon"] = lon + ex * step_mi / (69.0 * max(0.2, math.cos(math.radians(lat))))
        st["frame"] = None
        if self.radar is not None:
            self.radar.hold(KEY_HOLD)

    def l2_angles(self, pane):
        """Elevations (degrees) of the Level 2 volume a pane shows, once it has loaded."""
        panes = self.layout.get("panes") or []
        if pane < len(panes) and panes[pane][4] is not None:
            return list((panes[pane][4].l2 or {}).get("angles") or [])
        return []

    def radar_site_step(self, arg, loc):
        from . import nexrad
        st = self.radar_state
        if arg == "auto":
            shown = getattr(getattr(self, "last_radar", None), "view", None)
            here = st.get("auto_site") or (shown.site if shown is not None and shown.source == "site" else None)
            if st.get("site") is None and here:   # Auto was on: stay on this radar
                st["site"], st["source"] = here, "site"
                self.flash(f"Staying on {st['site']} (Auto is off; click Auto to follow the map again)")
                return
            st["site"] = None
            st["auto_site"] = None
            self.flash("Radar: Auto (the one nearest the map center)")
            return
        if self.radar is None:
            return
        lat, lon = self.radar_center()
        if lat is None:
            return
        if arg == "home":
            home = str(self.cfg.get("radar_home_site") or "").strip().upper()
            if not home:
                near = nexrad.nearest_sites(self.radar.sites(block=False), loc.get("lat") or lat,
                                            loc.get("lon") or lon, n=1)
                home = near[0]["id"] if near else ""
            if not home:
                self.flash("The radar list is still loading…")
                return
            arg = home
        if arg == "menu":
            self.open_radar_card("sites")
            return
        if arg == "nearest":
            near = nexrad.nearest_sites(self.radar.sites(block=False), lat, lon, n=1)
            if not near:
                self.flash("The radar list is still loading…")
                return
            arg = near[0]["id"]
        if arg not in ("prev", "next"):
            info = self.radar.site_info(arg)
            st["site"], st["source"] = arg, "site"
            if on(self.cfg, "radar_center_new") and info.get("lat") is not None:
                st["lat"], st["lon"] = info["lat"], info["lon"]
            kind = "TDWR" if info.get("type") == "TDWR" else "Radar"
            self.flash(f"{kind} {arg} {str(info.get('name') or '').title()}")
            return
        near = nexrad.nearest_sites(self.radar.sites(block=False), lat, lon, n=12)
        if not near:
            self.flash("The radar list is still loading…")
            return
        ids = [x["id"] for x in near]
        cur = st.get("site") or st.get("auto_site") or ids[0]
        i = ids.index(cur) if cur in ids else 0
        pick = near[(i + (-1 if arg == "prev" else 1)) % len(near)]
        st["site"] = pick["id"]
        st["source"] = "site"
        if on(self.cfg, "radar_center_new"):
            st["lat"], st["lon"] = pick["lat"], pick["lon"]
        self.flash(f"Radar {pick['id']} {pick['name'].title()}, {self.fmt.dist(pick['dist'])} from the map center")

    def move_inspect(self, k):
        st = self.radar_state
        lat, lon = st.get("inspect") or self.radar_center()
        if lat is None:
            return
        step_mi = max(0.25, st["span"] / 60.0)
        rot = math.radians(float(st.get("rot") or 0.0))
        dx, dy = {KEY_LEFT: (-1, 0), KEY_RIGHT: (1, 0), KEY_UP: (0, 1), KEY_DOWN: (0, -1)}[k]
        ex, ny = dx * math.cos(rot) + dy * math.sin(rot), -dx * math.sin(rot) + dy * math.cos(rot)
        lat += ny * step_mi / 69.0
        lon += ex * step_mi / (69.0 * max(0.2, math.cos(math.radians(lat))))
        st["inspect"] = (lat, lon)

    # -- copying, markers, files ------------------------------------------------------------
    def copy_coords(self):
        st = self.radar_state
        pt = st.get("hover") or st.get("inspect") or self.radar_center()
        if not pt or pt[0] is None:
            return
        text = f"{pt[0]:.4f}, {pt[1]:.4f}"
        if clipboard_ok():
            from . import crt as C
            try:
                self.term.write(C.osc52(text))
                self.term.flush()
                self.flash(f"Copied {text}")
                return
            except Exception:
                pass
        self.flash(f"{text}   (this terminal takes no clipboard text: select it to copy)", 8)

    def add_marker(self, arg=""):
        st = self.radar_state
        pt = st.get("hover") or st.get("inspect") or self.radar_center()
        if not pt or pt[0] is None:
            return
        lst = self.cfg.get("marker_list") if isinstance(self.cfg.get("marker_list"), list) else []
        name = f"Marker {len(lst) + 1}"
        lst = lst + [{"name": name, "lat": round(pt[0], 5), "lon": round(pt[1], 5), "icon": "pin", "color": "",
                      "image": ""}]
        self.cfg["marker_list"] = lst
        st["markers"] = True
        self.save_cfg("marker_list")
        self.store.version += 1    # the model takes the markers from the config
        self.flash(f"{name} added at {pt[0]:.4f}, {pt[1]:.4f} (the Markers card renames it)")

    def open_file(self, text):
        """Open file: a Level 2 or Level 3 radar file, or a saved warning text, on disk or at
        an address (fetched in the background; the main loop finishes it)."""
        from . import warntext
        text = str(text or "").strip().strip('"').strip("'")
        if not text:
            return
        if text.startswith(("https://", "http://")):
            self.cfg["radar_last_file"] = text
            self.save_cfg("radar_last_file")
            self.flash("Opening the address…")
            threading.Thread(target=self._fetch_open, args=(text,), daemon=True).start()
            return
        path = os.path.expanduser(text)
        if not os.path.isfile(path):
            self.flash(f"No such file: {text}")
            return
        path = os.path.abspath(path)
        self.cfg["radar_last_file"] = path
        self.save_cfg("radar_last_file")
        try:
            with open(path, "rb") as fh:
                head = fh.read(warntext.SNIFF)
                if warntext.is_text_product(head):
                    raw = head + fh.read(warntext.TEXT_MAX)
                    self.open_warning_text(path, raw)
                    return
        except OSError as e:
            self.flash(f"Couldn't open {os.path.basename(path)}: {e.strerror or e}")
            return
        self.open_radar_file(path)

    def _fetch_open(self, url):
        from . import warntext
        from .net import ApiError
        try:
            raw = self.store.http.get_bytes(url, ttl=3600, disk_ttl=86400, sniff=False)
            self.opened_pending = ("text", url, raw) if warntext.is_text_product(raw[:warntext.SNIFF]) \
                else ("radar", url, None)
        except ApiError as e:
            self.opened_pending = ("error", url, str(e))
        except Exception as e:  # a bad answer mustn't take the app down
            self.opened_pending = ("error", url, f"{type(e).__name__}: {e}")
        self.store.version += 1        # the main loop looks again

    def open_pending(self):
        """The main loop's part of opening an address: show what came back."""
        got, self.opened_pending = self.opened_pending, None
        if not got:
            return
        kind, url, payload = got
        if kind == "text":
            self.open_warning_text(url, payload)
        elif kind == "radar":
            self.open_radar_file(url)
        else:
            self.flash(f"Couldn't open {url}: {payload}", 8)

    def open_radar_file(self, path):
        st = self.radar_state
        st["file"] = path
        st["file_seen"] = None
        st["source"] = "site"
        st["frame"] = None
        self.flash("Opening the file… (Esc goes back to the live radar)")

    def open_warning_text(self, path, raw):
        """A saved warning text: its outlines on the map (until Esc), the map on the newest,
        and its text in the Alerts card's reader."""
        from . import warntext
        try:
            ws = warntext.parse(bytes(raw[:warntext.TEXT_MAX]).decode("utf-8", "replace"))
        except Exception as e:  # a strange file mustn't take the app down
            self.flash(f"Couldn't read {os.path.basename(path)}: {type(e).__name__}: {e}", 8)
            return
        if not ws:
            self.flash(f"{os.path.basename(path)} has no warning in it")
            return
        st = self.radar_state
        drawn = [w for w in ws if w.get("rings")]
        st["opened"] = (path, tuple(sorted({w["phen"] for w in drawn})))
        if self.radar is not None:
            self.radar.opened = drawn
        st["warnings"] = True
        w = (drawn or ws)[-1]
        bb = w.get("bbox")
        if bb:
            st["lat"], st["lon"] = (bb[1] + bb[3]) / 2, (bb[0] + bb[2]) / 2
            wide = (bb[2] - bb[0]) * 69.0 * math.cos(math.radians(st["lat"]))
            view = getattr(getattr(self, "last_radar", None), "view", None)
            tall = view.h * view.yscale / float(view.w) if view is not None and view.w else 0.66
            need = max(wide, (bb[3] - bb[1]) * 69.0 / max(0.2, tall)) * 1.3   # all of it, with a margin
            cur = st.get("span") or 120
            if cur < need or cur > max(15, need * 3):
                st["span"] = next((z for z in ZOOMS if z >= max(10, need)), ZOOMS[-1])
        st["frame"] = None
        from . import radarcards
        card = radarcards.make("alerts", self, holder="app")
        if card is not None:
            card.show_opened(w)
            self.card = card
        more = f" (and {len(ws) - 1} more)" if len(ws) > 1 else ""
        where = "" if drawn else "; it has no polygon to draw"
        self.flash(f"{warntext.describe(w)}{more}{where}. Esc clears it from the map", 8)

    def file_opened(self, res):
        """An opened file's first picture: the map goes to its radar, and a Level 2 file
        switches the pane to the Level 2 product nearest the one picked."""
        from . import nexrad, ui
        st = self.radar_state
        info = res.file or {}
        path = info.get("path")
        if not path or st.get("file") != path or st.get("file_seen") == path:
            return
        st["file_seen"] = path
        if info.get("lat") is not None:
            st["lat"], st["lon"] = info["lat"], info["lon"]
        cur = ui.pane_value(self, 0, "product")
        if info.get("kind") == "Level 2" and not nexrad.PRODUCT_BY_KEY[cur].level2:
            new = nexrad.L2_OF.get(cur, "l2ref")
            self.save_cfg(*ui.set_pane_value(self, 0, "product", new) + ui.set_pane_value(self, 0, "tilt",
                                                                                          nexrad.L2_TILT))
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(info["time"])) if info.get("time") else ""
        self.flash(f"{info.get('name')}: {info.get('kind')}" + (f" from {info['site']}" if info.get("site") else "")
                   + (f", {when}" if when else "") + ". Esc goes back to the live radar", 8)

    # -- the prompt line (Open file, the archive's time) --------------------------------------
    def ask(self, title, text, done):
        self.prompt = {"title": title, "text": str(text or ""), "done": done}

    def prompt_key(self, k):
        from .term import KEY_BACKSPACE, KEY_ENTER, Paste
        p = self.prompt
        if isinstance(k, Paste):
            p["text"] += k.text.replace("\n", " ").replace("\r", "")
        elif k == KEY_ESC:
            self.prompt = None
        elif k in (KEY_ENTER, "\r", "\n"):
            self.prompt = None
            p["done"](p["text"])
        elif k == KEY_BACKSPACE or k in ("\x7f", "\x08"):
            p["text"] = p["text"][:-1]
        elif k == "\x15":
            p["text"] = ""
        elif isinstance(k, str) and len(k) == 1 and k.isprintable():
            p["text"] += k
        return True

    def draw_prompt(self, canvas, H, W):
        """The line being typed, on the status line (enter takes it, Esc gives up)."""
        p = self.prompt
        y = H - 1
        head = f" {p['title']} "
        tail = "  enter · esc "
        room = max(4, W - len(head) - len(tail) - 2)
        text = p["text"][-room:]
        line = [(head, "stkey"), (" " + text, "status")]
        used = len(head) + 1 + len(text)
        line.append((" " * max(0, W - used - len(tail)), "status"))
        line.append((tail, "status"))
        canvas.put(y, 0, line, W)
        canvas.cursor = (y, min(W - 1, used))

    # -- cards --------------------------------------------------------------------------------
    def open_radar_card(self, which):
        from . import radarcards
        card = radarcards.make(which, self, holder="app")
        if card is not None:
            self.card = card

    # -- the mouse ---------------------------------------------------------------------------
    def radar_hit(self, ev):
        """((lat, lon), result, pane, (px, py)) under the mouse on the radar map, or None."""
        lay = self.layout
        top = lay.get("body_top")
        if top is None:
            return None
        for k, (gx, gy, gw, gh, res) in enumerate(lay.get("panes") or []):
            if res is None:
                continue
            cx, cy = ev.x - gx, ev.y - top - gy
            if 0 <= cx < gw and 0 <= cy < gh:
                px = (cx + 0.5) / gw * res.view.w
                py = (cy + 0.5) / gh * res.view.h
                return res.view.from_px(px, py), res, k, (px, py)
        return None

    def divider_at(self, ev):
        lay = self.layout
        top = lay.get("body_top")
        if top is None:
            return None
        for kind, x0, y0, x1, y1 in lay.get("dividers") or []:
            if x0 <= ev.x <= x1 and y0 <= ev.y - top <= y1:
                return kind
        return None

    def radar_mouse(self, ev):
        """The mouse over the radar map (the sidebar and the bars are the app's)."""
        st = self.radar_state
        lay = self.layout
        if ev.kind == "move":
            if st.get("drag") or st.get("rdrag") or st.get("split_drag"):
                return True
            hit = self.radar_hit(ev)
            new = hit[0] if hit else None
            ctrl = bool(getattr(ev, "mods", 0) & 4)
            changed = new != st.get("hover") or ctrl != bool(st.get("ctrl")) or \
                (hit[2] if hit else None) != st.get("hover_pane")
            if new != st.get("hover"):
                st["hover_t"] = time.time()
            st["hover"], st["ctrl"], st["hover_pane"] = new, ctrl, (hit[2] if hit else None)
            site = self.site_at(ev) if hit and on(self.cfg, "radar_site_hover") else None
            changed = changed or site != st.get("hover_site")
            st["hover_site"] = site
            return True if changed else None
        if ev.kind in ("wheel_up", "wheel_down"):
            now = time.time()
            last = st.get("wheel_at")
            if last is not None and last[1] == ev.kind and 0 <= now - last[0] < WHEEL_GAP:
                return None             # the same notch: Ghostty reports each one three times
            st["wheel_at"] = (now, ev.kind)
            hit = self.radar_hit(ev)
            at = (hit[1].view, *hit[3]) if hit else None
            self.zoom("in" if ev.kind == "wheel_up" else "out", at)
            st["frame"] = None
            return True
        if st.get("split_drag") and ev.kind in ("drag", "release"):
            return self.split_drag(ev)
        if st.get("rdrag") and ev.kind in ("drag", "release"):
            return self.rotate_drag(ev)
        if st.get("drag") and ev.kind in ("drag", "release") and ev.button == 0:
            return self.radar_drag(ev)
        if ev.kind == "release" and st.get("drag"):
            return self.radar_drag(ev)
        if ev.kind != "press":
            return True
        top = lay.get("body_top")
        for row, x0, x1, action in lay.get("toolbar_hits") or []:
            if ev.y - top == row and x0 <= ev.x < x1:
                self.click_blink(ev.y, x0, x1)
                self.radar_action(action)
                return True
        div = self.divider_at(ev)
        if div and ev.button == 0:
            st["split_drag"] = div
            return True
        hit = self.radar_hit(ev)
        if hit is None:
            return True
        (lat, lon), res, k, (px, py) = hit
        now = time.time()
        last = st.get("last_press")
        double = last is not None and now - last[0] < 0.4 and last[1] == ev.button and \
            abs(last[2] - ev.x) <= 1 and abs(last[3] - ev.y) <= 1
        st["last_press"] = None if double else (now, ev.button, ev.x, ev.y)
        if k != st.get("pane") and k < (st.get("panes") or 1):
            st["pane"] = k
        if ev.button == 0 and res.north:
            x0, y0, x1, y1 = res.north
            cw = res.view.w / max(1, (lay.get("panes") or [(0, 0, 1, 1, None)])[k][2])
            if x0 - cw <= px <= x1 + cw and y0 - cw <= py <= y1 + cw:
                st["rot"] = 0.0
                self.flash("North up")
                return True
        if double and ev.button in (0, 2):
            self.zoom("in" if ev.button == 0 else "out", (res.view, px, py))
            st["drag"], st["rdrag"] = None, None
            return True
        if ev.button == 0:
            view = res.view
            st["drag"] = (ev.x, ev.y, view, view.cx, view.cy, False, lat, lon, k)
        elif ev.button == 2:
            st["rdrag"] = (ev.x, ev.y, res.view, float(st.get("rot") or 0.0), False, lat, lon, k)
        elif ev.button == 1:
            self.radar_site_step("nearest", (self.model or {}).get("loc") or {})
        return True

    def pane_px(self, ev, k, view):
        """The mouse in pane k's picture pixels (may be outside it)."""
        lay = self.layout
        gx, gy, gw, gh, _res = (lay.get("panes") or [])[k]
        return (ev.x - gx + 0.5) / gw * view.w, (ev.y - lay["body_top"] - gy + 0.5) / gh * view.h

    def radar_drag(self, ev):
        from .radar import inv_merc
        st = self.radar_state
        x0, y0, view, cx, cy, moved, plat, plon, k = st["drag"]
        if ev.kind == "release":
            st["drag"] = None
            if not moved:
                site = self.site_at(ev)
                if site:
                    self.radar_site_step(site, (self.model or {}).get("loc") or {})
                else:
                    st["inspect"] = (plat, plon)
                    st["inspect_on"] = False
            elif self.radar is not None:
                self.radar.hold(0.0)
            return True
        if abs(ev.x - x0) + abs(ev.y - y0) < 1:
            return True
        ax, ay = view.px_to_merc(*self.pane_px(Mouse("press", 0, x0, y0), k, view))
        bx, by = view.px_to_merc(*self.pane_px(ev, k, view))
        st["lat"], st["lon"] = inv_merc(cx - (bx - ax), cy - (by - ay))
        st["drag"] = (x0, y0, view, cx, cy, True, plat, plon, k)
        st["frame"] = None
        if self.radar is not None:
            self.radar.hold(0.35)
        return True

    def rotate_drag(self, ev):
        """Right-drag: the map turns with the mouse about the pane's center."""
        st = self.radar_state
        x0, y0, view, rot0, moved, plat, plon, k = st["rdrag"]
        if ev.kind == "release":
            st["rdrag"] = None
            if not moved:               # a right click: center the map there
                st["lat"], st["lon"] = plat, plon
                st["frame"] = None
                self.flash("Map recentered (c returns home; right-drag turns the map)")
            elif self.radar is not None:
                self.radar.hold(0.0)
            return True
        if abs(ev.x - x0) + abs(ev.y - y0) < 1:
            return True

        def angle(px, py):
            return math.degrees(math.atan2(px - view.w / 2, (view.h / 2 - py) * view.yscale))

        a0 = angle(*self.pane_px(Mouse("press", 2, x0, y0), k, view))
        a1 = angle(*self.pane_px(ev, k, view))
        st["rot"] = round((rot0 - (a1 - a0)) % 360.0, 1)
        st["rdrag"] = (x0, y0, view, rot0, True, plat, plon, k)
        if self.radar is not None:
            self.radar.hold(0.35)
        return True

    def split_drag(self, ev):
        st = self.radar_state
        kind = st["split_drag"]
        lay = self.layout
        mx, my, mw, mh = lay.get("map_rect") or (0, 0, 1, 1)
        top = lay.get("body_top") or 0
        if kind == "x":
            pct = (ev.x - mx) * 100.0 / max(1, mw)
            self.cfg["radar_split"] = int(max(20, min(80, round(pct))))
        else:
            pct = (ev.y - top - my) * 100.0 / max(1, mh)
            self.cfg["radar_split_y"] = int(max(20, min(80, round(pct))))
        if ev.kind == "release":
            st["split_drag"] = None
            self.save_cfg("radar_split", "radar_split_y")
        return True

    def site_at(self, ev):
        """The radar site icon under a click, if the Sites layer is on."""
        if not self.radar_state.get("sites"):
            return None
        hit = self.radar_hit(ev)
        if hit is None:
            return None
        _ll, res, k, (cx, cy) = hit
        lay = self.layout
        _gx, _gy, gw, gh, _r = (lay.get("panes") or [])[k]
        cell_w, cell_h = res.view.w / gw, res.view.h / gh
        for sid, px, py in getattr(res, "site_marks", []):
            if abs(px - cx) <= cell_w * 1.2 and abs(py - cy) <= cell_h * 1.2:
                return sid
        return None

    def radar_side_click(self, ev):
        st = self.radar_state
        lay = self.layout
        line = ev.y - lay["body_top"] + self.fscroll[self.idx]
        rel = ev.x - lay["side_x"]
        for row, x0, x1, action in st.get("_side_hits") or []:
            if row == line and x0 <= rel < x1:
                self.click_blink(ev.y, lay["side_x"] + x0, lay["side_x"] + x1)
                self.radar_action(action)
                return True
        return True

    # -- GPS -----------------------------------------------------------------------------------
    def gps_tick(self):
        """Start or stop the GPS reader as the settings say; follow it on the map."""
        from . import gps
        want = str(self.cfg.get("gps") or "off")
        cur = getattr(self, "gps", None)
        sig = (want, self.cfg.get("gps_host"), self.cfg.get("gps_device"), self.cfg.get("gps_baud"))
        if cur is not None and cur.sig != sig:
            cur.stop()
            cur = self.gps = None
        if want != "off" and cur is None:
            self.gps = cur = gps.start(want, self.cfg, sig)
        fix = cur.fix if cur is not None else None
        fix = fix if fix and fix.get("lat") is not None else None
        self.store.alarm_gps = fix             # an alarm that listens where the GPS is
        if fix is None or not on(self.cfg, "radar_follow_gps"):
            return False
        st = self.radar_state
        lat, lon = self.radar_center()
        if lat is None or st.get("drag") or st.get("rdrag"):
            return False
        moved = math.hypot(fix["lat"] - lat, (fix["lon"] - lon) * math.cos(math.radians(lat))) * 69.0
        if moved > max(0.05, st["span"] * 0.02):
            st["lat"], st["lon"] = fix["lat"], fix["lon"]
            return True
        return False


def _plist_has(cfg, key):
    return any(x.strip() for x in str(cfg.get(key) or "").split(","))


def _key_from_name(name):
    """'↑', 'F3', 'Space', 'Shift+←' or a character -> the key the terminal sends. Shift, Ctrl and
    Alt with an arrow all send the same key here ('Ctrl+←' is how 4.3.0 and before saved it)."""
    s = str(name)
    names = {"↑": KEY_UP, "↓": KEY_DOWN, "←": KEY_LEFT, "→": KEY_RIGHT, "Shift+←": KEY_SLEFT, "Shift+→": KEY_SRIGHT,
             "Ctrl+←": KEY_SLEFT, "Ctrl+→": KEY_SRIGHT, "Space": " ", "Tab": "\t", "up": KEY_UP, "down": KEY_DOWN,
             "left": KEY_LEFT, "right": KEY_RIGHT, "PgUp": KEY_PPAGE, "PgDn": KEY_NPAGE}
    if s in names:
        return names[s]
    m = re.fullmatch(r"[Ff](\d{1,2})", s)
    if m and int(m.group(1)) in KEY_F:
        return KEY_F[int(m.group(1))]
    return s


def fmt_minutes(m):
    m = float(m)
    if m < 120:
        return f"{m:g} minutes" if m != 1 else "minute"
    h = m / 60.0
    return f"{h:g} hours"
