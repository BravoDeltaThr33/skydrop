"""4.5.0: the credits. Everyone whose data, maps, fonts, code, voices and programs skydrop uses,
with the credit each asks for and its terms: on a card (c on the help card, Settings > About >
Credits), from skydrop --credits, and in CREDITS.md, made from skydrop/credits.py.

Here: that every data source, voice, font and library in skydrop has its credit, with the
exact words its terms ask for; that CREDITS.md is the module's; the card, the help's c, the
About section and the flag; the map credits OpenStreetMap and RainViewer require, which stay
on with Map credit off, on the small maps and in text; the status line's Open-Meteo.com; the
.deb's copyright file and the DejaVu license's Arev part; the release's texts; and that the
README's install instructions name every program skydrop uses (skydrop/programs.py), with its
package on each system, and that every program the code runs is in that list."""

import contextlib
import io
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli, credits, gfx, programs  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import canvas as CV  # noqa: E402
from skydrop import radar as R  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import sources as S  # noqa: E402
from skydrop import speech  # noqa: E402
from skydrop import ui  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.term import KEY_ESC  # noqa: E402
from skydrop.theme import Theme  # noqa: E402

HAVE_PIL = gfx.HAVE_PIL


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def text(line):
    return "".join(t for t, _s in line)


def all_text():
    return flat(" ".join(w + " " + t for _h, rows in credits.sections() for w, t in rows))


# each data source, and words the credits say it with
SOURCE_WORDS = {
    "nws": "National Weather Service", "ndfd": "National Digital Forecast Database", "hrrr": "HRRR model",
    "owm": "Weather data provided by OpenWeather", "openmeteo": "Weather data by Open-Meteo.com",
    "openmeteo_aq": "Copernicus Atmosphere Monitoring Service", "nexrad_aws": "NEXRAD Level 2 and Level 3",
    "nexrad_l2": "NEXRAD Level 2", "nexrad_l2_live": "NEXRAD Level 2", "tdwr": "radar and county lists",
    "tgftp": "tgftp.nws.noaa.gov", "noaa_radar": "MRMS radar mosaic",
    "iem": "Iowa Environmental Mesonet of Iowa State University",
    "acis": "Applied Climate Information System", "tigerweb": "TIGERweb", "zippopotam": "Zippopotam.us",
    "rainviewer": "Weather data by RainViewer", "gibs": "NASA's Global Imagery Browse Services (GIBS)",
    "usgs_basemap": "U.S. Geological Survey, National Geospatial Program",
    "osm_tiles": "© OpenStreetMap contributors", "piper_voices": "huggingface.co/rhasspy/piper-voices",
}


# ---------------------------------------------------------------------------- the release
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 5, 0))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))

    def test_changelog_and_readme(self):
        self.assertIn("## 4.5.0", read("CHANGELOG.md"))
        readme = flat(read("README.md"))
        for words in ("[CREDITS.md](CREDITS.md)", "skydrop --credits", "Data sources, About)",
                      "`c` there opens the credits", "Weather data by Open-Meteo.com", "this README, the credits",
                      "© OpenStreetMap contributors, ODbL; the credit stays on the map"):
            self.assertIn(words, readme)
        self.assertIn("4.5.0, the credits", read("release", "release-notes.md"))

    def test_the_installers_copy_the_credits(self):
        self.assertIn("for f in README.md LICENSE CREDITS.md uninstall.sh; do", read("install.sh"))
        with open(os.path.join(ROOT, "install.ps1"), "rb") as fh:
            ps1 = fh.read()
        self.assertIn(b'@("README.md", "LICENSE", "CREDITS.md", "uninstall.ps1", "uninstall.cmd")', ps1)
        ps1.decode("ascii")                                        # PowerShell 5.1 reads ANSI
        self.assertNotIn(b"\n", ps1.replace(b"\r\n", b""))         # and its lines end in CRLF

    def test_the_windows_app_check_reads_them(self):
        check = read("tools", "check_exe.py")
        self.assertIn('["--credits", "--width", "100"]', check)
        self.assertIn('"Tavmjong Bah"', check)

    def test_the_windows_app_check_passes_the_real_credits(self):
        # CI's first 4.5.0 run: "The FreeType Project" ran over a line's end at --width 100
        import check_exe
        for width in (60, 80, 100, 140):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.print_credits(width)
            self.assertEqual(check_exe.missing_credits(out.getvalue()), [], width)
        self.assertEqual(check_exe.missing_credits("Weather data by\nOpen-Meteo.com"), list(check_exe.CREDITS_WANT[1:]))


