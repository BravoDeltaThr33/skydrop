"""3.18: skydrop at its best in every terminal - which terminal it runs in and what that
terminal draws (term.terminal_family and apply_profile, from XTVERSION, DA2 and the
environment, and the probe's two new questions), pictures in sextants where the terminal
draws them (gfx.sextant_lines, the image registry's block art, the icons, big numbers,
moon, radar and warnings map built for them), synchronized output, short color codes for
mlterm, iTerm2's inline images, 24-bit color in xterm, the meters' glyphs by terminal,
Settings' Block art row, --block-art and --graphics iterm."""

import base64
import io
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import types
import unicodedata
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

import pyte  # noqa: E402
from PIL import Image  # noqa: E402

from skydrop import VERSION, cli, gfx, icons, ui, window  # noqa: E402
from skydrop import crt as C  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop import term as TM  # noqa: E402
from skydrop.app import SCREENS, App  # noqa: E402
from skydrop.canvas import PIXEL_MODES, Canvas, ImageRegistry, Renderer  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.radar import RadarManager  # noqa: E402
from skydrop.settings import DISPLAY_KEYS, FIELD_BY_KEY, parse_field  # noqa: E402
from skydrop.theme import THEMES, Theme  # noqa: E402

SEXTANT_RANGE = range(0x1FB00, 0x1FB3C)
# terminal variables that would change what the profile finds
TERMINAL_VARS = ("TERM", "TERM_PROGRAM", "TERM_PROGRAM_VERSION", "COLORTERM", "VTE_VERSION", "KONSOLE_VERSION",
                 "KITTY_WINDOW_ID", "GHOSTTY_RESOURCES_DIR", "WT_SESSION", "TILIX_ID", "GNOME_TERMINAL_SCREEN",
                 "GNOME_TERMINAL_SERVICE", "ALACRITTY_SOCKET", "ALACRITTY_WINDOW_ID", "ALACRITTY_LOG",
                 "XTERM_VERSION", "MLTERM", "LC_TERMINAL", "LC_TERMINAL_VERSION", "TMUX", "STY", "WEZTERM_PANE")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in TERMINAL_VARS}
    env.update(extra)
    return env


def offline_cfg(**extra):
    """Settings for the app with every data source off (no network in tests)."""
    cfg = json.loads(json.dumps(DEFAULTS))
    cfg.update(lat=32.78, lon=-96.80, zip="75201", location_name="Dallas", refresh_seconds=3600)
    cfg["sources"] = {s.id: {"enabled": False} for s in S.SOURCES}
    cfg.update(extra)
    return cfg


def has_sextants(lines):
    return any(ord(ch) in SEXTANT_RANGE for line in lines for text, _s in line for ch in text)


