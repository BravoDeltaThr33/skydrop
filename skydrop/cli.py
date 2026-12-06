"""Command line entry point: the full-screen app or one-shot printouts."""

import argparse
import json
import locale
import os
import re
import shutil
import sys
import time
import traceback

from . import APP, VERSION, gfx
from .canvas import ImageRegistry
from .config import load_config, run_only, save_config
from .fmt import Fmt
from .model import build_model
from .net import prune_disk_cache
from .paths import LOG_PATH, ensure, CACHE_DIR
from .settings import FIELD_BY_KEY, parse_field
from .store import SOURCE_LABELS, DataStore, check_connections
from .text import padto
from .theme import THEMES, Theme

ONE_SHOT = [("--now", "now", "print current conditions"), ("--hourly", "hourly", "print the hourly forecast"),
            ("--daily", "daily", "print the daily forecast with details"),
            ("--maps", "maps", "print the NWS forecast map (text) and the forecast at home"),
            ("--radar", "radar", "print the radar map (text)"),
            ("--scenarios", "scenarios", "print the HRRR model's future radar (text) and the outlook for home"),
            ("--stations", "stations", "print the live station feed"), ("--alerts", "alerts", "print alerts and outlooks"),
            ("--air", "air", "print air quality"), ("--sky", "sky", "print sun, moon and almanac"),
            ("--office", "office", "print NWS office products and the weather radio script")]


class PrintView:
    """What screens need when printing to stdout instead of the full-screen app."""

    def __init__(self, cfg, store, fmt, mode):
        self.cfg = cfg
        self.store = store
        self.fmt = fmt
        self.sel = {"hourly": 0, "daily": 0, "stations": 0, "st_filter": "weather", "st_sort": "distance"}
        self.images = ImageRegistry()
        self.images.mode = mode
        self.gmode = mode
        self.theme = Theme(cfg.get("theme"), cfg.get("background"))
        # how the meters, boxes and pictures are drawn, as in the app (from what the
        # environment says of the terminal: printing asks it nothing)
        from . import crt as C
        from .config import on
        from .term import Caps, _env_caps, legacy_meters
        from .text import set_rounded
        caps = _env_caps(Caps())
        art = str(cfg.get("block_art") or "auto").lower()
        self.images.art = (art if art in ("sextants", "halves") else caps.art_auto()) if mode == "blocks" else "halves"
        style = C.meter_style(cfg)
        blocks = C.legacy_blocks(cfg)
        if C.meter_blocks_of(cfg) == "auto":
            blocks = legacy_meters(caps, style, blocks)
        C.METER.update(style=style, ascii=mode == "ascii", blocks=blocks)
        set_rounded(on(cfg, "rounded_borders"))
        self.radar = None
        self.radar_state = {"span": int(cfg.get("radar_span") or 120), "lat": None, "lon": None, "frame": None,
                            "layer": cfg.get("radar_layer") or "reflectivity", "labels": True, "temps": True,
                            "warnings": True}
        self.printing = True
        self.speech = None
        self.last_radar = None
        self.cell = (10, 20)

    @property
    def ascii(self):
        return self.gmode == "ascii"

    def meter_look(self):
        """How every meter is drawn (Settings, Display, Meters), as the app has it."""
        from . import crt as C
        return C.meter_style(self.cfg)


def to_ansi(line, theme, color, mode="256"):
    if not color:
        return "".join(t for t, _ in line).rstrip()
    from .canvas import Renderer

    class _T:
        def write(self, s):
            pass

        def flush(self):
            pass

    r = Renderer(_T(), theme, mode, "blocks")
    out = []
    for text, style in line:
        if isinstance(style, tuple) and style and style[0] == "@img":
            out.append(text)
            continue
        out.append(r.sgr(style) + text)
    out.append("\x1b[0m")
    return "".join(out)


def model_json(m):
    out = dict(m)
    out["tz"] = str(m.get("tz"))
    out["grid"] = {k: v for k, v in (m.get("grid") or {}).items() if k == "updated"}
    out["om"] = {"current": (m.get("om") or {}).get("current")}
    st = dict(m.get("stations") or {})
    out["stations"] = st
    return out


