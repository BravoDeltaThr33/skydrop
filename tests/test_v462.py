"""4.6.2: the live stream's yt-dlp on Linux Mint 21 and Ubuntu 22.04, and the voice ready for
Piper 2.0.

yt-dlp's versions after 2026.10.21 need Python 3.11 or later, and Mint 21 and Ubuntu 22.04 have
3.10, so the plain yt-dlp file the README's command fetched didn't start there. The README and
skydrop --check now give yt-dlp's own build for Linux, which brings its own Python (one for
x86_64, one for 64-bit ARM); the pop-up and skydrop --live say when a yt-dlp's Python is too old,
and --live gives the command that puts yt-dlp's own build in its place.

Piper 1.9 renamed its package piper_tts and keeps "piper" as an alias that Piper 2.0 drops:
skydrop finds and imports piper_tts first (piper with Piper 1.2 to 1.8), never takes another
program's package named piper for Piper, and the installers keep Piper below 2.0.

Everything here is offline: no page is fetched, and no yt-dlp or Piper runs (fake packages
stand in for Piper)."""

import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import threading
import types
import unittest
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli  # noqa: E402
from skydrop import live as LV  # noqa: E402
from skydrop import programs as PR  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop import speech as SP  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402

from test_v440 import LIVE_PAGE, FakeTools, stream_for  # noqa: E402

DOWNLOAD = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
INSTALL_X86 = (f"sudo curl -L {DOWNLOAD}yt-dlp_linux -o /usr/local/bin/yt-dlp "
               "&& sudo chmod a+rx /usr/local/bin/yt-dlp")
# what a yt-dlp after 2026.10.21 prints on Python 3.10 (Mint 21, Ubuntu 22.04), for any command
TOO_OLD = ('Traceback (most recent call last):\n'
           '  File "/usr/lib/python3.10/runpy.py", line 196, in _run_module_as_main\n'
           '    return _run_code(code, main_globals, None,\n'
           '  File "/usr/local/bin/yt-dlp/__main__.py", line 14, in <module>\n'
           '  File "/usr/local/bin/yt-dlp/yt_dlp/__init__.py", line 4, in <module>\n'
           'ImportError: You are using an unsupported version of Python. Only Python versions 3.11 and '
           'above are supported by yt-dlp\n')
# what 2026.10.21, the last for Python 3.10, prints there before anything else it says
WARNS = ("Deprecated Feature: Support for Python version 3.10 has been deprecated. Please update to "
         "Python 3.11 or above\n")
HINT = "yt-dlp's own build brings the Python it needs: skydrop --live gives the command."
UPDATE = "A new yt-dlp fixes most of these (yt-dlp -U)."


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def install_part():
    readme = read("README.md")
    return readme[readme.index("### Programs skydrop uses"):readme.index("## First run")]


def popup(lv):
    return [t for t, _s in LV.status_lines(lv, Fmt("imperial", None))]