def decode_sextants(lines, cols, rows):
    """Lines of sextant cells -> the picture they draw (cols*2 x rows*3)."""
    img = Image.new("RGB", (cols * 2, rows * 3))
    px = img.load()
    for r, line in enumerate(lines):
        c = 0
        for text, style in line:
            _rgb, fg, bg, _a = style
            for ch in text:
                bits = gfx.SEXTANTS.index(ch)
                for k in range(6):
                    px[c * 2 + k % 2, r * 3 + k // 2] = tuple(fg) if bits >> k & 1 else tuple(bg)
                c += 1
    return img


class Out:
    def __init__(self):
        self.writes = []

    def write(self, s):
        self.writes.append(s)

    def flush(self):
        pass

    def text(self):
        return "".join(self.writes)


class TestVersion(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (3, 18, 0))

    def test_installers_say_the_same(self):
        with open(os.path.join(ROOT, "install.sh"), encoding="utf-8") as fh:
            self.assertIn(f'VERSION="{VERSION}"', fh.read())
        with open(os.path.join(ROOT, "install.ps1"), encoding="utf-8") as fh:
            self.assertIn(f'$Version = "{VERSION}"', fh.read())

    def test_changelog_and_readme(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            self.assertIn(f"## {VERSION}", fh.read())
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        for words in ("--block-art", "Block art", "sextants", "auto, kitty, sixel, iterm, blocks or ascii"):
            self.assertIn(words, readme)


# ---------------------------------------------------------------------------- sextants
class TestSextantTable(unittest.TestCase):
    def test_every_pattern_once(self):
        self.assertEqual(len(gfx.SEXTANTS), 64)
        self.assertEqual(len(set(gfx.SEXTANTS)), 64)
        self.assertEqual((gfx.SEXTANTS[0], gfx.SEXTANTS[21], gfx.SEXTANTS[42], gfx.SEXTANTS[63]),
                         (" ", "▌", "▐", "█"))
        rest = sorted(ord(ch) for k, ch in enumerate(gfx.SEXTANTS) if k not in (0, 21, 42, 63))
        self.assertEqual(rest, list(SEXTANT_RANGE))

    @unittest.skipIf(unicodedata.unidata_version < "13", "this Python's Unicode has no sextants")
    def test_names_say_the_pattern(self):
        for bits, ch in enumerate(gfx.SEXTANTS):
            if bits in (0, 21, 42, 63):
                continue
            want = "BLOCK SEXTANT-" + "".join(str(k + 1) for k in range(6) if bits >> k & 1)
            self.assertEqual(unicodedata.name(ch), want, bits)


class TestSextantLines(unittest.TestCase):
    def test_two_colors_a_cell_come_back_exactly(self):
        rnd = random.Random(318)
        cols, rows = 9, 5
        img = Image.new("RGB", (cols * 2, rows * 3))
        px = img.load()
        for r in range(rows):
            for c in range(cols):
                a = tuple(rnd.randrange(256) for _ in range(3))
                while True:
                    b = tuple(rnd.randrange(256) for _ in range(3))
                    if max(abs(x - y) for x, y in zip(a, b)) >= 40:
                        break
                bits = rnd.randrange(64)
                for k in range(6):
                    px[c * 2 + k % 2, r * 3 + k // 2] = a if bits >> k & 1 else b
        lines = gfx.sextant_lines(img, cols, rows)
        self.assertEqual(len(lines), rows)
        for line in lines:
            self.assertEqual(sum(len(t) for t, _s in line), cols)
        self.assertEqual(decode_sextants(lines, cols, rows).tobytes(), img.tobytes())

    def test_the_lit_part_is_the_smaller(self):
        rnd = random.Random(7)
        img = Image.new("RGB", (40, 30))
        img.putdata([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(40 * 30)])
        for line in gfx.sextant_lines(img, 20, 10):
            for text, _style in line:
                for ch in text:
                    self.assertLessEqual(bin(gfx.SEXTANTS.index(ch)).count("1"), 3, hex(ord(ch)))

    def test_shapes(self):
        red, blue, white, black = (255, 0, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)
        img = Image.new("RGB", (2, 3), blue)
        for y in range(3):
            img.putpixel((0, y), red)
        self.assertEqual(gfx.sextant_lines(img, 1, 1), [[("▌", ("rgb", red, blue, ""))]])
        img = Image.new("RGB", (2, 3), black)
        img.putpixel((0, 0), white)
        img.putpixel((1, 0), white)
        self.assertEqual(gfx.sextant_lines(img, 1, 1), [[("\U0001FB02", ("rgb", white, black, ""))]])
        img = Image.new("RGB", (2, 3), white)          # four lit: the other two are drawn
        img.putpixel((0, 2), black)
        img.putpixel((1, 2), black)
        self.assertEqual(gfx.sextant_lines(img, 1, 1), [[(gfx.SEXTANTS[0b110000], ("rgb", black, white, ""))]])

    def test_plain_cells_and_runs(self):
        lines = gfx.sextant_lines(Image.new("RGB", (8, 6), (11, 22, 92)), 4, 2)
        self.assertEqual(lines, [[("    ", ("rgb", (11, 22, 92), (11, 22, 92), ""))]] * 2)

    def test_any_size_is_cut_to_the_grid(self):
        img = Image.new("RGB", (101, 37), (200, 100, 0))
        lines = gfx.sextant_lines(img, 6, 3)
        self.assertEqual([sum(len(t) for t, _s in ln) for ln in lines], [6, 6, 6])
        lines = gfx.sextant_lines(Image.new("RGBA", (3, 2), (0, 0, 0, 0)), 6, 3)     # smaller, and RGBA
        self.assertEqual(len(lines), 3)

    def test_block_lines(self):
        img = Image.new("RGB", (20, 12), (0, 0, 0))
        img.paste((255, 255, 255), (0, 0, 10, 12))
        self.assertEqual(gfx.block_lines(img, 10, 4, "sextants"), gfx.sextant_lines(img, 10, 4))
        self.assertEqual(gfx.block_lines(img, 10, 4, "halves"), gfx.halfblock_lines(img, 10, 4))
        self.assertEqual(gfx.block_lines(img, 10, 4, "bogus"), gfx.halfblock_lines(img, 10, 4))
        self.assertEqual(gfx.BLOCK_ART["sextants"][0], (2, 3))
        self.assertEqual(gfx.BLOCK_ART["halves"][0], (1, 2))


class TestRegistryArt(unittest.TestCase):
    def registry(self, art="sextants", mode="blocks"):
        reg = ImageRegistry()
        reg.mode, reg.art = mode, art
        return reg

    def test_grid_and_drawing_size(self):
        reg = self.registry("halves")
        self.assertEqual(reg.text_grid(13, 5), (13, 10))
        self.assertEqual(reg.text_px(13, 5), (13, 10))
        self.assertEqual(reg.text_px(13, 5, 4), (52, 40))
        self.assertFalse(reg.sextants)
        reg = self.registry()
        self.assertTrue(reg.sextants)
        self.assertEqual(reg.text_grid(13, 5), (26, 15))
        reg.cell_fn = lambda: (10, 20)
        w, h = reg.text_px(13, 5, 4)
        self.assertEqual(w, 104)
        self.assertAlmostEqual((13 * 10 / w) / (5 * 20 / h), 1.0, places=2)       # square pixels
        reg.cell_fn = lambda: (8, 18)
        w, h = reg.text_px(10, 4)
        self.assertAlmostEqual((10 * 8 / w) / (4 * 18 / h), 1.0, delta=0.03)
        reg.cell_fn = lambda: (0, 0)                                             # not known: 10x20
        self.assertEqual(reg.text_px(13, 5, 4), (104, 80))

    def test_only_in_blocks(self):
        for mode in ("ascii", "kitty", "sixel", "iterm"):
            self.assertFalse(self.registry(mode=mode).sextants, mode)
        self.assertEqual(PIXEL_MODES, ("kitty", "sixel", "iterm"))
        self.assertTrue(self.registry(mode="iterm").pixels)

    def test_block_draws_in_its_art(self):
        calls = []

        def build(mode, w, h):
            calls.append((mode, w, h))
            img = Image.new("RGB", (w * 2, h * 3), (11, 22, 92))
            img.paste((255, 200, 0), (w // 2 + 1, h + 1, w + w // 2 + 1, 2 * h + 1))    # not on the cells' edges
            return img

        reg = self.registry()
        sext = reg.block("s", "sun", 8, 3, build)
        self.assertTrue(has_sextants(sext))
        self.assertIs(reg.block("s", "sun", 8, 3, build), sext)           # cached
        reg.art = "halves"
        halves = reg.block("s", "sun", 8, 3, build)
        self.assertFalse(has_sextants(halves))
        self.assertEqual(len(calls), 2)                                    # each art drawn once


# ---------------------------------------------------------------------------- which terminal
# what the terminals answered in the 3.18 checks (XTVERSION, DA2), and what each is
REAL = [
    ("kitty(0.51.1)", "1;4000;51", {}, "kitty", "0.51.1", True, True),
    ("kitty(0.32.2)", "1;4000;32", {}, "kitty", "0.32.2", True, True),
    ("ghostty 1.4.0-arch2", "1;10;0", {}, "ghostty", "1.4.0", True, True),
    ("WezTerm 20260716-195552-76b606ec", "1;277;0", {}, "wezterm", "20260716", True, True),
    ("foot(1.16.2)", "1;011602;0", {}, "foot", "1.16.2", True, True),
    ("VTE(7600)", "61;7600;1", {}, "vte", "0.76", True, True),
    ("VTE(8402)", "61;8402;1", {}, "vte", "0.84.2", True, True),
    ("Konsole 23.08.5", "1;115;0", {}, "konsole", "23.08.5", True, True),
    ("Konsole 22.12.3", "1;115;0", {}, "konsole", "22.12.3", False, False),
    ("", "0;2300;1", {"TERM": "alacritty"}, "alacritty", "0.13.2", True, False),
    ("", "0;2600;1", {"TERM": "xterm-256color"}, "alacritty", "0.17", True, False),
    ("", "0;2000;1", {"TERM": "alacritty"}, "alacritty", "0.13", False, False),
    ("mlterm(3.9.3)", "24;279;0", {}, "mlterm", "3.9.3", False, False),
    ("XTerm(390)", "41;390;0", {}, "xterm", "390", False, False),
    ("XTerm(411)", "41;411;0", {}, "xterm", "411", False, False),
    ("iTerm2 3.5.0", "0;95;0", {}, "iterm2", "3.5.0", False, False),
    ("", "61;7600;1", {}, "vte", "0.76", True, True),
    ("", "0;10;1", {"WT_SESSION": "x"}, "wt", "", False, False),           # not Alacritty
]
# what the environment says, where the terminal said nothing
ENV = [
    ({"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty"}, "kitty", "", True),
    ({"TERM_PROGRAM": "ghostty", "TERM_PROGRAM_VERSION": "1.2.3"}, "ghostty", "1.2.3", True),
    ({"TERM_PROGRAM": "WezTerm", "TERM_PROGRAM_VERSION": "20240203-110809-5046fc22"}, "wezterm",
     "20240203-110809-5046fc22", True),
    ({"KONSOLE_VERSION": "230805"}, "konsole", "23.08.5", True),
    ({"KONSOLE_VERSION": "220401"}, "konsole", "22.04.1", False),
    ({"VTE_VERSION": "7600", "TERM": "xterm-256color"}, "vte", "0.76", True),
    ({"VTE_VERSION": "5802"}, "vte", "0.58.2", False),
    ({"ALACRITTY_WINDOW_ID": "1", "TERM": "xterm-256color"}, "alacritty", "", False),
    ({"TERM": "foot"}, "foot", "", True),
    ({"TERM_PROGRAM": "iTerm.app", "TERM_PROGRAM_VERSION": "3.5.0"}, "iterm2", "3.5.0", False),
    ({"WT_SESSION": "x"}, "wt", "", False),
    ({"TERM_PROGRAM": "Apple_Terminal", "TERM_PROGRAM_VERSION": "455"}, "apple", "455", False),
    ({"TERM_PROGRAM": "vscode"}, "vscode", "", False),
    ({"MLTERM": "3.9.3"}, "mlterm", "3.9.3", False),
    ({"XTERM_VERSION": "XTerm(390)"}, "xterm", "390", False),
]


def profile(xtversion="", da2="", env=None, **caps_fields):
    caps = TM.Caps()
    caps.utf8 = True
    caps.xtversion, caps.da2 = xtversion, da2
    for k, v in caps_fields.items():
        setattr(caps, k, v)
    return TM.apply_profile(caps, env if env is not None else {})


class TestProfiles(unittest.TestCase):
    def test_what_the_terminals_answered(self):
        for xt, da2, env, fam, ver, sextants, eighths in REAL:
            caps = profile(xt, da2, env)
            self.assertEqual((caps.family, caps.version), (fam, ver), (xt, da2))
            self.assertEqual((caps.sextants, caps.eighths), (sextants, eighths), (xt, da2))
            self.assertEqual(caps.art_auto(), "sextants" if sextants else "halves", (xt, da2))

    def test_what_the_environment_says(self):
        for env, fam, ver, sextants in ENV:
            caps = profile(env=env)
            self.assertEqual((caps.family, caps.version, caps.sextants), (fam, ver, sextants), env)

    @unittest.skipIf(os.name == "nt", "the Windows console is the answer there")
    def test_nothing_known(self):
        caps = profile()
        self.assertEqual((caps.family, caps.version, caps.sextants), ("", "", False))
        self.assertTrue(caps.sgr_split)                      # a terminal skydrop doesn't know: short codes
        self.assertEqual(profile(env={"TERM": "linux"}).family, "linux")

    def test_the_answers_come_first(self):
        # over ssh the environment can name another terminal than the one answering
        caps = profile("VTE(7600)", "61;7600;1", {"KITTY_WINDOW_ID": "1", "TERM_PROGRAM": "WezTerm"})
        self.assertEqual(caps.family, "vte")

    def test_label(self):
        caps = profile("VTE(7600)", "61;7600;1")
        self.assertEqual(caps.label(), "VTE 0.76")
        caps.app = "Tilix"
        self.assertEqual(caps.label(), "Tilix (VTE 0.76)")
        self.assertEqual(profile("kitty(0.51.1)").label(), "kitty 0.51.1")
        self.assertEqual(profile(env={"WT_SESSION": "x"}).label(), "Windows Terminal")
        unknown = TM.Caps()
        unknown.name = "xterm-256color"
        self.assertEqual(unknown.label(), "xterm-256color")

    def test_env_caps_names_the_program(self):
        with mock.patch.dict(os.environ, clean_env(VTE_VERSION="7600", TILIX_ID="x", TERM="xterm-256color"),
                             clear=True):
            caps = TM._env_caps(TM.Caps())
        self.assertEqual((caps.family, caps.app, caps.label()), ("vte", "Tilix", "Tilix (VTE 0.76)"))
        self.assertTrue(caps.sextants)
        with mock.patch.dict(os.environ, clean_env(VTE_VERSION="8402", GNOME_TERMINAL_SCREEN="/x"), clear=True):
            self.assertEqual(TM._env_caps(TM.Caps()).label(), "GNOME Terminal (VTE 0.84.2)")

    def test_synchronized_output_only_when_it_says(self):
        for answer, want in ((None, False), (0, False), (1, True), (2, True), (3, False), (4, False)):
            self.assertEqual(profile("kitty(0.51.1)", sync_answer=answer).sync, want, answer)
        self.assertFalse(profile("kitty(0.51.1)", sync_answer=2, tmux=True).sync)

    def test_short_codes_for_mlterm(self):
        self.assertTrue(profile("mlterm(3.9.3)").sgr_split)
        self.assertFalse(profile("kitty(0.51.1)").sgr_split)
        self.assertFalse(profile("XTerm(390)").sgr_split)

    def test_xterm_takes_24_bit_color(self):
        caps = profile("XTerm(390)", truecolor=False, colors=16)
        self.assertTrue(caps.truecolor)
        self.assertEqual(caps.color_auto(), "truecolor")

    def test_iterm2(self):
        caps = profile("iTerm2 3.5.0", sixel=True)
        self.assertTrue(caps.iterm)
        self.assertEqual(caps.graphics_auto(), "iterm")
        self.assertIn("iTerm2 images", caps.describe())

    def test_graphics_and_art(self):
        caps = profile("kitty(0.51.1)", kitty=True, iterm=True)
        self.assertEqual(caps.graphics_auto(), "kitty")
        caps = profile("foot(1.16.2)", sixel=True, sync_answer=2)
        self.assertEqual(caps.graphics_auto(), "sixel")
        self.assertIn("sextants", caps.describe())
        self.assertIn("synchronized output", caps.describe())
        caps = profile("VTE(7600)")
        self.assertEqual((caps.graphics_auto(), caps.art_auto()), ("blocks", "sextants"))
        caps.tmux = True
        self.assertEqual(caps.art_auto(), "halves")            # tmux: as before
        caps = profile("VTE(7600)", utf8=False)
        caps.utf8 = False
        self.assertEqual(caps.art_auto(), "halves")

    def test_meters(self):
        vte, ala, ml = profile("VTE(7600)"), profile("", "0;2300;1", {"TERM": "alacritty"}), profile("mlterm(3.9.3)")
        for style, want in (("led", (True, True, False)), ("dots", (True, True, False)),
                            ("bricks", (True, False, False)), ("raised", (True, False, False))):
            got = tuple(TM.legacy_meters(c, style, None) for c in (vte, ala, ml))
            self.assertEqual(got, want, style)
        self.assertEqual(TM.legacy_meters(vte, "solid", "keep"), "keep")
        self.assertEqual(TM.legacy_meters(TM.Caps(), "led", "keep"), "keep")   # not known: as 3.17 did

    def test_the_window(self):
        caps = window.window_caps((10, 22))
        self.assertEqual((caps.family, caps.sextants, caps.eighths), ("window", True, True))
        self.assertTrue(caps.label().startswith("skydrop window"))


@unittest.skipIf(os.name == "nt", "select() can't wait on pipes on Windows")
class TestProbe(unittest.TestCase):
    def probe(self, reply, **env):
        t = TM.Terminal.__new__(TM.Terminal)
        t.buf = b""
        rin, win = os.pipe()
        rout, wout = os.pipe()
        os.write(win, reply)
        t.fd_in, t.fd_out = rin, wout
        try:
            with mock.patch.dict(os.environ, clean_env(**env), clear=True):
                t.caps = TM._env_caps(TM.Caps())            # what the environment says, as at the start
                caps = t.probe(timeout=0.3)
            asked = os.read(rout, 4096)
        finally:
            for fd in (rin, win, rout, wout):
                os.close(fd)
        return caps, t.buf, asked

    def test_asks_before_da1(self):
        _caps, _rest, asked = self.probe(b"\x1b[?62c")
        self.assertLess(asked.index(b"\x1b[>c"), asked.index(b"\x1b[?2026$p"))
        self.assertLess(asked.index(b"\x1b[?2026$p"), asked.rindex(b"\x1b[c"))

    def test_tilix(self):
        caps, rest, _ = self.probe(b"\x1bP>|VTE(7600)\x1b\\\x1b[6;19;9t\x1b[>61;7600;1c\x1b[?2026;4$y"
                                   b"\x1b[?61;1;21;22c", TILIX_ID="x", VTE_VERSION="7600")
        self.assertEqual((caps.family, caps.version, caps.da2, caps.sync_answer), ("vte", "0.76", "61;7600;1", 4))
        self.assertTrue(caps.sextants)
        self.assertFalse(caps.sync)
        self.assertEqual(caps.label(), "Tilix (VTE 0.76)")
        self.assertEqual(rest, b"")                              # nothing left over as keystrokes

    def test_alacritty(self):
        caps, rest, _ = self.probe(b"\x1b[>0;2300;1c\x1b[?2026;2$y\x1b[?6c", TERM="alacritty")
        self.assertEqual((caps.family, caps.version), ("alacritty", "0.13.2"))
        self.assertTrue(caps.sync and caps.sextants)
        self.assertEqual(rest, b"")

    def test_iterm2_shows_its_own_pictures(self):
        caps, _rest, _ = self.probe(b"\x1b_Gi=31;OK\x1b\\\x1bP>|iTerm2 3.5.0\x1b\\\x1b[?2026;2$y\x1b[?62;4c",
                                    TERM_PROGRAM="iTerm.app")
        self.assertFalse(caps.kitty)
        self.assertTrue(caps.iterm)
        self.assertEqual(caps.graphics_auto(), "iterm")

    def test_tmux_asks_only_da1(self):
        caps, _rest, asked = self.probe(b"\x1b[?62c", TMUX="/tmp/x", VTE_VERSION="7600")
        self.assertEqual(asked, b"\x1b[c")
        self.assertEqual(caps.family, "vte")                     # from the environment
        self.assertFalse(caps.sync)
        self.assertEqual(caps.art_auto(), "halves")


# ---------------------------------------------------------------------------- the renderer
class TestRendererOutput(unittest.TestCase):
    def canvas(self, text="hello"):
        cv = Canvas(30, 4, "text")
        cv.put(2, 1, [(text, "value")])
        return cv

    def test_synchronized_frames(self):
        out = Out()
        r = Renderer(out, Theme("weatherstar"), "truecolor", "blocks")
        r.sync = True
        r.present(self.canvas(), ImageRegistry())
        self.assertTrue(out.text().startswith("\x1b[?2026h"))
        self.assertTrue(out.text().endswith("\x1b[?2026l"))
        out.writes.clear()
        r.present(self.canvas(), ImageRegistry())                  # nothing changed: nothing sent
        self.assertEqual(out.text(), "")
        r.present(self.canvas("world"), ImageRegistry())
        self.assertEqual(out.text().count("\x1b[?2026h"), 1)
        out2 = Out()
        Renderer(out2, Theme("weatherstar"), "truecolor", "blocks").present(self.canvas(), ImageRegistry())
        self.assertNotIn("2026", out2.text())

    def test_short_codes_mean_the_same(self):
        for mode in ("truecolor", "256", "16"):
            for theme in ("weatherstar", "magnetic"):
                whole = Renderer(Out(), Theme(theme), mode, "blocks")
                split = Renderer(Out(), Theme(theme), mode, "blocks")
                split.sgr_split = True
                for style in ("value", "status", "title", ("rgb", (1, 2, 3), (250, 240, 230), "b")):
                    s = split.sgr(style)
                    for code in re.findall(r"\x1b\[([0-9;]*)m", s):
                        self.assertLessEqual(len(code.split(";")), 10, (mode, style, s))
                    cells = []
                    for seq in (whole.sgr(style), s):
                        screen = pyte.Screen(4, 1)
                        pyte.Stream(screen).feed(seq + "X")
                        c = screen.buffer[0][0]
                        cells.append((c.fg, c.bg, c.bold, c.reverse))
                    self.assertEqual(cells[0], cells[1], (mode, theme, style))

    def test_iterm_pictures(self):
        out = Out()
        reg = ImageRegistry()
        reg.mode = "iterm"
        r = Renderer(out, Theme("weatherstar"), "truecolor", "iterm")
        cv = Canvas(30, 8, "text")
        lines = reg.block("pic", "red", 6, 3, lambda mode, w, h: Image.new("RGB", (w, h), (200, 0, 0)))
        for k, line in enumerate(lines):
            cv.put(1 + k, 2, line)
        r.present(cv, reg, cell=(10, 20))
        m = re.search(r"\x1b\]1337;File=inline=1;size=(\d+);width=6;height=3;preserveAspectRatio=0;"
                      r"doNotMoveCursor=1:([A-Za-z0-9+/=]+)\x07", out.text())
        self.assertIsNotNone(m)
        png = base64.b64decode(m.group(2))
        self.assertEqual(int(m.group(1)), len(png))
        with Image.open(io.BytesIO(png)) as img:
            self.assertEqual(img.size, (60, 60))
            self.assertEqual(img.convert("RGB").getpixel((30, 30)), (200, 0, 0))
        out.writes.clear()
        r.present(cv, reg, cell=(10, 20))                          # still there: not sent again
        self.assertNotIn("1337", out.text())

    def test_iterm_image(self):
        data = gfx.iterm_image(Image.new("P", (16, 8)), 4, 2)
        self.assertTrue(data.startswith("\x1b]1337;File=inline=1;"))
        self.assertTrue(data.endswith("\x07"))
        self.assertIn("width=4;height=2;", data)


# ---------------------------------------------------------------------------- the app
class TestAppChoosesArt(unittest.TestCase):
    def fake(self, art="auto", gmode="blocks", crt=False, caps_art="sextants"):
        caps = types.SimpleNamespace(art_auto=lambda: caps_art)
        reg = ImageRegistry()
        reg.mode = gmode
        renderer = types.SimpleNamespace(crt=types.SimpleNamespace(on=crt), invalidated=0)

        def invalidate():
            renderer.invalidated += 1
        renderer.invalidate = invalidate
        return types.SimpleNamespace(cfg={"block_art": art}, term=types.SimpleNamespace(caps=caps), gmode=gmode,
                                     renderer=renderer, images=reg)

    def test_block_art(self):
        for kw, want in ((dict(), "sextants"), (dict(caps_art="halves"), "halves"), (dict(art="halves"), "halves"),
                         (dict(art="sextants", caps_art="halves"), "sextants"), (dict(crt=True), "halves"),
                         (dict(art="sextants", crt=True), "halves"), (dict(gmode="kitty"), "halves"),
                         (dict(gmode="ascii", art="sextants"), "halves"), (dict(art="bogus"), "sextants")):
            app = self.fake(**kw)
            App.block_art(app)
            self.assertEqual(app.images.art, want, kw)
            self.assertEqual(app.renderer.invalidated, 1 if want == "sextants" else 0, kw)

    def tearDown(self):
        C.METER.update(blocks=True, ascii=False, style="led")

    def test_meter_glyphs(self):
        ala = profile("", "0;2300;1", {"TERM": "alacritty"})
        for style, meter_blocks, before, want in (("led", "auto", False, True), ("bricks", "auto", True, False),
                                                  ("led", "plain", False, False), ("led", "legacy", True, True)):
            C.METER.update(style=style, blocks=before)
            App.meter_glyphs(types.SimpleNamespace(cfg={"meter_blocks": meter_blocks},
                                                   term=types.SimpleNamespace(caps=ala)))
            self.assertEqual(C.METER["blocks"], want, (style, meter_blocks))


def run_in_window(cfg, start, keys=(), settle=1.0, size=(110, 40)):
    """The real app in skydrop's own window terminal (which draws sextants), offline: the
    screen's text once it has drawn (and the keys given have been pressed)."""
    term_ = window.WindowTerminal(*size)
    from skydrop.store import DataStore
    store = DataStore(cfg, persist=False)
    result = {}

    def app():
        result["rc"] = window.run_app(term_, cfg, store, start)

    th = threading.Thread(target=app, daemon=True)
    with mock.patch("urllib.request.urlopen", side_effect=OSError("offline in tests")):
        th.start()
        t0 = time.time()
        while term_.frames == 0 and time.time() - t0 < 30:
            time.sleep(0.05)
        time.sleep(settle)
        for key in keys:
            term_.give(key.encode())
            time.sleep(settle)
        text = term_.screen.text()
        term_.close()
        th.join(15)
    return text, result


SKY = [s[0] for s in SCREENS].index("sky")          # Sky & Almanac (the Maps tab moved it along in 4.1.0)


class TestAppInTheWindow(unittest.TestCase):
    def tearDown(self):
        C.METER.update(blocks=True, ascii=False, style="led")

    def test_moon_in_sextants_then_halves(self):
        text, result = run_in_window(offline_cfg(graphics="blocks"), SKY)
        self.assertEqual(result.get("rc"), 0)
        self.assertTrue(any(ord(ch) in SEXTANT_RANGE for ch in text))
        self.assertIn("Tonight's moon", text)
        text, _ = run_in_window(offline_cfg(graphics="blocks", block_art="halves"), SKY)
        self.assertIn("Tonight's moon", text)
        self.assertTrue("▀" in text or "▄" in text)
        moon_rows = text.splitlines()[2:14]
        self.assertFalse(any(ord(ch) in SEXTANT_RANGE and ch != "\U0001FB13" for row in moon_rows for ch in row))

    def test_help_says_how_it_draws(self):
        text, _ = run_in_window(offline_cfg(graphics="blocks"), 0, keys=["?"], size=(120, 50))
        flat = " ".join(text.split())
        self.assertIn("Drawing: blocks graphics, pictures in sextants", flat)
        self.assertIn("in skydrop window", flat)

    def test_crt_keeps_halves(self):
        text, _ = run_in_window(offline_cfg(graphics="blocks", crt=True, crt_levels={"blacks": 0, "power": 0,
                                                                                    "post": 0}), SKY)
        self.assertIn("moon", text)
        self.assertFalse(any(0x1FB00 <= ord(ch) <= 0x1FB3B and ch not in ("\U0001FB13", "\U0001FB03")
                             for ch in text))


class TestPictures(unittest.TestCase):
    def view(self, art="sextants", theme="weatherstar"):
        reg = ImageRegistry()
        reg.mode, reg.art = "blocks", art
        reg.cell_fn = lambda: (10, 20)
        return types.SimpleNamespace(theme=Theme(theme), images=reg, ascii=False)

    def test_icons(self):
        for theme in THEMES:
            lines = ui.icon_block(self.view(theme=theme), "partly", True)
            self.assertEqual(len(lines), 5)
            self.assertTrue(has_sextants(lines), theme)
        art = ui.icon_block(self.view("halves"), "partly", True)       # line art, as before
        self.assertFalse(has_sextants(art))
        self.assertFalse(any("▀" in t or "▄" in t for ln in art for t, _s in ln))

    def test_big_numbers(self):
        got = ui.big_temp_block(self.view(), "66°", "t_mild")
        self.assertIsNotNone(got)
        lines, cols = got
        self.assertEqual(cols, icons.number_cols("66°", 5) + 1)
        self.assertTrue(has_sextants(lines))
        self.assertIsNone(ui.big_temp_block(self.view("halves"), "66°", "t_mild"))   # block digits there
        v = self.view()
        v.ascii = True
        self.assertIsNone(ui.big_temp_block(v, "66°", "t_mild"))

    def test_numbers_without_smudges(self):
        bg = (11, 22, 92)
        soft = icons.number_image("42", (0, 228, 0), 96, 60, bg)
        crisp = icons.number_image("42", (0, 228, 0), 96, 60, bg, soft=False)
        changed = []
        for img in (soft, crisp):
            data = img.tobytes()
            changed.append(sum(1 for k in range(0, len(data), 3) if tuple(data[k:k + 3]) != bg))
        self.assertLess(changed[1], changed[0])

    def test_moon(self):
        lines = ui.moon_block(self.view(), 0.4, 14, 6)
        self.assertEqual(len(lines), 6)
        self.assertTrue(has_sextants(lines))
        self.assertFalse(has_sextants(ui.moon_block(self.view("halves"), 0.4, 14, 6)))


class TestRadar(unittest.TestCase):
    def tearDown(self):
        C.METER.update(blocks=True, ascii=False, style="led")

    def print_view(self, **cfg_extra):
        cfg = offline_cfg(**cfg_extra)
        utf8 = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.dict(os.environ, clean_env(VTE_VERSION="7600", TERM="xterm-256color"), clear=True), \
                mock.patch.object(sys, "stdout", utf8):
            return cli.PrintView(cfg, None, Fmt("imperial", None), "blocks")

    def test_view_in_sextants(self):
        v = self.print_view()
        self.assertEqual(v.images.art, "sextants")
        view = ui.radar_view(v, {"loc": {"lat": 32.78, "lon": -96.80}}, 40, 12)
        self.assertEqual((view.mode, view.w, view.h), ("sextants", 80, 36))
        self.assertAlmostEqual(view.yscale, (20 / 3) / (10 / 2))
        self.assertEqual(RadarManager._metrics(None, view), (2.0, 3.0))
        v = self.print_view(block_art="halves")
        view = ui.radar_view(v, {"loc": {"lat": 32.78, "lon": -96.80}}, 40, 12)
        self.assertEqual((view.mode, view.w, view.h), ("blocks", 40, 24))

    def test_text_in_sextants(self):
        v = self.print_view()
        view = ui.radar_view(v, {"loc": {"lat": 32.78, "lon": -96.80}}, 20, 6)
        frame = Image.new("RGB", (view.w, view.h), (20, 30, 60))
        frame.paste((0, 200, 0), (10, 6, 25, 14))
        res = types.SimpleNamespace(view=view, labels=[("Dallas", 20.0, 9.0, "l")], temps=[], marks=[],
                                    marker=(4.0, 3.0))
        lines = ui.radar_text(res, frame, 20, 6, "blocks")
        self.assertEqual(len(lines), 6)
        self.assertTrue(has_sextants(lines))
        text = ["".join(t for t, _s in ln) for ln in lines]
        self.assertIn("Dallas", text[3])                       # row = y / 3
        self.assertEqual(text[1][2], "◆")

    def test_print_view_follows_the_terminal(self):
        def art(cfg, mode="blocks", **env):
            utf8 = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")       # a UTF-8 terminal on every system
            with mock.patch.dict(os.environ, clean_env(**env), clear=True), mock.patch.object(sys, "stdout", utf8):
                return cli.PrintView(cfg, None, Fmt("imperial", None), mode).images.art

        self.assertEqual(art(offline_cfg(), VTE_VERSION="7600"), "sextants")
        self.assertEqual(art(offline_cfg(), TMUX="/tmp/x", VTE_VERSION="7600"), "halves")
        self.assertEqual(art(offline_cfg(), TERM="xterm-256color"), "halves")
        self.assertEqual(art(offline_cfg(block_art="sextants"), TERM="xterm-256color"), "sextants")
        self.assertEqual(art(offline_cfg(block_art="halves"), VTE_VERSION="7600"), "halves")
        self.assertEqual(art(offline_cfg(block_art="sextants"), "ascii"), "halves")


# ---------------------------------------------------------------------------- settings and flags
class TestSettingsAndFlags(unittest.TestCase):
    def test_block_art_row(self):
        item = FIELD_BY_KEY["block_art"]
        self.assertEqual(item[3], "choice:auto,sextants,halves")
        self.assertEqual(parse_field(item, "sextants"), ("sextants", None))
        self.assertEqual(DEFAULTS["block_art"], "auto")
        self.assertIn("block_art", DISPLAY_KEYS)
        self.assertIn("iterm", FIELD_BY_KEY["graphics"][3].split(":", 1)[1].split(","))
        self.assertEqual(parse_field(FIELD_BY_KEY["graphics"], "iterm"), ("iterm", None))

    def test_flags_for_this_run_only(self):
        class Stop(Exception):
            pass

        seen = {}

        def store(cfg, *a, **k):
            seen.update(cfg)
            raise Stop()

        with mock.patch.object(cli, "DataStore", side_effect=store), mock.patch.object(cli, "load_config",
                                                                                       return_value=dict(DEFAULTS)):
            with self.assertRaises(Stop):
                cli.main(["--graphics", "iterm", "--block-art", "halves"])
        self.assertEqual((seen["graphics"], seen["block_art"]), ("iterm", "halves"))
        self.assertEqual(set(seen["_runonly"]), {"graphics", "block_art"})
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["--block-art", "octants"])


if __name__ == "__main__":
    unittest.main()