# ---------------------------------------------------------------------------- what's credited
class TestTheCredits(unittest.TestCase):
    def test_credits_md_is_the_modules(self):
        self.assertEqual(read("CREDITS.md"), credits.markdown(),
                         "CREDITS.md is out of date: python3 -m skydrop.credits > CREDITS.md")

    def test_credits_md_lines_fit_a_terminal(self):
        for line in read("CREDITS.md").splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_every_data_source_is_credited(self):
        self.assertEqual(set(SOURCE_WORDS), {s.id for s in S.SOURCES}, "a new data source needs its credit")
        words = all_text()
        for sid, said in SOURCE_WORDS.items():
            self.assertIn(said, words, sid)

    def test_the_words_each_asks_for(self):
        words = all_text()
        for said in ("Weather data by Open-Meteo.com (https://open-meteo.com)",
                     "Creative Commons Attribution 4.0 (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/)",
                     "skydrop changes them",                      # CC BY: say what changed
                     "Its free API is for non-commercial use",
                     "contains modified Copernicus Atmosphere Monitoring Service information",
                     "Neither the European Commission nor ECMWF is responsible for any use that may be made of "
                     "the Copernicus information or data it contains",
                     "Weather data provided by OpenWeather (https://openweathermap.org)",
                     "Weather data by RainViewer (https://www.rainviewer.com)",
                     "map data © OpenStreetMap contributors, under the Open Database License "
                     "(https://www.openstreetmap.org/copyright)",
                     "we acknowledge the use of imagery provided by services from NASA's Global Imagery Browse "
                     "Services (GIBS), part of NASA's Earth Science Data and Information System (ESDIS)",
                     "map services and data available from U.S. Geological Survey, National Geospatial Program",
                     "GeoNames (https://www.geonames.org), under CC BY 4.0",
                     "NOAA doesn't endorse skydrop",
                     "Portions of this software are copyright © 2026 The FreeType Project (https://freetype.org). "
                     "All rights reserved.",
                     "This software is based in part on the work of the Independent JPEG Group.",
                     "are trademarks of their owners"):
            self.assertIn(said, words)

    def test_every_voice(self):
        voices = flat(" ".join(w + " " + t for h, rows in credits.SECTIONS if h == "Read-aloud voices"
                               for w, t in rows))
        for name in speech.VOICE_CHOICES:
            speaker = name.split("-")[1]
            self.assertIn(speaker, voices, name)
        for lic in ("RyanSpeech, CC BY-NC-SA 4.0", "Hi-Fi-CAPTAIN corpus (NICT), CC BY-NC-SA 4.0", "CC0",
                    "LibriVox recordings, public domain", "Mycroft AI, all rights reserved",
                    "piper-tts: GPL 3.0 from version 1.3"):
            self.assertIn(lic, voices)

    def test_every_font_and_bit_of_code(self):
        words = all_text()
        names = {"DejaVu": "DejaVu Sans, Sans Condensed and Sans Mono 2.37", "JetBrainsMono": "JetBrains Mono",
                 "emoji-": "Noto Color Emoji 2.047", "Ghostty": "Ghostty's font code"}
        for f in os.listdir(os.path.join(ROOT, "skydrop", "fonts")):
            key = next((k for k in names if k in f or (k == "emoji-" and "NotoColorEmoji" in f)), None)
            self.assertIsNotNone(key, f"skydrop/fonts/{f} needs its credit")
            self.assertIn(names[key], words, f)
            if f.endswith(".txt"):
                self.assertIn(f"skydrop/fonts/{f}", words)         # the license each points to

    def test_everything_inside_the_exe(self):
        words = all_text()
        pins = read("tools", "exe-requirements.txt")
        for pkg, said in (("pillow", "Pillow"), ("numpy", "NumPy"), ("tzdata", "tzdata"),
                          ("pyinstaller", "PyInstaller")):
            self.assertIn(f"\n{pkg}==", pins)
            self.assertIn(said, words)
        for lib in ("FreeType", "HarfBuzz", "libjpeg-turbo", "libpng", "LibTIFF", "libwebp", "libavif",
                    "OpenJPEG", "Little CMS", "Brotli", "XZ", "zlib-ng", "OpenBLAS", "GCC Runtime Library Exception",
                    "Tcl/Tk", "OpenSSL", "Microsoft Visual C++ runtime", "IANA time zone database"):
            self.assertIn(lib, words)

    def test_the_names_and_not_affiliated(self):
        words = all_text()
        for said in ("GRLevelX", "Gibson Ridge Software", "Ryan Hall, Y'all", "WeatherSTAR 4000",
                     "Local on the 8s", "isn't affiliated with or endorsed by The Weather Channel, NOAA"):
            self.assertIn(said, words)

    def test_nothing_private(self):
        words = all_text().lower() + read("CREDITS.md").lower()
        for banned in ("clau" + "de", "anthro" + "pic", "sport" + "st", "722" + "11", "little " + "rock",
                       "arkan" + "sas", "super" + "cell"):
            self.assertNotIn(banned, words)

    def test_ascii(self):
        for heading, rows in credits.sections(ascii_only=True):
            heading.encode("ascii")
            for who, what in rows:
                who.encode("ascii")
                what.encode("ascii")
        self.assertIn("(c) OpenStreetMap contributors", flat(credits.text(ascii_only=True)))

    def test_the_card_fits_and_keeps_names_whole(self):
        for width in (72, 102, 108):
            lines = credits.card_lines(width)
            for ln in lines:
                self.assertLessEqual(len(text(ln)), width, text(ln))
            joined = " ".join(text(ln) for ln in lines)
            self.assertIn("skydrop/fonts/LICENSE-DejaVu.txt", joined)    # never broken at its hyphen
            self.assertEqual(text(lines[0]), "ABOUT SKYDROP")

    def test_plain_text(self):
        out = credits.text(78)
        self.assertTrue(out.startswith("SKYDROP CREDITS\n\nABOUT SKYDROP\n"))
        self.assertTrue(all(len(line) <= 78 for line in out.splitlines()))
        self.assertIn("WEATHER DATA", out)


