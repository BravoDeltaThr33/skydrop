"""4.4.0: the live stream (&): a pop-up over the top-left corner of any screen that plays a
YouTube channel's live stream (Ryan Hall, Y'all's unless Settings names another) with its
sound, drawn by skydrop as it draws its radar. And on Radar, Maps and Scenarios whatever you
click blinks once.

What the channel's page says, what yt-dlp answers, the kitty pictures mpv hands over, the
pop-up's states, its text and picture, how it lies over the screen's own pictures, its keys and
buttons, Settings, --live, and the release's texts; then the blink: which clicks start it, how
it's drawn and for how long, and what it leaves alone.

Everything here is offline: no page is fetched and no player runs."""

import base64
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli, gfx, osdeps  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import canvas as CV  # noqa: E402
from skydrop import live as LV  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402
from skydrop.fmt import Fmt  # noqa: E402
from skydrop.term import Mouse  # noqa: E402
from skydrop.text import seglen  # noqa: E402
from skydrop.theme import Theme  # noqa: E402

HAVE_PIL = gfx.HAVE_PIL


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def text(line):
    return "".join(t for t, _s in line)


# a channel's live page, as YouTube serves it (cut down to what skydrop reads)
LIVE_PAGE = ('<!DOCTYPE html><html><head><link rel="canonical" href="https://www.youtube.com/watch?v=AbCdEfGhIjK">'
             '<meta name="title" content="LIVE - Storms Tonight"></head><body><script>var ytInitialPlayerResponse = '
             '{"videoDetails":{"videoId":"AbCdEfGhIjK","title":"\\ud83d\\udd34 LIVE - Tornado Warnings \\u0026 '
             'Storms Tonight","lengthSeconds":"0","isLive":true,"author":"Test Channel"},"microformat":'
             '{"playerMicroformatRenderer":{"liveBroadcastDetails":{"isLiveNow":true,"startTimestamp":'
             '"2026-12-05T18:31:07-06:00"},"ownerChannelName":"Test Channel"}}};</script></body></html>')
# the channel's own page: nothing live
OFF_PAGE = ('<html><head><link rel="canonical" href="https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv">'
            '</head><body></body></html>')
# a stream set to start later
UPCOMING_PAGE = ('<link rel="canonical" href="https://www.youtube.com/watch?v=AbCdEfGhIjK">'
                 '{"videoDetails":{"videoId":"AbCdEfGhIjK","title":"Tonight\'s outlook","isUpcoming":true},'
                 '"liveStreamOfflineSlateRenderer":{"scheduledStartTime":"1796529600"}}')
# the last stream, over
OVER_PAGE = ('<link rel="canonical" href="https://www.youtube.com/watch?v=AbCdEfGhIjK">'
             '{"videoDetails":{"videoId":"AbCdEfGhIjK","title":"Last night"},'
             '"liveBroadcastDetails":{"isLiveNow":false,"startTimestamp":"2026-12-04T23:00:00+00:00"}}')
# YouTube's sign-in page (it asks some addresses now and then)
SIGN_IN_PAGE = ('<link rel="canonical" href="https://www.youtube.com/@SomeChannel/live">'
                '{"playabilityStatus":{"status":"LOGIN_REQUIRED","reason":"Sign in to confirm"}}')

YTDLP_LIVE = {"id": "AbCdEfGhIjK", "title": "\U0001F534 LIVE: Storms Tonight", "channel": "Test Channel",
              "live_status": "is_live", "url": "https://example.invalid/hls/playlist.m3u8",
              "http_headers": {"User-Agent": "Mozilla/5.0 test", "Referer": "https://www.youtube.com/"},
              "release_timestamp": 1796517067}


def kitty_frame(w, h, rgb=(10, 20, 30), fmt=24, piece=4096):
    """A picture as mpv's vo=kitty writes it: a=T with its size, the pixels in m=1 pieces."""
    px = bytes(rgb) * (w * h) if fmt == 24 else (bytes(rgb) + b"\xff") * (w * h)
    data = base64.standard_b64encode(px)
    chunks = [data[i:i + piece] for i in range(0, len(data), piece)]
    out = [b"\x1b[?25l\x1b[1;1H"]                   # what mpv writes around its pictures
    for k, c in enumerate(chunks):
        more = b"1" if k < len(chunks) - 1 else b"0"
        head = b"a=T,f=%d,s=%d,v=%d,C=1,q=2,m=" % (fmt, w, h) if k == 0 else b"m="
        out.append(b"\x1b_G" + head + more + b";" + c + b"\x1b\\")
    return b"".join(out), px


class FakeTools:
    """What Tools finds, set by hand."""
    def __init__(self, ytdlp="/x/yt-dlp", mpv="/x/mpv", ffmpeg=None, kitty=True, sound=None):
        self.ytdlp, self.mpv, self.ffmpeg, self.deno = ytdlp, mpv, ffmpeg, None
        self.mpv_kitty, self.ffmpeg_sound = kitty, sound
        self.mpv_version = (0, 37) if mpv else None
        self.versions = {}

    player = LV.Tools.player
    missing = LV.Tools.missing
    describe = LV.Tools.describe


class FakePlayer:
    """A player that runs nothing: the test hands it pictures."""
    kind = "mpv"
    pictures = True
    can_mute = True
    made = []

    def __init__(self, tools, stream, cfg, on_picture, on_exit):
        self.stream, self.on_picture, self.on_exit = stream, on_picture, on_exit
        self.mutes, self.volumes, self.stopped, self.started_with = [], [], False, None
        FakePlayer.made.append(self)

    def start(self, size, fps, volume, muted):
        self.started_with = (size, fps, volume, muted)

    def stop(self):
        self.stopped = True

    def mute(self, on):
        self.mutes.append(on)
        return True

    def volume(self, value):
        self.volumes.append(value)
        return True


def wait_for(cond, secs=3.0):
    t0 = time.time()
    while time.time() - t0 < secs:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def stream_for(cfg=None, page=LIVE_PAGE, tools=None, ytdlp=(0, json.dumps(YTDLP_LIVE), ""), players=None):
    """A LiveStream run to its end with a page, a yt-dlp answer and the players given."""
    FakePlayer.made = []
    fetch = (lambda url: page.encode()) if not isinstance(page, Exception) else (lambda url: (_ for _ in ()).throw(page))
    lv = LV.LiveStream(dict(cfg or {}), fetch, tools=tools or FakeTools(),
                       players=players or {"mpv": FakePlayer, "ffmpeg": FakePlayer, "window": FakePlayer})
    with mock.patch.object(LV, "_run", lambda args, timeout: ytdlp):
        lv._run()
    return lv


# ---------------------------------------------------------------------------- the release
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 4, 0))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))

    def test_changelog_and_readme(self):
        self.assertIn("## 4.4.0", read("CHANGELOG.md"))
        readme = flat(read("README.md"))
        for words in ("## Live stream", "skydrop --live", "| & | Live stream |", "Ryan Hall, Y'all",
                      "yt-dlp", "deno", "**mpv** 0.36 or later", "| \\| | mutes the live stream",
                      "Settings > Live stream", "Voice and sound, Live stream,"):    # Music follows since 4.6.0
            self.assertIn(words, readme)
        self.assertIn("4.4.0, the live stream", read("release", "release-notes.md"))

    def test_the_help_and_the_status_line_name_the_keys(self):
        rows = dict(AP.HELP)
        self.assertIn("&", rows)
        joined = " ".join(k + " " + w for k, w in AP.HELP)
        for words in ("& again closes it", "| mutes it", "Settings > Live stream", "top-left corner"):
            self.assertIn(words, joined)
        self.assertTrue(all(len(what) <= 100 for _k, what in AP.HELP))
        self.assertEqual((LV.KEY, LV.MUTE_KEY), ("&", "|"))

    def test_no_screen_takes_the_keys(self):
        from skydrop import mapscreen as MS
        from skydrop import radarapp as RA
        from skydrop import scenscreen as SS
        for _a, _name, keys, wasd in RA.RADAR_ACTIONS:
            self.assertNotIn("&", keys + wasd)
            self.assertNotIn("|", keys + wasd)
        for table in (MS.LAYER_KEYS, MS.GROUP_KEYS, SS.LAYER_KEYS, SS.ROW_KEYS):
            self.assertFalse({"&", "|"} & set(table))
        self.assertFalse({"&", "|"} & set(AP.KEY_SCREEN))
        self.assertFalse({"&", "|"} & set(ST.SHORTCUTS))