def one_shot(args, cfg, store):
    from .app import SCREENS
    from .radar import RadarManager
    store.refresh_sync()
    m = build_model(store, cfg)
    if args.raw:
        with store.lock:
            raw = {k: e["data"] for k, e in store.entries.items()}
        json.dump(raw, sys.stdout, indent=2, default=str)
        print()
        return 0
    if args.json:
        json.dump(model_json(m), sys.stdout, indent=2, default=str)
        print()
        return 0
    color = sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ
    mode = "blocks" if color and (args.graphics in (None, "auto", "blocks", "kitty", "sixel", "iterm")) else "ascii"
    if args.graphics == "ascii":
        mode = "ascii"
    F = Fmt(args.units or cfg.get("units"), m.get("tz"))
    view = PrintView(cfg, store, F, mode)
    if args.once in ("radar", "maps", "scenarios") and gfx.HAVE_PIL:
        view.radar = RadarManager(store)
    if args.once == "maps" and view.radar is not None:
        maps_view(view, cfg, store)
    if args.once == "scenarios" and view.radar is not None:
        scen_view(view, cfg, store)
    width = args.width or min(shutil.get_terminal_size((110, 24)).columns, 160)
    idx = next(i for i, s in enumerate(SCREENS) if s[0] == args.once)
    name, fn = SCREENS[idx][1], SCREENS[idx][3]
    if args.once == "radar" and view.radar is not None:
        from .ui import radar_view
        v0 = radar_view(view, m, min(width, 100), 30)
        view.radar.get(v0, m)
        t0 = time.time()
        while view.radar.busy() and time.time() - t0 < 40:
            time.sleep(0.2)
    loc = m.get("loc") or {}
    theme = Theme(cfg.get("theme"), cfg.get("background"))
    cmode = "truecolor" if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit") else "256"
    head = [(f" {name}   {loc.get('name', '')} {loc.get('zip', '')} ".ljust(width), "head")]
    r = fn(m, view, width, 60, printing=True)
    for line in [head, []] + r["lines"]:
        if color:
            line = padto(line, width)
        print(to_ansi(line, theme, color, cmode))
    for k, e in m["errors"].items():
        print(f"{APP}: {SOURCE_LABELS.get(k, k)}: {e}", file=sys.stderr)
    return 0


def maps_view(view, cfg, store):
    """What --maps (and --speak maps) need: the forecast maps, drawn as they're asked for."""
    from .maps import MapsManager
    from .mapscreen import new_state
    view.maps = MapsManager(store, view.radar)
    view.maps_state = new_state(cfg)


def scen_view(view, cfg, store):
    """What --scenarios (and --speak scenarios) need: the HRRR model's runs, fetched as they're
    asked for."""
    from .scenarios import ScenariosManager
    from .scenscreen import new_state
    view.scen = ScenariosManager(store, view.radar)
    view.scen_state = new_state(cfg)


def speak_once(cfg, store, what, units=None):
    from .scripts import SCRIPTS
    from .speech import Speaker
    if what not in SCRIPTS:
        print(f"{APP}: --speak takes one of: {', '.join(SCRIPTS)}", file=sys.stderr)
        return 2
    store.refresh_sync()
    m = build_model(store, cfg)
    F = Fmt(units or cfg.get("units"), m.get("tz"))
    view = PrintView(cfg, store, F, "ascii")
    if what == "maps" and gfx.HAVE_PIL:
        from .mapscreen import print_maps
        from .radar import RadarManager
        view.radar = RadarManager(store)
        maps_view(view, cfg, store)
        print_maps(m, view, 100, view.maps_state)
    if what == "scenarios" and gfx.HAVE_PIL:
        from .radar import RadarManager
        from .scenscreen import print_scenarios
        view.radar = RadarManager(store)
        scen_view(view, cfg, store)
        print_scenarios(m, view, 100, view.scen_state)
    title, text = SCRIPTS[what](m, view)
    sp = Speaker(cfg)
    print(f"{title}: {sp.describe()}")
    if not sp.speak(title, text):
        print(f"{APP}: can't speak: {sp.error}", file=sys.stderr)
        return 1
    try:
        last = -1
        while sp.active:
            if sp.index != last and sp.index >= 0:
                print("  " + sp.current())
                last = sp.index
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        sp.shutdown()
    return 0