# ---------------------------------------------------------------------------- the card
def bare_app(screen="now", ascii_=False):
    a = AP.App.__new__(AP.App)
    a.idx = AP.SCREEN_IDX[screen]
    a.local8s, a.prompt, a.card, a.guide, a.help, a.alarm = None, None, None, None, False, None
    a.guide_kind = "radar"
    a.help_top, a.help_page = 0, 0
    a.settings = types.SimpleNamespace(capturing=False, card=None, crt_key=lambda k: False, nav_key=lambda k: False)
    a.renderer = types.SimpleNamespace(crt=types.SimpleNamespace(on=False))
    a.speech = types.SimpleNamespace(active=False, stop=lambda: None)
    a.cfg = dict(DEFAULTS)
    a.flashes = []
    a.flash = lambda msg, secs=3.5: a.flashes.append(msg)
    a.term = types.SimpleNamespace(size=lambda: (110, 40, 0, 0), cell_px=lambda: (9, 18), wake=lambda: None,
                                   caps=types.SimpleNamespace(family="", name="test", label=lambda: "test"),
                                   is_window=False)
    a.images = CV.ImageRegistry()
    a.images.mode = "ascii" if ascii_ else "kitty"
    a.gmode = "ascii" if ascii_ else "kitty"               # a.ascii follows it
    a.color_mode = "truecolor"
    a.theme = Theme("weatherstar", None)
    a.fmt = Fmt("imperial", None)
    a.layout = {}
    a.radar_state, a.maps_state, a.scen_state = {}, {}, {}
    a.radar_keymap = lambda: {}
    a.radar_key = a.maps_key = a.scen_key = lambda k: False
    a.live = None
    a.sb_drag = None
    a.ring_off = (0, 0)
    return a