# ---------------------------------------------------------------------------- yt-dlp's download
class TestYtdlpsOwnBuild(unittest.TestCase):
    def test_the_list_gives_its_build_for_linux(self):
        p = next(p for p in PR.PROGRAMS if p.name == "yt-dlp")
        self.assertEqual(p.linux, ("web", DOWNLOAD + "yt-dlp_linux"))
        self.assertEqual((p.macos, p.windows), (("brew", "yt-dlp"), ("winget", "yt-dlp.yt-dlp")))

    def test_the_build_for_each_machine(self):
        for machine, file in (("x86_64", "yt-dlp_linux"), ("AMD64", "yt-dlp_linux"),
                              ("aarch64", "yt-dlp_linux_aarch64"), ("arm64", "yt-dlp_linux_aarch64"),
                              ("armv7l", "yt-dlp"), ("i686", "yt-dlp"), ("riscv64", "yt-dlp")):
            self.assertEqual(PR.ytdlp_download(machine), DOWNLOAD + file, machine)
        with mock.patch.object(PR.platform, "machine", lambda: "aarch64"):
            self.assertEqual(PR.ytdlp_download(), DOWNLOAD + "yt-dlp_linux_aarch64")

    def test_it_goes_in_as_yt_dlp(self):
        self.assertEqual(PR.web_command(DOWNLOAD + "yt-dlp_linux"), INSTALL_X86)
        self.assertEqual(PR.web_command(DOWNLOAD + "yt-dlp_linux_aarch64"),
                         INSTALL_X86.replace("yt-dlp_linux ", "yt-dlp_linux_aarch64 "))
        self.assertEqual(PR.web_command(DOWNLOAD + "yt-dlp"), INSTALL_X86.replace("yt-dlp_linux ", "yt-dlp "))
        self.assertEqual(PR.web_command("https://deno.land/install.sh"), "curl -fsSL https://deno.land/install.sh | sh")

    def test_in_place_of_one_that_is_there(self):
        address = DOWNLOAD + "yt-dlp_linux"
        with mock.patch.object(PR.os, "access", lambda path, how: False):
            self.assertEqual(PR.web_command(address, "/usr/local/bin/yt-dlp"), INSTALL_X86)
        with mock.patch.object(PR.os, "access", lambda path, how: True):     # the user's own: no sudo
            self.assertEqual(PR.web_command(address, "/home/u/.local/bin/yt-dlp"),
                             f"curl -L {address} -o /home/u/.local/bin/yt-dlp && chmod a+rx /home/u/.local/bin/yt-dlp")
            self.assertIn("-o '/home/u/my bin/yt-dlp' && chmod a+rx '/home/u/my bin/yt-dlp'",
                          PR.web_command(address, "/home/u/my bin/yt-dlp"))

    def test_install_command_for_this_machine(self):
        self.assertEqual(PR.install_command("yt-dlp", "linux", "x86_64"), INSTALL_X86)
        self.assertEqual(PR.install_command("yt-dlp", "linux", "aarch64"),
                         INSTALL_X86.replace("yt-dlp_linux ", "yt-dlp_linux_aarch64 "))
        self.assertEqual(PR.install_command("yt-dlp", "macos"), "brew install yt-dlp")
        self.assertEqual(PR.install_command("yt-dlp", "windows"), "winget install yt-dlp.yt-dlp")
        with mock.patch.object(PR, "here", lambda: "linux"), \
                mock.patch.object(PR.platform, "machine", lambda: "aarch64"):
            self.assertIn("yt-dlp_linux_aarch64", PR.install_command("yt-dlp"))           # this machine's
            self.assertIn("yt-dlp_linux_aarch64", PR.install_command("yt-dlp", "linux"))
        with mock.patch.object(PR, "here", lambda: "macos"), \
                mock.patch.object(PR.platform, "machine", lambda: "arm64"):
            self.assertEqual(PR.install_command("yt-dlp", "linux"), INSTALL_X86)        # another system: x86_64's
            self.assertEqual(PR.install_command("yt-dlp"), "brew install yt-dlp")

    def test_check_gives_it(self):
        lines = cli.program_lines({}, system="linux", find=lambda name, configured="": None,
                                  choose=lambda cfg: (None, None, ""), sound=lambda pref: None,
                                  module=lambda name: False, venv=False, app=False)
        live = next(ln for ln in lines if ln.startswith("Live stream (&)"))
        self.assertIn("yt-dlp: sudo curl -L " + DOWNLOAD, live)
        self.assertIn(" -o /usr/local/bin/yt-dlp && sudo chmod a+rx /usr/local/bin/yt-dlp", live)

    def test_the_readme(self):
        part = install_part()
        self.assertIn(INSTALL_X86 + "\n", part)
        self.assertNotIn(DOWNLOAD + "yt-dlp -o", part)                    # the plain file needs Python 3.11+
        words = flat(part)
        for w in ("take yt-dlp's own build, which brings the Python 3.11+ it needs",
                  "update it with `sudo yt-dlp -U`", "on 64-bit ARM, take `yt-dlp_linux_aarch64` instead"):
            self.assertIn(w, words)
        readme = flat(read("README.md"))
        self.assertIn("take yt-dlp's own download (on Linux, its build that brings its own Python)", readme)
        trouble = readme[readme.index("**The live stream doesn't play**"):]
        trouble = trouble[:trouble.index("* **")]
        for w in ("a yt-dlp that needs a newer Python (Mint 21 and Ubuntu 22.04 have 3.10) wants its own build",
                  "`skydrop --live` gives the command"):
            self.assertIn(w, trouble)

    def test_settings_say_it(self):
        help_ = next(f[4] for f in ST.FIELDS if f[0] == "fld" and f[1] == "live_ytdlp_path")
        self.assertIn("On Linux, take yt-dlp's own build, which brings the Python it needs (3.11 or later)", help_)
        self.assertIn("skydrop --live says when yours can't run or update", help_)