def get_voice(cfg, name=None):
    """Download a Piper voice into ~/.local/share/skydrop/voices (used by install.sh)."""
    from .speech import VOICE_CHOICES, Speaker, voice_path
    sp = Speaker(cfg)
    if name and not re.fullmatch(r"[a-z]{2}_[A-Z]{2}-[A-Za-z0-9_]+-(x_low|low|medium|high)", name.strip()):
        print(f"{APP}: '{name}' doesn't look like a Piper voice name (e.g. {VOICE_CHOICES[0]})", file=sys.stderr)
        return 2
    chosen = bool(name and name.strip())
    name = name.strip() if chosen else sp.voice_name()
    path = voice_path(name)

    def use_it():
        if chosen and cfg.get("voice") != name:
            cfg["voice"] = name
            try:
                save_config(cfg)
            except OSError:
                pass

    if os.path.exists(path) and os.path.exists(path + ".json"):
        print(f"Voice {name} is already installed.")
        use_it()
        return 0
    state = {"pct": -1}

    def progress(done, total):
        if total:
            pct = int(done * 100 / total)
            if pct >= state["pct"] + 5 or pct == 100:
                state["pct"] = pct
                print(f"\r  downloading {name}: {pct:3d}% of {total / 1048576:.0f} MB", end="", flush=True)

    ok = sp.download_voice(name, wait=True, progress=progress)
    print()
    if not ok:
        print(f"{APP}: voice download failed: {(sp.download or ('', 0, 0, 'unknown error'))[3]}", file=sys.stderr)
        return 1
    print(f"Voice {name} is ready.")
    use_it()
    return 0


def voice_check(cfg):
    """Make Piper say one word into memory (install.sh runs this in a separate process, so a
    computer whose CPU can't run it falls back to another engine instead of crashing the app)."""
    import io
    import wave
    from .speech import Speaker, _piper_available, voice_path
    sp = Speaker(cfg)
    if not _piper_available():
        print("Piper isn't installed")
        return 1
    path = voice_path(sp.voice_name())
    if not os.path.exists(path):
        print(f"voice {sp.voice_name()} isn't downloaded")
        return 1
    from piper import PiperVoice
    voice = PiperVoice.load(path)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        if hasattr(voice, "synthesize_wav"):      # piper-tts 1.3+
            voice.synthesize_wav("Weather.", wf)
        else:
            voice.synthesize("Weather.", wf)
    if buf.tell() < 1000:
        print("Piper produced no audio")
        return 1
    print("Piper works")
    return 0


def _set_crt(cfg, key, raw):
    """--set for the CRT settings: crt, crt_phosphor, crt_font, crt_font_size (the chosen font's), meter_style,
    meter_blocks and crt.EFFECT=0-10."""
    from . import crt as C
    if key == "crt_meter":                                  # its 3.2.0 name
        key, raw = "meter_style", {"segments": "led"}.get(raw, raw)
    if key == "crt":
        if raw.lower() not in ("on", "off", "true", "false"):
            return "must be on or off"
        cfg["crt"] = raw.lower() in ("on", "true")
        return None
    if key == "crt_phosphor":
        raw = "color" if raw.lower() == "colour" else raw.lower()
        if raw not in C.ORDER:
            return "must be one of: " + ", ".join(C.ORDER)
        cfg[key] = raw
        return None
    if key == "meter_style":
        raw = "shade" if raw.lower() == "shaded" else raw.lower()
        if raw not in C.METER_ORDER:
            return "must be one of: " + ", ".join(C.METER_ORDER)
        cfg[key] = raw
        return None
    if key == "meter_blocks":
        if raw.lower() not in C.METER_BLOCKS:
            return "must be one of: " + ", ".join(C.METER_BLOCKS)
        cfg[key] = raw.lower()
        return None
    if key == "crt_font_size":
        font = C.font_of(cfg)
        if raw.lower() in ("standard", "default"):
            size = C.FONT_SIZES[font][0]
        elif raw.lower() in ("own", "terminal") and font == "own":
            size = None
        else:
            try:
                size = float(raw)
            except ValueError:
                return "a size in points, such as 12 or 18.75 (or standard)"
            if not C.SIZE_RANGE[0] <= size <= C.SIZE_RANGE[1]:
                return f"from {C.SIZE_RANGE[0]:g} to {C.SIZE_RANGE[1]:g} points"
        cfg["crt_font_sizes"] = C.font_sizes_saved(cfg, font, size)
        return None
    if key == "crt_font":
        pick = C.FONT_OLD.get(raw, raw.lower())
        if pick not in C.FONT_KEYS:
            return "must be one of: " + ", ".join(C.FONT_KEYS)
        cfg[key] = pick
        return None
    fx = C.OLD_EFFECT_KEYS.get(key[4:], key[4:])
    levels = C.levels_of(cfg)
    if fx not in C.EFFECT_KEYS:
        return "unknown effect; one of: " + ", ".join(C.EFFECT_KEYS)
    if not raw.isdigit() or not 0 <= int(raw) <= 10:
        return "a level from 0 (off) to 10 (5 is the standard)"
    levels[fx] = int(raw)
    cfg["crt_levels"] = C.levels_saved(levels)
    return None