# ---------------------------------------------------------------------------- the channel's page
class TestThePage(unittest.TestCase):
    def test_a_live_page(self):
        info = LV.parse_page(LIVE_PAGE)
        self.assertIs(info.live, True)
        self.assertEqual(info.video_id, "AbCdEfGhIjK")
        self.assertEqual(info.title, "Tornado Warnings & Storms Tonight")       # no emoji, no "LIVE -"
        self.assertEqual(info.channel, "Test Channel")
        self.assertEqual(info.started, 1796517067)                              # 6:31:07 PM CST
        self.assertEqual(info.watch_url, "https://www.youtube.com/watch?v=AbCdEfGhIjK")

    def test_bytes_too(self):
        self.assertIs(LV.parse_page(LIVE_PAGE.encode()).live, True)

    def test_nothing_live(self):
        info = LV.parse_page(OFF_PAGE)
        self.assertIs(info.live, False)
        self.assertEqual(info.video_id, "")

    def test_upcoming(self):
        info = LV.parse_page(UPCOMING_PAGE)
        self.assertIs(info.live, False)
        self.assertEqual(info.upcoming, 1796529600)

    def test_the_last_stream_is_over(self):
        info = LV.parse_page(OVER_PAGE)
        self.assertIs(info.live, False)
        self.assertEqual(info.title, "Last night")

    def test_a_sign_in_page_doesnt_say(self):
        info = LV.parse_page(SIGN_IN_PAGE)
        self.assertIsNone(info.live)
        self.assertIn("sign-in", info.note)

    def test_odd_pages_never_raise(self):
        for page in ("", "<html>", '"videoDetails":{"videoId":"short"', b"\xff\xfe\x00", None):
            info = LV.parse_page(page)
            self.assertIn(info.live, (None, False))

    def test_iso_times(self):
        self.assertEqual(LV.iso_epoch("2026-12-06T00:31:07+00:00"), 1796517067)
        self.assertEqual(LV.iso_epoch("2026-12-06T00:31:07Z"), 1796517067)
        self.assertEqual(LV.iso_epoch("2026-12-05T18:31:07-0600"), 1796517067)
        self.assertEqual(LV.iso_epoch("2026-12-06 00:31"), 1796517060)
        for bad in ("", "yesterday", None, "2026-13-45T99:99:99Z"):
            self.assertIsNone(LV.iso_epoch(bad))

    def test_titles(self):
        self.assertEqual(LV.clean_title("\U0001F534 LIVE - Big Storms ⚡⚡"), "Big Storms")
        self.assertEqual(LV.clean_title("LIVE NOW: Tornado Coverage"), "Tornado Coverage")
        self.assertEqual(LV.clean_title("Live | Iowa & Missouri"), "Iowa & Missouri")
        self.assertEqual(LV.clean_title("  two\nlines  "), "two lines")
        self.assertEqual(LV.clean_title("Liveliness"), "Liveliness")

    def test_channels(self):
        self.assertEqual(LV.channel_url(""), LV.CHANNEL)
        self.assertEqual(LV.CHANNEL, "https://www.youtube.com/@RyanHallYall/live")
        self.assertEqual(LV.channel_url("@SomeOne"), "https://www.youtube.com/@SomeOne/live")
        self.assertEqual(LV.channel_url("youtube.com/@SomeOne"), "https://www.youtube.com/@SomeOne/live")
        self.assertEqual(LV.channel_url("https://www.youtube.com/@SomeOne/streams"),
                         "https://www.youtube.com/@SomeOne/live")
        self.assertEqual(LV.channel_url("https://www.youtube.com/channel/UCabc_def-123"),
                         "https://www.youtube.com/channel/UCabc_def-123/live")
        watch = "https://www.youtube.com/watch?v=AbCdEfGhIjK"
        self.assertEqual(LV.channel_url(watch), watch)                      # a video stays a video


# ---------------------------------------------------------------------------- yt-dlp
class TestYtdlp(unittest.TestCase):
    def test_the_format_wants_pictures_and_sound(self):
        f = LV.ytdlp_format(480)
        self.assertTrue(f.startswith("best[height<=480][vcodec!=none][acodec!=none]/"))
        self.assertTrue(f.endswith("/best"))

    def test_its_arguments(self):
        t = FakeTools()
        args = LV.ytdlp_args(t, LV.CHANNEL, 360)
        self.assertEqual(args[0], "/x/yt-dlp")
        self.assertEqual(args[-1], LV.CHANNEL)
        self.assertIn("-J", args)
        self.assertIn("--no-playlist", args)
        t.deno = "/home/someone/.deno/bin/deno"
        with mock.patch.object(LV.shutil, "which", lambda name: None):
            args = LV.ytdlp_args(t, LV.CHANNEL, 360)
        self.assertIn("deno:/home/someone/.deno/bin/deno", args)            # a deno the PATH doesn't reach

    def test_its_answer(self):
        st = LV.parse_ytdlp(json.dumps(YTDLP_LIVE))
        self.assertEqual(st["url"], YTDLP_LIVE["url"])
        self.assertEqual(st["title"], "Storms Tonight")
        self.assertTrue(st["live"])
        self.assertEqual(st["headers"]["Referer"], "https://www.youtube.com/")
        split = dict(YTDLP_LIVE, url="", requested_formats=[{"url": "https://v.invalid/video"},
                                                            {"url": "https://v.invalid/audio"}])
        self.assertEqual(LV.parse_ytdlp(json.dumps(split))["url"], "https://v.invalid/video")
        listed = {"_type": "playlist", "entries": [YTDLP_LIVE]}
        self.assertEqual(LV.parse_ytdlp(json.dumps(listed))["id"], "AbCdEfGhIjK")
        for bad in ('[]', '{"_type": "playlist", "entries": []}', '{"title": "no address"}'):
            with self.assertRaises(ValueError):
                LV.parse_ytdlp(bad)

    def test_its_errors(self):
        err = ("WARNING: something\nERROR: [youtube:tab] @SomeOne: The channel is not currently live. "
               "Use --cookies-from-browser or --cookies for the authentication.")
        msg = LV.ytdlp_error(err)
        self.assertEqual(msg, "@SomeOne: The channel is not currently live.")
        self.assertTrue(LV.offline_reason(msg))
        bot = LV.ytdlp_error("ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot. Use --cookies x")
        self.assertEqual(bot, "Sign in to confirm you're not a bot.")
        self.assertFalse(LV.offline_reason(bot))
        self.assertTrue(LV.offline_reason("This live event will begin in 3 hours."))
        self.assertEqual(LV.ytdlp_error(""), "")