# ---------------------------------------------------------------------------- when its Python is too old
class TestTooOldAPython(unittest.TestCase):
    def test_what_yt_dlp_says(self):
        self.assertEqual(LV.ytdlp_python(TOO_OLD), "3.11")
        self.assertEqual(LV.ytdlp_python(WARNS + "ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm"), "3.11")
        self.assertEqual(LV.ytdlp_python("ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot."), "")
        self.assertEqual(LV.ytdlp_python(""), "")
        self.assertEqual(LV.ytdlp_python(None), "")
        self.assertEqual(LV.ytdlp_error(TOO_OLD), "this yt-dlp needs Python 3.11 or later")
        self.assertEqual(LV.ytdlp_error("ImportError: You are using an unsupported version of Python."),
                         "this yt-dlp needs a newer Python")
        self.assertEqual(LV.ytdlp_error(WARNS + "ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot."),
                         "Sign in to confirm you're not a bot.")

    def test_tools_notice_it(self):
        def run(args, timeout):
            if os.path.basename(args[0]) == "yt-dlp":
                return 1, "", TOO_OLD
            return 0, "", ""
        found = {"yt-dlp": "/usr/local/bin/yt-dlp", "mpv": "/usr/bin/mpv"}
        t = LV.Tools({}, run=run, find=lambda name, configured="": found.get(name))
        self.assertEqual(t.versions["yt-dlp"], "?")
        self.assertEqual(t.ytdlp_problem, "this yt-dlp needs Python 3.11 or later")
        self.assertEqual(t.ytdlp_python, "3.11")
        self.assertEqual(t.describe(), "yt-dlp ?, mpv ?")
        t = LV.Tools({}, run=lambda args, timeout: (None, "", "[Errno 8] Exec format error"),
                     find=lambda name, configured="": found.get(name))
        self.assertEqual((t.ytdlp_problem, t.ytdlp_python), ("[Errno 8] Exec format error", ""))
        t = LV.Tools({}, run=lambda args, timeout: (0, "2026.12.12\n", ""),
                     find=lambda name, configured="": found.get(name))
        self.assertEqual((t.versions["yt-dlp"], t.ytdlp_problem, t.ytdlp_python), ("2026.12.12", "", ""))

    def test_the_pop_up_says_so(self):
        lv = stream_for(ytdlp=(1, "", TOO_OLD))
        self.assertEqual(lv.state, "error")
        self.assertEqual(lv.message, "yt-dlp: this yt-dlp needs Python 3.11 or later")
        self.assertEqual(lv.ytdlp_python, "3.11")
        lines = popup(lv)
        self.assertIn(HINT, lines)
        self.assertNotIn(UPDATE, lines)                    # yt-dlp -U can't help on that Python
        self.assertEqual(lines[0], "Couldn't play the stream.")
        self.assertEqual(lines[-1], "Browser opens it in your web browser.")

    def test_and_for_the_last_one_that_ran_there(self):
        err = WARNS + "ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot."
        lv = stream_for(ytdlp=(1, "", err))
        self.assertEqual(lv.message, "yt-dlp: Sign in to confirm you're not a bot.")
        self.assertIn(HINT, popup(lv))
        self.assertNotIn(UPDATE, popup(lv))
        lv = stream_for(ytdlp=(1, "", WARNS + "ERROR: [youtube:tab] @SomeOne: The channel is not currently live."))
        self.assertEqual(lv.state, "offline")             # not live is still not live

    def test_other_errors_as_before(self):
        lv = stream_for(ytdlp=(1, "", "ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot."))
        self.assertEqual(lv.ytdlp_python, "")
        self.assertIn(UPDATE, popup(lv))
        self.assertNotIn(HINT, popup(lv))
        old = types.SimpleNamespace(state="error", message="yt-dlp: something", info=LV.LiveInfo(),
                                    channel=lambda: LV.CHANNEL)       # a pop-up from before 4.6.2's attribute
        self.assertIn(UPDATE, popup(old))
        lv = stream_for(ytdlp=(0, "not json", ""))
        self.assertEqual(lv.state, "error")
        self.assertEqual(lv.ytdlp_python, "")

    def test_the_hint_fits_the_pop_up(self):
        lv = stream_for(ytdlp=(1, "", TOO_OLD))
        text_ = " ".join(popup(lv))
        self.assertTrue(text_.isascii())
        self.assertLess(len(HINT), 160)