class TestTheCard(unittest.TestCase):
    def test_c_on_the_help_opens_it_and_c_closes_it(self):
        for screen in ("now", "radar", "maps", "scenarios", "settings"):
            a = bare_app(screen)
            self.assertTrue(a._on_event("?"))
            self.assertTrue(a.help)
            self.assertTrue(a._on_event("c"))
            self.assertFalse(a.help, screen)
            self.assertEqual((a.guide, a.guide_kind), (0, "credits"), screen)
            a._on_event("j")
            self.assertEqual(a.guide, 1)                 # it scrolls
            a._on_event("c")
            self.assertIsNone(a.guide, screen)

    def test_other_keys_still_close_the_help(self):
        a = bare_app()
        a._on_event("?")
        a._on_event("x")
        self.assertFalse(a.help)
        self.assertIsNone(a.guide)

    def test_esc_closes_it_and_c_doesnt_close_other_cards(self):
        a = bare_app()
        a.open_credits()
        a._on_event(KEY_ESC)
        self.assertIsNone(a.guide)
        a.open_info("radar")
        a._on_event("c")
        self.assertEqual(a.guide, 0)                     # c is only the credits card's

    def draw(self, ascii_=False, W=110, H=40):
        a = bare_app(ascii_=ascii_)
        a.open_credits()
        canvas = CV.Canvas(W, H)
        a.draw_guide(canvas, H, W)
        return a, canvas_lines(canvas, H)

    def test_drawn(self):
        a, rows = self.draw()
        joined = "\n".join(rows)
        self.assertIn("SKYDROP CREDITS", joined)
        self.assertIn("ABOUT SKYDROP", joined)
        self.assertIn("c or Esc closes", joined)
        a, rows = self.draw(ascii_=True)
        self.assertIn("c or Esc closes", "\n".join(rows))

    def test_the_help_says_so(self):
        a = bare_app()
        a.help = True
        canvas = CV.Canvas(110, 40)
        a.shadow = lambda *args: None
        a.draw_help(canvas, 40, 110)
        self.assertIn("c credits", "\n".join(canvas_lines(canvas, 40)))
        canvas = CV.Canvas(80, 24)                       # short: it scrolls, and still says so
        a.draw_help(canvas, 24, 80)
        self.assertTrue(a.help_page)
        self.assertIn("c credits", "\n".join(canvas_lines(canvas, 24)))


def canvas_lines(canvas, H):
    return ["".join(canvas.chars[y]) for y in range(H)]


# ---------------------------------------------------------------------------- Settings > About
class TestSettings(unittest.TestCase):
    def test_the_section(self):
        self.assertIn(("sec", "About"), ST.FIELDS)
        btn = next(f for f in ST.FIELDS if f[0] == "btn" and f[1] == "credits")
        self.assertEqual(ST.SECTION_OF[btn], "About")
        self.assertIn(("credits",), ST.BUTTON_ROWS)
        self.assertIn("About", ST.SECTION_HELP)
        self.assertIn("c on the help card", btn[4])
        self.assertIn("skydrop --credits", btn[4])
        # About comes last, before the buttons at the foot
        secs = [f[1] for f in ST.FIELDS if f[0] == "sec"]
        self.assertEqual(secs[-2:], ["Data sources", "About"])

    def test_the_voices_terms(self):
        help_ = ST.FIELD_BY_KEY["voice"][4]
        for words in ("ryan (the default) and the hfc voices are non-commercial", "lessac is for research",
                      "alan not for commercial use", "About > Credits"):
            self.assertIn(words, help_)

    def test_the_map_credit_says_what_stays(self):
        self.assertIn("OpenStreetMap's and RainViewer's", ST.FIELD_BY_KEY["radar_attribution"][4])

    def test_the_sources_terms(self):
        by = S.SOURCE_BY_ID
        self.assertIn("Weather data by Open-Meteo.com", by["openmeteo"].license)
        self.assertIn("non-commercial", by["openmeteo"].license)
        self.assertIn("Copernicus", by["openmeteo_aq"].license)
        self.assertIn("Weather data provided by OpenWeather", by["owm"].license)
        self.assertIn("Weather data by RainViewer", by["rainviewer"].license)
        self.assertIn("non-commercial", by["piper_voices"].license)
        self.assertNotIn("MIT code", by["piper_voices"].license)
        for s in S.SOURCES:
            self.assertFalse(s.license.endswith("."), s.id)       # Settings puts the full stop after it

    def test_the_button_opens_the_card(self):
        a = bare_app("settings")
        s = ST.Settings.__new__(ST.Settings)
        s.app = a
        s.items = [f for f in ST.FIELDS if f[0] == "btn" and f[1] == "credits"]
        s.focus = 0
        s.activate()
        self.assertEqual((a.guide, a.guide_kind), (0, "credits"))

    def test_the_title_row_shows_the_version(self):
        s = ST.Settings.__new__(ST.Settings)
        s.app = types.SimpleNamespace(ascii=False)
        s.open, s.items, s.focus, s.draft = set(), [("sec", "Location"), ("sec", "About")], 0, {}
        row = text(s.title_row(("sec", "About"), 100, set()))
        self.assertIn(f"skydrop {VERSION} · MIT License · credits", row)
        self.assertNotIn("0 settings", row)