def set_options(cfg, pairs):
    """--set key=value (used by install.sh)."""
    for pair in pairs:
        key, _, raw = pair.partition("=")
        if key.strip() in ("crt", "crt_phosphor", "crt_meter", "meter_style", "meter_blocks", "crt_font",
                           "crt_font_size") or \
                key.strip().startswith("crt."):
            err = _set_crt(cfg, key.strip(), raw.strip())
            if err:
                print(f"{APP}: {key.strip()}: {err}", file=sys.stderr)
                return 2
            continue
        item = FIELD_BY_KEY.get(key.strip())
        if item is None and key.strip() in ("placefiles", "map_markers"):
            cfg[key.strip()] = raw.strip()     # the older one-line lists (the cards' lists replace them)
            continue
        if item is None:
            print(f"{APP}: unknown setting '{key}'", file=sys.stderr)
            return 2
        if item[3].startswith("choice:") and raw.strip() not in item[3].split(":", 1)[1].split(","):
            print(f"{APP}: {key} must be one of: {item[3].split(':', 1)[1].replace(',', ', ')}", file=sys.stderr)
            return 2
        val, err = parse_field(item, raw)
        if err:
            print(f"{APP}: {key}: {err}", file=sys.stderr)
            return 2
        cfg[key.strip()] = val
    save_config(cfg)
    return 0


def write_icon(path, size=256):
    """Draw the app icon, a raindrop, as a PNG or ICO (the desktop menu entry, the Windows shortcuts)."""
    if not gfx.HAVE_PIL:
        print(f"{APP}: Pillow is needed to draw the icon", file=sys.stderr)
        return 1
    from . import icons
    img = icons.raindrop_icon(size)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img.save(path)
    return 0


def frozen():
    """True in skydrop.exe (built with PyInstaller), False when Python runs skydrop's files."""
    return bool(getattr(sys, "frozen", False))


class Console:
    """skydrop.exe's stdout or stderr: a window program has none, so the first thing
    printed finds the console it was started from (a Command Prompt, PowerShell), or
    prints nowhere when it was started from the desktop."""

    streams = None

    def __init__(self, which):
        self.which = which

    @classmethod
    def open(cls):
        if cls.streams is None:
            from .osdeps import attach_console
            got = attach_console()
            if got is None:
                null = open(os.devnull, "w", encoding="utf-8")
                got = (null, null)
            cls.streams = got
        return cls.streams

    @classmethod
    def quiet(cls):
        """The window: nothing printed goes to a console."""
        if cls.streams is None:
            null = open(os.devnull, "w", encoding="utf-8")
            cls.streams = (null, null)

    def write(self, text):
        return self.open()[self.which].write(text)

    def isatty(self):
        stream = self.open()[self.which]
        if getattr(stream, "name", None) == os.devnull:
            return False                    # Windows calls its NUL device a terminal
        return stream.isatty()

    def __getattr__(self, name):
        return getattr(self.open()[self.which], name)


def play_wav(path):
    """skydrop.exe --play-wav FILE: the .exe plays a sound itself on Windows (the Python
    versions run `python -c "import winsound ..."` for it)."""
    try:
        import winsound
    except ImportError:
        print(f"{APP}: --play-wav works on Windows only", file=sys.stderr)
        return 2
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    except RuntimeError:
        return 1
    return 0