# ---------------------------------------------------------------------------- the programs
class TestTools(unittest.TestCase):
    def run_(self, answers):
        def run(args, timeout):
            name = os.path.basename(args[0])
            return answers.get((name, args[1]), (0, "", ""))
        return run

    def test_what_is_found(self):
        found = {"yt-dlp": "/u/yt-dlp", "mpv": "/u/mpv", "ffmpeg": None, "deno": "/u/deno"}
        run = self.run_({("mpv", "--version"): (0, "mpv 0.37.0 Copyright", ""),
                         ("mpv", "--vo=help"): (0, "Available video outputs:\n  gpu   Shader-based\n  kitty  Kitty "
                                                   "terminal graphics\n", ""),
                         ("yt-dlp", "--version"): (0, "2026.11.30\n", "")})
        t = LV.Tools({}, run=run, find=lambda name, configured="": found.get(name))
        self.assertEqual(t.mpv_version, (0, 37))
        self.assertTrue(t.mpv_kitty)
        self.assertEqual(t.player("auto"), "mpv")
        self.assertEqual(t.player("window"), "window")
        self.assertEqual(t.missing("auto"), "")
        self.assertEqual(t.describe(), "yt-dlp 2026.11.30, mpv 0.37")

    def test_which_player(self):
        t = FakeTools(mpv="/x/mpv", kitty=False, ffmpeg=None)
        self.assertEqual(t.player("auto"), "window")         # an mpv before 0.36: its own window
        self.assertIsNone(t.player("popup"))
        self.assertEqual(t.missing("popup"), "mpv 0.36 or later")
        t = FakeTools(mpv=None, ffmpeg="/x/ffmpeg")
        self.assertEqual(t.player("auto"), "ffmpeg")
        self.assertIsNone(t.player("window"))
        self.assertEqual(t.missing("window"), "mpv")
        t = FakeTools(ytdlp=None, mpv=None, ffmpeg=None)
        self.assertEqual(t.missing("auto"), "yt-dlp and mpv")

    def test_a_program_set_in_settings(self):
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "my-mpv")
            with open(exe, "w") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(exe, 0o755)
            self.assertEqual(LV.find_program("mpv", exe), exe)
            self.assertIsNone(LV.find_program("mpv", os.path.join(d, "not-there")))

    def test_ffmpeg_sound(self):
        listing = (" DE alsa            ALSA audio output\n  E pulse           Pulse audio output\n"
                   " D  lavfi           Libavfilter virtual input device\n")
        outs = LV.ffmpeg_outputs(listing)
        self.assertEqual(outs, {"alsa", "pulse"})
        with mock.patch.object(osdeps, "WINDOWS", False), mock.patch.object(osdeps, "MACOS", False), \
                mock.patch.object(osdeps, "LINUX", True):
            self.assertEqual(LV.sound_device(outs)[:2], ["-f", "pulse"])
            self.assertEqual(LV.sound_device({"alsa"}), ["-f", "alsa", "default"])
        with mock.patch.object(osdeps, "WINDOWS", True), mock.patch.object(osdeps, "MACOS", False), \
                mock.patch.object(osdeps, "LINUX", False):
            self.assertIsNone(LV.sound_device({"sdl2"}))

    def test_the_players_commands(self):
        tools = FakeTools(ffmpeg="/x/ffmpeg", sound=["-f", "pulse", "-name", "skydrop", "live stream"])
        st = LV.parse_ytdlp(json.dumps(YTDLP_LIVE))
        mpv = LV.MpvPictures(tools, st, {}, None, None)
        mpv.size, mpv.fps = (640, 360), 12
        args = mpv.command_for(80, False)
        for a in ("--vo=kitty", "--vo-kitty-width=640", "--vo-kitty-height=360", "--vf=fps=12", "--volume=80",
                  "--mute=no", "--no-terminal", "--ytdl=no", "--user-agent=Mozilla/5.0 test"):
            self.assertIn(a, args)
        self.assertIn("--http-header-fields-append=Referer: https://www.youtube.com/", args)
        self.assertEqual(args[-2:], ["--", YTDLP_LIVE["url"]])
        mpv.ipc.close()
        ff = LV.FfmpegPictures(tools, st, {}, None, None)
        ff.size, ff.fps = (320, 180), 8
        args = ff.command_for(100, False)
        self.assertLess(args.index("-user_agent"), args.index("-i"))
        self.assertIn("rgb24", args)
        self.assertIn("pulse", args)
        self.assertNotIn("pulse", ff.command_for(100, True))                 # muted: no sound at all
        win = LV.MpvWindow(tools, st, {}, None, None)
        win.size, win.where = (512, 288), (20, 40)
        args = win.command_for(100, True)
        self.assertIn("--geometry=512x288+20+40", args)
        self.assertIn("--ontop", args)
        self.assertIn("--mute=yes", args)
        win.ipc.close()


# ---------------------------------------------------------------------------- mpv's pictures
class TestKittyReader(unittest.TestCase):
    def test_pictures_in_pieces(self):
        got = []
        r = LV.KittyReader(lambda w, h, mode, data: got.append((w, h, mode, data)))
        one, px1 = kitty_frame(64, 36, (200, 10, 10), piece=1000)
        two, px2 = kitty_frame(64, 36, (10, 200, 10), fmt=32, piece=777)
        stream = one + b"\x1b[2J" + two
        for k in range(0, len(stream), 333):            # the pipe hands it over in any pieces
            r.feed(stream[k:k + 333])
        self.assertEqual([(g[0], g[1], g[2]) for g in got], [(64, 36, "RGB"), (64, 36, "RGBA")])
        self.assertEqual(got[0][3], px1)
        self.assertEqual(got[1][3], px2)
        self.assertLess(len(r.buf), 4)

    def test_bad_pictures_are_passed_over(self):
        got = []
        r = LV.KittyReader(lambda *a: got.append(a))
        r.feed(b"\x1b_Ga=T,f=24,s=4,v=4,m=0;" + base64.b64encode(b"\x00" * 10) + b"\x1b\\")   # too few pixels
        r.feed(b"\x1b_Ga=T,f=100,s=4,v=4,m=0;AAAA\x1b\\")                                        # PNG
        r.feed(b"\x1b_Ga=T,f=24,s=x,v=4,m=0;AAAA\x1b\\")
        r.feed(b"\x1b_Gm=0;AAAA\x1b\\")                                                         # no picture begun
        r.feed(b"\x1b_Ga=T,t=s,f=24,s=1,v=1,m=0;AAAA\x1b\\")                                    # shared memory
        self.assertEqual(got, [])
        frame, _px = kitty_frame(2, 2)
        r.feed(frame)
        self.assertEqual(len(got), 1)


