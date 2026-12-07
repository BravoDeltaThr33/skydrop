"""The full-screen app: main loop, layout, keys and mouse."""

import math
import os
import sys
import threading
import time

from . import APP, VERSION, gfx, mapscreen, osdeps, scenscreen, screens, screens2
from . import live as LV
from . import music as MU
from . import crt as C
from .canvas import PIXEL_MODES, Canvas, ImageRegistry, Renderer
from .config import intval, on
from .fmt import Fmt
from .local8s import Local8s
from .maps import MapsManager
from .mapscreen import MAPS_VOLATILE, MapsScreen
from .model import build_model, empty_model
from .radar import RadarManager
from .radarapp import ZOOMS, RadarScreen
from .scenarios import ScenariosManager
from .scenscreen import SCEN_VOLATILE, ScenariosScreen
from .scripts import SCRIPTS
from .settings import Settings
from .speech import Speaker
from .term import (CTRL_C, CTRL_L, CTRL_Z, KEY_BTAB, KEY_DOWN, KEY_END, KEY_ENTER, KEY_ESC, KEY_F, KEY_HOME,
                   KEY_LEFT, KEY_NPAGE, KEY_PPAGE, KEY_RESIZE, KEY_RIGHT, KEY_SLEFT, KEY_SRIGHT, KEY_UP, Mouse,
                   Paste, legacy_meters)
from .termfont import KITTY
from .text import card, corners, padto, seglen, set_rounded
from .ui import dedent
from .theme import PALETTES, Theme, blend, temp_style
from . import sounds, watch
from .alerts import AlertWatcher, alarm_events, ticker_items, where_text
from .ticker import AlertCrawl, Ticker, build_items
from .errlog import LOG
from .util import bearing_deg, cap, log, num

SCREENS = [
    ("now", "Now", "Now", screens.render_now),
    ("hourly", "Hourly", "Hourly", screens.render_hourly),
    ("daily", "10-Day", "Daily", screens.render_daily),
    ("maps", "Maps", "Maps", mapscreen.render_maps),
    ("radar", "Radar", "Radar", screens2.render_radar),
    ("scenarios", "Scenarios", "Scen", scenscreen.render_scenarios),
    ("stations", "Stations", "Stns", screens2.render_stations),
    ("alerts", "Alerts", "Alerts", screens.render_alerts),
    ("air", "Air & UV", "Air", screens.render_air),
    ("sky", "Sky & Almanac", "Sky", screens.render_sky),
    ("office", "NWS & Radio", "NWS", screens.render_office),
    ("settings", "Settings", "Set", None),
]
SETTINGS_IDX = len(SCREENS) - 1
SCREEN_IDX = {s[0]: i for i, s in enumerate(SCREENS)}
# each screen's key, shown on its tab: the digits as they always were, M for Maps and F for
# Scenarios (future radar)
TAB_KEYS = {"now": "1", "hourly": "2", "daily": "3", "maps": "M", "radar": "4", "scenarios": "F", "stations": "5",
            "alerts": "6", "air": "7", "sky": "8", "office": "9", "settings": "0"}
KEY_SCREEN = {TAB_KEYS[s[0]]: i for i, s in enumerate(SCREENS)}
# the screens with a list to move through (the selection, ↑ ↓)
LISTS = ("hourly", "daily", "stations")

HELP = [
    ("1-9, 0, M, F", "jump to a screen (0 is Settings, M the forecast maps, F the future radar)"),
    ("", "on Radar, M and F are its markers and placefiles: Tab goes on to Scenarios, or click a tab"),
    ("Tab, ← →, h l", "next or previous screen (Shift-Tab back);"),
    ("", "on Radar the arrows pan, on Maps and Scenarios they step the times"),
    ("↑ ↓, j k", "move the selection or scroll"),
    ("PgUp PgDn, space", "page up and down"),
    ("Home End, g G", "top and bottom"),
    ("J K", "scroll the detail pane or sidebar"),
    ("s", "read this screen aloud (s again or Esc stops)"),
    ("[ ]", "previous / next sentence while reading"),
    ("L", "Local on the 8s: ← → pages, space pauses, n narration, s reads, ~ music, Esc leaves"),
    ("&", "the live stream: a pop-up in the top-left corner plays Ryan Hall, Y'all's live coverage"),
    ("", "& again closes it, | mutes it (| again: sound); Settings > Live stream for its size and players"),
    (MU.KEY, "music, on any screen (Local on the 8s plays it); your own MP3s: Settings > Music"),
    ("z", "weather for another ZIP code or place"),
    ("r, F5", "refresh now"),
    ("u", "switch °F and °C"),
    ("Radar", "p P product, e E tilt, n N radar, g auto radar, H home radar, S radar list, m site/mosaic"),
    ("", "v panes (1, 2, 2 stacked, 4), V next pane, + - zoom, arrows or drag pan, ( ) turn, ^ north up"),
    ("", "c center, space , . < > loop, [ ] its length, ; ' its speed, : \" its end pause, # its frames"),
    ("", "A archive ({ } an hour, PgUp PgDn a day), O open a file, x inspect, X copy the place"),
    ("", "a tracks, T past/forecast tracks, o smooth, % opacity, b map background (B back)"),
    ("", "l t w labels/temps/warnings, d range, D sites, M markers, F placefiles, Y layers card"),
    ("", "f placefiles card, * radar data card, W alerts card, ! next alert in view, @ marker at the mouse"),
    ("", "C crosshair, G follow the GPS, y mosaic layer, i the radar guide, I the data and technology"),
    ("", "while reading aloud [ ] still skip sentences; Settings > Radar > Keys: WASD or your own keys"),
    ("Maps", "m M or ↑ ↓ what to map, T P S W H A step the rows Temp, Precip, Sky, Wind, Moisture, Alerts"),
    ("", "← → the time, Shift-← → a day, Home End first and last, space plays (Esc stops), a the area's view"),
    ("", "+ - or wheel zoom, drag moves the map, right-click centers it, c home"),
    ("", "double-click zooms in (a right double-click out)"),
    ("", "n values, i isotherms, o counties, d roads, b wind barbs, w hazards, I the data and technology"),
    ("Scenarios", "↑ ↓ or v V the scenario, w W the Show row, e E a run, g G an outlook line, ← → the hour"),
    ("", "Shift-← → 6 hours, Home End first and last, space plays (Esc stops), t colors, a the view"),
    ("", "+ - or wheel zoom, drag moves, right-click centers, double-click zooms in (a right double-click out)"),
    ("", "c home, o counties, i roads, n towns, d the home ring, I the data and technology"),
    ("", "each toolbox row shows its key after its caption; click a card's title to roll it up"),
    ("", "on Radar, Maps and Scenarios a button you click blinks once, so you see the click took"),
    ("Alarm", "any key acknowledges a tornado alarm"),
    ("Stations", "f filter, o sort, + - radius, Enter use station"),
    ("Settings", "↑↓ move, PgUp PgDn sections, Enter opens a section or edits, ← → change, / find"),
    ("", "Esc closes a section, + - open or close them all, S save, T test, D discard"),
    ("", "R restore sources, A test alarm, x delete source, e edit its address, v show API keys"),
    ("CRT", "c on Settings opens the CRT effects card: j k pick, h l or 0-9 level, Enter off/back,"),
    ("", "T try it, R this one to 5, A all to 5, U undo all, Esc closes"),
    ("Ctrl-L", "redraw the screen"),
    ("Ctrl-Z", "suspend skydrop, fg brings it back (Linux and macOS)"),
    ("q", "quit"),
]
# the help's groups of each screen: the help shows them first, and keeps them when it's short of room
HELP_HERE = {"radar": ("Radar",), "maps": ("Maps",), "scenarios": ("Scenarios",), "stations": ("Stations",),
             "settings": ("Settings", "CRT")}
HELP_GROUPS = ("Radar", "Maps", "Scenarios", "Alarm", "Stations", "Settings", "CRT", "Window")


def help_body(rows, screen, W, H, how=""):
    """The help card's lines and width: the keys for every screen, then this screen's own group
    (so a short terminal still shows it), then the other groups, and how skydrop draws (how).
    Where they don't fit in H - 5 lines, the gaps between groups go first, then other screens'
    groups; what still doesn't fit is there to scroll to (the card shows H - 5 lines of it)."""
    import textwrap
    need = max(len(what) for _k, what in rows) + 24
    bw = max(44, min(W - 4, need))
    tw = bw - 4 - 18
    blocks = []
    for keys, what in rows:
        if keys in HELP_GROUPS:
            blocks.append((keys, [(keys, what)]))
        elif keys == "" and blocks and blocks[-1][0]:
            blocks[-1][1].append((keys, what))
        else:
            if not blocks or blocks[-1][0]:
                blocks.append(("", []))
            blocks[-1][1].append((keys, what))
    here = HELP_HERE.get(screen, ())
    first = blocks[:1] if blocks and not blocks[0][0] else []
    order = first + [b for b in blocks if b[0] == "Window"] + [b for b in blocks if b[0] in here] + \
        [b for b in blocks[len(first):] if b[0] != "Window" and b[0] not in here]

    flow = tw < max(len(what) for _k, what in rows)

    def lay(blocks_):
        # where the lines don't fit as written, each key's text and the lines after it (no key of
        # their own) flow as one paragraph
        paras = []
        for _name, rows_ in blocks_:
            for keys, what in rows_:
                if keys or not paras or not flow:
                    paras.append([keys, what])
                else:
                    prev = paras[-1][1].rstrip()
                    paras[-1][1] = prev + (" " if prev.endswith((",", ";", ":", ".")) else ", ") + what.strip()
        out = []
        for keys, what in paras:
            if keys in HELP_GROUPS:
                out.append([])
            for j, part in enumerate(textwrap.wrap(what, tw) or [""]):
                out.append([((keys if j == 0 else "").ljust(18), "title" if keys in HELP_GROUPS else "accent"),
                            (part, "text")])
        return out
    foot = ([[]] + [[(part, "dim")] for part in textwrap.wrap(how, bw - 4)]) if how else []
    body = lay(order) + foot
    if len(body) > H - 5:
        body = [row for row in body if row]
        while len(body) > H - 5:
            others = [b for b in order if b[0] and b[0] not in here and b[0] not in ("Window", "Alarm")]
            if not others:
                break
            order.remove(others[-1])
            body = [row for row in lay(order) + foot if row] + [[("Other screens' keys: press ? on them.", "dim")]]
    return body, bw
# skydrop's own window (skydrop.exe, --window): its keys, shown after the keys of every
# screen, where a small window still has room for them
WINDOW_HELP = [
    ("Window", "F11 or Alt-Enter full screen, Ctrl + Ctrl - font size, Ctrl 0 the size in Settings"),
    ("", "drag selects text (Shift-drag while the mouse is on), Ctrl-Shift-C or a right-click copies, "
         "Ctrl-V pastes"),
]


# radar state that changes by itself (animation, mouse) and doesn't by itself change a screen
RADAR_VOLATILE = {"tick", "hold", "drag", "nframes", "hover", "times", "rdrag", "split_drag", "last_press", "ctrl",
                  "hover_pane", "hover_t"}


def screen_key(i):
    return TAB_KEYS.get(SCREENS[i][0], "")


# a button clicked on the Radar, Maps or Scenarios screen blinks once: drawn reversed this long
BLINK_SECONDS = 0.2