def licenses_text():
    """skydrop's license, then those of the fonts, code and music it includes: the files in
    skydrop/fonts and skydrop/music and, in skydrop.exe, those of Python, Tcl/Tk, Pillow,
    tzdata and PyInstaller's bootloader (tools/build_exe.py puts them in)."""
    here = os.path.dirname(os.path.abspath(__file__))
    paths = [p for p in (os.path.join(here, "LICENSE.txt"), os.path.join(os.path.dirname(here), "LICENSE"))
             if os.path.isfile(p)][:1]
    for sub in ("fonts", "music"):
        where = os.path.join(here, sub)
        if os.path.isdir(where):
            paths += [os.path.join(where, n) for n in sorted(os.listdir(where)) if n.endswith(".txt")]
    paths.append(os.path.join(here, "THIRD-PARTY.txt"))
    parts = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                parts.append(fh.read().strip())
        except OSError:
            continue
    return ("\n\n" + "=" * 78 + "\n\n").join(parts) + "\n"


def print_safely(text):
    """Print text; a console that can't show a character (·, …) gets a stand-in."""
    try:
        print(text)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.replace("·", "-").replace("…", "...").encode(enc, "replace").decode(enc, "replace"))


def print_credits(width=None, ascii_only=False):
    """skydrop --credits: the credits card as plain text, as wide as the terminal (100 at most)."""
    from . import credits
    width = width or min(100, shutil.get_terminal_size((80, 24)).columns - 1)
    out = credits.text(max(40, width), ascii_only)
    try:
        sys.stdout.write(out)
    except UnicodeEncodeError:              # a console that can't show the ©
        sys.stdout.write(credits.plain(out))
    return 0


def screen_arg(text):
    """--screen: a screen's key, 0 to 9, M (Maps) or F (Scenarios, the future radar)."""
    t = str(text).strip()
    if t.lower() in ("m", "maps"):
        return "M"
    if t.lower() in ("f", "scenarios", "future"):
        return "F"
    if re.fullmatch(r"\d", t):
        return t
    raise argparse.ArgumentTypeError("a screen's key: 1 to 9, 0 for Settings, M for Maps or F for Scenarios")


def start_screen(args):
    from .app import KEY_SCREEN
    return KEY_SCREEN.get(str(args.screen), 0)


def window_module():
    """skydrop.window, which draws with Pillow (None, and why, without it)."""
    if not gfx.HAVE_PIL:
        print(f"{APP}: the window needs Pillow (on Debian and Ubuntu: sudo apt install python3-pil "
              "python3-pil.imagetk python3-tk)", file=sys.stderr)
        return None
    from . import window
    window.own_environment()
    return window


def run_window(args, cfg, store):
    """The app in a window of its own (skydrop.exe; skydrop --window)."""
    window = window_module()
    if window is None:
        return 2
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    return window.run(cfg, store, start_screen(args), args.units, args.local8s)


PROGRAMS_HELP = "How to install them: the README, Install > Programs skydrop uses"


def _module_here(name):
    """Can Python import this module here (without importing it)?"""
    import importlib.util
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):       # the package itself isn't here
        return False


def program_lines(cfg, system=None, find=None, choose=None, sound=None, module=None, venv=None,
                  app=None):
    """skydrop --check: for each feature, the programs it uses beyond Python and Pillow that it
    found here, and the command that installs what it lacks (from skydrop/programs.py, which the
    README's table follows). The voice has its own line; skydrop --probe tells about pictures."""
    from . import live, music, programs, speech
    system = system or programs.here()
    find = find or live.find_program
    choose = choose or music.choose
    sound = sound or speech.find_player
    module = module or _module_here
    venv = (sys.prefix != getattr(sys, "base_prefix", sys.prefix)) if venv is None else venv
    app = frozen() if app is None else app
    lines, short = [], []

    def needs(names):
        short.extend(names)
        how = [(n, programs.install_command(n, system)) for n in names]
        return "; ".join(f"{n}: {cmd}" if cmd else n for n, cmd in how)

    player = sound(cfg.get("audio_player") or "auto")
    if not player:
        player = ("needs " + needs(["aplay"]) if system == "linux" else
                  "none answered (try Settings > Voice and sound > Audio player: auto)")
    lines.append("Sound (the voice, the alarm): " + player)
    name, _exe, note = choose(cfg)
    if name:
        lines.append(f"Music (~): {music.NAMES.get(name, name)}" + (f" ({note})" if note else ""))
    else:
        lines.append("Music (~): no player; needs " + needs(["mpv"]))
    if system == "linux":
        pops = "notify-send" if find("notify-send") else "needs " + needs(["notify-send"])
        lines.append("Desktop pop-ups: " + pops)
    else:
        lines.append("Desktop pop-ups: " + ("osascript" if system == "macos" else "PowerShell") + ", built in")
    have = {"yt-dlp": find("yt-dlp", cfg.get("live_ytdlp_path")), "deno": find("deno"),
            "mpv": find("mpv", cfg.get("live_mpv_path")), "ffmpeg": find("ffmpeg", cfg.get("live_ffmpeg_path"))}
    lack = [n for n in ("yt-dlp", "deno") if not have[n]] + ([] if have["mpv"] or have["ffmpeg"] else ["mpv"])
    found = ", ".join(n for n in have if have[n])
    text = "Live stream (&): " + (found or "none of its programs")
    lines.append(text + ("; needs " + needs(lack) if lack else ""))
    if not app:
        lack = [n for n, mod in (("tkinter", "tkinter"), ("ImageTk", "PIL._imagingtk")) if not module(mod)]
        if lack and system == "windows":
            text = "needs " + needs(lack).replace("; ", " and ") + " (skydrop.exe, the app, has them)"
        else:
            text = "needs " + needs(lack) if lack else "tkinter, ImageTk"
        lines.append("skydrop --window: " + text)
        if module("numpy"):
            lines.append("Future radar: numpy (it decodes about five times faster)")
        else:
            short.append("numpy")
            how = "run skydrop's installer again" if venv else programs.install_command("numpy", system)
            lines.append(f"Future radar: no numpy, so it decodes about five times slower; to add it: {how}")
    if short:
        lines.append(PROGRAMS_HELP)
    return lines