# ---------------------------------------------------------------------------- skydrop --live
class TestLiveSaysWhatToDo(unittest.TestCase):
    def tools(self, problem="", python="", version="?", path="/usr/local/bin/yt-dlp"):
        t = FakeTools(ytdlp=path)
        t.ytdlp_problem, t.ytdlp_python, t.versions = problem, python, {"yt-dlp": version}
        return t

    def lines(self, tools, run=None, system="linux", machine="x86_64", writable=False):
        runs = []

        def run_(args, timeout):
            runs.append(args)
            return (run or (lambda a: (2, "", "Usage: yt-dlp [OPTIONS] URL [URL...]")))(args)
        with mock.patch.object(PR, "here", lambda: system), \
                mock.patch.object(PR.platform, "machine", lambda: machine), \
                mock.patch.object(PR.os, "access", lambda path, how: writable):
            return LV.ytdlp_python_lines(tools, run=run_), runs

    def test_one_that_needs_a_newer_python(self):
        lines, runs = self.lines(self.tools("this yt-dlp needs Python 3.11 or later", "3.11"))
        self.assertEqual(runs, [])                        # --version already said it
        self.assertEqual(lines, [
            "yt-dlp didn't run (/usr/local/bin/yt-dlp): this yt-dlp needs Python 3.11 or later.",
            "yt-dlp's own build for this machine brings its own Python; to put it in place of /usr/local/bin/yt-dlp:",
            "  " + INSTALL_X86])

    def test_one_that_runs_but_wont_update(self):
        lines, runs = self.lines(self.tools(version="2026.10.21"), run=lambda a: (2, "", WARNS + "Usage: ..."))
        self.assertEqual(runs, [["/usr/local/bin/yt-dlp", "--ignore-config"]])
        self.assertEqual(lines[0], "yt-dlp 2026.10.21 won't update on this Python: newer ones need Python 3.11 "
                                   "or later.")
        self.assertEqual(lines[2], "  " + INSTALL_X86)
        lines, _runs = self.lines(self.tools(version="?"), run=lambda a: (2, "", WARNS))
        self.assertTrue(lines[0].startswith("This yt-dlp won't update"))

    def test_one_thats_fine(self):
        lines, runs = self.lines(self.tools(version="2026.12.12"))
        self.assertEqual(lines, [])
        self.assertEqual(len(runs), 1)
        self.assertEqual(self.lines(FakeTools(ytdlp=None))[0], [])
        lines, _runs = self.lines(FakeTools(), run=lambda a: (None, "", "[Errno 2] No such file"))
        self.assertEqual(lines, [])                       # FakeTools: no 4.6.2 attributes, and nothing found

    def test_another_machines_build(self):
        lines, _runs = self.lines(self.tools("[Errno 8] Exec format error"), machine="aarch64")
        self.assertEqual(lines[0], "yt-dlp didn't run (/usr/local/bin/yt-dlp): [Errno 8] Exec format error.")
        self.assertIn("yt-dlp_linux_aarch64 -o /usr/local/bin/yt-dlp", lines[-1])

    def test_one_of_your_own(self):
        lines, _runs = self.lines(self.tools("this yt-dlp needs Python 3.11 or later", "3.11",
                                             path="/home/u/.local/bin/yt-dlp"), writable=True)
        self.assertEqual(lines[-1], f"  curl -L {DOWNLOAD}yt-dlp_linux -o /home/u/.local/bin/yt-dlp "
                                    "&& chmod a+rx /home/u/.local/bin/yt-dlp")

    def test_elsewhere(self):
        lines, _runs = self.lines(self.tools("this yt-dlp needs Python 3.11 or later", "3.11"), system="macos")
        self.assertEqual(lines[-1], "To get a yt-dlp that runs here: brew install yt-dlp")
        lines, _runs = self.lines(self.tools("this yt-dlp needs Python 3.11 or later", "3.11"), system="windows")
        self.assertEqual(lines[-1], "To get a yt-dlp that runs here: winget install yt-dlp.yt-dlp")

    def test_print_live_has_them(self):
        tools = self.tools("this yt-dlp needs Python 3.11 or later", "3.11")
        with mock.patch.object(LV, "Tools", lambda cfg: tools), mock.patch.object(PR, "here", lambda: "linux"), \
                mock.patch.object(PR.platform, "machine", lambda: "x86_64"), \
                mock.patch.object(PR.os, "access", lambda path, how: False):
            out = LV.print_live({}, lambda url: LIVE_PAGE.encode())
        lines = out.splitlines()
        at = lines.index("yt-dlp didn't run (/usr/local/bin/yt-dlp): this yt-dlp needs Python 3.11 or later.")
        self.assertTrue(lines[at - 1].startswith("Found: yt-dlp ?"))
        self.assertEqual(lines[at + 2], "  " + INSTALL_X86)