# ---------------------------------------------------------------------------- one opening, step by step
class TestTheSteps(unittest.TestCase):
    def test_live_plays(self):
        woke = []
        lv = stream_for()
        lv.notify = lambda: woke.append(1)
        self.assertEqual(lv.state, "starting")
        p = FakePlayer.made[-1]
        self.assertEqual(p.started_with, (LV.PIXEL_SIZE["pixels"], 12, 100, False))
        self.assertEqual(p.stream["url"], YTDLP_LIVE["url"])
        self.assertEqual(lv.info.title, "Tornado Warnings & Storms Tonight")       # the page's title stays
        look = lv.look
        p.on_picture(4, 2, "RGB", b"\x01" * 24)
        self.assertEqual(lv.state, "playing")
        self.assertGreater(lv.look, look)
        look, ver = lv.look, lv.version
        p.on_picture(4, 2, "RGB", b"\x02" * 24)
        self.assertEqual(lv.look, look)                      # a new picture alone: what it says is the same
        self.assertGreater(lv.version, ver)
        self.assertEqual(lv.picture()[0], 2)
        self.assertTrue(woke)
        lv.close(wait=True)
        self.assertTrue(p.stopped)
        self.assertIsNone(lv.player)
        p.on_picture(4, 2, "RGB", b"\x03" * 24)              # after closing, nothing more
        self.assertEqual(lv.picture()[0], 2)

    def test_offline(self):
        lv = stream_for(page=OFF_PAGE)
        self.assertEqual(lv.state, "offline")
        self.assertEqual(FakePlayer.made, [])
        lv = stream_for(page=UPCOMING_PAGE)
        self.assertEqual((lv.state, lv.message), ("offline", "upcoming"))

    def test_yt_dlp_says_its_offline(self):
        err = "ERROR: [youtube:tab] @SomeOne: The channel is not currently live."
        lv = stream_for(page=SIGN_IN_PAGE, ytdlp=(1, "", err))
        self.assertEqual(lv.state, "offline")
        self.assertIs(lv.info.live, False)

    def test_yt_dlp_fails(self):
        lv = stream_for(ytdlp=(1, "", "ERROR: [youtube] AbCdEfGhIjK: Sign in to confirm you're not a bot."))
        self.assertEqual(lv.state, "error")
        self.assertIn("not a bot", lv.message)
        lines = [t for t, _s in LV.status_lines(lv, Fmt("imperial", None))]
        self.assertIn("A new yt-dlp fixes most of these (yt-dlp -U).", lines)
        lv = stream_for(ytdlp=(None, "", "took longer than 90 s"))
        self.assertEqual(lv.state, "error")
        lv = stream_for(ytdlp=(0, "not json", ""))
        self.assertEqual(lv.state, "error")

    def test_the_page_doesnt_load(self):
        lv = stream_for(page=OSError("no network"))
        self.assertEqual(lv.state, "starting")              # yt-dlp is asked anyway
        self.assertIn("didn't load", lv.info.note)

    def test_programs_missing(self):
        lv = stream_for(tools=FakeTools(ytdlp=None, mpv=None))
        self.assertEqual((lv.state, lv.message), ("needs", "yt-dlp and mpv"))
        lines = [t for t, _s in LV.status_lines(lv, Fmt("imperial", None))]
        self.assertEqual(lines[0], "To watch here, install yt-dlp and mpv.")

    def test_browser_setting(self):
        with mock.patch.object(osdeps, "open_url", lambda url: True):
            lv = stream_for({"live_play": "browser"})
        self.assertEqual(lv.state, "browser")

    def test_the_window_player(self):
        FakePlayer.made = []
        lv = stream_for({"live_play": "window", "live_size": "large"})
        self.assertEqual(lv.state, "window")
        self.assertEqual(FakePlayer.made[-1].started_with[0], (640, 360))   # half of 1280 x 720

    def test_settings_read(self):
        lv = LV.LiveStream({"live_fps": "99", "live_volume": "-5", "live_quality": "700", "live_play": "x"}, None)
        self.assertEqual((lv.fps(), lv.volume_setting(), lv.quality(), lv.play_in()), (30, 0, 720, "auto"))
        lv = LV.LiveStream({"live_fps": "abc", "live_volume": None, "live_quality": "?"}, None)
        self.assertEqual((lv.fps(), lv.volume_setting(), lv.quality()), (12, 100, 480))
        lv = LV.LiveStream({"live_channel": "@Another"}, None)
        self.assertEqual(lv.channel(), "https://www.youtube.com/@Another/live")
        self.assertIn("the channel's", lv.message)

    def test_a_crash_in_a_step_is_an_error(self):
        lv = LV.LiveStream({}, lambda url: LIVE_PAGE.encode(), tools=FakeTools())
        with mock.patch.object(LV, "_run", mock.Mock(side_effect=RuntimeError("boom"))):
            lv._run()
        self.assertEqual(lv.state, "error")
        self.assertIn("boom", lv.message)

    def test_mute_and_quiet(self):
        lv = stream_for()
        p = FakePlayer.made[-1]
        lv.player = p
        self.assertTrue(lv.toggle_mute())
        self.assertEqual(p.mutes, [True])
        lv.duck(True)                                          # already quiet: nothing to send
        self.assertEqual(p.mutes, [True])
        self.assertFalse(lv.toggle_mute())                     # unmuted, but still quiet while ducked
        self.assertEqual(p.mutes, [True])
        lv.duck(False)
        self.assertEqual(p.mutes, [True, False])
        lv.duck(True)
        self.assertEqual(p.mutes, [True, False, True])
        lv.set_volume(40)
        self.assertEqual(p.volumes, [40])
        self.assertEqual(LV.buttons(lv)[0], ("Mute", "mute"))
        lv.toggle_mute()
        self.assertEqual(LV.buttons(lv)[0], ("Sound", "mute"))
        p.can_mute = False
        self.assertEqual([a for _l, a in LV.buttons(lv)], ["browser", "close"])

    def test_the_player_stops_by_itself(self):
        lv = stream_for()
        p = FakePlayer.made[-1]
        p.on_exit("Failed to open the stream.")
        self.assertEqual((lv.state, lv.message), ("ended", "Failed to open the stream."))
        self.assertIsNone(lv.player)

    def test_opening_runs_in_the_background(self):
        gate = threading.Event()

        def fetch(url):
            gate.wait(2)
            return OFF_PAGE.encode()
        lv = LV.LiveStream({}, fetch, tools=FakeTools()).open((320, 180))
        self.assertEqual(lv.state, "looking")                  # open() came straight back
        gate.set()
        self.assertTrue(wait_for(lambda: lv.state == "offline"))
        self.assertEqual(lv.size, (320, 180))