def main(argv=None):
    if frozen() and (sys.stdout is None or sys.stderr is None):
        sys.stdout = sys.stdout or Console(0)
        sys.stderr = sys.stderr or Console(1)
    ap = argparse.ArgumentParser(prog=APP, description="Retro Weather Channel style weather for the terminal "
                                                       "(NWS, Open-Meteo, NOAA radar, live stations, read-aloud).")
    ap.set_defaults(once=None)
    modes = ap.add_mutually_exclusive_group()
    for flag, key, helptext in ONE_SHOT:
        modes.add_argument(flag, dest="once", action="store_const", const=key, help=helptext)
    modes.add_argument("--history", dest="once", action="store_const", const="stations", help=argparse.SUPPRESS)
    modes.add_argument("--json", action="store_true", help="print the merged data as JSON")
    modes.add_argument("--raw", action="store_true", help="print the raw API responses as JSON")
    modes.add_argument("--check", action="store_true", help="test every enabled data source, say what each feature found here, and exit")
    modes.add_argument("--live", action="store_true",
                       help="whether the live stream (& in the app: Ryan Hall, Y'all unless Settings names another "
                            "channel) is on the air now, and what plays it here; then exit")
    modes.add_argument("--music", action="store_true",
                       help="when the background music plays (~ in the app), the player found here, your music "
                            "folder and the tracks it plays; then exit")
    modes.add_argument("--probe", action="store_true",
                       help="show which terminal this is and what it supports, and exit")
    modes.add_argument("--speak", nargs="?", const="now", metavar="SCREEN",
                       help="read a forecast aloud and exit (now, hourly, daily, maps, radar, scenarios, stations, "
                            "alerts, air, sky, office)")
    modes.add_argument("--get-voice", nargs="?", const="", metavar="VOICE",
                       help="download a Piper voice and use it (default: the one chosen in Settings), then exit")
    modes.add_argument("--watch", action="store_true",
                       help="watch for tornado warnings in the background, without a window (Settings > "
                            "Watch when closed starts this for you at login)")
    modes.add_argument("--watch-stop", action="store_true", help="stop the background watch")
    modes.add_argument("--test-alarm", action="store_true", help="play the tornado alarm as it will sound, then exit")
    modes.add_argument("--watch-sync", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--write-icon", metavar="FILE", help=argparse.SUPPRESS)
    modes.add_argument("--voice-check", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--set", nargs="+", metavar="KEY=VALUE",
                       help="change settings without opening the app (the names in config.json), then exit")
    modes.add_argument("--licenses", action="store_true",
                       help="print the licenses of skydrop and of the fonts and code it includes")
    modes.add_argument("--credits", action="store_true",
                       help="print the credits: the data, maps, fonts, code, voices and programs skydrop uses, "
                            "and the terms of each")
    modes.add_argument("--snapshot", metavar="FILE", help=argparse.SUPPRESS)   # the window, as a PNG
    modes.add_argument("--play-wav", metavar="FILE", help=argparse.SUPPRESS)   # skydrop.exe's sounds
    ap.add_argument("--window", action="store_true",
                    help="open in a window of its own, drawn as Ghostty draws it (skydrop.exe always does; "
                         "needs tkinter)")
    ap.add_argument("--zip", metavar="PLACE", help="ZIP code or 'City, ST' for this run only (not saved)")
    ap.add_argument("--screen", type=screen_arg, default="1",
                    help="start on screen N (1-9, 0 for Settings, M for the forecast maps, F for the future "
                         "radar)")
    ap.add_argument("--local8s", action="store_true", help="start in Local on the 8s presentation mode")
    ap.add_argument("--units", choices=["imperial", "metric"], help="units for this run only")
    ap.add_argument("--graphics", choices=["auto", "kitty", "sixel", "iterm", "blocks", "ascii"],
                    help="graphics for this run only")
    ap.add_argument("--block-art", choices=["auto", "sextants", "halves"],
                    help="pictures in text (blocks graphics) for this run only")
    ap.add_argument("--theme", choices=list(THEMES), help="theme for this run only: " + ", ".join(THEMES))
    ap.add_argument("--crt", nargs="?", const="on", choices=["on", "off", "color", "green", "amber", "white"],
                    help="CRT mode for this run only: on, off, or a phosphor (color, green, amber, white)")
    ap.add_argument("--width", type=int, help="output width for one-shot modes")
    ap.add_argument("--no-color", action="store_true", help="plain one-shot output; the app runs without the CRT effect")
    ap.add_argument("--version", action="version", version=f"{APP} {VERSION}")
    args = ap.parse_args(argv)
    if args.play_wav:
        return play_wav(args.play_wav)
    if args.licenses:
        sys.stdout.write(licenses_text())
        return 0
    if args.credits:
        return print_credits(args.width, args.graphics == "ascii")
    one_off = (args.once is not None or args.json or args.raw or args.check or args.live or args.music or
               args.speak or args.get_voice is not None or args.watch or args.watch_stop or args.test_alarm or
               args.watch_sync or args.write_icon or args.voice_check or args.set or args.snapshot)
    in_window = (args.window or frozen()) and not one_off
    if in_window and isinstance(sys.stdout, Console):
        Console.quiet()

    cfg = load_config()
    persist = True
    if args.graphics:
        run_only(cfg, graphics=args.graphics)
    if args.block_art:
        run_only(cfg, block_art=args.block_art)
    if args.theme:
        run_only(cfg, theme=args.theme)
    if args.crt:
        run_only(cfg, crt=args.crt != "off")
        if args.crt not in ("on", "off"):
            run_only(cfg, crt_phosphor=args.crt)
    if args.no_color:
        run_only(cfg, crt=False)                       # the CRT needs color
    store = DataStore(cfg)
    if args.zip:
        val, err = parse_field(FIELD_BY_KEY["zip"], args.zip)
        if err or not val:
            ap.error(err or "enter a ZIP code or place")
        cfg = dict(cfg, zip=val, lat="", lon="", nws_station="", location_name="")
        for k in ("_geo", "_nws_points", "_nws_station", "_rev", "_acis"):
            cfg.pop(k, None)
        persist = False
    if not persist:
        store = DataStore(cfg, persist=False)

    if args.watch:
        from . import watch
        return watch.run(cfg)
    if args.watch_stop:
        from . import watch
        pid = watch.stop_watcher()
        print(f"{APP}: stopped the background watch (process {pid})." if pid else
              f"{APP}: the background watch isn't running.")
        return 0
    if args.test_alarm:
        from . import watch
        return watch.test_alarm(cfg)
    if args.watch_sync:   # the installer: start or stop the watch (and its login entry) to match Settings
        from . import watch
        err = watch.sync(load_config())
        if err:
            print(f"{APP}: {err}", file=sys.stderr)
        return 1 if err else 0
    if args.write_icon:
        return write_icon(args.write_icon)
    if args.voice_check:
        return voice_check(cfg)
    if args.set:
        return set_options(load_config(), args.set)
    if args.get_voice is not None:
        return get_voice(cfg, args.get_voice or None)

    if args.check:
        def programs_here():      # what each feature found, even without a location
            from .speech import Speaker
            print(f"info  Voice: {Speaker(cfg).describe()}")
            print(f"info  Pillow (pixel graphics): {'yes' if gfx.HAVE_PIL else 'no - radar and icons fall back to text'}")
            for line in program_lines(cfg):
                print_safely(f"info  {line}")
        loc = store._location(dict(cfg))
        if not loc:
            print(store.err("loc"))
            programs_here()
            return 1
        print(f"Location: {loc['lat']:.4f}, {loc['lon']:.4f} ({loc['how']})")
        bad = 0
        for name, ok, msg in check_connections(cfg, loc["lat"], loc["lon"], store.usage):
            bad += 1 if ok is False else 0
            print(f"{'ok  ' if ok else 'off ' if ok is None else 'FAIL'}  {name}: {msg}")
        programs_here()
        return 1 if bad else 0

    if args.live:
        from .live import print_live
        print(print_live(cfg, lambda url: store.http.fetch(url, ttl=0, min_age=0, keep=False)))
        return 0

    if args.music:
        from .music import print_music
        print_safely(print_music(cfg))
        return 0

    if args.speak:
        return speak_once(cfg, store, args.speak, args.units)

    if args.once is not None or args.json or args.raw:
        return one_shot(args, cfg, store)

    if args.snapshot:
        window = window_module()
        return 2 if window is None else window.snapshot(cfg, store, args.snapshot, start_screen(args), args.units)
    if in_window and args.probe:
        window = window_module()
        return 2 if window is None else window.probe(cfg)
    if in_window:
        rc = run_window(args, cfg, store)
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except (AttributeError, OSError, ValueError):
                pass
        os._exit(rc)       # downloads still in flight would otherwise hold the exit

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(f"{APP}: the full-screen app needs a terminal; try --now or --help", file=sys.stderr)
        return 2
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    from .app import App
    from .local8s import Local8s
    from .term import open_terminal
    term = open_terminal()
    try:
        term.raw()
        term.probe()
    except Exception:
        term.cooked()
    if args.probe:
        term.cooked()
        c = term.caps
        cols, rows, xp, yp = term.size()
        print(f"Terminal:  {c.label() if c.family else c.name}")
        print(f"Supports:  {c.describe()}")
        print(f"Size:      {cols}x{rows} cells" + (f", {xp}x{yp} px" if xp else ""))
        print(f"DA1:       {c.da1 or '(no reply)'}   DA2: {c.da2 or '(no reply)'}   "
              f"XTVERSION: {c.xtversion or '(no reply)'}")
        sync = {None: "(no reply)", 0: "not recognized", 1: "supported (on)", 2: "supported", 3: "always on",
                4: "not supported"}
        print(f"Mode 2026: {sync.get(c.sync_answer, c.sync_answer)} (synchronized output)")
        if c.kitty:
            how = ("in temporary files it reads (it runs on this computer)" if c.kitty_dir else
                   "as compressed pixels" if c.kitty_z else "as PNG")
            print(f"Pictures:  sent {how}" + ("; shown under the text too (the buttons' outlines)"
                                              if c.under_text else ""))
        g = c.graphics_auto()
        art = (f", pictures in {'sextants' if c.art_auto() == 'sextants' else 'half blocks'}"
               if g == "blocks" else "")
        print(f"Auto mode: {g} graphics, {c.color_auto()} color{art}"
              f"{', synced redraws' if c.sync else ''}")
        print(f"Pillow:    {'available' if gfx.HAVE_PIL else 'missing (pip install pillow)'}")
        return 0
    start = start_screen(args)
    app = None
    rc = 0
    try:
        prune_disk_cache()
        term.enter(mouse=str(cfg.get("mouse", "on")).lower() in ("on", "true", "1"))
        app = App(term, cfg, store, start, args.units)
        if args.local8s:
            app.local8s = Local8s(app)
        app.run()
    except KeyboardInterrupt:
        pass
    except Exception:
        term.leave()
        tb = traceback.format_exc()
        try:
            ensure(CACHE_DIR)
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(f"--- {time.ctime()} {APP} {VERSION}\n{tb}\n")
        except OSError:
            pass
        print(tb, file=sys.stderr)
        print(f"{APP} hit an unexpected problem; details were saved to {LOG_PATH}", file=sys.stderr)
        rc = 1
    finally:
        if app is not None:
            app.speech.shutdown()
        term.leave()
        gfx.kitty_sweep()          # picture files the terminal didn't read and delete
    # Downloads still in flight would otherwise hold the exit until they time out.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