# ---------------------------------------------------------------------------- Piper
class FakePiper:
    """Packages that stand in for piper-tts, in a folder that alone (with the standard library)
    is on sys.path while a test runs, so a Piper installed here doesn't count. Each kind is
    "name:what": piper_tts:new (Piper 1.9 and later), piper:new (1.3 to 1.8), piper:old (1.2,
    without SynthesisConfig), piper:alias (1.9's old name, which imports piper_tts and warns) or
    piper:mouse (a mouse settings tool's package)."""

    VOICE = '''
class SynthesisConfig:
    def __init__(self, length_scale=1.0):
        self.length_scale = length_scale


class PiperVoice:
    @classmethod
    def load(cls, path):
        return cls()

    def synthesize_wav(self, text, wf, syn_config=None):
        self.said = (text, syn_config.length_scale if syn_config else None)
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(b"\\x01\\x00" * 4000)
'''
    OLD_VOICE = '''
class PiperVoice:
    @classmethod
    def load(cls, path):
        return cls()

    def synthesize(self, text, wf, length_scale=1.0):
        self.said = (text, length_scale)
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(b"\\x01\\x00" * 4000)
'''
    INIT = {"new": "from .voice import *\n", "old": "from .voice import *\n",
            "alias": "import warnings\nfrom piper_tts import *\n"
                     "warnings.warn(\"'import piper' will stop working in piper 2.0\", DeprecationWarning)\n",
            "mouse": '"""A mouse settings tool."""\n'}

    def __init__(self, test, kinds):
        import importlib
        self.dir = tempfile.mkdtemp(prefix="sd-piper-")
        test.addCleanup(shutil.rmtree, self.dir, True)
        for kind in kinds:
            name, what = kind.split(":")
            folder = os.path.join(self.dir, name)
            os.makedirs(folder)
            with open(os.path.join(folder, "__init__.py"), "w") as fh:
                fh.write(self.INIT[what])
            if what in ("new", "old"):
                with open(os.path.join(folder, "voice.py"), "w") as fh:
                    fh.write(self.VOICE if what == "new" else self.OLD_VOICE)
        forget()
        only = [self.dir] + [d for d in sys.path if d and os.path.isdir(d) and "-packages" not in d
                             and not os.path.basename(d).startswith("sd-piper-")]      # nor another test's
        patch = mock.patch.object(sys, "path", only)
        patch.start()
        test.addCleanup(patch.stop)
        test.addCleanup(forget)
        importlib.invalidate_caches()


def forget():
    for name in list(sys.modules):
        if name.split(".")[0] in ("piper", "piper_tts"):
            del sys.modules[name]
    SP._PIPER = None