# ---------------------------------------------------------------------------- what the pop-up says and shows
class TestThePopUp(unittest.TestCase):
    def live(self, state="playing", page=LIVE_PAGE):
        lv = LV.LiveStream({}, None)
        lv.info = LV.parse_page(page)
        lv.state = state
        lv.player = FakePlayer(None, {}, {}, None, None)
        return lv

    def test_its_size(self):
        bw, bh, vr = LV.card_size(193, 2, 50, (9, 18), 0.40)
        self.assertEqual((bw, bh, vr), (77, 24, 21))
        self.assertAlmostEqual((bw - 4) * 9 / (vr * 18), 16 / 9, delta=0.06)    # the picture is 16:9
        bw, bh, vr = LV.card_size(110, 2, 37, (9, 18), 0.40)
        self.assertEqual(bw, 44)
        self.assertLessEqual(bh, 35)
        self.assertEqual(LV.card_size(60, 2, 12, (9, 18), 0.30), (LV.MIN_WIDTH, 10, 7))   # short: no taller
        self.assertEqual(LV.card_size(100, 0, 30, None, 0.5)[0], 50)

    def test_every_line_is_its_width(self):
        F = Fmt("imperial", None)
        for state in ("looking", "offline", "needs", "resolving", "starting", "playing", "window", "ended", "error",
                      "browser"):
            for bw in (30, 44, 77, 96):
                for asc in (False, True):
                    lv = self.live(state)
                    lv.message = {"needs": "yt-dlp and mpv", "ended": "x" * 300, "error": "yt-dlp: no"}.get(state, "")
                    vr = 8
                    video = None
                    if state == "playing":
                        video = [[("#" * (bw - 4), "text")] for _ in range(vr)]
                    lines, hits = LV.text_card(lv, F, bw, vr, video, asc)
                    self.assertEqual(len(lines), vr + 3, (state, bw))
                    for ln in lines:
                        self.assertEqual(seglen(ln), bw, (state, bw, asc, text(ln)))
                        if asc:
                            self.assertTrue(text(ln).isascii(), text(ln))
                    for row, c0, c1, action in hits:
                        self.assertEqual(row, vr + 1)
                        label = text(lines[row])[c0:c1].strip()
                        self.assertEqual(label.lower(), {"mute": "mute", "browser": "browser",
                                                         "close": "close"}[action], (state, bw))

    def test_the_title_bar(self):
        lv = self.live()
        F = Fmt("imperial", None)
        F.tz = None
        chip, style, who, since, keys = LV.head_parts(lv, F)
        self.assertEqual((chip, style, who, keys), ("● LIVE", "alert", "Test Channel", "& closes"))
        self.assertTrue(since.startswith("since "))
        self.assertEqual(LV.head_parts(lv, F, True)[0], "LIVE")
        lv.info = LV.parse_page(OFF_PAGE)
        self.assertEqual(LV.head_parts(lv, F)[:3], ("OFF AIR", "chipopt", "Ryan Hall, Y'all"))
        lv.info = LV.LiveInfo()
        self.assertEqual(LV.head_parts(lv, F)[0], "LIVE STREAM")

    def test_narrow_buttons_go_mute_first(self):
        btns = [("Mute", "mute"), ("Browser", "browser"), ("Close", "close")]
        title, out = LV.caption_layout(60, "A title", btns)
        self.assertEqual([a for _l, a, _s, _e in out], ["mute", "browser", "close"])
        self.assertEqual(out[-1][3], 60)                                  # flush with the right edge
        title, out = LV.caption_layout(17, "A title", btns)
        self.assertEqual([a for _l, a, _s, _e in out], ["browser", "close"])
        self.assertEqual(title, "")
        title, out = LV.caption_layout(16, "A title", btns)
        self.assertEqual([a for _l, a, _s, _e in out], ["close"])
        self.assertEqual(title, "A title")
        title, out = LV.caption_layout(8, "A title", btns)
        self.assertEqual([a for _l, a, _s, _e in out], ["close"])

    @unittest.skipUnless(HAVE_PIL, "Pillow")
    def test_fit_keeps_the_shape(self):
        from PIL import Image
        img = Image.new("RGB", (160, 90), (255, 0, 0))
        out = LV.fit(img, (200, 200))                       # square pixels: bars above and below
        self.assertEqual(out.size, (200, 200))
        self.assertEqual(out.getpixel((100, 5)), (0, 0, 0))
        self.assertEqual(out.getpixel((100, 100)), (255, 0, 0))
        out = LV.fit(img, (80, 30), (2, 3), (9, 18))        # sextants in 9 x 18 cells: 4.5 x 6 a pixel
        bbox = out.getbbox()
        w_px, h_px = (bbox[2] - bbox[0]) * 4.5, (bbox[3] - bbox[1]) * 6
        self.assertAlmostEqual(w_px / h_px, 16 / 9, delta=0.15)
        self.assertIs(LV.fit(img, (160, 90)), img)

    @unittest.skipUnless(HAVE_PIL, "Pillow")
    def test_the_picture(self):
        from PIL import Image
        lv = self.live()
        theme = Theme("weatherstar", None)
        F = Fmt("imperial", None)
        bw, vr = 44, 11
        w, h = bw * 9, (vr + 3) * 18
        frame = Image.new("RGB", (320, 180), (0, 200, 0))
        img = LV.picture_card(lv, F, theme, w, h, bw, vr, frame)
        self.assertEqual(img.size, (w, h))
        self.assertEqual(img.getpixel((w // 2, (1 + vr // 2) * 18)), (0, 200, 0))    # the stream in its place
        self.assertEqual(img.getpixel((1, 1)), tuple(theme.pal.get("card_bg") or theme.spec("panel")[1]))
        again = LV.picture_card(lv, F, theme, w, h, bw, vr, frame)
        self.assertEqual(again.tobytes(), img.tobytes())
        lv.state, lv.message = "starting", "Starting the stream…"
        words = LV.picture_card(lv, F, theme, w, h, bw, vr, None)
        self.assertNotEqual(words.getpixel((w // 2, (1 + vr // 2) * 18)), (0, 200, 0))
        for name in ("weatherstar", "midnight", "retro8s", "star4000", "magnetic"):
            LV.picture_card(lv, F, Theme(name, None), w, h, bw, vr, frame)
        pic = (1, 4, 2, "RGBA", bytes([1, 2, 3, 255]) * 8)
        self.assertEqual(LV.picture_of(pic).mode, "RGB")


# ---------------------------------------------------------------------------- over the screen's pictures
class Spec:
    def __init__(self, cols, rows, overlay=False):
        self.cols, self.rows, self.overlay, self.key = cols, rows, overlay, ("k", cols, rows, overlay)


class TestOverThePictures(unittest.TestCase):
    def frame(self, popup=True, text_over=None):
        c = CV.Canvas(60, 20)
        reg = types.SimpleNamespace(current={"radar": Spec(40, 16)})
        for r in range(16):
            c.put(2 + r, 0, [(" " * 40, ("@img", "radar", r, "text"))])
        if popup:
            reg.current["live"] = Spec(20, 8, True)
            for r in range(8):
                c.put(2 + r, 0, [(" " * 20, ("@img", "live", r, "text"))])
        if text_over:
            c.put(*text_over)
        return c, reg

    def test_the_radar_stays_under_the_pop_up(self):
        c, reg = self.frame()
        got = c.placements(reg)
        self.assertEqual([p[0] for p in got], ["radar", "live"])          # the pop-up last, on top
        self.assertEqual(got[1], ("live", 2, 0, 20, 8))

    def test_text_over_the_pop_up_hides_it(self):
        c, reg = self.frame(text_over=(4, 5, [("a card", "text")]))
        got = [p[0] for p in c.placements(reg)]
        self.assertNotIn("live", got)
        self.assertNotIn("radar", got)                    # as before 4.4.0: text over a picture hides it

    def test_text_over_the_radar_elsewhere_still_hides_the_radar(self):
        c, reg = self.frame(text_over=(15, 30, [("x", "text")]))
        self.assertEqual([p[0] for p in c.placements(reg)], ["live"])

    def test_without_a_pop_up_nothing_changes(self):
        c, reg = self.frame(popup=False)
        self.assertEqual(c.placements(reg), [("radar", 2, 0, 40, 16)])

    @unittest.skipUnless(HAVE_PIL, "Pillow")
    def test_kitty_takes_two_ids_in_turn(self):
        from PIL import Image
        layer = CV._KittyLayer()
        reg = CV.ImageRegistry()
        reg.mode = "kitty"
        colors = iter([(255, 0, 0), (0, 255, 0), (0, 0, 255)])

        def build(kind, w, h):
            return Image.new("RGB", (w, h), next(colors))
        ids = []
        for n in range(3):
            reg.begin_frame()
            reg.block("live", ("live", n), 4, 2, build, overlay=True)
            out = []
            layer.update([("live", 2, 0, 4, 2)], reg, (10, 20), out)
            s = "".join(out)
            iid = int(re.search(r"a=p,i=(\d+)", s).group(1)) if "a=p" in s else None
            self.assertIn("z=1", s)
            ids.append(iid)
            if n:
                self.assertRegex(s, r"a=d,d=i,i=%d" % ids[n - 1])           # the last one taken away
        self.assertEqual(ids, [500, 501, 500])
        self.assertEqual(reg.pix_cache, {})                                 # kept out of the caches
        out = []
        reg.begin_frame()
        reg.block("live", ("live", 2), 4, 2, build, overlay=True)
        layer.update([("live", 2, 0, 4, 2)], reg, (10, 20), out)
        self.assertEqual(out, [])                                           # the same picture: nothing sent

    @unittest.skipUnless(HAVE_PIL, "Pillow")
    def test_sixel_draws_it_again_over_a_new_picture(self):
        from PIL import Image
        layer = CV._SixelLayer()
        layer.encode = lambda img, cols, rows: f"<sixel {img.getpixel((0, 0))}>"
        reg = CV.ImageRegistry()
        reg.mode = "sixel"

        def frame(radar_key):
            reg.begin_frame()
            reg.block("radar", radar_key, 10, 6, lambda k, w, h: Image.new("RGB", (w, h), (9, 9, 9)))
            reg.block("live", ("live", 1), 4, 2, lambda k, w, h: Image.new("RGB", (w, h), (200, 0, 0)), overlay=True)
            out = []
            layer.update([("radar", 2, 0, 10, 6), ("live", 2, 0, 4, 2)], reg, (2, 3), out)
            return "".join(out)
        first = frame("r1")
        self.assertIn("(200, 0, 0)", first)
        self.assertEqual(frame("r1"), "")                       # nothing new
        again = frame("r2")                                     # a new radar picture under it
        self.assertLess(again.index("(9, 9, 9)"), again.index("(200, 0, 0)"))


# ---------------------------------------------------------------------------- the app: keys, drawing, mouse
class FakeLive:
    """The app's view of a LiveStream, set by hand."""
    def __init__(self, cfg, fetch, notify=None):
        self.cfg, self.fetch, self.notify = cfg, fetch, notify
        self.state, self.message = "playing", ""
        self.info = LV.parse_page(LIVE_PAGE)
        self.player = FakePlayer(None, {}, {}, None, None)
        self.version = self.look = 1
        self.muted = self.ducked = False
        self.closed = False
        self.opened_with = None
        self.pic = None
        self.ducks = []

    def open(self, size=None):
        self.opened_with = size
        return self

    def close(self, wait=False):
        self.closed = True

    def picture(self):
        return self.pic

    def toggle_mute(self):
        self.muted = not self.muted
        return self.muted

    def duck(self, on):
        self.ducks.append(on)

    def fps(self):
        return 12

    def link(self):
        return self.info.watch_url

    def channel(self):
        return LV.CHANNEL

    def waiting_long(self):
        return False

    def set_volume(self, v):
        pass

    def volume_setting(self):
        return 100


def bare_app(mode="kitty", screen="now"):
    """Enough of the app for the pop-up's keys, drawing and clicks."""
    a = AP.App.__new__(AP.App)
    a.idx = AP.SCREEN_IDX[screen]
    a.local8s, a.prompt, a.card, a.guide, a.help, a.alarm = None, None, None, None, False, None
    a.settings = types.SimpleNamespace(capturing=False, card=None, crt_key=lambda k: False, nav_key=lambda k: False)
    a.renderer = types.SimpleNamespace(crt=types.SimpleNamespace(on=False))
    a.speech = types.SimpleNamespace(active=False, stop=lambda: None)
    a.cfg = dict(DEFAULTS)
    a.flashes = []
    a.flash = lambda msg, secs=3.5: a.flashes.append(msg)
    a.term = types.SimpleNamespace(size=lambda: (193, 53, 0, 0), cell_px=lambda: (9, 18), wake=lambda: None)
    a.images = CV.ImageRegistry()
    a.images.mode = mode
    a.images.cell_fn = lambda: (9, 18)
    a.gmode = "ascii" if mode == "ascii" else ("blocks" if mode == "blocks" else mode)
    a.theme = Theme("weatherstar", None)
    a.fmt = Fmt("imperial", None)
    a.layout = {}
    a.radar_state, a.maps_state, a.scen_state = {"hover": (1, 2)}, {}, {}
    a.sb_drag = None
    a.ring_off = (0, 0)
    a.store = types.SimpleNamespace(http=types.SimpleNamespace(fetch=lambda url, **kw: LIVE_PAGE.encode()))
    return a


class TestTheApp(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(LV, "LiveStream", FakeLive)
        p.start()
        self.addCleanup(p.stop)

    def test_the_key_opens_and_closes_it_on_every_screen(self):
        for screen in ("now", "radar", "maps", "scenarios", "settings", "alerts"):
            a = bare_app(screen=screen)
            a.radar_keymap = lambda: {}
            a.radar_key = a.maps_key = a.scen_key = lambda k: False
            self.assertTrue(a._on_event("&"), screen)
            self.assertIsInstance(a.live, FakeLive, screen)
            self.assertEqual(a.live.opened_with[0] % 2, 0)
            lv = a.live
            self.assertTrue(a._on_event("&"))
            self.assertIsNone(a.live)
            self.assertTrue(lv.closed)

    def test_the_mute_key(self):
        a = bare_app()
        self.assertFalse(a.live_key("|"))                     # nothing open: the key isn't used
        a.open_live()
        self.assertTrue(a.live_key("|"))
        self.assertTrue(a.live.muted)
        self.assertIn("muted", a.flashes[-1])
        a.live_key("|")
        self.assertIn("sound on", a.flashes[-1])
        a.live.player = None
        a.live_key("|")
        self.assertEqual(a.flashes[-1], "Nothing to mute yet")

    def test_local_on_the_8s_lets_it_through(self):
        a = bare_app()
        a.local8s = object()
        a.local8s_key = lambda k: self.fail("Local on the 8s took &")
        self.assertTrue(a._on_event("&"))
        self.assertIsNotNone(a.live)

    def test_browser_setting_opens_the_browser(self):
        a = bare_app()
        a.cfg["live_play"] = "browser"
        with mock.patch.object(osdeps, "open_url", lambda url: url == LV.CHANNEL):
            a.open_live()
        self.assertIsNone(a.live)
        self.assertIn("web browser", a.flashes[-1])

    def draw(self, a, W=193, top=2, bottom=50):
        c = CV.Canvas(W, 53)
        a.images.begin_frame()
        a.draw_live(c, top, bottom, W)
        return c

    def test_pixels_one_picture_over_the_corner(self):
        a = bare_app("kitty")
        a.open_live()
        c = self.draw(a)
        y0, x0, bw, bh, hits = a.layout["live"]
        self.assertEqual((y0, x0, bw, bh), (2, 0, 77, 24))
        spec = a.images.current["live"]
        self.assertTrue(spec.overlay)
        self.assertEqual(c.placements(a.images), [("live", 2, 0, 77, 24)])
        self.assertEqual([h[3] for h in hits], ["mute", "browser", "close"])

    @unittest.skipUnless(HAVE_PIL, "Pillow")
    def test_text_the_stream_in_block_art(self):
        for mode, art in (("blocks", "sextants"), ("blocks", "halves"), ("ascii", "halves")):
            a = bare_app(mode)
            a.images.art = art
            a.open_live()
            a.live.pic = (1, 32, 18, "RGB", bytes([0, 200, 0]) * (32 * 18))
            c = self.draw(a)
            y0, x0, bw, bh, hits = a.layout["live"]
            row = "".join(c.chars[y0 + bh // 2][x0:x0 + bw])
            self.assertTrue(row.startswith("│" if mode != "ascii" else "|"), (mode, row))
            if mode == "ascii":
                self.assertTrue(all(ch.isascii() for r in c.chars for ch in r), mode)
            first = a.live_text
            self.draw(a)
            self.assertIs(a.live_text, first)                  # the same picture isn't drawn again
            a.live.pic = (2, 32, 18, "RGB", bytes([0, 0, 200]) * (32 * 18))
            a.live_shown = None
            self.draw(a)
            self.assertIsNot(a.live_text, first)

    def test_under_the_acknowledged_warning_bar(self):
        a = bare_app("kitty")
        a.cfg["alert_ticker"] = "off"
        a.alarm = {"kind": "tornado", "ack": True}
        a.open_live()
        self.draw(a)
        self.assertEqual(a.layout["live"][0], 3)
        a.cfg["alert_ticker"] = "on"
        self.draw(a)
        self.assertEqual(a.layout["live"][0], 2)

    def test_no_room_no_pop_up(self):
        a = bare_app("kitty")
        a.open_live()
        self.draw(a, W=80, top=2, bottom=5)
        self.assertNotIn("live", a.layout)

    def test_clicks(self):
        a = bare_app("kitty", "radar")
        a.open_live()
        self.draw(a)
        y0, x0, bw, bh, hits = a.layout["live"]
        row, c0, c1, _act = [h for h in hits if h[3] == "mute"][0]
        self.assertTrue(a.live_mouse(Mouse("press", 0, x0 + c0, y0 + row)))
        self.assertTrue(a.live.muted)
        self.assertTrue(a.live_mouse(Mouse("press", 0, 5, y0 + 4)))            # the picture: nothing under it
        self.assertTrue(a.live_mouse(Mouse("wheel_up", 0, 5, y0 + 4)))
        self.assertTrue(a.live_mouse(Mouse("move", 0, 5, y0 + 4)))             # the radar's hover readout goes
        self.assertIsNone(a.radar_state["hover"])
        self.assertIsNone(a.live_mouse(Mouse("move", 0, 6, y0 + 4)))
        self.assertIs(a.live_mouse(Mouse("press", 0, x0 + bw + 3, y0 + 4)), False)   # beside it: not its
        with mock.patch.object(osdeps, "open_url", lambda url: True):
            row, c0, c1, _act = [h for h in hits if h[3] == "browser"][0]
            a.live_mouse(Mouse("press", 0, x0 + c1 - 1, y0 + row))
        self.assertIsNone(a.live)                                               # in the browser now
        a.open_live()
        self.draw(a)
        row, c0, c1, _act = [h for h in a.layout["live"][4] if h[3] == "close"][0]
        a.live_mouse(Mouse("press", 0, x0 + c0 + 1, y0 + row))
        self.assertIsNone(a.live)
        self.assertNotIn("live", a.layout)

    def test_pictures_wait_while_drawing_is_slow(self):
        a = bare_app("sixel")
        a.open_live()
        a.live.pic = (1, 4, 2, "RGB", b"\x00" * 24)
        self.assertEqual(a.live_picture(a.live)[0], 1)
        a.live_cost = 0.2                                     # a sixel picture took 0.2 s
        a.live.pic = (2, 4, 2, "RGB", b"\x00" * 24)
        self.assertEqual(a.live_picture(a.live)[0], 1)        # within 0.6 s: the last one stays
        a.live_shown = (a.live_shown[0], a.live_shown[1] - 1.0, False, 0.0)
        self.assertEqual(a.live_picture(a.live)[0], 2)
        a.live_cost = 0.0
        a.live.pic = (3, 4, 2, "RGB", b"\x00" * 24)
        a.live_shown = (a.live_shown[0], a.live_shown[1] - 0.07, False, 0.0)
        self.assertEqual(a.live_picture(a.live)[0], 3)        # quick to draw: every picture

    def test_the_frame_size_asked_for(self):
        a = bare_app("kitty")
        w, h = a.live_frame_size()
        self.assertEqual((w % 2, h % 2), (0, 0))
        self.assertAlmostEqual(w / h, 16 / 9, delta=0.1)
        self.assertLessEqual(w, 1280)
        a.images.mode = "blocks"
        self.assertEqual(a.live_frame_size(), LV.PIXEL_SIZE["text"])

    def test_the_status_line_names_the_key(self):
        a = bare_app()
        a.flash_until, a.more = 0, None
        a.badges = lambda: []
        c = CV.Canvas(193, 3)
        with mock.patch.object(AP, "LOG", []):
            a.status(c, 193, 0)
        self.assertIn("& live", "".join(c.chars[0]))


# ---------------------------------------------------------------------------- Settings and the command line
class TestSettings(unittest.TestCase):
    def test_the_section(self):
        keys = [f[1] for f in ST.FIELDS if f[0] == "fld" and f[1].startswith("live_")]
        self.assertEqual(set(keys), ST.LIVE_KEYS)
        for k in keys:
            self.assertIn(k, DEFAULTS)
        self.assertIn(("sec", "Live stream"), ST.FIELDS)
        self.assertIn("Live stream", ST.SECTION_HELP)
        texts = {f[1]: f[-1] for f in ST.FIELDS if f[0] == "fld"}
        self.assertIn("@RyanHallYall", texts["live_channel"])
        self.assertIn("| mutes it", texts["live_volume"])
        self.assertEqual(DEFAULTS["live_channel"], "")
        self.assertEqual(DEFAULTS["live_play"], "auto")

    def test_values(self):
        item = ST.FIELD_BY_KEY["live_quality"]
        self.assertEqual(ST.parse_field(item, "720"), (720, None))
        self.assertEqual(ST.parse_field(item, "nonsense"), (360, None))
        self.assertEqual(ST.parse_field(ST.FIELD_BY_KEY["live_fps"], "40")[0], None)
        self.assertEqual(ST.parse_field(ST.FIELD_BY_KEY["live_channel"], " @Someone "), ("@Someone", None))

    def test_saved_values_dont_count_as_changes(self):
        for k in ST.LIVE_KEYS:
            item = ST.FIELD_BY_KEY[k]
            val, err = ST.parse_field(item, ST.as_text(DEFAULTS[k]))
            self.assertIsNone(err, k)
            self.assertEqual(val, DEFAULTS[k], k)               # saving untouched restarts nothing


class TestCommandLine(unittest.TestCase):
    def test_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"COLUMNS": "100"}), \
                self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("--live", out.getvalue())

    def test_print_live(self):
        tools = FakeTools()
        with mock.patch.object(LV, "Tools", lambda cfg: tools):
            text_ = LV.print_live({}, lambda url: LIVE_PAGE.encode())
        lines = text_.splitlines()
        self.assertTrue(lines[0].startswith("Test Channel: LIVE since "), lines[0])
        self.assertEqual(lines[1], "Tornado Warnings & Storms Tonight")
        self.assertEqual(lines[2], "https://www.youtube.com/watch?v=AbCdEfGhIjK")
        self.assertIn("Plays with mpv, in the pop-up", text_)
        with mock.patch.object(LV, "Tools", lambda cfg: FakeTools(ytdlp=None, mpv=None)):
            text_ = LV.print_live({}, lambda url: OFF_PAGE.encode())
        self.assertIn("not live right now", text_)
        self.assertIn("install yt-dlp and mpv", text_)

        def broken(url):
            raise OSError("no network")
        with mock.patch.object(LV, "Tools", lambda cfg: tools):
            self.assertIn("couldn't tell", LV.print_live({}, broken))

    def test_the_flag_runs_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(LV, "print_live", lambda cfg, fetch: "checked"):
            self.assertEqual(cli.main(["--live"]), 0)
        self.assertEqual(out.getvalue().strip(), "checked")


class TestOpenUrl(unittest.TestCase):
    def test_only_web_addresses(self):
        for bad in ("", None, "file:///etc/passwd", "javascript:alert(1)", "-rf"):
            self.assertFalse(osdeps.open_url(bad))

    def test_it_runs_the_desktops_opener(self):
        calls = []
        with mock.patch.object(osdeps, "WINDOWS", False), mock.patch.object(osdeps, "MACOS", False), \
                mock.patch.object(osdeps.shutil, "which", lambda n: "/usr/bin/" + n if n == "xdg-open" else None), \
                mock.patch.object(osdeps.subprocess, "Popen", lambda args, **kw: calls.append(args)):
            self.assertTrue(osdeps.open_url("https://www.youtube.com/@RyanHallYall/live"))
        self.assertEqual(calls, [["/usr/bin/xdg-open", "https://www.youtube.com/@RyanHallYall/live"]])

    def test_program_folders(self):
        dirs = osdeps.program_dirs()
        self.assertTrue(dirs)
        self.assertTrue(any(d.endswith(os.path.join(".deno", "bin")) for d in dirs))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------- a clicked button blinks
from skydrop import radarcards as RC  # noqa: E402
from skydrop.term import KEY_ENTER  # noqa: E402
from skydrop.theme import THEMES, contrast  # noqa: E402

SIDE = {"radar": ("radar_state", "radar_side_click", "radar_mouse"),
        "maps": ("maps_state", "maps_side_click", "maps_mouse"),
        "scenarios": ("scen_state", "scen_side_click", "scen_mouse")}


def blink_app(screen="radar"):
    """The app on Radar, Maps or Scenarios with its toolbox at column 150, the body at row 2:
    the actions the clicks call are written down, not done."""
    a = bare_app(screen=screen)
    a.fscroll = [0] * len(AP.SCREENS)
    a.layout = {"body_top": 2, "side_x": 150}
    a.done = []
    a.radar_action = a.maps_action = a.scen_action = a.done.append
    a.settings.bump = lambda: None
    return a


def toolbox_canvas():
    """A toolbox row: a keycap, a gap, a chosen chip in a card and a meter segment."""
    cv = CV.Canvas(193, 53)
    cv.put(5, 160, [(" + ", "chipact"), (" ", "text"), (" Live ", ("onpanel", "chipsel")), ("█", ("rev", "good"))])
    return cv


class TwoRowCard(RC.ListCard):
    title = "Two rows"

    def rows(self):
        return [{"cells": [("first", "text")]}, {"cells": [("second", "text")]}]

    def keys(self, row):
        return [("enter", "pick", KEY_ENTER), ("d", "drop", "d")]


class TestTheBlink(unittest.TestCase):
    def test_a_click_in_the_toolbox_blinks_that_button_on_each_screen(self):
        for screen, (attr, side_click, _mouse) in SIDE.items():
            a = blink_app(screen)
            a.fscroll[a.idx] = 4                               # the toolbox scrolled down 4 rows
            getattr(a, attr)["_side_hits"] = [(7, 10, 13, "speed:+"), (8, 2, 8, "fold:map")]
            self.assertTrue(getattr(a, side_click)(Mouse("press", 0, 161, 2 + 7 - 4)), screen)
            self.assertEqual(a.done, ["speed:+"], screen)
            self.assertEqual(a.blink, {"idx": a.idx, "y": 5, "x0": 160, "x1": 163, "card": None, "until": None})
            a.blink = None
            getattr(a, side_click)(Mouse("press", 0, 150 + 20, 2 + 8 - 4))   # beside every button
            self.assertIsNone(a.blink, screen)
            self.assertEqual(a.done, ["speed:+"], screen)

    def test_a_click_on_the_bars_over_and_under_the_map_blinks_too(self):
        for screen, (_attr, _side, mouse) in SIDE.items():
            a = blink_app(screen)
            a.layout["toolbar_hits"] = [(45, 6, 9, "time:back"), (45, 25, 26, "frame:0")]
            self.assertTrue(getattr(a, mouse)(Mouse("press", 0, 7, 2 + 45)), screen)
            self.assertEqual(a.done, ["time:back"], screen)
            self.assertEqual((a.blink["y"], a.blink["x0"], a.blink["x1"], a.blink["card"]), (47, 6, 9, None), screen)

    def test_it_is_the_buttons_own_colors_swapped(self):
        a = blink_app()
        a.click_blink(5, 160, 170)
        cv = toolbox_canvas()
        a.draw_blink(cv)
        row = cv.styles[5]
        self.assertEqual(row[160:163], [("rev", "chipact")] * 3)
        self.assertEqual(row[163], ("rev", "text"))
        self.assertEqual(row[164:170], [("rev", ("onpanel", "chipsel"))] * 6)
        self.assertEqual(row[170], ("rev", "good"))             # past its end: as it was
        self.assertEqual(row[159], "text")
        self.assertEqual("".join(cv.chars[5][160:170]), " +   Live ")   # the letters stay
        for name in THEMES:                                        # each theme's own colors, swapped
            th = Theme(name, None)
            for st in ("chipsel", "chipopt", "chipact", "btnsel", "btnopt", "btnact", "btnval", "tgon", "tgonmk",
                       "keyhint", "tab", "tabon", "sel"):
                for inner in (st, ("onpanel", st)):
                    fg, bg, attrs = th.spec(("rev", inner))[:3]
                    self.assertEqual((fg, bg), tuple(th.spec(inner)[:2]), (name, inner))
                    self.assertEqual(attrs, "r")
                    self.assertGreaterEqual(contrast(fg, bg), 3.0, (name, inner))

    def test_a_reversed_cell_turns_the_other_way(self):
        a = blink_app()
        a.click_blink(5, 170, 171)
        cv = toolbox_canvas()
        a.draw_blink(cv)
        self.assertEqual(cv.styles[5][170], "good")              # a meter segment: drawn reversed already

    def test_it_blinks_once(self):
        a = blink_app()
        self.assertFalse(a.blink_on())
        self.assertIsNone(a.blink_end())
        a.click_blink(5, 160, 163)
        self.assertTrue(a.blink_on())                             # not drawn yet: still to come
        self.assertIsNone(a.blink_end())
        t0 = time.time()
        a.draw_blink(toolbox_canvas())
        end = a.blink_end()
        self.assertTrue(t0 + AP.BLINK_SECONDS <= end <= time.time() + AP.BLINK_SECONDS)
        self.assertTrue(0.1 <= AP.BLINK_SECONDS <= 0.3)
        self.assertTrue(a.blink_on(end - 0.01))
        self.assertFalse(a.blink_on(end))                         # the loop draws again then
        cv = toolbox_canvas()
        a.draw_blink(cv)
        self.assertEqual(cv.styles[5][160], ("rev", "chipact"))   # until then, each drawing has it
        a.blink["until"] = time.time() - 0.01
        cv = toolbox_canvas()
        a.draw_blink(cv)
        self.assertEqual(cv.styles[5][160], "chipact")
        self.assertIsNone(a.blink)
        self.assertFalse(a.blink_on())

    def test_a_picture_keeps_its_cells(self):
        a = blink_app()
        cv = toolbox_canvas()
        cv.put(5, 172, [("    ", ("@img", "swatch", 0, "text"))])
        a.click_blink(5, 160, 180)
        a.draw_blink(cv)
        self.assertEqual(cv.styles[5][172:176], ["text"] * 4)     # the picture stays shown
        self.assertEqual(cv.styles[5][176], ("rev", "text"))
        self.assertEqual(cv.styles[5][171], ("rev", "text"))

    def test_another_screen_or_local_on_the_8s_drops_it(self):
        a = blink_app("radar")
        a.click_blink(5, 160, 163)
        a.idx = AP.SCREEN_IDX["maps"]
        cv = toolbox_canvas()
        a.draw_blink(cv)
        self.assertEqual(cv.styles[5][160], "chipact")
        self.assertIsNone(a.blink)

    def test_it_is_drawn_under_the_pop_up_and_the_cards(self):
        import inspect
        code = inspect.getsource(AP.App.compose)
        body = code.index("self.draw_blink(canvas)")
        self.assertLess(code.index("self.draw_body(canvas, r, top, height, W)"), body)
        self.assertLess(code.index("self.status(canvas, W, H - 1)"), body)
        self.assertLess(body, code.index("self.draw_live(canvas, top, bottom, W)"))
        self.assertLess(code.index("card.draw(canvas, H, W)"), code.index("self.draw_blink(canvas, True, card)"))
        self.assertLess(code.index("self.local8s.draw(canvas, self.model, W, H)"), body)
        self.assertIn("self.blink = None", code[:body])          # Local on the 8s: none
        loop = inspect.getsource(AP.App._loop)
        self.assertIn("self.blink_on(now)", loop)                 # its end changes what's drawn
        self.assertIn("blink_end", loop)                          # and wakes the loop on time

    def test_a_radar_cards_keys_blink_over_the_card(self):
        a = blink_app("radar")
        card = TwoRowCard(a)
        a.card = card
        cv = CV.Canvas(193, 53)
        card.draw(cv, 53, 193)
        self.assertEqual(len(card.buttons), 4)                    # enter pick, d drop, / find, esc close
        y, x0, x1 = sorted(card.buttons, key=lambda b: b[1])[1]  # d drop
        self.assertEqual("".join(cv.chars[y][x0:x1]), "d drop")
        card.mouse(Mouse("press", 0, x0 + 1, y))
        self.assertIs(a.blink["card"], card)
        self.assertEqual((a.blink["y"], a.blink["x0"], a.blink["x1"]), (y, x0, x1))
        cv = CV.Canvas(193, 53)
        card.draw(cv, 53, 193)
        a.draw_blink(cv)                                          # the screen's own pass leaves it
        self.assertEqual(cv.styles[y][x0], "accent")
        a.draw_blink(cv, True, card)
        self.assertEqual(cv.styles[y][x0:x1], [("rev", "accent")] + [("rev", "dim")] * 5)
        a.draw_blink(CV.Canvas(193, 53), True, None)              # the card closed: so has its blink
        self.assertIsNone(a.blink)
        a.blink = None
        rows = [h for h in card.hits if (h[0], h[1], h[2]) not in card.buttons]
        self.assertTrue(rows)
        ry, rx0, _rx1, _act = rows[1]
        card.mouse(Mouse("press", 0, rx0 + 3, ry))                # a row: it's picked, the bar shows that
        self.assertIsNone(a.blink)
        self.assertEqual(card.cursor, 1)

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_a_buttons_outline_goes_while_it_blinks_and_comes_back(self):
        th = Theme("weatherstar", None)
        out = []
        lines = CV.Outlines()
        a = blink_app()

        def frame(blink):
            cv = toolbox_canvas()
            if blink:
                a.click_blink(5, 164, 170)
                a.draw_blink(cv)
            lines.update(cv, th, (9, 18), out)
            return set(lines.placed)

        before = frame(False)
        self.assertEqual({k[1] for k in before}, {160, 164})
        during = frame(True)
        self.assertEqual({k[1] for k in during}, {160})           # the chip drawn reversed: no outline
        self.assertEqual(frame(False), before)                    # and back as it was

    def test_the_texts_say_so(self):
        log = flat(read("CHANGELOG.md").split("## 4.3.1")[0])
        self.assertIn("whatever you click blinks once", log)
        self.assertIn("blinks once", flat(read("README.md")))
        self.assertIn("blinks once", " ".join(w for _k, w in AP.HELP))
        self.assertIn("blinks once", read("release", "release-notes.md"))