class App(RadarScreen, MapsScreen, ScenariosScreen):
    live = None                    # the live stream's pop-up (&): see __init__
    live_shown = live_text = None
    live_cost = 0.0
    blink = None                   # the button clicked a moment ago: see click_blink
    music = None                   # the background music (~): see __init__
    music_auto = music_manual = None
    music_seen = 0

    def __init__(self, term, cfg, store, screen=0, units=None):
        self.term = term
        self.cfg = cfg
        self.store = store
        self.idx = screen
        self.prev_idx = 0
        self.units_override = units
        self.scroll = [0] * len(SCREENS)
        self.fscroll = [0] * len(SCREENS)
        self.sb_drag = None        # dragging a scroll bar's thumb: the row of it that was taken hold of
        self.sel = {"hourly": 0, "daily": 0, "stations": 0, "st_filter": "weather", "st_sort": "distance"}
        self.help = False
        self.help_top, self.help_page = 0, 0   # the help card's first line shown; its page when it scrolls
        self.flash_msg, self.flash_until = "", 0.0
        self.flash_style = "stkey"
        self.ring_off = (0, 0)          # the CRT bezel's ring of cells around the app
        self.pending_refresh = False
        self.model, self.model_version = None, -1
        self.fmt = Fmt(self.units(), None)
        self.images = ImageRegistry()
        self.images.cell_fn = term.cell_px
        self.theme = Theme(cfg.get("theme"), cfg.get("background"))
        self.gmode, self.color_mode = "blocks", "256"
        self.renderer = Renderer(term, self.theme, "256", "blocks")
        self.radar = RadarManager(store) if gfx.HAVE_PIL else None
        if self.radar is not None:
            self.radar.notify = getattr(term, "wake", None)   # a new picture is drawn at once, not at the next tick
        self.radar_state = {"span": int(num(cfg.get("radar_span")) or 120), "lat": None, "lon": None, "frame": None,
                            "playing": True, "layer": cfg.get("radar_layer") or "reflectivity",
                            "labels": on(cfg, "radar_labels"), "temps": on(cfg, "radar_stations"),
                            "warnings": on(cfg, "radar_warnings"), "tick": 0.0, "nframes": 0, "hold": 0,
                            "source": cfg.get("radar_source") or "site", "site": None,
                            "product": cfg.get("radar_product") or "ref", "tilt": 0,
                            "panes": intval(cfg, "radar_panes", 1, 4), "smooth": on(cfg, "radar_smooth"),
                            "cells": on(cfg, "radar_cells"), "inspect": None, "inspect_on": False, "hover": None,
                            "drag": None, "range": False, "sites": False, "markers": True, "placefiles": True,
                            "rot": 0.0, "pane": 0, "archive": False, "atime": None, "past": True, "fcst": True,
                            "rdrag": None, "split_drag": None, "times": [], "file": None}
        self.radar_from_cfg()
        # the Maps screen: NWS forecast maps, drawn in the background as the radar's are
        self.maps = MapsManager(store, self.radar) if self.radar is not None else None
        if self.maps is not None:
            self.maps.notify = getattr(term, "wake", None)
        self.maps_state = mapscreen.new_state(cfg)
        # the Scenarios screen: the HRRR model's future radar, its hours fetched in the background
        self.scen = ScenariosManager(store, self.radar) if self.radar is not None else None
        if self.scen is not None:
            self.scen.notify = getattr(term, "wake", None)
        self.scen_state = scenscreen.new_state(cfg)
        self.scen_preload_at = time.time() + 12.0   # after the radar's preload (see scen_preload_tick)
        self.guide = None      # radar guide card (or an info card): scroll offset while open
        self.guide_kind = "radar"   # which: the radar guide, "info:<screen>" (I on Maps, Radar, Scenarios)
        #                             or "credits" (c on the help card, Settings > About)
        self.card = None       # a card over the Radar screen (sites, layers, alerts...)
        self.prompt = None     # a line of text being typed (Open file, the archive's time)
        self.gps = None        # the GPS reader, when Settings > Radar > Location has one
        self.last_gps = 0.0
        self.preload_at = time.time() + 2.0   # the radar preload starts then (see preload_tick)
        self.opened_pending = None   # Open file's answer from an address, for the main loop
        if self.radar_state["panes"] not in (1, 2, 4):
            self.radar_state["panes"] = 1
        self.speech = Speaker(cfg)
        self.ticker = Ticker()
        self.settings = Settings(self)
        self.local8s = None
        self.watcher = AlertWatcher()
        self.crawl = AlertCrawl()
        self.alarm = None          # the alarm on screen: {kind, alert, at, ack, phase, ...}
        self.alarm_shown = set()   # alerts whose banner has been shown this session
        self.warn_sig = None       # the warning polygons the radar last drew
        self.last_radar = None
        self.body_h = 10
        self.last_cursor = {}
        self.more = None
        self.layout = {}
        self.cache = {}
        self.last_stations = 0.0
        self.last_ticker_items = 0.0
        self.printing = False
        self.speech_highlight = None
        self.live = None           # the live stream's pop-up (&): live.LiveStream while it's open
        self.live_shown = None     # (picture, when) the pop-up shows: a new one waits while drawing is slow
        self.live_text = None      # (key, lines): its picture in block art or ASCII, as last drawn
        self.live_cost = 0.0       # seconds a new picture of it took to draw (to send, for sixel)
        self.blink = None          # a clicked button's blink (click_blink): where it is, till when
        self.music = MU.Music(cfg, notify=getattr(term, "wake", None))   # the background music (~)
        self.music_auto = None     # whether Play music wants it now; ~ has its say until that changes
        self.music_manual = None   # True or False since ~ was pressed; None: Play music decides
        self.music_seen = 0        # the music's version the status line last told of
        self.apply_display()

    # -- properties used by screens ---------------------------------------------
    @property
    def ascii(self):
        return self.gmode == "ascii"

    @property
    def cell(self):
        return self.term.cell_px()

    def units(self):
        return self.units_override or self.cfg.get("units") or "imperial"

    def apply_crt(self):
        """CRT settings changed (they apply as you change them)."""
        self.renderer.crt.configure(self.cfg, self.theme, self.gmode, self.color_mode)
        self.meter_glyphs()
        self.block_art()
        self.cache.clear()

    def block_art(self):
        """Pictures in text (Settings, Display: Block art): sextants where the terminal
        draws them, half blocks elsewhere - and under the CRT, whose phosphor shows half-block
        pictures in their exact colors (crt.py stays as it is)."""
        art = (self.cfg.get("block_art") or "auto").lower()
        if art not in ("sextants", "halves"):
            caps = self.term.caps
            art = caps.art_auto() if hasattr(caps, "art_auto") else "halves"
        if self.gmode != "blocks" or self.renderer.crt.on:
            art = "halves"
        if art != self.images.art:
            self.images.art = art
            self.images.forget()
            self.renderer.invalidate()

    def meter_glyphs(self):
        """Meter blocks on auto: the legacy computing glyphs in the terminals that draw the
        meter look's own glyphs (crt.configure has set the answer by the terminal's name)."""
        if C.meter_blocks_of(self.cfg) == "auto":
            C.METER["blocks"] = legacy_meters(self.term.caps, C.METER["style"], C.METER["blocks"])

    def post_check(self, index):
        """The POST screen's check `index` (of the CRT's POST_LINES): (what, the finding, its
        verdict - "OK", "NONE" or "WARN" - and, for a figure that counts up while it is
        checked, that figure; the finding has {n} where it goes)."""
        import platform
        from . import sources as S
        from .paths import CACHE_DIR, CONFIG_PATH
        crt = self.renderer.crt
        kind = C.terminal_kind()
        if index == 0:
            return ("CPU", f"{platform.machine() or 'processor'} · {os.cpu_count() or 1} cores · "
                           f"Python {platform.python_version()}", "OK", None)
        if index == 1:
            try:
                import resource
                used = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                kilobytes = used // 1024 if sys.platform == "darwin" else used
            except (ImportError, AttributeError, OSError, ValueError):
                return ("Memory", "not measured here", "OK", None)
            return ("Memory", "{n} K in use", "OK", int(kilobytes))
        if index == 2:
            W, H = self.term.size()[:2]
            colors = {"truecolor": "24-bit color", "256": "256 colors", "16": "16 colors"}.get(
                self.color_mode, f"{self.color_mode} colors")
            where = self.term.caps.name if getattr(self.term, "is_window", False) else os.environ.get("TERM", "?")
            return ("Display", f"{W} × {H} cells · {where} · {colors}", "OK", None)
        if index == 3:
            if crt.pictures:
                name = C.TERMINAL.get("name") or kind or "this terminal"
                W, H = self.term.size()[:2]
                framed = " · a bezel" if crt.ring(W, H) else ""
                return ("Glass", f"pictures in {name}{framed}", "OK", None)
            return ("Glass", "none: this terminal shows no pictures", "NONE", None)
        if index == 4:
            return ("Phosphor", C.PHOSPHOR_LABEL[crt.phosphor], "OK", None)
        if index == 5:
            current, path = C.terminal_font(kind)
            pick = C.font_of(self.cfg)
            if current:
                return ("Font", f"{current} (from {os.path.basename(path)})", "OK", None)
            if pick == "own":
                return ("Font", "the terminal's own", "OK", None)
            word = C.font_word(pick, kind)
            return ("Font", f"{C.font_label(pick)} · {word}", "WARN" if word == "not installed" else "OK", None)
        if index == 6:
            there = os.path.isfile(CONFIG_PATH)
            return ("Config", C.home_path(CONFIG_PATH) + ("" if there else " · not written yet"), "OK", None)
        if index == 7:
            total, n = 0, 0
            for dp, _dn, fn in os.walk(CACHE_DIR):
                for f in fn:
                    n += 1
                    try:
                        total += os.path.getsize(os.path.join(dp, f))
                    except OSError:
                        pass
                if n > 4000:
                    break
            if not n:
                return ("Cache", "empty", "OK", None)
            size = f"{total / 1048576:.1f} MB" if total >= 1048576 else f"{max(1, total // 1024)} KB"
            return ("Cache", f"{n} entries · {size}", "OK", None)
        if index == 8:
            vis = [src for src in S.SOURCES if not S.removed(self.cfg, src.id)]
            n_on = sum(1 for src in vis if S.enabled(self.cfg, src.id))
            return ("Sources", f"{n_on} of {len(vis)} data sources on · {SCREENS[self.idx][1]} first", "OK", None)
        failed = len(LOG) > 0
        busy = 1 if self.store.busy else 0
        return ("Network", f"{self.store.http.requests} requests · {busy} in flight" +
                (" · one failed" if failed else ""), "WARN" if failed else "OK", None)

    def meter_look(self):
        """How every meter is drawn (Settings, Display, Meters)."""
        return C.meter_style(self.cfg)

    def apply_display(self):
        caps = self.term.caps
        g = (self.cfg.get("graphics") or "auto").lower()
        if g == "auto":
            g = caps.graphics_auto()
        if g in PIXEL_MODES and not gfx.HAVE_PIL:
            g = "blocks"
        c = (self.cfg.get("color_mode") or "auto").lower()
        if c == "auto":
            c = caps.color_auto()
        self.gmode, self.color_mode = g, c
        self.theme = Theme(self.cfg.get("theme"), self.cfg.get("background"), getattr(caps, "bg_rgb", None))
        set_rounded(on(self.cfg, "rounded_borders"))
        self.images.mode = g
        self.images.forget()
        self.renderer.crt.checks = self.post_check
        who = f"{caps.name} {getattr(caps, 'xtversion', '')}".lower()
        C.TERMINAL["name"] = who.strip()
        # the CRT glass: kitty, Ghostty and skydrop's own window
        self.renderer.crt.glass_ok = "kitty" in who or "ghostty" in who or "skydrop window" in who
        # a frame held back until it is whole, where the terminal can; short color codes
        # where long ones get lost
        self.renderer.sync = bool(getattr(caps, "sync", False))
        self.renderer.sgr_split = bool(getattr(caps, "sgr_split", False))
        self.renderer.configure(self.theme, c, g, cfg=self.cfg)
        self.meter_glyphs()
        self.block_art()
        self.term.set_mouse(on(self.cfg, "mouse"))
        self.cache.clear()
        self.live_cost = 0.0                 # the live stream's pop-up: drawn another way now

    # -- loop -------------------------------------------------------------------
    def run(self):
        self.term.install_signals()
        self.store.refresh()
        if on(self.cfg, "background_watch") and self.store.persist_enabled:
            if getattr(sys, "frozen", False):
                watch.set_autostart(True)  # skydrop.exe has no installer: the login item follows it about
            watch.start_watcher()          # in case it isn't running (it was stopped, or never started)
        try:
            self._loop()
        finally:
            self.close_live(wait=True)     # its player stops with skydrop
            if self.music is not None:
                self.music.shutdown()      # and the music's
            watch.ui_gone()                # the background watch takes over again

    def _loop(self):
        drawn, last, beat = None, 0.0, 0.0
        while True:
            now = time.time()
            if now - beat > 30:
                watch.ui_heartbeat()       # 'a window is open': the background watch stands back
                beat = now
            if getattr(self.term, "resumed", False):  # back from Ctrl-Z / kill -TSTP
                self.term.resumed = False
                self.renderer.reset_graphics()
                self.cache.clear()
            if not self.store.busy and (self.pending_refresh or now >= self.next_refresh_at()):
                self.store.refresh(force=self.pending_refresh)
                self.pending_refresh = False
            on_stations = SCREENS[self.idx][0] == "stations"
            self.store.stations_visible = on_stations
            if on_stations and now - self.last_stations > 180 and not self.store.busy:
                if self.store.refresh_stations():
                    self.last_stations = now
            self.ensure_model()
            self.preload_tick(now)
            self.scen_preload_tick(now)
            if self.opened_pending is not None:
                self.open_pending()
            self.tick_alarm(now)
            anim = self.animate(now)
            anim = self.maps_animate(now) or anim
            anim = self.scen_animate(now) or anim
            if now - self.last_gps >= 1.0:
                self.last_gps = now
                try:
                    anim = self.gps_tick() or anim
                except Exception as e:  # a GPS that misbehaves mustn't take the app down
                    LOG.report("gps", "GPS", f"{type(e).__name__}: {e}")
            if self.local8s is not None and self.model is not None:
                anim = self.local8s.tick(self.model) or anim
            if self.live is not None:
                # quiet while skydrop reads aloud or a tornado alarm sounds
                self.live.duck(self.speech.active or bool(self.alarm and not self.alarm.get("ack")))
            self.music_tick()
            state = (self.store.version, self.settings.version, self.speech.version, self.idx,
                     (self.radar.version if self.radar else 0), (self.maps.version if self.maps else 0),
                     (self.scen.version if self.scen else 0), (self.live.version if self.live else 0),
                     self.blink_on(now), self.music.version if self.music is not None else 0)
            ticking = (self.cfg.get("ticker") or "paged") != "off"
            period = 0.25 if ticking or self.speech.active else 1.0
            if self.crawl.moving:
                period = min(period, self.crawl.step)      # a warning's counties go by a cell at a time
            crt = self.renderer.crt
            # While the CRT glass moves (grain, flicker, hum bar: a step every 0.1 s), the screen's
            # own timed redraws (the clock, the tickers) ride the same beat, so the text and the glass
            # change in one write and the terminal redraws once for both.
            riding = crt.on and crt.glass.moving()
            beat_due = crt.on and crt.wake_at is not None and now >= crt.wake_at
            due = now - last >= (period - 0.051 if riding else period)
            if state != drawn or anim or (due and (beat_due or not riding)):
                # a frame fresh data drew (not a key): its changed numbers flash
                crt.fresh = drawn is not None and state[0] != drawn[0]
                self.draw()
                drawn, last = state, now
            elif beat_due:
                self.renderer.repaint()           # the CRT's effects move on; the screen itself didn't change
            fast = anim or self.radar_state.get("playing") and SCREENS[self.idx][0] == "radar"
            on_radar = SCREENS[self.idx][0] == "radar" and self.local8s is None
            on_maps = SCREENS[self.idx][0] == "maps" and self.local8s is None
            on_scen = SCREENS[self.idx][0] == "scenarios" and self.local8s is None
            self.term.set_motion((on_radar and on(self.cfg, "radar_hover")) or
                                 (on_maps and on(self.cfg, "maps_hover")) or
                                 (on_scen and on(self.cfg, "scen_hover")) or self.sb_drag is not None)
            wait = 0.08 if fast else 0.2
            if self.crawl.moving:
                wait = max(0.004, min(wait, last + period - time.time()))
            nxt = self.next_frame_at()
            for mnext in (self.maps_next_at(), self.scen_next_at()):
                if mnext is not None:
                    nxt = mnext if nxt is None else min(nxt, mnext)
            if nxt is not None:
                wait = max(0.004, min(wait, nxt - time.time()))           # the radar loop's next frame, on time
            if crt.on and crt.wake_at is not None:
                wait = max(0.004, min(wait, crt.wake_at - time.time()))   # the CRT may only shorten the wait
            blink_end = self.blink_end()
            if blink_end is not None:
                wait = max(0.004, min(wait, blink_end - time.time()))    # a clicked button's blink ends on time
            held = KITTY.pump(time.time())                                  # a kitty reload held back (CRT font size)
            if held is not None:
                wait = max(0.004, min(wait, held))
            events = self.term.read_events(wait)
            for ev in events:
                got = self.on_event(ev)
                if got is False:
                    self.speech.stop()
                    return
                if got is not None:
                    drawn = None

    def preload_tick(self, now):
        """A moment after startup, once the location is known and the screen drawn: the Radar
        screen's picture, and what it needs to move about quickly, fetched in the background
        (Settings > Radar > Map > Preload)."""
        if self.preload_at is None or now < self.preload_at or self.radar is None:
            return
        m = self.model or {}
        if (m.get("loc") or {}).get("lat") is None:
            return
        self.preload_at = None
        if not on(self.cfg, "radar_preload"):
            return
        try:
            W, H = self.term.size()[:2]
            views = screens2.radar_pane_views(self, m, W, max(10, H - 4))
            for view in views:
                self.radar.get(view, m)       # the Radar screen's own picture, ready when it opens
            sizes = {}
            for view in views:                # the map pieces: one set per pane size
                sizes.setdefault((view.w, view.h, view.mode, view.basemap), view)
            span = self.radar_state.get("span") or 120
            spans = sorted(ZOOMS, key=lambda z: abs(math.log(z / float(span))))   # nearest zooms first
            threading.Thread(target=self.radar.preload, args=(list(sizes.values()), spans), daemon=True).start()
        except Exception as e:  # a head start only: the Radar screen fetches what it needs anyway
            LOG.report("preload", "Radar preload", f"{type(e).__name__}: {e}")

    def scen_preload_tick(self, now):
        """A little after the radar's preload: the HRRR runs listed and every hour of their
        scenarios fetched in the background, so the Scenarios screen opens on them (Settings >
        Scenarios > Preload)."""
        if self.scen_preload_at is None or now < self.scen_preload_at or self.scen is None:
            return
        m = self.model or {}
        loc = m.get("loc") or {}
        if loc.get("lat") is None:
            return
        self.scen_preload_at = None
        if not on(self.cfg, "scen_preload"):
            return
        from . import hrrr
        from .scenarios import radius_of
        if not hrrr.in_grid(loc.get("lat"), loc.get("lon")):
            return                         # the model's grid covers the lower 48 only
        try:
            self.scen.start_preload(self.store.cfg_copy(), (loc.get("lat"), loc.get("lon")), radius_of(self.cfg))
        except Exception as e:  # a head start only
            LOG.report("hrrr", "HRRR preload", f"{type(e).__name__}: {e}")

    def next_refresh_at(self):
        return self.store.last_refresh + intval(self.cfg, "refresh_seconds", 15, 3600)

    def request_refresh(self):
        if not self.store.refresh(force=True):
            self.pending_refresh = True

    def ensure_model(self):
        ver = self.store.version
        rebuilt = False
        if self.model is None or ver != self.model_version or self.fmt.imp != (self.units() != "metric"):
            try:
                self.model = build_model(self.store, self.cfg)
                LOG.resolve("model")
            except Exception as e:  # one odd payload mustn't take the whole app down
                import traceback
                log("build_model: " + traceback.format_exc())
                LOG.report("model", "Combining the data", f"{type(e).__name__}: {e}")
                if self.model is None:
                    self.model = empty_model(self.store)
            self.model_version = ver
            self.fmt = Fmt(self.units(), self.model.get("tz"))
            rebuilt = True
            self.update_alerts()
        now = time.time()
        if rebuilt or now - self.last_ticker_items > 20 or not self.ticker.items:
            try:
                self.ticker.update(build_items(self.model, self.fmt, self.last_radar))
            except Exception as e:
                LOG.report("ticker", "Bottom ticker", f"{type(e).__name__}: {e}")
            self.last_ticker_items = now

    def flash(self, msg, secs=3.5):
        self.flash_msg, self.flash_until, self.flash_style = msg, time.time() + secs, "stkey"

    def flash_alert(self, msg):
        """A new warning on the status line. In CRT mode it blinks until a key is pressed."""
        crt = self.renderer.crt
        blink = crt.on and crt.levels.get("blink")
        self.flash_msg, self.flash_style = msg, "stalert"
        self.flash_until = time.time() + (600 if blink else 10)
        if blink:
            crt.start_blink()

    # -- alerts: crawl, banner, alarms ------------------------------------------------
    def update_alerts(self):
        """After new data: refresh the crawl, note new alerts, sound alarms for the ZIP code."""
        m = self.model or {}
        if not self.store.last_done:
            return
        alerts = m.get("area_alerts") or []
        fresh = self.watcher.update(alerts)
        sig = (tuple(sorted(a["key"] for a in alerts if a.get("rings"))),
               tuple(sorted(str(w.get("id")) for w in m.get("sbw_all") or m.get("sbw") or [])),
               repr(m.get("markers")), tuple((pf.get("url"), pf.get("fetched"), pf.get("thresholds"), pf.get("title"))
                                             for pf in m.get("placefiles") or []))
        if sig != self.warn_sig:
            if self.warn_sig is not None and self.radar:
                # a warning was issued, changed or ended, or a marker or placefile changed: redraw now
                self.radar.invalidate()
            self.warn_sig = sig
        try:
            self.crawl.update(ticker_items(alerts, m.get("lsrs"), self.cfg, self.fmt))
            pts = m.get("pts") or {}
            self.crawl.county = pts.get("county_name") or ""
            self.crawl.county_zone = pts.get("county_zone") or ""
            LOG.resolve("ticker")
        except Exception as e:
            LOG.report("ticker", "Warnings crawl", f"{type(e).__name__}: {e}")
        place = self.alarm_place()
        events = alarm_events(alerts, self.cfg, place, m.get("alarm_alerts"), m.get("sbw_all")) if place else []
        due = []
        for kind, a, key in events:
            first_time = AlertWatcher.claim(key)
            if kind == "tornado":
                if first_time or key not in self.alarm_shown:
                    due.append((kind, a, key, first_time))
            elif first_time:
                due.append((kind, a, key, True))
        if due:
            # several at once (a new place, or the first look at the whole country): the most
            # urgent sounds, the rest are only noted
            due.sort(key=lambda d: (d[0] != "tornado", not d[3]))
            kind, a, key, loud = due[0]
            self.start_alarm(kind, a, key, sound=loud, place=place)
            self.alarm_shown.update(d[2] for d in due[1:])
        shown = {a["key"] for _k, a, _x in events}
        if self.alarm and self.alarm["alert"]["key"] not in shown and self.alarm["kind"] == "tornado" \
                and not self.alarm.get("test"):
            self.alarm["expired"] = True
        near = [a for a in fresh if not a.get("in_zip") and a["sig"] == "W" and a.get("dist") is not None
                and a["dist"] <= 60]
        if near and not self.alarm:
            a = near[0]
            self.flash_alert(f"NEW: {a['event']} {where_text(a, self.fmt)}")

    def alarm_place(self):
        """Where the full alarm listens now (Settings > Tornado alarm > Where), or None."""
        from .alerts import alarm_place, alarm_radar
        m = self.model or {}
        gps = self.gps.fix if getattr(self, "gps", None) is not None else None
        radar = None
        if str(self.cfg.get("alarm_where") or "") == "radar":
            st = getattr(self, "radar_state", None) or {}
            shown = getattr(getattr(self, "last_radar", None), "view", None)
            sid = st.get("site") or st.get("auto_site") or (shown.site if shown is not None else None)
            sites = self.radar.sites(block=False) if self.radar is not None else self.alarm_sites()
            radar = alarm_radar(self.cfg, sites, m.get("loc"), sid)
        return alarm_place(self.cfg, m.get("pts"), gps, radar)

    def alarm_sites(self):
        """The radar list without a radar screen (no Pillow): loaded once, in the background."""
        got = getattr(self, "_alarm_sites", None)
        if got is None:
            self._alarm_sites = got = []

            def load():
                self._alarm_sites[:] = self.store.radar_sites()
            threading.Thread(target=load, daemon=True).start()
        return got

    def start_alarm(self, kind, a, key, sound=True, place=None):
        self.alarm_shown.add(key)
        now = time.time()
        if kind == "tornado" or self.alarm is None or self.alarm.get("ack"):
            self.alarm = {"kind": kind, "alert": a, "key": key, "at": now, "ack": False, "phase": "idle",
                          "next": 0.0, "plays": 0, "place": place or {"kind": "zip"}}
        if not sound:
            self.alarm["phase"] = "done"
            return
        self.play_alarm()

    def play_alarm(self):
        """Sound it: SAME bursts and the 1050 Hz tone for a tornado warning, then the voice,
        then the end-of-message bursts; a chime or tone for other warnings."""
        al = self.alarm
        if al is None:
            return
        a = al["alert"]
        now = time.time()
        al["plays"] += 1
        if al["kind"] == "tornado":
            from .alerts import same_event
            path, secs, snd = sounds.alarm_sound(self.cfg, same_event(a), a.get("same") or None,
                                                 max(15, int(((a.get("end") or now + 2700) - now) / 60)),
                                                 f"{a.get('office') or 'KWNS'}/NWS", a.get("issued"))
            if path is None:
                LOG.report("alarm", "Tornado alarm sound", snd)
            self.speech.stop()
            if path and self.speech.play_file(path):
                LOG.resolve("alarm")
            elif path:
                LOG.report("alarm", "Tornado alarm sound", "no audio player found (install alsa-utils or pipewire)")
            al["phase"] = "tone"
            al["voice_at"] = now + secs + 0.3
            al["own"] = snd == "own"
            al["eom"] = snd == "noaa"
            rep = intval(self.cfg, "tornado_alarm_repeat", 0, 60)
            al["next"] = now + rep * 60 if rep else 0.0
        else:
            snd = (self.cfg.get("warning_alarm") or "chime").lower()
            if snd in ("chime", "nwr"):
                self.speech.tone(snd)
            al["phase"] = "voice" if on(self.cfg, "auto_read_warnings") else "done"
            al["voice_at"] = now + 2.5

    def tick_alarm(self, now):
        al = self.alarm
        if al is None:
            return
        a = al["alert"]
        if al["phase"] == "tone" and now >= al.get("voice_at", 0) and \
                not (al.get("own") and self.speech.playing() and now - al["voice_at"] < 90):
            if on(al.get("cfg") or self.cfg, "tornado_alarm_voice"):
                say = (al.get("place") or {}).get("say", "for your area")
                text = [f"{a['event']} {say}".strip() + "." if not al.get("test") else "",
                        a.get("nws_headline") or "", (a.get("desc") or "").split("\n\n")[0],
                        a.get("instruction") or ""]
                self.speech.speak(a["event"], [t for t in text if t], overrides=al.get("cfg"))
                al["phase"] = "voice"
            else:
                al["phase"] = "eom" if al.get("eom") else "done"
        elif al["phase"] == "voice" and al["kind"] != "tornado" and now >= al.get("voice_at", 0):
            text = [a["event"] + ".", a.get("nws_headline") or a.get("headline") or "", a.get("instruction") or ""]
            self.speech.speak("New warning", [t for t in text if t])
            al["phase"] = "done"
        elif al["phase"] == "voice" and al["kind"] == "tornado" and not self.speech.active and \
                now - al.get("voice_at", 0) > 3:
            al["phase"] = "eom" if al.get("eom") else "done"
        if al["phase"] == "eom":
            try:
                self.speech.play_file(sounds.eom_file())
            except OSError:
                pass
            al["phase"] = "done"
        if al["kind"] == "tornado" and not al["ack"] and al.get("next") and now >= al["next"] \
                and not al.get("expired") and al["phase"] == "done":
            self.play_alarm()
        if al.get("test") and al["phase"] == "done":
            self.alarm = None
        elif al["kind"] != "tornado" and al["phase"] == "done" and now - al["at"] > 12:
            self.alarm = None
        elif al.get("expired") and al["ack"]:
            self.alarm = None

    def acknowledge_alarm(self):
        if self.alarm is None:
            return False
        if self.alarm["kind"] != "tornado":
            self.alarm = None
            return False
        if not self.alarm["ack"]:
            self.alarm["ack"] = True
            self.alarm["next"] = 0.0
            return True
        return False

    def test_alarm(self, cfg=None):
        """Settings button: the tornado alarm as it will sound, with a test header and message,
        run through the same alarm sequence as a real warning (tone, voice, end of message)."""
        cfg = cfg or self.cfg
        path, secs, snd = sounds.alarm_sound(cfg, "RWT", None, 15, "SKYDROP")
        if path is None:
            self.flash(f"Couldn't make the alarm sound: {snd}")
            return False
        self.speech.stop()
        if not self.speech.play_file(path, cfg):
            return False
        now = time.time()
        test = {"event": "Required Weekly Test", "key": "TEST", "nws_headline": "",
                "desc": "This is a test of the skydrop tornado alarm. If this were a real tornado warning for "
                        "your area, you would hear the warning here.",
                "instruction": "This concludes the test.", "end": now + 900}
        self.alarm = {"kind": "tornado", "alert": test, "key": "TEST", "at": now, "ack": True, "phase": "tone",
                      "next": 0.0, "plays": 1, "voice_at": now + secs + 0.3, "eom": snd == "noaa", "test": True,
                      "cfg": cfg, "own": snd == "own"}
        self.flash("Playing the tornado alarm (test)", 8)
        return True

    # -- keys -------------------------------------------------------------------------
    def switch(self, i):
        if i != self.idx:
            self.prev_idx = self.idx
        self.idx = i
        if i == SETTINGS_IDX:
            self.settings.on_show()

    def back(self):
        self.switch(self.prev_idx if self.prev_idx != SETTINGS_IDX else 0)

    def on_event(self, k):
        handled = self._on_event(k)
        if SCREENS[self.idx][0] == "radar" or self.idx == SETTINGS_IDX:
            self.persist_radar()
        if SCREENS[self.idx][0] == "maps":
            self.persist_maps()
        if SCREENS[self.idx][0] == "scenarios":
            self.persist_scen()
        return handled

    def _on_event(self, k):
        on_radar = SCREENS[self.idx][0] == "radar" and self.local8s is None
        on_maps = SCREENS[self.idx][0] == "maps" and self.local8s is None
        on_scen = SCREENS[self.idx][0] == "scenarios" and self.local8s is None
        if k in (KEY_SLEFT, KEY_SRIGHT) and not (self.idx == SETTINGS_IDX and not self.settings.capturing) and \
                not (on_radar and k in self.radar_keymap() and self.card is None and self.prompt is None) and \
                not ((on_maps or on_scen) and not self.help and self.guide is None):
            k = KEY_LEFT if k == KEY_SLEFT else KEY_RIGHT     # Settings, the radar and the maps use Shift-arrows
        if k == KEY_RESIZE:
            self.renderer.invalidate()
            self.cache.clear()
            return True
        crt = self.renderer.crt
        if crt.on and (not isinstance(k, Mouse) or k.kind == "press"):
            crt.skip_boot()                  # a key during the power-on sweep ends it
            if crt.post is not None:
                crt.post = None              # any key ends the self test, and does nothing else
                crt.cache = None
                return True
            if crt.blinking:
                crt.blinking = False         # a blinking alert holds still
                if self.flash_style == "stalert":
                    self.flash_until = min(self.flash_until, time.time() + 10)
        if isinstance(k, Mouse):
            return self.on_mouse(k)
        if k == CTRL_C:
            return False
        if k == CTRL_Z:
            self.close_live(wait=True)       # its sound mustn't go on while skydrop is stopped
            if self.music is not None:
                self.music.suspend(True)     # nor the music
            self.term.suspend()
            if self.music is not None:
                self.music.suspend(False)    # back: it goes on where it was
            self.term.resumed = False
            self.renderer.reset_graphics()  # the terminal dropped our pictures while we were stopped
            self.cache.clear()
            return True
        if k == CTRL_L:
            self.renderer.reset_graphics()
            self.images.forget()
            self.cache.clear()
            return True
        if self.acknowledge_alarm():
            return True              # the first key after a tornado alarm just acknowledges it
        if self.idx == SETTINGS_IDX and self.settings.capturing:
            self.settings.edit_key(k)
            return True
        if self.idx == SETTINGS_IDX and self.settings.card is not None and self.local8s is None:
            return self.settings.card.key(k)     # the CRT effects card has every key while it's open
        if self.prompt is not None and on_radar:
            return self.prompt_key(k)
        if self.card is not None and on_radar:
            return self.card.key(k)              # a radar card has every key while it's open
        if isinstance(k, Paste):
            return True
        if self.guide is not None:
            return self.guide_key(k)
        if self.help:
            if self.help_page and self.help_key(k):
                return True                      # the help scrolls where it doesn't fit
            self.help = False
            if k in ("c", "C"):
                self.open_credits()              # c: the credits, in place of the keys
            return True
        if self.local8s is not None:
            if k in (LV.KEY, LV.MUTE_KEY):
                return self.live_key(k)
            if k == MU.KEY:
                return self.music_key()
            return self.local8s_key(k)
        # while reading aloud, Esc stops it and [ ] skip, even where the radar has them for the loop's length
        speech_key = self.speech.active and (k == KEY_ESC or (
            on_radar and k in ("[", "]") and str(self.radar_keymap().get(k, "")).startswith("loop:")))
        if on_radar and not speech_key and self.radar_key(k):
            return True                          # the radar's keys (any layout) come before the rest
        if on_maps and not (k == KEY_ESC and self.speech.active) and self.maps_key(k):
            return True                          # and the maps' theirs
        if on_scen and not (k == KEY_ESC and self.speech.active) and self.scen_key(k):
            return True                          # and the future radar's theirs
        if k in (LV.KEY, LV.MUTE_KEY) and self.live_key(k):
            return True                          # the live stream's pop-up, on every screen
        if k == MU.KEY:
            return self.music_key()              # the music, on every screen
        if k in ("q", "Q"):
            return False
        if k == "?":
            self.help, self.help_top, self.help_page = True, 0, 0
        elif k == KEY_ESC and self.speech.active:
            self.speech.stop()
        elif self.idx == SETTINGS_IDX and self.settings.crt_key(k):
            pass                             # a CRT effect row: digits set its level, R A U T act on it
        elif isinstance(k, str) and len(k) == 1 and (k.isdigit() or k in ("M", "F")) and k in KEY_SCREEN:
            self.switch(KEY_SCREEN[k])
        elif k in ("z", "Z"):
            if self.idx != SETTINGS_IDX:
                self.prev_idx = self.idx
            self.idx = SETTINGS_IDX
            self.settings.begin_edit("zip", quick=True)
        elif self.idx == SETTINGS_IDX and self.settings.nav_key(k):
            pass
        elif k == "L":
            self.local8s = Local8s(self)
            self.speech.stop()
        elif k in ("s",):
            self.toggle_speech()
        elif k == "[":
            self.speech.skip(-1)
        elif k == "]":
            self.speech.skip(1)
        elif SCREENS[self.idx][0] == "stations" and self.stations_key(k):
            pass
        elif k in ("\t", KEY_RIGHT, "l"):
            self.switch((self.idx + 1) % len(SCREENS))
        elif k in (KEY_BTAB, KEY_LEFT, "h"):
            self.switch((self.idx - 1) % len(SCREENS))
        elif k in ("r", "R", KEY_F[5]):
            self.flash("Refreshing…" if self.store.refresh(force=True) else "Already refreshing…")
            if self.radar:
                self.radar.invalidate()
            if self.maps:
                self.maps.invalidate()
            if self.scen:
                self.scen.invalidate()
        elif k in ("u", "U"):
            self.toggle_units()
        elif k in (KEY_DOWN, "j"):
            self.move(1)
        elif k in (KEY_UP, "k"):
            self.move(-1)
        elif k in (KEY_NPAGE, " "):
            self.move(max(1, self.body_h - 1))
        elif k == KEY_PPAGE:
            self.move(-max(1, self.body_h - 1))
        elif k in (KEY_HOME, "g"):
            self.move(-10 ** 6)
        elif k in (KEY_END, "G"):
            self.move(10 ** 6)
        elif k == "J":
            self.fscroll[self.idx] += 3
        elif k == "K":
            self.fscroll[self.idx] = max(0, self.fscroll[self.idx] - 3)
        return True

    def help_key(self, k):
        """The help card's scrolling keys, when it doesn't fit: True if k was one."""
        page = max(1, self.help_page - 1)
        moves = {KEY_DOWN: 1, "j": 1, KEY_UP: -1, "k": -1, KEY_NPAGE: page, " ": page, KEY_PPAGE: -page,
                 KEY_HOME: -10 ** 6, "g": -10 ** 6, KEY_END: 10 ** 6, "G": 10 ** 6}
        if k not in moves:
            return False
        self.help_top = max(0, self.help_top + moves[k])      # the card keeps it in range
        return True

    def local8s_key(self, k):
        l8 = self.local8s
        if k in (KEY_ESC, "L", "q", "Q"):
            self.local8s = None
            self.speech.stop()
            self.renderer.invalidate()
        elif k in (KEY_RIGHT, "l", KEY_DOWN, "j", "\t"):
            l8.advance(1)
        elif k in (KEY_LEFT, "h", KEY_UP, "k", KEY_BTAB):
            l8.advance(-1)
        elif k == " ":
            l8.paused = not l8.paused
            l8.t0 = time.time()
        elif k == "s":
            if self.speech.active:
                self.speech.stop()
            else:
                title, text = l8.script(self.model, l8.page(self.model))
                if not self.speech.speak(title, text):
                    self.flash(f"Can't speak: {self.speech.error}")
        elif k == "n":
            self.cfg["narrate"] = "off" if on(self.cfg, "narrate") else "on"
            l8.narrate_failed = False
            self.settings.adopt("narrate")
            self.store.persist()
            if not on(self.cfg, "narrate"):
                self.speech.stop()
        return True

    def toggle_speech(self):
        if self.speech.active:
            self.speech.stop()
            return
        key = SCREENS[self.idx][0]
        fn = SCRIPTS.get(key)
        if fn is None or self.model is None:
            self.flash("Nothing to read on this screen.")
            return
        title, text = fn(self.model, self)
        if not self.speech.speak(title, text):
            self.flash(f"Can't speak: {self.speech.error}", 6)

    # -- the live stream's pop-up (&) ---------------------------------------------------
    def live_key(self, k):
        """& opens or closes the live stream's pop-up; | mutes it. True if the key was used."""
        if k == LV.KEY:
            if self.live is not None:
                self.close_live()
            else:
                self.open_live()
            return True
        if k == LV.MUTE_KEY and self.live is not None:
            p = self.live.player
            if p is not None and p.can_mute:
                self.flash("Live stream muted (| for sound)" if self.live.toggle_mute() else "Live stream sound on")
            else:
                self.flash("Nothing to mute yet" if p is None else "Mute works with mpv (Settings > Live stream)")
            return True
        return False

    # -- the music (~) ---------------------------------------------------------------------
    def music_tick(self):
        """What the music should do now: Play music's say (Local on the 8s, always, never), or ~'s
        until Play music's answer changes; quieter while skydrop reads aloud; paused while an alarm
        or a warning's chime sounds (until a tornado alarm is acknowledged and done) and while the
        live stream plays. A track that starts is named on the status line. A problem in any of it
        goes to the status line: the app goes on."""
        try:
            self._music_tick()
        except Exception as e:  # the music mustn't take the app down
            LOG.report("music", "Music", f"{type(e).__name__}: {e}")

    def _music_tick(self):
        mu = self.music
        if mu is None:
            return
        auto = MU.auto_wanted(self.cfg, self.local8s is not None)
        if auto != self.music_auto:
            self.music_auto, self.music_manual = auto, None
        want = auto if self.music_manual is None else self.music_manual
        al = self.alarm
        hold = bool(al and (not al.get("ack") or al.get("phase") in ("tone", "voice", "eom"))) \
            or self.speech.playing() or bool(self.live is not None and self.live.sounding())
        mu.update(want, duck=self.speech.active, hold=hold)
        if mu.version != self.music_seen:
            self.music_seen = mu.version
            if mu.news and mu.want:
                self.flash(mu.news, 5)

    def music_key(self):
        """~ plays the music, or stops it, on any screen."""
        if self.music is None:
            return True
        self.music_auto = MU.auto_wanted(self.cfg, self.local8s is not None)   # so the tick keeps ~'s say
        self.music_manual = not self.music.want
        self.music_tick()
        self.flash(f"Music on ({MU.KEY} stops it)" if self.music_manual else f"Music off ({MU.KEY} plays it)")
        return True

    def open_live(self):
        """The pop-up opens: it looks for the channel's live stream and plays it in the top-left
        corner. Play in: browser opens the channel's live page in the web browser instead."""
        if str(self.cfg.get("live_play") or "auto").lower() == "browser":
            url = LV.channel_url(self.cfg.get("live_channel") or "")
            self.flash("Opened the live stream in your web browser" if osdeps.open_url(url) else
                       f"Couldn't open a web browser: {url}", 5)
            return
        self.live = LV.LiveStream(self.cfg, self.live_fetch, notify=getattr(self.term, "wake", None))
        self.live_shown = self.live_text = None
        self.live_cost = 0.0
        self.live.open(self.live_frame_size())

    def close_live(self, wait=False):
        lv, self.live = self.live, None
        self.layout.pop("live", None)
        self.live_shown = self.live_text = None
        if lv is not None:
            lv.close(wait)

    def live_fetch(self, url):
        """The channel's live page (one request, when the pop-up opens; never kept)."""
        return self.store.http.fetch(url, ttl=0, min_age=0, keep=False)

    def live_place(self, W, top, bottom):
        """The pop-up's (width, height, picture rows) in cells, at the top-left corner."""
        share = LV.SIZE_SHARE.get(str(self.cfg.get("live_size") or "medium").lower(), LV.SIZE_SHARE["medium"])
        return LV.card_size(W, top, bottom, self.cell, share)

    def live_frame_size(self):
        """The size the player hands pictures over at: the pop-up's picture in pixels, where the
        terminal shows pixels (no bigger than 1280 x 720); a small one for pictures in text."""
        if not self.images.pixels:
            return LV.PIXEL_SIZE["text"]
        W, H, _xp, _yp = self.term.size()
        bw, _bh, vr = self.live_place(W, 2, H - 2)
        cw, ch = self.cell if self.cell and self.cell[0] and self.cell[1] else (10, 20)
        w, h = (bw - 4) * cw, vr * ch
        scale = min(1.0, 1280 / max(1, w), 720 / max(1, h))
        return max(160, int(w * scale) // 2 * 2), max(90, int(h * scale) // 2 * 2)

    def draw_live(self, canvas, top, bottom, W):
        """The live stream's pop-up over the top-left corner, under the tabs: in pixel
        terminals one picture (its edge, title bar, the stream and its buttons) shown over
        the screen's own pictures; elsewhere text, the stream in block art or ASCII."""
        lv = self.live
        if lv is None:
            self.layout.pop("live", None)
            return
        al = self.alarm
        if al is not None and al.get("kind") == "tornado" and al.get("ack") and not al.get("test") and \
                not on(self.cfg, "alert_ticker") and top <= 2:
            top = 3                              # the acknowledged warning's red bar keeps row 2
        bw, bh, vr = self.live_place(W, top, bottom)
        if bh > bottom - top or bw > W:
            self.layout.pop("live", None)
            return                               # no room for it (it comes back when there is)
        y0, x0 = top, 0
        t0 = time.perf_counter()
        pic = self.live_picture(lv)
        F = self.fmt
        theme = self.theme
        if self.images.pixels and gfx.HAVE_PIL:
            key = ("live", id(lv), lv.look, pic[0] if pic else 0, bw, vr, theme.name, theme.pal.get("card_bg"))

            def build(kind, w, h):
                if kind != "pixels":
                    return None
                frame = LV.picture_of(pic) if pic is not None else None
                return LV.picture_card(lv, F, theme, w, h, bw, vr, frame)
            lines = self.images.block("live", key, bw, bh, build, bg="text", overlay=True)
            for k, ln in enumerate(lines):
                canvas.put(y0 + k, x0, ln)
            hits = LV.button_hits(LV.caption(lv, bw)[1], vr)
        else:
            video = None
            if pic is not None and gfx.HAVE_PIL:
                inner, cell, art, asc = bw - 4, self.cell, self.images.art, self.ascii
                key = ("live", id(lv), pic[0], inner, vr, art, asc, self.renderer.crt.on)
                if self.live_text is not None and self.live_text[0] == key:
                    video = self.live_text[1]
                else:
                    def build(kind, cols, rows):
                        frame = LV.picture_of(pic)
                        if kind == "ascii":
                            return gfx.ascii_lines(LV.fit(frame, (cols, rows), (1, 1), cell), cols, rows)
                        gx, gy = gfx.BLOCK_ART.get(art, gfx.BLOCK_ART["halves"])[0]
                        img = LV.fit(frame, (cols * gx, rows * gy), (gx, gy), cell)
                        return gfx.block_lines(img, cols, rows, art)
                    video = self.images.block("live", key, inner, vr, build, overlay=True)
                    self.live_text = (key, video)
            lines, hits = LV.text_card(lv, F, bw, vr, video, self.ascii)
            for k, ln in enumerate(lines):
                canvas.put(y0 + k, x0, ln, bw)
            self.shadow(canvas, y0, x0, bw, bh)
        self.layout["live"] = (y0, x0, bw, bh, hits)
        sh = self.live_shown
        if sh is not None and sh[2] and not sh[3]:
            self.live_shown = sh[:3] + (time.perf_counter() - t0,)   # its share of the drawing (text)

    def live_picture(self, lv):
        """The picture the pop-up shows now: the newest, unless the last one went out less than
        three times its drawing time ago (sixel pictures take long to make: the pop-up shows
        fewer a second rather than slow the rest of the screen down), or a frame's time ago."""
        pic = lv.picture()
        shown = self.live_shown
        if pic is None:
            return None
        now = time.perf_counter()
        if shown is not None and shown[0] is not None and shown[0][0] != pic[0]:
            gap = max(1.0 / max(1, lv.fps()) - 0.02, 3 * self.live_cost)
            if now - shown[1] < gap:
                return shown[0]                  # a newer one comes at the next picture after the gap
        if shown is None or shown[0] is None or shown[0][0] != pic[0]:
            self.live_shown = (pic, now, True, 0.0)
        return pic

    def live_mouse(self, ev):
        """The mouse over the pop-up: a click on a button presses it; the rest of the pop-up
        takes clicks, the wheel and moves, so nothing under it moves. False: not over it."""
        lr = self.layout.get("live")
        if lr is None:
            return False
        y0, x0, bw, bh, hits = lr
        if not (y0 <= ev.y < y0 + bh and x0 <= ev.x < x0 + bw):
            return False
        if ev.kind == "move":
            gone = False
            for st in (self.radar_state, self.maps_state, self.scen_state):
                if st.get("hover") is not None:
                    st["hover"] = None                   # as if the mouse had left the map
                    gone = True
            return True if gone else None
        if ev.kind == "press" and ev.button == 0:
            for row, c0, c1, action in hits:
                if ev.y == y0 + row and x0 + c0 <= ev.x < x0 + c1:
                    self.live_action(action)
                    break
        return True

    def live_action(self, action):
        lv = self.live
        if lv is None:
            return
        if action == "close":
            self.close_live()
        elif action == "mute":
            self.live_key(LV.MUTE_KEY)
        elif action == "browser":
            url = lv.link()
            if osdeps.open_url(url):
                self.close_live()                # its sound would play twice
                self.flash("Opened the live stream in your web browser")
            else:
                self.flash(f"Couldn't open a web browser: {url}", 5)

    def stations_key(self, k):
        from .screens2 import FILTERS, SORTS, station_rows
        if k == "f":
            cur = self.sel.get("st_filter", "weather")
            self.sel["st_filter"] = FILTERS[(FILTERS.index(cur) + 1) % len(FILTERS)]
            self.sel["stations"] = 0
            self.flash(f"Showing: {self.sel['st_filter']}")
        elif k == "o":
            rows = station_rows(self.model or {}, self)
            keep = rows[max(0, min(self.sel.get("stations", 0), len(rows) - 1))]["id"] if rows else None
            cur = self.sel.get("st_sort", "distance")
            self.sel["st_sort"] = SORTS[(SORTS.index(cur) + 1) % len(SORTS)]
            rows = station_rows(self.model or {}, self)  # keep the same station selected
            self.sel["stations"] = next((i for i, r in enumerate(rows) if r["id"] == keep), 0)
            self.flash(f"Sorted by {self.sel['st_sort']}")
        elif k in ("+", "=", "-", "_"):
            r = intval(self.cfg, "station_radius", 1, 100)
            steps = [1, 2, 3, 5, 10, 15, 20, 30, 50, 75, 100]
            if k in ("+", "="):
                r = next((s for s in steps if s > r), r)
            else:
                r = next((s for s in reversed(steps) if s < r), r)
            self.cfg["station_radius"] = r
            self.store.persist()
            self.settings.adopt("station_radius")
            self.store.refresh_stations(force=False)
            self.flash(f"Station radius: {self.fmt.dist(r)}")
        elif k == KEY_ENTER:
            rows = station_rows(self.model or {}, self)
            if rows:
                s = rows[max(0, min(self.sel.get("stations", 0), len(rows) - 1))]
                if not s.get("has_met"):
                    self.flash("That site doesn't report weather.")
                    return True
                with self.store.cfg_lock:
                    self.cfg["nws_station"] = s["id"]
                    self.cfg.pop("_nws_station", None)
                self.store.persist()
                self.settings.adopt("nws_station")
                for key in ("nws_obs", "nws_obs_hist", "nws_station", "nws_taf"):
                    self.store.clear(key)
                self.request_refresh()
                self.flash(f"Using {s['id']} ({s['name']}) for current conditions")
        else:
            return False
        return True

    def move(self, delta):
        key = SCREENS[self.idx][0] if SCREENS[self.idx][0] in LISTS else None
        if key:
            if key == "stations":
                from .screens2 import station_rows
                count = len(station_rows(self.model or {}, self))
            else:
                count = len((self.model or {}).get(key) or [])
            if count:
                new = max(0, min(count - 1, self.sel[key] + delta))
                if new != self.sel[key]:
                    self.sel[key] = new
                    self.fscroll[self.idx] = 0
        else:
            self.scroll[self.idx] = max(0, self.scroll[self.idx] + delta)

    def toggle_units(self):
        new = "metric" if self.units() == "imperial" else "imperial"
        keep_draft = "units" not in self.settings.dirty()
        self.units_override = None
        with self.store.cfg_lock:
            self.cfg["units"] = new
        self.store.persist()
        if keep_draft:
            self.settings.draft["units"] = new
        self.settings.bump()
        self.request_refresh()
        self.flash(f"Units: {new}")

    def open_info(self, screen):
        """The info card over the screen: the data and the technology behind its pictures."""
        self.guide, self.guide_kind = 0, "info:" + screen

    def open_credits(self):
        """The credits card over the screen: everyone whose data, maps, fonts, code, voices and
        programs skydrop uses, and their terms (c on the help card, Settings > About > Credits)."""
        self.guide, self.guide_kind = 0, "credits"

    def guide_key(self, k):
        page = max(1, self.term.size()[1] - 10)
        if k in (KEY_ESC, "i", "I", "q", "Q", "?", KEY_ENTER) or (k in ("c", "C") and self.guide_kind == "credits"):
            self.guide = None
        elif k in (KEY_DOWN, "j"):
            self.guide += 1
        elif k in (KEY_UP, "k"):
            self.guide = max(0, self.guide - 1)
        elif k in (KEY_NPAGE, " "):
            self.guide += page
        elif k == KEY_PPAGE:
            self.guide = max(0, self.guide - page)
        elif k in (KEY_HOME, "g"):
            self.guide = 0
        elif k in (KEY_END, "G"):
            self.guide = 10 ** 6
        return True

    def on_mouse(self, ev):
        oy, ox = self.ring_off
        if oy or ox:                                   # the CRT bezel's ring: the app sits inside it
            ev = Mouse(ev.kind, ev.button, ev.x - ox, ev.y - oy, getattr(ev, "mods", 0))
            if ev.x < 0 or ev.y < 0:
                return None
        lay = self.layout
        if ev.kind == "press" and self.acknowledge_alarm():
            return True
        if self.idx == SETTINGS_IDX and self.settings.card is not None and self.local8s is None:
            return self.settings.card.mouse(ev)
        on_radar = SCREENS[self.idx][0] == "radar" and self.local8s is None and not self.help
        on_maps = SCREENS[self.idx][0] == "maps" and self.local8s is None and not self.help
        on_scen = SCREENS[self.idx][0] == "scenarios" and self.local8s is None and not self.help
        if on_radar and self.card is not None:
            return self.card.mouse(ev)
        if on_radar and self.prompt is not None:
            if ev.kind == "press":
                self.prompt = None
            return True
        if self.guide is not None:
            if ev.kind in ("wheel_up", "wheel_down"):
                self.guide = max(0, self.guide + (-3 if ev.kind == "wheel_up" else 3))
            elif ev.kind == "press":
                self.guide = None
            return True if ev.kind != "move" else None
        if self.sb_drag is not None:                   # a scroll bar's thumb in hand
            if ev.kind == "drag" and ev.button == 0:
                self.bar_scroll(ev.y)
                return True
            if ev.kind in ("release", "move", "drag"):  # let go (a move: no button down any more)
                self.sb_drag = None
                return True
            self.sb_drag = None
        side = lay.get("side_x") is not None and ev.x >= lay["side_x"]
        st = self.radar_state if on_radar else {}
        busy = st.get("drag") or st.get("rdrag") or st.get("split_drag")
        if self.live is not None and not self.help and not (busy or (on_maps and self.maps_state.get("drag")) or
                                                            (on_scen and self.scen_state.get("drag"))):
            got = self.live_mouse(ev)
            if got is not False:
                return got                       # the pop-up's: nothing under it moves
        if on_radar and (busy or (not side and ev.kind in ("move", "wheel_up", "wheel_down"))):
            return self.radar_mouse(ev)
        mst = self.maps_state if on_maps and self.guide is None else {}
        if on_maps and self.guide is None and (mst.get("drag") or
                                               (not side and ev.kind in ("move", "wheel_up", "wheel_down"))):
            return self.maps_mouse(ev)
        sst = self.scen_state if on_scen and self.guide is None else {}
        if on_scen and self.guide is None and (sst.get("drag") or
                                               (not side and ev.kind in ("move", "wheel_up", "wheel_down"))):
            return self.scen_mouse(ev)
        if ev.kind == "move":
            if on_radar and st.get("hover") is not None:
                st["hover"] = None             # the mouse left the map
                return True
            if on_maps and mst.get("hover") is not None:
                mst["hover"] = None
                return True
            if on_scen and sst.get("hover") is not None:
                sst["hover"] = None
                return True
            return None
        if ev.kind in ("wheel_up", "wheel_down"):
            d = -3 if ev.kind == "wheel_up" else 3
            if self.help:
                if self.help_page:
                    self.help_top = max(0, self.help_top + d)
                return True
            if side:
                self.fscroll[self.idx] = max(0, self.fscroll[self.idx] + d)
            else:
                self.move(d // 3 if SCREENS[self.idx][0] in LISTS else d)
            return True
        if ev.kind != "press":
            return True
        if self.local8s is not None:
            self.local8s.advance(1)
            return True
        if self.help:
            self.help = False
            return True
        if ev.y == 1 and ev.button == 0:
            for x0, x1, i in lay.get("tabs", []):
                if x0 <= ev.x < x1:
                    self.switch(i)
                    return True
            return True
        top = lay.get("body_top")
        if top is None or ev.y < top:
            return True
        if side and (on_radar or on_maps or on_scen) and ev.y >= top + (lay.get("side_h") or 0):
            return True          # the status lines under the toolbox: its rows scrolled out of view aren't there
        sb = lay.get("scrollbar")
        if sb and ev.button == 0 and ev.x == sb["x"] and sb["rows"][0] <= ev.y <= sb["rows"][-1]:
            k = ev.y - sb["rows"][0]
            # the thumb: hold it where it was taken; the bar: the thumb comes to the mouse
            self.sb_drag = k - sb["pos"] if sb["pos"] <= k < sb["pos"] + sb["size"] else sb["size"] // 2
            self.bar_scroll(ev.y)
            return True
        if on_radar:
            if side:
                return self.radar_side_click(ev)
            return self.radar_mouse(ev)
        if on_maps:
            if side:
                return self.maps_side_click(ev)
            return self.maps_mouse(ev)
        if on_scen:
            if side:
                return self.scen_side_click(ev)
            return self.scen_mouse(ev)
        if ev.button != 0:
            return True
        rowmap = lay.get("rowmap") or {}
        sticky = lay.get("sticky", 0)
        line = None
        rel = ev.y - top
        if rel >= sticky + lay.get("body_h", 10 ** 6):
            return True  # a click in the detail pane below the table
        if rel < sticky:
            line = rel
        else:
            line = sticky + lay.get("scroll", 0) + (rel - sticky)
        if self.idx == SETTINGS_IDX and self.local8s is None:
            self.settings.click(line, ev.x)        # a section's title opens or closes, a button presses
            return True
        key = SCREENS[self.idx][0] if SCREENS[self.idx][0] in LISTS else None
        if key and line in rowmap and (lay.get("side_x") is None or ev.x < lay["side_x"]):
            self.sel[key] = rowmap[line]
            self.fscroll[self.idx] = 0
        return True

    # -- drawing --------------------------------------------------------------------------
    def header(self, canvas, W):
        th = self.theme
        h1, h2 = th.rgb("head1"), th.rgb("head2")
        truecolor = self.color_mode == "truecolor"
        for x in range(W):
            canvas.chars[0][x] = " "
            canvas.styles[0][x] = ("rgb", th.rgb("head_title"), blend(h1, h2, x / max(1, W - 1)), "b") if truecolor else "head"

        def bg(x):
            return blend(h1, h2, x / max(1, W - 1)) if truecolor else None

        def st(role, x, attrs=""):
            if not truecolor:
                return "head" if role == "title" else "headdim"
            return ("rgb", th.rgb("head_" + role), bg(x), attrs)

        loc = (self.model or {}).get("loc") or {}
        name = loc.get("name") or self.cfg.get("location_name") or ""
        zipc = loc.get("zip") or ""
        sym = "*" if self.ascii else "💧"
        # the name, then the version in the same chip, not bold
        chip = (th.rgb("brand_fg"), th.rgb("brand_bg"))
        x = canvas.put(0, 0, [(f" {sym} {APP} ", ("rgb",) + chip + ("b",) if truecolor else "tabon"),
                              (f"{VERSION} ", ("rgb",) + chip + ("",) if truecolor else "tabon")])
        x = canvas.put(0, x + 1, [(f" {name}", st("white", x + 1, "b")), (f" {zipc}" if zipc else "", st("label", x + 1))])
        F = self.fmt
        now = F.now()
        clock = F.clock(on(self.cfg, "clock_seconds"))
        date = f"{now:%a %b} {now.day}"
        right = f"{clock} {F.tzname()}  {date} "
        s = self.store
        if s.busy:
            spin = "|/-\\"[int(time.time() * 4) % 4]
            upd = f"Updating {spin}   "
        else:
            wait = max(0, int(self.next_refresh_at() - time.time()))
            done = F.time(s.last_done) if s.last_done else "never"
            upd = f"Updated {done} · next {wait // 60}:{wait % 60:02d}   "
        rx = W - len(right)
        # the weather right now, on every screen: the temperature in its color, the sky in words
        now_ = (self.model or {}).get("now") or {}
        temp, desc = now_.get("temp"), cap(now_.get("desc") or "")
        if temp is not None:
            # the title bar is dark in every theme: a light theme takes the dark themes' colors here
            tcol = PALETTES["weatherstar"][temp_style(temp)] if th.light else th.spec(temp_style(temp))[0]
            seg = [("   ", st("label", x)), (F.t(temp), ("rgb", tcol, bg(x + 3), "b") if truecolor else "head"),
                   (f" {desc}" if desc else "", st("white", x + 3))]
            if x + seglen(seg) + 2 > rx - len(upd) and len(desc) > 12:
                seg[2] = (f" {desc[:12].rstrip()}…", st("white", x + 3))
            if x + seglen(seg) + 2 <= rx:
                x = canvas.put(0, x, seg)
        if rx - len(upd) > x + 2:
            canvas.put(0, rx - len(upd), [(upd, st("label", rx - len(upd)))])
        if rx > x + 2:
            canvas.put(0, rx, [(right, st("white", rx, "b"))])

    def tabs(self, canvas, W):
        alerts = len((self.model or {}).get("alerts") or [])

        def label(i, name):
            return name + (f" {alerts}" if i == SCREEN_IDX["alerts"] and alerts else "")

        # widest layout that fits: full names, short names, then short names packed tight
        layouts = [(1, 1, lambda i, s: label(i, s[1])), (1, 1, lambda i, s: label(i, s[2])),
                   (0, 0, lambda i, s: label(i, s[2])), (0, 0, lambda i, s: label(i, s[2][:3]))]
        for lead, gap, name_of in layouts:
            total = sum(lead + 1 + len(name_of(i, sc)) + 2 + gap for i, sc in enumerate(SCREENS))
            if total <= W:
                break
        x = 0
        hot = []
        canvas.fill(1, 0, W, 1, "tab")
        for i, sc in enumerate(SCREENS):
            on_ = i == self.idx
            style = "tabon" if on_ else ("tabalert" if i == SCREEN_IDX["alerts"] and alerts else "tab")
            seg = [((" " if lead else "") + screen_key(i), "tabon" if on_ else "tabkey"), (f" {name_of(i, sc)} ", style)]
            w = seglen(seg)
            if x + w > W:
                break
            canvas.put(1, x, seg)
            hot.append((x, x + w, i))
            x += w + gap
        self.layout["tabs"] = hot

    def badges(self):
        s = self.store
        out = []

        def badge(label, keys, need_any=True):
            if all(s.is_off(k) for k in keys):
                return
            errs = sum(1 for k in keys if s.err(k))
            have = sum(1 for k in keys if s.get(k) is not None)
            if not have and not errs:
                out.append((label, "status"))
            elif errs and not have:
                out.append((label, "stbad"))
            elif errs:
                out.append((label, "stwarn"))
            else:
                out.append((label, "stgood"))

        badge("NWS", ("nws_obs", "nws_forecast", "nws_hourly", "nws_alerts"))
        if (self.cfg.get("owm_api_key") or "").strip():
            if s.fresh("owm_onecall", 3600) and not s.err("owm_onecall"):
                out.append(("OpenWeather", "stgood"))
            elif not s.is_off("owm_current"):
                badge("OpenWeather free", ("owm_current",))
        badge("Open-Meteo.com", ("om_forecast",))     # the credit Open-Meteo asks for wherever its data show
        badge("IEM", ("iem_currents", "iem_outlook"))
        badge("ACIS", ("acis",))
        return out

    def status(self, canvas, W, y):
        segs = [(" ", "status")]
        if time.time() < self.flash_until:
            segs.append((self.flash_msg + "   ", self.flash_style))
        else:
            for label, style in self.badges():
                segs += [("●" if not self.ascii else "*", style), (f" {label}  ", "status")]
            n = len(LOG)
            if n:
                segs += [(f"{'!' if self.ascii else '⚠'} {n} active error{'s' if n != 1 else ''}", "stbad"),
                         (" (0 Settings)  ", "status")]
        keys = [("s", "speak"), ("L", "local 8s"), (LV.KEY, "live"), (MU.KEY, "music"), ("z", "ZIP"), ("r", "refresh"),
                ("?", "help"), ("q", "quit")]
        more = ""
        if self.more and self.more[1] > self.more[2]:
            top, total, h = self.more
            more = f"{top + 1}-{min(total, top + h)}/{total}  "
        room = W - seglen(segs) - len(more)
        while keys and sum(len(k) + len(w) + 3 for k, w in keys) > room:
            keys.pop(0)
        right = [(more, "status")] if more else []
        for k, what in keys:
            right += [(k, "stkey"), (f" {what}  ", "status")]
        segs.append((" " * max(0, W - seglen(segs) - seglen(right)), "status"))
        segs += right
        canvas.put(y, 0, segs, W)

    def speech_bar(self, canvas, W, y):
        sp = self.speech
        n = len(sp.sentences)
        cur = sp.current()
        head = [(" ♪ " if not self.ascii else " > ", "speaklabel"), (f"{sp.title} ", "speaklabel"),
                (f"{max(1, sp.index + 1)}/{n} ", "speak")]
        tail = [("  s/Esc stop  [ ] skip ", "speak")]
        room = W - seglen(head) - seglen(tail)
        body = cur if len(cur) <= room else cur[:max(0, room - 1)] + "…"
        line = head + [(" " + body + " ", "speakhi" if sp.state == "speaking" else "speak")]
        line = padto(line, W - seglen(tail), "speak") + tail
        canvas.put(y, 0, line)

    def render_screen(self, W, H):
        """Render the current screen, cached until something it depends on changes."""
        key_name = SCREENS[self.idx][0]
        st = self.radar_state
        rv = self.radar.version if self.radar else 0
        ckey = (self.idx, self.store.version, self.settings.version if self.idx == SETTINGS_IDX else 0,
                tuple(sorted((k, v) for k, v in self.sel.items())), W, H, self.fmt.imp, self.gmode,
                self.theme.name, rv if key_name in ("radar", "now", "alerts", "stations") else 0,
                # every toolbox choice and radar setting: any of them can change the picture
                (tuple(sorted((k, repr(v)) for k, v in st.items() if k not in RADAR_VOLATILE and k[:1] != "_")),
                 tuple(sorted((k, repr(v)) for k, v in self.cfg.items() if k.startswith("radar_") or
                              k in ("map_markers", "placefiles"))),
                 (st.get("hover"), st.get("ctrl"), st.get("hover_pane"),
                  time.time() - (st.get("hover_t") or 0) >= 0.3) if key_name == "radar" else None)
                if key_name in ("radar", "now", "alerts", "stations") else None,
                self.speech.version if key_name in ("office", "settings") else 0,
                self.music.version if key_name == "settings" and self.music is not None else 0,
                (LOG.version, self.speech.download) if key_name == "settings" else 0,
                # the forecast map: everything chosen, where the mouse is, and what's been drawn
                (tuple(sorted((k, repr(v)) for k, v in self.maps_state.items()
                              if k not in MAPS_VOLATILE and k[:1] != "_")),
                 tuple(sorted((k, repr(v)) for k, v in self.cfg.items() if k.startswith("maps_"))),
                 self.maps_state.get("hover"), self.maps_state.get("drag") is None,
                 self.maps.version if self.maps else 0,
                 self.maps.busy() if self.maps else False) if key_name == "maps" else None,
                # the future radar: the same, and the runs and hours read so far
                (tuple(sorted((k, repr(v)) for k, v in self.scen_state.items()
                              if k not in SCEN_VOLATILE and k[:1] != "_")),
                 tuple(sorted((k, repr(v)) for k, v in self.cfg.items() if k.startswith("scen_"))),
                 self.scen_state.get("hover"), self.scen_state.get("drag") is None,
                 self.scen.version if self.scen else 0,
                 self.scen.busy() if self.scen else False) if key_name == "scenarios" else None,
                int(time.time() // 30), (self.radar.busy() if self.radar else False), self.meter_look())
        hit = self.cache.get("screen")
        if hit and hit[0] == ckey:
            self.images.current.update(hit[2])
            return hit[1]
        self.images.begin_frame()
        name, fn = SCREENS[self.idx][1], SCREENS[self.idx][3]
        if fn is None:
            r = self.settings.render(W, H)
        else:
            try:
                self.speech_highlight = self.speech.current() if key_name == "office" and self.speech.active else None
                r = fn(self.model, self, W, H)
                LOG.resolve(f"draw:{key_name}")
            except Exception as e:  # a bad payload shouldn't take the app down
                import traceback
                tb = traceback.format_exc().splitlines()[-3:]
                log(f"draw {name}: " + traceback.format_exc())
                LOG.report(f"draw:{key_name}", f"{name} screen", f"{type(e).__name__}: {e}")
                r = {"lines": [[(f"  Couldn't draw {name}: {type(e).__name__}: {e}", "bad")]] +
                              [[("  " + t, "dim")] for t in tb]}
        if key_name == "radar":
            res = r.get("radar")
            self.radar_state["nframes"] = len(res.frames) if res is not None else 0
            self.radar_state["times"] = [t for t, _i in res.frames] if res is not None else []
            if res is not None and res.file:
                self.file_opened(res)
        self.cache["screen"] = (ckey, r, dict(self.images.current))
        return r

    def draw(self):
        W, H, _xp, _yp = self.term.size()
        crt = self.renderer.crt
        crt.urgent = bool(self.alarm and self.alarm.get("kind") == "tornado" and not self.alarm.get("ack"))
        crt.first_screen = SCREENS[self.idx][1]
        ring = crt.ring(W, H)
        if ring:
            top, left, bottom, right = ring
            canvas = Canvas(W, H, "text")
            canvas.embed(self.compose(W - left - right, H - top - bottom), top, left)
            self.ring_off = (top, left)
        else:
            canvas = self.compose(W, H)
            self.ring_off = (0, 0)
        shown = self.live_shown
        t0 = time.perf_counter()
        self.renderer.present(canvas, self.images, self.cell)
        if shown is not None and shown[1] >= t0 - 1.0 and self.live_shown is shown and shown[2]:
            # a new picture went out with this frame: how long the pop-up takes to draw
            took = time.perf_counter() - t0 + shown[3]
            self.live_cost = took if not self.live_cost else 0.7 * self.live_cost + 0.3 * took
            self.live_shown = shown[:2] + (False, 0.0)

    def compose(self, W, H):
        """Everything on screen, W x H."""
        canvas = Canvas(W, H, "text")
        self.crawl.moving = False                # until the crawl draws counties going by
        if H < 16 or W < 60:
            canvas.put(0, 0, [("Make the terminal at least 60x16.", "warn")])
            self.images.begin_frame()
            return canvas
        if self.model is None:
            self.ensure_model()
        if self.local8s is not None:
            self.blink = None
            self.images.begin_frame()
            self.local8s.draw(canvas, self.model, W, H)
            self.draw_live(canvas, 0, H - 1, W)
            return canvas
        self.header(canvas, W)
        self.tabs(canvas, W)
        ticker = (self.cfg.get("ticker") or "paged") != "off"
        crawl = on(self.cfg, "alert_ticker")
        if ticker and crawl and H < 26 and self.crawl.items:
            ticker = False                       # short screen: the warnings win
        bottom = H - 1 - (1 if ticker else 0) - (1 if crawl else 0)
        if self.speech.active:
            bottom -= 1
        top = 2                                  # the screen's cards start right under the tabs
        height = bottom - top
        r = self.render_screen(W, height)
        self.draw_body(canvas, r, top, height, W)
        y = bottom
        if self.speech.active:
            self.speech_bar(canvas, W, y)
            y += 1
        if ticker:
            canvas.put(y, 0, self.ticker.render(W, self.cfg.get("ticker") or "paged"))
            y += 1
        if crawl:
            canvas.put(y, 0, self.crawl.render(W, time.time(), self.calm_line(W), self.cfg.get("ticker_speed") or "normal",
                                               self.ascii), W)
            y += 1
        self.status(canvas, W, H - 1)
        self.draw_blink(canvas)
        self.draw_live(canvas, top, bottom, W)
        if self.alarm is not None and self.alarm["kind"] == "tornado":
            self.draw_alarm(canvas, H, W)
        card = self.settings.card if self.idx == SETTINGS_IDX else None
        if card is None and SCREENS[self.idx][0] == "radar":
            card = self.card
        if card is not None:
            card.draw(canvas, H, W)
        self.draw_blink(canvas, True, card)
        if self.prompt is not None and SCREENS[self.idx][0] == "radar":
            self.draw_prompt(canvas, H, W)
        if self.guide is not None:
            self.draw_guide(canvas, H, W)
        elif self.help:
            self.draw_help(canvas, H, W)
        elif card is None and SCREENS[self.idx][3] is None and self.settings.editing and r.get("ccol") is not None:
            row = self.layout.get("cursor_row")
            if row is not None:
                canvas.cursor = (row, min(W - 1, r["ccol"]))
        return canvas

    def draw_body(self, canvas, r, top, height, W):
        i = self.idx
        side = r.get("side")
        side_w = r.get("side_w", 0) if side else 0
        main_w = W - side_w - 1 if side_w else W
        lines = r.get("lines") or []
        footer = r.get("footer") or []
        sticky = min(r.get("sticky", 0), len(lines))
        fh = 0
        if footer:
            if len(lines) + len(footer) + 2 <= height:
                fh = len(footer) + 2
            else:
                fh = min(len(footer) + 2, max(height // 3, height - len(lines)), height - sticky - 3)
                fh = max(0, fh)
        main_h = height - fh
        body = lines[sticky:]
        body_h = max(1, main_h - sticky)
        self.body_h = body_h
        scroll = 0 if r.get("fixed") else self.scroll[i]
        cur = r.get("cursor")
        # follow the selection when it moves, but let PgDn/G scroll past it otherwise
        if cur is not None and cur >= sticky and (cur, len(lines)) != self.last_cursor.get(i):
            ci = cur - sticky
            if ci < scroll:
                scroll = ci
            elif ci >= scroll + body_h:
                scroll = ci - body_h + 1
        self.last_cursor[i] = (cur, len(lines))
        scroll = max(0, min(scroll, max(0, len(body) - body_h)))
        self.scroll[i] = scroll
        self.more = (scroll, len(body), body_h)
        y = top
        for ln in lines[:sticky]:
            canvas.put(y, 0, ln, main_w)
            y += 1
        for ln in body[scroll:scroll + body_h]:
            canvas.put(y, 0, ln, main_w)
            y += 1
        cursor_row = None
        if cur is not None:
            if cur < sticky:
                cursor_row = top + cur
            elif scroll <= cur - sticky < scroll + body_h:
                cursor_row = top + sticky + (cur - sticky - scroll)
        self.layout.update({"body_top": top, "sticky": sticky, "scroll": scroll, "rowmap": r.get("rowmap"),
                            "body_h": body_h,
                            "cursor_row": cursor_row, "side_x": (main_w + 1) if side_w else None,
                            "map_rect": r.get("map_rect"), "panes": r.get("panes"),
                            "toolbar_hits": r.get("toolbar_hits"), "dividers": r.get("dividers")})
        self.layout["scrollbar"] = (self.scrollbar(canvas, main_w - 1, top + sticky, body_h, scroll, len(body))
                                    if r.get("scrollbar") and len(body) > body_h else None)
        if fh:
            # the detail pane: a card along the bottom, its lines scrolling with J and K
            fy = top + height - fh
            room = max(0, fh - 2)
            fs = max(0, min(self.fscroll[i], len(footer) - room))
            self.fscroll[i] = fs
            title = r.get("footer_title") or ""
            more = f"{fs + 1}-{min(len(footer), fs + room)} of {len(footer)}, J/K scroll" if len(footer) > room else ""
            box = card(title, [dedent(ln, 2) for ln in footer[fs:fs + room]], main_w, more, self.ascii, room)
            for k, ln in enumerate(box[:fh]):
                canvas.put(fy + k, 0, ln, main_w)
        if side_w:
            sx = main_w
            fs = max(0, min(self.fscroll[i], max(0, len(side) - height)))
            self.fscroll[i] = fs
            self.layout["side_total"], self.layout["side_h"] = len(side), height
            for k, ln in enumerate(side[fs:fs + height]):
                canvas.put(top + k, sx + 1, ln, side_w)
            if len(side) > height:
                ind = "▼" if fs + height < len(side) else "▲"
                canvas.put(top + height - 1, W - 1, [(ind, "dim")])

    # -- a clicked button blinks once --------------------------------------------------------
    def click_blink(self, y, x0, x1, card=None):
        """A button clicked on the Radar, Maps or Scenarios screen blinks once, so the click
        shows: its cells (row y, columns x0 to x1 on the screen) drawn reversed, the button's
        own two colors swapped, for BLINK_SECONDS from when it's first drawn. A radar card's
        own button names its card: that blink is drawn over the card, and goes with it."""
        self.blink = {"idx": self.idx, "y": y, "x0": x0, "x1": x1, "card": card, "until": None}

    def blink_on(self, now=None):
        """Whether a blink shows now or is about to: the loop draws again when it ends."""
        b = self.blink
        if b is None:
            return False
        return b["until"] is None or (time.time() if now is None else now) < b["until"]

    def blink_end(self):
        """When the blink on screen ends (None: none shows)."""
        b = self.blink
        return b["until"] if b is not None else None

    def draw_blink(self, canvas, on_card=False, card=None):
        """The clicked button, reversed for its blink: on the screen's own toolbox and toolbar
        (before the pop-up and the cards go over them), or, on_card, on the radar card just
        drawn (`card`, None when none shows). Cells a picture lies over keep it (text styled
        over one would take its place)."""
        b = self.blink
        if b is None or (b["card"] is not None) != on_card:
            return
        if on_card and b["card"] is not card:
            self.blink = None                    # its card has closed: its button went with it
            return
        now = time.time()
        if b["idx"] != self.idx or (b["until"] is not None and now >= b["until"]):
            self.blink = None
            return
        if b["until"] is None:
            b["until"] = now + BLINK_SECONDS
        y = b["y"]
        if not 0 <= y < canvas.h:
            return
        pics = set()
        for rows in canvas.img_rows.values():
            for py, px, pw, _fill in rows.values():
                if py == y:
                    pics.update(range(px, px + pw))
        row = canvas.styles[y]
        for x in range(max(0, b["x0"]), min(canvas.w, b["x1"])):
            if x not in pics:
                st = row[x]
                row[x] = st[1] if isinstance(st, tuple) and len(st) == 2 and st[0] == "rev" else ("rev", st)

    def scrollbar(self, canvas, x, y0, h, scroll, total):
        """A scroll bar down the right edge of the card that scrolls, over its border: the
        thumb is the part on screen, and where it sits is how far down that is. Returns where
        it is, for the mouse (press the bar to jump there, drag the thumb)."""
        edge = "|" if self.ascii else "│"
        rows = [y for y in range(max(0, y0), min(y0 + h, canvas.h))
                if 0 <= x < canvas.w and canvas.chars[y][x] == edge]
        if len(rows) < 3:
            return None
        n = len(rows)
        span = max(1, total - h)
        size = max(1, min(n - 1, round(n * h / total)))
        pos = round((n - size) * max(0, min(scroll, span)) / span)
        for y in rows[pos:pos + size]:
            canvas.put(y, x, [("#" if self.ascii else "█", ("onpanel", "title"))], 1)
        return {"x": x, "rows": rows, "pos": pos, "size": size, "span": span}

    def bar_scroll(self, y):
        """Scroll to where the mouse is on the scroll bar, the thumb held where it was taken."""
        sb = self.layout.get("scrollbar")
        if not sb:
            return
        n, size = len(sb["rows"]), sb["size"]
        pos = max(0, min(n - size, y - sb["rows"][0] - (self.sb_drag or 0)))
        self.scroll[self.idx] = round(pos * sb["span"] / max(1, n - size))

    def calm_line(self, W):
        """The crawl line when nothing is in effect."""
        m = self.model or {}
        area = str(self.cfg.get("ticker_area") or "100").lower()
        state = ((m.get("pts") or {}).get("state") or "").upper()
        where = {"zip": "for your ZIP code", "county": "for your county",
                 "state": f"in {state}" if state else "in your state"}.get(area, f"within {self.fmt.dist(float(area))}"
                                                                          if area.replace(".", "").isdigit() else "")
        err = self.store.err("nws_alerts_area") or self.store.err("nws_alerts")
        at = m.get("alerts_at")
        if err and not m.get("area_alerts"):
            segs = [(" ! " if self.ascii else " ⚠ ", "stwarn"), (f"Can't check alerts right now: {err}", "status")]
        else:
            segs = [(" ✓ " if not self.ascii else " ok ", "stgood"), (f"No watches or warnings {where}", "status"),
                    (f"   checked {self.fmt.time(at)}" if at else "   checking…", "status")]
        return [(t, st) for t, st in segs] + [(" " * max(0, W - sum(len(t) for t, _s in segs)), "status")]

    def home_zip(self):
        return (((self.model or {}).get("loc") or {}).get("zip") or "").strip()

    def alarm_where_text(self, al):
        """'covers 75201', 'at your GPS position', 'within 50 mi of KFWS', or where it is from home."""
        place = al.get("place") or {"kind": "zip"}
        if place.get("kind", "zip") == "zip":
            zc = self.home_zip()
            return f"covers {zc}" if zc else "covers your ZIP code"
        if place.get("text"):
            return place["text"]
        a = al["alert"]
        loc = (self.model or {}).get("loc") or {}
        if a.get("rings") and loc.get("lat") is not None:
            from .alerts import distance_to_rings, rings_center
            from .wxmath import compass
            d = distance_to_rings(loc["lat"], loc["lon"], a["rings"])
            c = rings_center(a["rings"])
            if d is not None and d > 0 and c:
                return f"{self.fmt.dist(d)} {compass(bearing_deg(loc['lat'], loc['lon'], c[0], c[1]))} of home"
            if d == 0:
                return "at home"
        return ""

    def draw_alarm(self, canvas, H, W):
        """The tornado warning banner: big and flashing until acknowledged, then a red bar."""
        al = self.alarm
        if al.get("test"):
            return
        a = al["alert"]
        F = self.fmt
        from .alerts import threat_text
        flash_on = int(time.time() * 2) % 2 == 0
        red, white = (200, 0, 20), (255, 255, 255)
        until = f" until {F.time(a['end'])}" if a.get("end") else ""
        title = ("TORNADO EMERGENCY" if a.get("emergency") else a["event"].upper()) + until
        if al["ack"]:
            # acknowledged: the crawl along the bottom carries it; with the crawl off, a red bar
            # under the tabs keeps it in view
            if on(self.cfg, "alert_ticker"):
                return
            covers = self.alarm_where_text(al)
            line = f" ▲ {title} · {covers} · press 6 for details " if not self.ascii else \
                f" ! {title} - {covers} - press 6 "
            line = line.replace(" ·  · ", " · ").replace(" -  - ", " - ")
            canvas.put(2, 0, [(line.ljust(W)[:W], ("rgb", white, red if flash_on else (150, 0, 15), "b"))])
            return
        bw = min(W - 4, 96)
        x0 = (W - bw) // 2
        y0 = 4
        bg = red if flash_on else (120, 0, 10)
        lines = []
        lines.append(("", "b"))
        lines.append(((" ▲ " if not self.ascii else " ! ") + title + (" ▲ " if not self.ascii else " ! "), "big"))
        lines.append(("", "b"))
        detail = " · ".join(x for x in (threat_text(a), self.alarm_where_text(al)) if x)
        lines.append((detail, ""))
        mo = a.get("motion")
        if mo and mo.get("kt"):
            from .wxmath import compass
            dist = f"{F.dist(mo['dist'])} from you, " if mo.get("dist") is not None else ""
            lines.append((f"Storm {dist}moving {compass(mo['toward'])} at {F.speed_mph(mo['kt'] * 1.15078)}", ""))
        area = a.get("area") or ""
        if area:
            lines.append((area[:bw - 6], ""))
        lines.append(("", ""))
        instr = a.get("instruction") or ("TAKE COVER NOW! Move to a basement or an interior room on the lowest "
                                         "floor of a sturdy building. Avoid windows."
                                         if (a.get("phen") or "TO") == "TO" else "")
        import textwrap
        for piece in textwrap.wrap(" ".join(instr.split()), bw - 6)[:4]:
            lines.append((piece, "b"))
        if instr:
            lines.append(("", ""))
        lines.append(("press any key to acknowledge (the warning stays on screen)", "dim"))
        lines.append(("", ""))
        for k, (text, kind) in enumerate(lines):
            if kind == "big":
                style = ("rgb", red if flash_on else white, white if flash_on else red, "b")
            elif kind == "dim":
                style = ("rgb", (255, 200, 200), bg, "")
            else:
                style = ("rgb", white, bg, "b" if kind == "b" else "")
            canvas.put(y0 + k, x0, [(text.center(bw)[:bw], style)])

    def guide_keys(self):
        """The radar's keys as the guide card lists them: [(keys, what they do)], in the layout in use."""
        from .radarapp import RADAR_ACTIONS, key_name
        by_action = {}
        for k, action in self.radar_keymap().items():
            by_action.setdefault(action, []).append(key_name(k))
        out = []
        for action, name, _sky, _wasd in RADAR_ACTIONS:
            if action in by_action:
                names = " ".join(sorted(by_action[action], key=lambda n: (len(n) > 1, n)))
                if self.ascii:
                    names = names.replace("↑", "up").replace("↓", "down").replace("←", "left").replace("→", "right")
                out.append((names, name))
        return out

    def draw_guide(self, canvas, H, W):
        """The radar guide card, or a screen's info card: a framed, scrollable panel over the screen."""
        bw = max(50, min(W - 4, 112))
        inner = bw - 4
        kind = str(self.guide_kind or "radar")
        if kind.startswith("info:"):
            from .techinfo import TITLES, info_lines
            lines = info_lines(self, kind[5:], inner, self.ascii)
            title, closer = " " + TITLES.get(kind[5:], "Data and technology").upper() + " ", "I"
        elif kind == "credits":
            from .credits import TITLE, card_lines
            lines = card_lines(inner, self.ascii)
            title, closer = f" {APP.upper()} {TITLE.upper()} ", "c"
        else:
            from .guide import guide_lines
            cfg = getattr(self, "cfg", None) or {}
            lines = guide_lines(inner, self.ascii, self.guide_keys(),
                                str(cfg.get("radar_keys") or "") == "wasd" or bool(cfg.get("radar_keymap")))
            title, closer = " RADAR GUIDE ", "i"
        bh = max(8, min(H - 2, len(lines) + 4))
        room = bh - 4
        top = max(0, min(self.guide, max(0, len(lines) - room)))
        self.guide = top
        y0, x0 = max(0, (H - bh) // 2), max(0, (W - bw) // 2)
        for yy in range(max(3, y0 - 1), min(H - 1, y0 + bh + 1)):   # a quiet backdrop behind the card
            canvas.put(yy, 0, [(" " * W, "status")])
        edge = "paneltitle"
        h_, v_ = ("-", "|") if self.ascii else ("─", "│")
        tl, tr, bl, br = corners(self.ascii)
        canvas.put(y0, x0, [(tl + h_ * 2, edge), (title, "paneltitle"), (h_ * (bw - 4 - len(title)) + tr, edge)])
        for r in range(room):
            ln = lines[top + r] if top + r < len(lines) else []
            row = [(v_ + " ", edge)] + list(ln)
            used = sum(len(t) for t, _s in row)
            row.append((" " * max(0, bw - 1 - used), "panel"))
            canvas.put(y0 + 1 + r, x0, row[:], bw - 1)
            canvas.put(y0 + 1 + r, x0 + bw - 1, [(v_, edge)])
        pos = f" {top + 1}-{min(len(lines), top + room)} of {len(lines)} "
        foot = f" ↑↓ PgUp PgDn scroll · {closer} or Esc closes " if not self.ascii else \
            f" up/down scroll, {closer} or Esc closes "
        canvas.put(y0 + bh - 3, x0, [(v_, edge), (" " * (bw - 2), "panel"), (v_, edge)])
        canvas.put(y0 + bh - 2, x0, [(v_, edge), (foot.ljust(bw - 2 - len(pos))[:bw - 2 - len(pos)], "paneldim"),
                                     (pos, "paneldim"), (v_, edge)])
        canvas.put(y0 + bh - 1, x0, [(bl + h_ * (bw - 2) + br, edge)])

    def draw_help(self, canvas, H, W):
        """The keys, in a card over the screen with a shadow under it."""
        rows = list(HELP)
        if str(self.cfg.get("radar_keys") or "") == "wasd" or self.cfg.get("radar_keymap"):
            # the radar's keys as they are now (WASD, or your own), not skydrop's own layout
            at = next(i for i, (k, _w) in enumerate(rows) if k == "Radar")
            end = next(i for i, (k, _w) in enumerate(rows) if i > at and k)
            keys = self.guide_keys()
            per = []
            for k, what in keys:
                per.append(f"{k} {what[0].lower() + what[1:]}")
            lines, line, room = [], "", max(40, min(96, W - 26))
            for piece in per:
                if line and len(line) + 2 + len(piece) > room:
                    lines.append(line)
                    line = ""
                line = f"{line}, {piece}" if line else piece
            if line:
                lines.append(line)
            rows[at:end] = [("Radar" if j == 0 else "", ln) for j, ln in enumerate(lines)]
        if getattr(self.term, "is_window", False):
            at = next(i for i, (k, _w) in enumerate(rows) if k == "Radar")
            rows[at:at] = WINDOW_HELP
        # how skydrop draws here, and in which terminal (as Settings' Terminal panel says)
        caps = self.term.caps
        how = f"Drawing: {self.gmode} graphics"
        if self.gmode == "blocks":
            how += ", pictures in " + ("sextants" if self.images.art == "sextants" else "half blocks")
        how += ", " + {"truecolor": "24-bit color", "256": "256 colors", "16": "16 colors"}.get(self.color_mode,
                                                                                              self.color_mode)
        who = caps.label() if getattr(caps, "family", "") else getattr(caps, "name", "")
        if who:
            how += f", in {who}"
        body, bw = help_body(rows, SCREENS[self.idx][0], W, H, how)
        room = max(1, H - 5)
        top = max(0, min(self.help_top, len(body) - room))
        self.help_top = top
        self.help_page = room if len(body) > room else 0     # the keys scroll it (0: it all fits)
        shown = body[top:top + room]
        note = f"{APP} {VERSION} · c credits · any other key closes this"
        if self.help_page:
            where = f"{top + 1}-{top + len(shown)} of {len(body)}, {'up/down' if self.ascii else '↑ ↓'} scroll"
            note = next((where + tail for tail in (", c credits, other keys close", ", c credits")
                         if len(where) + len(tail) + 2 <= bw - 12), where)
        box = card("Keys", shown, bw, note, self.ascii)
        bh = len(box)
        y0, x0 = max(0, (H - bh) // 2), max(0, (W - bw) // 2)
        self.shadow(canvas, y0, x0, bw, bh)
        for i, ln in enumerate(box):
            canvas.put(y0 + i, x0, ln, bw)

    def shadow(self, canvas, y0, x0, w, h):
        """A dark edge to the right of and under a box drawn over the screen, as if it
        floated over it: what it falls on stays, darkened."""
        if self.renderer.crt.on:
            return
        dark = ("rgb", self.theme.rgb("dim"), self.theme.rgb("bar"), "")
        for y in range(y0 + 1, y0 + h):
            canvas.recolor(y, x0 + w, 1, dark)
        canvas.recolor(y0 + h, x0 + 1, w, dark)