class TestPiperByItsNewName(unittest.TestCase):
    def setUp(self):
        self.addCleanup(forget)

    def found(self, *kinds):
        FakePiper(self, kinds)
        return SP._piper_name(), SP._piper_available()

    def test_which_name(self):
        self.assertEqual(self.found("piper_tts:new", "piper:alias"), ("piper_tts", True))     # 1.9
        self.assertEqual(self.found("piper_tts:new"), ("piper_tts", True))                    # 2.0
        self.assertEqual(self.found("piper:new"), ("piper", True))                            # 1.3 to 1.8
        self.assertEqual(self.found("piper:old"), ("piper", True))                            # 1.2
        self.assertEqual(self.found("piper:mouse"), ("", False))                              # not Piper
        self.assertEqual(self.found(), ("", False))

    def test_found_once(self):
        self.found("piper_tts:new")
        with mock.patch("importlib.util.find_spec", side_effect=AssertionError("looked again")):
            self.assertEqual(SP._piper_name(), "piper_tts")

    def test_imports_the_new_name_without_the_old(self):
        self.found("piper_tts:new", "piper:alias")
        mod = SP.piper_module()
        self.assertEqual(mod.__name__, "piper_tts")
        self.assertNotIn("piper", sys.modules)            # the alias that warns isn't imported

    def speak(self, *kinds):
        self.found(*kinds)
        sp = SP.Speaker({})
        utt = types.SimpleNamespace(cache={}, sentences=["Partly cloudy."], seq=7, cfg={"voice_rate": 125},
                                    stop=threading.Event())
        os.makedirs(SP.TTS_DIR, exist_ok=True)
        with mock.patch.object(SP, "voice_path", lambda name: os.path.join(self.voices, name + ".onnx")):
            path = sp._synth(utt, 0, "piper")
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        with wave.open(path) as wf:
            self.assertEqual(wf.getnframes(), 4000)
        return sp._voice

    def test_it_speaks(self):
        self.voices = tempfile.mkdtemp(prefix="sd-voices-")
        self.addCleanup(shutil.rmtree, self.voices, True)
        voice = self.speak("piper_tts:new", "piper:alias")
        self.assertEqual(voice.said, ("Partly cloudy.", 0.8))   # at 125%
        self.assertEqual(type(voice).__module__, "piper_tts.voice")
        self.assertNotIn("piper", sys.modules)
        voice = self.speak("piper:new")
        self.assertEqual(type(voice).__module__, "piper.voice")
        self.assertEqual(voice.said, ("Partly cloudy.", 0.8))
        voice = self.speak("piper:old")                         # 1.2: no SynthesisConfig
        self.assertEqual(voice.said, ("Partly cloudy.", 0.8))

    def test_voice_check(self):
        self.found("piper_tts:new", "piper:alias")
        folder = tempfile.mkdtemp(prefix="sd-voices-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "v.onnx"), "w") as fh:
            fh.write("not a model: the fake voice doesn't read it")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(SP, "voice_path", lambda name: os.path.join(folder, "v.onnx")):
            self.assertEqual(cli.voice_check({}), 0)
        self.assertEqual(out.getvalue().strip(), "Piper works")
        self.assertNotIn("piper", sys.modules)
        self.found("piper:mouse")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.voice_check({}), 1)
        self.assertEqual(out.getvalue().strip(), "Piper isn't installed")

    def test_no_import_by_the_old_name_left(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "skydrop"))):
            if name.endswith(".py"):
                src = read("skydrop", name)
                self.assertIsNone(re.search(r"^\s*(from piper\b|import piper\b)", src, re.M), name)

    def test_installers_keep_it_below_2(self):
        self.assertIn('pipi --only-binary=:all: "piper-tts>=1.3,<2"', read("install.sh"))
        with open(os.path.join(ROOT, "install.ps1"), "rb") as fh:
            ps1 = fh.read()
        self.assertIn(b'Pip-Install @("--only-binary=:all:", "piper-tts>=1.3,<2")', ps1)
        self.assertTrue(ps1.isascii())
        self.assertEqual(ps1.count(b"\n"), ps1.count(b"\r\n"))       # Windows line endings, every line


# ---------------------------------------------------------------------------- the texts
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 6, 2))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))
        self.assertIn(f"tar xzf skydrop-{VERSION}-linux.tar.gz && cd skydrop-{VERSION} && ./install.sh",
                      read("README.md"))

    def test_changelog(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.6.2\n\nThe live stream's yt-dlp for Linux Mint 21 and Ubuntu 22.04, and the voice\n"
                      "ready for Piper 2.0.", log)
        entry = flat(log[log.index("## 4.6.2"):log.index("## 4.6.1")])
        for words in ("Python 3.11 or later", "yt-dlp_linux", "yt-dlp_linux_aarch64", "skydrop --check",
                      "skydrop --live", "Piper 1.9 renamed", "Piper 2.0", "below 2.0"):
            self.assertIn(words, entry)

    def test_release_notes(self):
        notes = read("release", "release-notes.md")
        self.assertTrue(notes.startswith("skydrop 4.6.2 fixes the **live stream's yt-dlp on Linux Mint 21 and "
                                         "Ubuntu 22.04**"))
        self.assertIn("* **4.6.2, the live stream's yt-dlp and the voice**", notes)
        self.assertLess(notes.index("* **4.6.2,"), notes.index("* **4.6.1,"))
        for line in notes.splitlines():
            if line.startswith("  "):
                self.assertFalse(line.lstrip().startswith((">", "- ", "+ ", "* ", "#")), line)


if __name__ == "__main__":
    unittest.main()