# ---------------------------------------------------------------------------- the command line
class TestCommandLine(unittest.TestCase):
    def test_the_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--credits", "--width", "90"]), 0)
        printed = out.getvalue()
        self.assertTrue(printed.startswith("SKYDROP CREDITS"))
        self.assertIn("Weather data by Open-Meteo.com", flat(printed))
        self.assertTrue(all(len(line) <= 90 for line in printed.splitlines()))

    def test_a_console_without_the_copyright_sign(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="ascii")
        with mock.patch.object(sys, "stdout", out):
            self.assertEqual(cli.print_credits(80), 0)
            out.flush()
        self.assertIn(b"(c) OpenStreetMap contributors", raw.getvalue())

    def test_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"COLUMNS": "100"}), \
                self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("--credits", out.getvalue())


# ---------------------------------------------------------------------------- the map's credits
class TestMapCredits(unittest.TestCase):
    def test_which_must_stay(self):
        osm = "© OpenStreetMap contributors, U.S. Census TIGERweb"
        self.assertEqual(R.required_credits([osm, "NOAA MRMS base reflectivity"]), ["© OpenStreetMap contributors"])
        self.assertEqual(R.required_credits(["USGS imagery, U.S. Census TIGERweb", "RainViewer"]), ["RainViewer"])
        self.assertEqual(R.required_credits(["U.S. Census TIGERweb", "IEM NEXRAD composite", None]), [])
        self.assertEqual(R.credit_text(["© OpenStreetMap contributors", "RainViewer"], short=True),
                         "© OpenStreetMap · RainViewer")
        self.assertEqual(R.credit_text(["© OpenStreetMap contributors"], ascii_only=True),
                         "(c) OpenStreetMap contributors")

    def view(self, mini=False, attrib=True, w=600, h=400):
        return R.View(35.0, -97.0, 200, w, h, mini=mini, style=None if mini else {"attrib": attrib})

    def res(self, base, radar="NOAA MRMS base reflectivity"):
        return types.SimpleNamespace(base_src=base, radar_src=radar, attrib_box=None)

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_drawn_with_map_credit_off_and_on_small_maps(self):
        for view, base, drawn in (
                (self.view(attrib=True), "U.S. Census TIGERweb", True),          # as before
                (self.view(attrib=False), "U.S. Census TIGERweb", False),        # off: nothing that may go
                (self.view(attrib=False), "© OpenStreetMap contributors, U.S. Census TIGERweb", True),
                (self.view(mini=True, w=240, h=160), "U.S. Census TIGERweb", False),
                (self.view(mini=True, w=240, h=160), "© OpenStreetMap contributors", True)):
            img = gfx.Image.new("RGBA", (view.w, view.h), (0, 0, 0, 255))
            res = self.res(base)
            R.RadarManager._attribution(None, img, view, res)
            self.assertEqual(res.attrib_box is not None, drawn, (view.mini, view.opt("attrib"), base))
            if drawn:
                x0 = res.attrib_box[0]
                self.assertGreaterEqual(x0, 0)          # the short form where the long one won't fit

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_in_text(self):
        for mode, cols, want in (("ascii", 60, "(c) OpenStreetMap contributors"),
                                 ("blocks", 60, "© OpenStreetMap contributors"),
                                 ("blocks", 20, "© OpenStreetMap"),
                                 ("ascii", 20, "(c) OpenStreetMap")):
            view = R.View(35.0, -97.0, 200, 200, 100, mode="pixels", mapcolors=[(10, 20, 60)] * 8)
            res = types.SimpleNamespace(view=view, labels=[], temps=[], marks=[], marker=(-50, -50), base=None,
                                        base_src="© OpenStreetMap contributors", radar_src="NOAA MRMS")
            lines = ui.radar_text(res, gfx.Image.new("RGB", (200, 100)), cols, 12, mode, show_labels=False)
            self.assertTrue(text(lines[-1]).rstrip().endswith(want), (mode, cols, text(lines[-1])))
            res.base_src = "U.S. Census TIGERweb"
            lines = ui.radar_text(res, gfx.Image.new("RGB", (200, 100)), cols, 12, mode, show_labels=False)
            self.assertNotIn("OpenStreetMap", text(lines[-1]))


# ---------------------------------------------------------------------------- the status line
class TestStatusLine(unittest.TestCase):
    def store(self, fresh_onecall=False):
        return types.SimpleNamespace(is_off=lambda k: False, err=lambda k: None,
                                     get=lambda k: {} if k in ("om_forecast", "owm_current") else None,
                                     fresh=lambda k, age=0: fresh_onecall and k == "owm_onecall")

    def test_open_meteo_by_its_credit(self):
        a = bare_app()
        a.store = self.store()
        labels = [label for label, _s in a.badges()]
        self.assertIn("Open-Meteo.com", labels)
        self.assertNotIn("OpenWeather free", labels)              # no key, no badge
        a.cfg["owm_api_key"] = "x" * 32
        self.assertIn("OpenWeather free", [label for label, _s in a.badges()])
        a.store = self.store(fresh_onecall=True)
        self.assertIn("OpenWeather", [label for label, _s in a.badges()])


# ---------------------------------------------------------------------------- the license files
class TestLicenseFiles(unittest.TestCase):
    def test_dejavu_has_its_arev_part(self):
        lic = read("skydrop", "fonts", "LICENSE-DejaVu.txt")
        for words in ("Glyphs imported from Arev fonts are (c) Tavmjong Bah (see below)",
                      "Bitstream Vera Fonts Copyright", "Arev Fonts Copyright",
                      "Copyright (c) 2006 by Tavmjong Bah. All Rights Reserved.",
                      'the words "Tavmjong Bah" or the word "Arev"'):
            self.assertIn(words, lic)
        lic.encode("ascii")

    def test_the_debs_copyright_file(self):
        import build_release as BR
        self.assertIn("CREDITS.md", BR.DOCS)
        text_ = BR.copyright_file()
        for words in ("Upstream-Name: skydrop", "Files: *\nCopyright: 2026 BravoDeltaThr33\nLicense: MIT",
                      "Files: skydrop/fonts/JetBrainsMono-Regular.ttf skydrop/fonts/JetBrainsMono-Bold.ttf",
                      "2020 The JetBrains Mono Project Authors", "Files: skydrop/fonts/emoji-1f4a7.png",
                      "Copyright: 2022 Google Inc.", "Files: skydrop/paint.py",
                      " 2024 Mitchell Hashimoto, Ghostty contributors", "License: OFL-1.1\n SIL OPEN FONT LICENSE",
                      "License: MIT\n Permission is hereby granted", "/usr/share/doc/skydrop/CREDITS.md.gz"):
            self.assertIn(words, text_)
        # Debian's format: a paragraph's lines after its first field are indented, blank ones " ."
        for para in text_.strip().split("\n\n"):
            lines = para.split("\n")
            self.assertTrue(re.match(r"^[A-Z][\w-]*: ", lines[0]) or lines[0].startswith("Format:"), lines[0])
            for line in lines[1:]:
                self.assertTrue(re.match(r"^[A-Z][\w-]*: ", line) or line.startswith(" "), line)
                self.assertNotEqual(line.strip(), "")


# ---------------------------------------------------------------------------- the programs it uses
def install_part():
    """The README's Install > Programs skydrop uses, up to the next heading."""
    readme = read("README.md")
    start = readme.index("### Programs skydrop uses")
    end = re.compile(r"\n#{2,3} ").search(readme, start + 10).start()    # not the commands' "# macOS"
    return readme[start:end]


def programs_the_code_runs():
    """Every program skydrop looks for or runs by name, read from its code."""
    found = set()
    for name in sorted(os.listdir(os.path.join(ROOT, "skydrop"))):
        if not name.endswith(".py"):
            continue
        src = read("skydrop", name)
        for rx in (r'shutil\.which\(\s*"([^"]+)"', r'(?<![.\w])find(?:_program)?\(\s*"([^"]+)"',
                   r'(?:subprocess\.\w+|Popen)\(\s*\[\s*"([^"]+)"'):
            found.update(re.findall(rx, src))
        for players in re.findall(r"^\s*PLAYERS\s*=\s*\(([^)]*)\)", src, re.M):
            found.update(re.findall(r'"([^"]+)"', players))
    return found


class TestTheProgramsItUses(unittest.TestCase):
    """2026-12-06: the programs that make skydrop fully work are always in the install
    instructions. A feature that runs a new program fails here until skydrop/programs.py
    and the README's table name it."""

    def test_the_install_instructions_have_them(self):
        readme = read("README.md")
        self.assertIn("### Programs skydrop uses", readme[readme.index("## Install"):readme.index("## First run")])
        for where in ("## Requirements", "## Live stream", "## Pictures in every terminal"):
            part = readme[readme.index(where):]
            self.assertIn("(#programs-skydrop-uses)", part[:part.index("\n## ", 5)], where)

    def test_every_program_the_code_runs_is_listed(self):
        found = programs_the_code_runs()
        self.assertTrue({"yt-dlp", "mpv", "deno", "notify-send", "pw-play", "espeak-ng", "say"} <= found, found)
        names = {p.name for p in programs.PROGRAMS}
        known = names | set(programs.SYSTEM) | set(programs.ALIASES)
        self.assertEqual(sorted(found - known), [], "add them to skydrop/programs.py and the README")
        self.assertTrue(set(programs.ALIASES.values()) <= names)

    def test_the_readme_names_each_program_and_its_packages(self):
        part = install_part()
        for p in programs.PROGRAMS:
            self.assertIn(p.name.lower(), part.lower(), p.name)
            for how in (p.linux, p.macos, p.windows):
                if how and how[1]:
                    self.assertIn(how[1], part, (p.name, how))

    def test_the_table_has_a_row_for_each_feature(self):
        part = install_part()
        rows = [line for line in part.splitlines() if line.startswith("| ") and not line.startswith("| For ")]
        firsts = [re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", row.split("|")[1]).strip().strip("`") for row in rows]
        self.assertEqual(firsts, list(programs.FEATURES))
        self.assertEqual({p.feature for p in programs.PROGRAMS}, set(programs.FEATURES))
        for row in rows:
            self.assertEqual(row.count("|"), 5, row)            # a cell for each system

    def test_the_commands_install_only_listed_packages(self):
        part = install_part()
        block = part[part.index("```bash"):part.index("```", part.index("```bash") + 3)]
        lines = block.splitlines()
        known = {system: {how[1] for how in programs.packages(system)}
                 for system in ("linux", "macos", "windows")}
        apt = [w for line in lines if line.startswith("sudo apt install ") for w in line.split()[3:]]
        brew = [w for line in lines if line.startswith("brew install ") for w in line.split()[2:] if w != "--cask"]
        win = [w for line in lines if line.startswith("winget install ") for w in line.split()[2:]]
        self.assertTrue(apt and brew and win)
        self.assertEqual([w for w in apt if w not in known["linux"]], [])
        self.assertEqual([w for w in brew if w not in known["macos"]], [])
        self.assertEqual([w for w in win if w not in known["windows"]], [])
        self.assertEqual(sorted(set(win)), sorted(known["windows"]))     # every winget package
        for how in programs.packages("linux"):
            if how[0] == "web":
                self.assertIn(how[1], block)                             # yt-dlp's and deno's downloads
        for name in ("yt-dlp", "deno", "mpv", "ffmpeg"):                 # the live stream on each system
            self.assertTrue(any(name in w for w in apt + brew + win if w) or name in block, name)

    def test_packages_per_system(self):
        self.assertIn(("winget", "shinchiro.mpv"), programs.packages("windows"))
        self.assertIn(("cask", "ghostty"), programs.packages("macos"))
        self.assertIn(("apt", "libnotify-bin"), programs.packages("linux"))
        self.assertNotIn(programs.BUILT_IN, programs.packages("macos"))
        self.assertEqual(len(programs.packages("linux")), len(set(programs.packages("linux"))))

    def test_the_release_texts_point_to_them(self):
        self.assertIn("Programs skydrop uses", flat(read("CHANGELOG.md").split("## 4.4.0")[0]).replace("*", ""))
        self.assertIn("*Programs skydrop uses*", flat(read("release", "release-notes.md")))


if __name__ == "__main__":
    unittest.main()
