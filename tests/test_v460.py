"""4.6.0: background music. Local on the 8s plays it and ~ plays or stops it on any screen:
skydrop's own four tracks (CC0, from OpenGameArt.org) or the music in your music folder.
Settings > Music, skydrop --music, the credits and licenses, and the release files that carry
the tracks.

Here: the tracks and what's said of them (their tags, credits, license, the .deb's copyright,
the size they add); your folder and the playlist; ID3 tags of every version; finding a player
on each system and each player's command line; Windows' own player through a fake MCI; the
music's thread, step by step with a fake player (it plays, moves on, pauses for an alarm,
goes quieter under the voice, fails, retries, finds no player or nothing to play); the app's
~ and what it asks of the music; Local on the 8s's hint; Settings; the command line; archives
that keep the tracks' bytes as they are; uninstall --purge keeping your music; the texts."""

import contextlib
import gzip
import io
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import types
import unittest
import zipfile
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli, credits, osdeps  # noqa: E402
from skydrop import app as AP  # noqa: E402
from skydrop import live as LV  # noqa: E402
from skydrop import music as MU  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402

import build_release as BR  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def cfg_with(**kw):
    c = dict(DEFAULTS)
    c.update(kw)
    return c


# ---------------------------------------------------------------------------- ID3 tags to test with
def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def id3(version, frames, flags=0):
    """An ID3v2 tag: frames are (id, data) or (id, data, format flags)."""
    body = b""
    for f in frames:
        fid, data = f[0], f[1]
        fmt = f[2] if len(f) > 2 else 0
        if version == 2:
            body += fid + len(data).to_bytes(3, "big") + data
        elif version == 3:
            body += fid + len(data).to_bytes(4, "big") + bytes([0, fmt]) + data
        else:
            body += fid + syncsafe(len(data)) + bytes([0, fmt]) + data
    return b"ID3" + bytes([version, 0, flags]) + syncsafe(len(body)) + body


def latin(s):
    return b"\x00" + s.encode("latin-1")


def utf16(s):
    return b"\x01" + s.encode("utf-16") + b"\x00\x00"


def utf8(s):
    return b"\x03" + s.encode("utf-8")


def id3v1(title, artist):
    return (b"TAG" + title.encode("latin-1").ljust(30, b"\0") + artist.encode("latin-1").ljust(30, b"\0")
            + b"\0" * 30 + b"1999" + b"\0" * 30 + b"\xff")


FRAME = b"\xff\xfb\x90\x64" + b"\0" * 413          # an MP3 frame's worth of bytes


class Folder:
    """A music folder made for a test, removed after."""

    def __init__(self, case):
        self.path = tempfile.mkdtemp(prefix="sd-music-")
        case.addCleanup(shutil.rmtree, self.path, True)

    def add(self, rel, data=FRAME):
        full = os.path.join(self.path, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(data)
        return full


# ---------------------------------------------------------------------------- the tracks
class TestTheTracks(unittest.TestCase):
    def test_each_is_there_and_its_tags_say_what_the_credits_do(self):
        for file, title, artist, page in MU.TRACKS:
            path = os.path.join(ROOT, "skydrop", "music", file)
            self.assertTrue(os.path.isfile(path), file)
            self.assertEqual(MU.tags(path), (title, artist), file)
            self.assertTrue(page.startswith("https://opengameart.org/content/"), page)
        self.assertEqual([t.title for t in MU.own_tracks()], [t[1] for t in MU.TRACKS])
        self.assertTrue(all(t.own for t in MU.own_tracks()))

    def test_nothing_else_in_the_folder(self):
        names = sorted(os.listdir(os.path.join(ROOT, "skydrop", "music")))
        self.assertEqual(names, sorted([t[0] for t in MU.TRACKS] + ["LICENSE-CC0.txt"]))

    def test_mp3s_at_44_1_khz_and_their_tags_hold_nothing_more(self):
        for file, title, artist, page in MU.TRACKS:
            with open(os.path.join(ROOT, "skydrop", "music", file), "rb") as fh:
                data = fh.read()
            self.assertEqual(data[:4], b"ID3\x03", file)                  # ID3v2.3, as written
            size = MU._syncsafe(data[6:10])
            tag, audio = data[10:10 + size], data[10 + size:]
            ids = []
            pos = 0
            while pos + 10 <= len(tag) and tag[pos:pos + 4].strip(b"\0"):
                n = int.from_bytes(tag[pos + 4:pos + 8], "big")
                ids.append((tag[pos:pos + 4], tag[pos + 10:pos + 10 + n]))
                pos += 10 + n
            # ffmpeg keeps the comment (the track's page) in a TXXX frame named "comment"
            self.assertEqual(sorted(i for i, _d in ids), [b"TALB", b"TCOP", b"TIT2", b"TPE1", b"TXXX"], file)
            said = b" ".join(d for _i, d in ids)
            for words in (title, artist, "skydrop", MU.LICENSE, page):
                self.assertIn(words.encode("latin-1"), said, file)
            # the first audio frame: MPEG-1 Layer III at 44.1 kHz
            self.assertEqual(audio[0], 0xFF, file)
            self.assertEqual(audio[1] & 0xFE, 0xFA, file)
            self.assertEqual((audio[2] >> 2) & 3, 0, file)
            self.assertNotIn(b"TAG", data[-128:-125], file)                # no ID3v1 tag

    def test_the_size_they_add(self):
        total = sum(os.path.getsize(os.path.join(ROOT, "skydrop", "music", t[0])) for t in MU.TRACKS)
        self.assertLess(total, 8 * 1024 * 1024)       # every download carries them: keep them small

    def test_the_license_file(self):
        text = read("skydrop", "music", "LICENSE-CC0.txt")
        for _file, title, artist, page in MU.TRACKS:
            self.assertIn(title, text)
            self.assertIn(artist, text)
            self.assertIn(page, text)
        self.assertIn("Creative Commons Legal Code\n\nCC0 1.0 Universal", text)
        self.assertIn("Statement of Purpose", text)
        self.assertIn("tools/make_music.py", text)
        text.encode("ascii")

    def test_make_music_makes_these(self):
        import make_music
        self.assertEqual([(t[0], t[1], t[2], t[3]) for t in make_music.TRACKS], MU.TRACKS)
        src = read("tools", "make_music.py")
        for words in ("-fflags", "+bitexact", "-map_metadata", "libmp3lame", "-id3v2_version", "opengameart.org"):
            self.assertIn(words, src)


# ---------------------------------------------------------------------------- the credits and licenses
class TestCredits(unittest.TestCase):
    def test_the_music_section(self):
        rows = dict(credits.SECTIONS)["Music"]
        words = flat(" ".join(w + " " + t for w, t in rows))
        for _file, title, artist, page in MU.TRACKS:
            self.assertIn(f"{title} by {artist} ({page})", words)
        for said in ("CC0 1.0 Universal (https://creativecommons.org/publicdomain/zero/1.0/)",
                     "skydrop/music/LICENSE-CC0.txt", "OpenGameArt.org", "they stay in the public domain",
                     "never copies it or sends it anywhere"):
            self.assertIn(said, words)
        programs = flat(" ".join(w + " " + t for w, t in dict(credits.SECTIONS)["Programs skydrop works with"]))
        for player in ("mpv", "mpg123", "ffplay", "pw-play", "paplay", "afplay", "Windows' own player"):
            self.assertIn(player, programs)
        self.assertIn("skydrop/music", credits.INTRO)

    def test_credits_md_and_the_licenses(self):
        md = flat(read("CREDITS.md"))
        self.assertIn("## Music", read("CREDITS.md"))
        self.assertIn("[skydrop/music](skydrop/music)", md)
        lic = cli.licenses_text()
        self.assertIn("CC0 1.0 Universal", lic)
        self.assertIn("Zane Little", lic)
        self.assertIn("Copyright (c) 2026 BravoDeltaThr33", lic)      # skydrop's own still first

    def test_the_debs_copyright_file(self):
        text = BR.copyright_file()
        self.assertIn("Files: skydrop/music/*\nCopyright: Zane Little\n Alex McCulloch (Pro Sensory)\n"
                      "License: CC0-1.0\n", text)
        for _file, title, artist, page in MU.TRACKS:
            self.assertIn(f"  {title}, by {artist}:\n    {page}\n", text)
        self.assertIn("\nLicense: CC0-1.0\n Creative Commons Legal Code\n .\n CC0 1.0 Universal\n", text)
        for line in text.splitlines():                     # DEP-5: a field, or a line of one
            self.assertTrue(line == "" or line[0] == " " or re.match(r"[A-Z][\w-]*: ?", line), line)


# ---------------------------------------------------------------------------- your folder and the playlist
class TestYourFolder(unittest.TestCase):
    def test_where_it_is(self):
        self.assertEqual(MU.folder({}), MU.MUSIC_DIR)
        from skydrop.paths import CONFIG_DIR
        self.assertEqual(MU.MUSIC_DIR, os.path.join(CONFIG_DIR, "music"))
        self.assertEqual(MU.folder({"music_folder": '  "~/Tunes"  '}), os.path.expanduser("~/Tunes"))

    def test_skydrop_makes_its_own_with_a_note_but_never_writes_in_yours(self):
        home = tempfile.mkdtemp(prefix="sd-conf-")
        self.addCleanup(shutil.rmtree, home, True)
        own = os.path.join(home, "music")
        with mock.patch.object(MU, "MUSIC_DIR", own):
            self.assertEqual(MU.make_folder({}), own)
            with open(os.path.join(own, "README.txt"), encoding="utf-8") as fh:
                note = fh.read()
            self.assertIn("Put MP3 files here", note)
            self.assertIn("~ plays or stops the music", note)
            with open(os.path.join(own, "README.txt"), "w", encoding="utf-8") as fh:
                fh.write("mine now")
            MU.make_folder({})
            with open(os.path.join(own, "README.txt"), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "mine now")              # never written over
            yours = os.path.join(home, "yours")
            self.assertEqual(MU.make_folder({"music_folder": yours}), yours)
            self.assertFalse(os.path.exists(yours))                  # a folder you name is yours

    def test_the_files_read(self):
        f = Folder(self)
        f.add("b.mp3")
        f.add("A.MP3")
        f.add("c.ogg")
        f.add("notes.txt")
        f.add(".hidden.mp3")
        f.add(".dot/inside.mp3")
        f.add("Album/01 one.mp3")
        f.add("1/2/3/4/deep.mp3")
        f.add("1/2/3/4/5/too-deep.mp3")
        names = [os.path.relpath(p, f.path).replace(os.sep, "/") for p in MU.folder_files(f.path)]
        self.assertEqual(names, ["A.MP3", "b.mp3", "c.ogg", "1/2/3/4/deep.mp3", "Album/01 one.mp3"])
        self.assertEqual(len(MU.folder_files(f.path, (".mp3",))), 4)
        self.assertEqual(len(MU.folder_files(f.path, limit=2)), 2)
        self.assertEqual(MU.folder_files(os.path.join(f.path, "nothing")), [])
        self.assertEqual(MU.folder_files(""), [])

    def test_a_tracks_name(self):
        f = Folder(self)
        named = f.add("x.mp3", id3(3, [(b"TIT2", latin("Real Title")), (b"TPE1", latin("Real Band"))]) + FRAME)
        bare = f.add("my_great__song.mp3")
        self.assertEqual(MU.file_track(named).label(), "Real Title · Real Band")
        self.assertEqual(MU.file_track(bare).label(), "my great song")
        self.assertFalse(MU.file_track(bare).own)

    def test_which_tracks(self):
        f = Folder(self)
        f.add("one.mp3")
        f.add("two.mp3")
        own = [t[1] for t in MU.TRACKS]
        base = {"music_folder": f.path, "music_shuffle": "off"}
        tracks, note = MU.playlist(dict(base, music_tracks="mine"))
        self.assertEqual(([t.title for t in tracks], note), (["one", "two"], "your music"))
        tracks, note = MU.playlist(dict(base, music_tracks="all"))
        self.assertEqual(([t.title for t in tracks], note), (["one", "two"] + own, "your music and skydrop's"))
        tracks, note = MU.playlist(dict(base, music_tracks="skydrop"))
        self.assertEqual(([t.title for t in tracks], note), (own, "skydrop's tracks"))
        empty = Folder(self)
        tracks, note = MU.playlist(dict(base, music_folder=empty.path, music_tracks="mine"))
        self.assertEqual(([t.title for t in tracks], note), (own, "skydrop's tracks (your folder has none)"))
        tracks, _note = MU.playlist(dict(base, music_tracks="nonsense"))
        self.assertEqual([t.title for t in tracks], ["one", "two"])           # mine
        # only what the player plays
        f.add("three.flac")
        tracks, _note = MU.playlist(dict(base, music_tracks="mine"), MU.FORMATS["mpg123"])
        self.assertEqual([t.title for t in tracks], ["one", "two"])
        tracks, _note = MU.playlist(dict(base, music_tracks="mine"), MU.FORMATS["mpv"])
        self.assertEqual([t.title for t in tracks], ["one", "three", "two"])

    def test_shuffled(self):
        f = Folder(self)
        for i in range(12):
            f.add(f"t{i:02}.mp3")
        cfg = {"music_folder": f.path}
        a, _ = MU.playlist(cfg, rng=random.Random(1))
        b, _ = MU.playlist(cfg, rng=random.Random(1))
        self.assertEqual([t.title for t in a], [t.title for t in b])
        self.assertNotEqual([t.title for t in a], sorted(t.title for t in a))
        self.assertEqual(sorted(t.title for t in a), [f"t{i:02}" for i in range(12)])


# ---------------------------------------------------------------------------- ID3 tags
class TestTags(unittest.TestCase):
    def tags(self, data):
        f = Folder(self)
        return MU.tags(f.add("t.mp3", data))

    def test_each_version(self):
        self.assertEqual(self.tags(id3(3, [(b"TIT2", latin("Café")), (b"TPE1", latin("Ann"))]) + FRAME),
                         ("Café", "Ann"))
        self.assertEqual(self.tags(id3(4, [(b"TPE1", utf8("Zoë")), (b"TIT2", utf8("Ünder"))]) + FRAME),
                         ("Ünder", "Zoë"))
        self.assertEqual(self.tags(id3(2, [(b"TT2", latin("Old")), (b"TP1", latin("Timer"))]) + FRAME),
                         ("Old", "Timer"))
        self.assertEqual(self.tags(id3(3, [(b"TIT2", utf16("Wide ✓"))]) + FRAME), ("Wide ✓", ""))
        self.assertEqual(self.tags(id3(4, [(b"TIT2", b"\x02" + "Big end".encode("utf-16-be"))]) + FRAME),
                         ("Big end", ""))
        self.assertEqual(self.tags(FRAME * 3 + id3v1("Version One", "Band")), ("Version One", "Band"))

    def test_other_frames_first_and_v1_fills_in(self):
        art = (b"APIC", b"\x00image/png\x00\x03\x00" + b"\x89PNG" + b"\x00" * 300)
        data = id3(3, [(b"TALB", latin("Album")), art, (b"TIT2", latin("After Art"))]) + FRAME
        self.assertEqual(self.tags(data), ("After Art", ""))
        data = id3(3, [(b"TALB", latin("No title here"))]) + FRAME + id3v1("From V1", "V1 Band")
        self.assertEqual(self.tags(data), ("From V1", "V1 Band"))

    def test_frame_flags(self):
        # 2.4: a group byte, then the data's length, and a frame of its own unsynchronised
        tag = id3(4, [(b"TIT2", b"\x07" + syncsafe(6) + utf8("Group"), 0x41)])
        self.assertEqual(MU._id3v2(tag[:10], tag[10:]), ("Group", ""))
        tag = id3(4, [(b"TIT2", latin("ÿ Sync").replace(b"\xff", b"\xff\x00"), 0x02)])
        self.assertEqual(MU._id3v2(tag[:10], tag[10:]), ("ÿ Sync", ""))
        # 2.3: a group byte first; compressed or encrypted frames aren't read
        tag = id3(3, [(b"TIT2", b"\x09" + latin("Grouped"), 0x20)])
        self.assertEqual(MU._id3v2(tag[:10], tag[10:]), ("Grouped", ""))
        tag = id3(3, [(b"TIT2", b"\0\0\0\x10" + zlib.compress(latin("Packed")), 0x80), (b"TPE1", latin("Seen"))])
        self.assertEqual(MU._id3v2(tag[:10], tag[10:]), ("", "Seen"))
        tag = id3(4, [(b"TIT2", latin("Secret"), 0x04), (b"TPE1", latin("Seen"))])
        self.assertEqual(MU._id3v2(tag[:10], tag[10:]), ("", "Seen"))

    def test_the_whole_tag_unsynchronised_and_an_extended_header(self):
        body = id3(3, [(b"TIT2", latin("ÿÿ Sync"))])[10:].replace(b"\xff", b"\xff\x00")
        self.assertEqual(MU._id3v2(b"ID3\x03\x00\x80", body), ("ÿÿ Sync", ""))
        frames = id3(3, [(b"TIT2", latin("Past the header"))])[10:]
        ext = (6).to_bytes(4, "big") + b"\0" * 6
        self.assertEqual(MU._id3v2(b"ID3\x03\x00\x40", ext + frames), ("Past the header", ""))
        frames4 = id3(4, [(b"TIT2", latin("Four"))])[10:]
        self.assertEqual(MU._id3v2(b"ID3\x04\x00\x40", syncsafe(6) + b"\x01\x00" + frames4), ("Four", ""))

    def test_nothing_breaks_it(self):
        rng = random.Random(7)
        cases = [b"", b"ID3", b"ID3\x03\x00\x00\x7f\x7f\x7f\x7f", b"ID3\x09\x00\x00\x00\x00\x00\x10TIT2",
                 id3(3, [(b"TIT2", latin("Cut"))])[:15], b"TAG" + b"\xff" * 125,
                 id3(3, [(b"TIT2", b"")]), id3(3, [(b"TIT2", b"\x01\xff")]), id3(3, [(b"tit2", latin("lower"))]),
                 id3(4, [(b"TIT2", b"\x05odd encoding")])]
        cases += [b"ID3\x03\x00\x00" + bytes(rng.randrange(256) for _ in range(300)) for _ in range(30)]
        cases += [bytes(rng.randrange(256) for _ in range(rng.randrange(400))) for _ in range(30)]
        for data in cases:
            title, artist = self.tags(data)
            self.assertIsInstance(title, str)
            self.assertIsInstance(artist, str)
        self.assertEqual(MU.tags(os.path.join(tempfile.gettempdir(), "no-such-file.mp3")), ("", ""))


# ---------------------------------------------------------------------------- players
class TestPlayers(unittest.TestCase):
    def test_volume_curves(self):
        self.assertEqual((MU.gain(0), MU.gain(100), MU.gain(150), MU.gain(-5)), (0.0, 1.0, 1.0, 0.0))
        self.assertAlmostEqual(MU.gain(60), 0.216)
        self.assertEqual((MU.mci_volume(0), MU.mci_volume(100)), (0, 1000))
        self.assertEqual(MU.mci_volume(60), 867)                    # 0.216 is -13.3 dB: 133 tenths below
        self.assertEqual(MU.volume_of({}), 60)
        self.assertEqual(MU.volume_of({"music_volume": "75"}), 75)
        self.assertEqual(MU.volume_of({"music_volume": 400}), 100)
        self.assertEqual(MU.volume_of({"music_volume": "loud"}), 60)

    def test_when_it_plays(self):
        self.assertEqual(MU.mode({}), "local8s")
        self.assertEqual(DEFAULTS["music_play"], "local8s")
        self.assertEqual(MU.mode({"music_play": "ALWAYS"}), "always")
        self.assertEqual(MU.mode({"music_play": "sometimes"}), "local8s")
        self.assertTrue(MU.auto_wanted({}, True))
        self.assertFalse(MU.auto_wanted({}, False))
        self.assertTrue(MU.auto_wanted({"music_play": "always"}, False))
        self.assertFalse(MU.auto_wanted({"music_play": "off"}, True))

    def test_command_lines(self):
        a = MU.Afplay("/usr/bin/afplay").args("/m/a b.mp3", 60)
        self.assertEqual(a, ["/usr/bin/afplay", "-v", "0.2160", "/m/a b.mp3"])
        m = MU.Mpg123("mpg123")
        self.assertEqual(m.args("/m/x.mp3", 100), ["mpg123", "-q", "-f", "32768", "--", "/m/x.mp3"])
        self.assertEqual(m.args("/m/x.mp3", 60, 26.122)[:6], ["mpg123", "-q", "-f", "7078", "-k", "1000"])
        f = MU.Ffplay("ffplay").args("/m/-x.mp3", 50, 12.5)
        self.assertEqual(f, ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", "-volume", "12", "-ss", "12.50",
                             "-i", "/m/-x.mp3"])
        self.assertEqual(MU.PwPlay("pw-play").args("/m/x.mp3", 60),
                         ["pw-play", "--volume=0.2160", "--media-role=Music", "/m/x.mp3"])
        self.assertEqual(MU.Paplay("paplay").args("/m/x.mp3", 60), ["paplay", "--volume=39322", "/m/x.mp3"])
        mpv = MU.Mpv("/usr/bin/mpv")
        a = mpv.args("/m/-x.mp3", 70, 3.0)
        self.addCleanup(lambda: mpv.ipc and mpv.ipc.close())
        for want in ("--no-config", "--no-video", "--really-quiet", "--volume=70", "--start=3.00", "--ytdl=no"):
            self.assertIn(want, a)
        self.assertEqual(a[-2:], ["--", "/m/-x.mp3"])               # a name starting with - is still a file
        self.assertTrue(any(x.startswith("--input-ipc-") for x in a))

    def test_the_ipc_reaches_mpv(self):
        # 4.6.0's first try passed mpv the socket from before its args made a new one: it had none
        mpv = MU.Mpv("mpv")
        seen = {}

        def popen(args, **kw):
            seen["args"], seen["kw"] = args, kw
            return types.SimpleNamespace(pid=1, stderr=io.BytesIO(b""), poll=lambda: None, terminate=lambda: None,
                                         wait=lambda timeout=None: 0, kill=lambda: None)
        with mock.patch.object(MU.subprocess, "Popen", popen), mock.patch.object(MU.os, "kill"):
            mpv.play("/m/x.mp3", 50)
            if not osdeps.WINDOWS:
                fd = seen["kw"]["pass_fds"][0]
                self.assertIn(f"--input-ipc-client=fd://{fd}", seen["args"])
            else:
                self.assertTrue(any(a.startswith("--input-ipc-server=") for a in seen["args"]))
            mpv.stop()

    def test_choosing_one(self):
        here = {"mpg123": "/usr/bin/mpg123", "ffplay": "/usr/bin/ffplay"}
        finder = lambda cfg, name: here.get(name)     # noqa: E731
        with mock.patch.object(MU, "ORDER", ("mpv", "mpg123", "ffplay", "pw-play", "paplay")):
            self.assertEqual(MU.choose({}, finder), ("mpg123", "/usr/bin/mpg123", ""))
            self.assertEqual(MU.choose({"music_player": "ffplay"}, finder), ("ffplay", "/usr/bin/ffplay", ""))
            self.assertEqual(MU.choose({"music_player": "mpv"}, finder),
                             ("mpg123", "/usr/bin/mpg123", "mpv isn't here, so mpg123 plays"))
            name, exe, note = MU.choose({}, lambda cfg, name: None)
            self.assertEqual((name, exe), (None, None))
            self.assertTrue(note.startswith("No music player found: "))
        with mock.patch.object(MU, "ORDER", ("windows", "mpv", "ffplay")):
            self.assertEqual(MU.choose({}, lambda cfg, name: "winmm" if name == "windows" else None)[0], "windows")

    def test_finding_them(self):
        found = {"mpv": "/opt/mpv", "ffplay": "/usr/bin/ffplay", "pw-play": "/usr/bin/pw-play", "paplay": "/b/paplay",
                 "mpg123": "/usr/bin/mpg123", "afplay": "/usr/bin/afplay"}
        fp = lambda name, configured=None: configured or found.get(name)     # noqa: E731
        self.assertEqual(MU.find({"live_mpv_path": "/my/mpv"}, "mpv", fp), "/my/mpv")    # Live stream's mpv
        self.assertEqual(MU.find({}, "mpg123", fp), "/usr/bin/mpg123")
        with mock.patch.object(MU, "sndfile_mp3", return_value=False):
            self.assertIsNone(MU.find({}, "pw-play", fp))          # no MP3 in its libsndfile
            self.assertIsNone(MU.find({}, "paplay", fp))
        with mock.patch.object(MU, "sndfile_mp3", return_value=True):
            self.assertEqual(MU.find({}, "pw-play", fp), "/usr/bin/pw-play")
        self.assertEqual(MU.find({}, "windows", fp), "winmm" if osdeps.WINDOWS else None)
        d = tempfile.mkdtemp(prefix="sd-ff-")
        self.addCleanup(shutil.rmtree, d, True)
        exe = ".exe" if osdeps.WINDOWS else ""
        for name in ("ffmpeg", "ffplay"):
            with open(os.path.join(d, name + exe), "wb"):
                pass
        self.assertEqual(MU.find({"live_ffmpeg_path": os.path.join(d, "ffmpeg" + exe)}, "ffplay", fp),
                         os.path.join(d, "ffplay" + exe))             # beside the ffmpeg Settings names
        self.assertIsNone(MU.find({}, "nonsense", fp))

    def test_what_settings_says_on_each_system(self):
        for win, mac, words in ((True, False, "Windows' own player"), (False, True, "afplay"),
                                (False, False, "sudo apt install mpv")):
            with mock.patch.object(osdeps, "WINDOWS", win), mock.patch.object(osdeps, "MACOS", mac):
                self.assertIn(words, MU.player_help())
                self.assertTrue(MU.install_hint())
        self.assertEqual(MU.PLAYER_CHOICES[0], "auto")
        self.assertEqual(set(MU.ORDER) <= set(MU.BACKENDS), True)
        self.assertEqual(set(MU.NAMES), set(MU.BACKENDS))
        self.assertEqual(set(MU.FORMATS), set(MU.BACKENDS))

    def test_a_player_that_says_why_it_stopped(self):
        p = MU.Ffplay(sys.executable)
        with mock.patch.object(MU.Ffplay, "args", lambda self, path, volume, offset=0.0: [
                sys.executable, "-c", "import sys; sys.stderr.write('Invalid data found\\n'); sys.exit(1)"]):
            p.play("/m/x.mp3", 50)
            p.proc.wait(10)
            for _ in range(100):
                if p.tail:
                    break
                threading.Event().wait(0.02)
        self.assertEqual(p.poll(), "failed")
        self.assertEqual(p.why(), "Invalid data found")
        p.stop()

    @unittest.skipIf(osdeps.WINDOWS, "POSIX signals pause a player")
    def test_pausing_a_player_program(self):
        p = MU.Ffplay(sys.executable)
        with mock.patch.object(MU.Ffplay, "args", lambda self, path, volume, offset=0.0: [
                sys.executable, "-c", "import time; time.sleep(30)"]):
            p.play("/m/x.mp3", 50, 4.0)
        try:
            self.assertEqual(p.poll(), "playing")
            self.assertGreaterEqual(p.position(), 4.0)
            p.pause(True)
            at = p.position()
            threading.Event().wait(0.2)
            self.assertEqual(p.position(), at)                       # stopped, and the clock with it
            with open(f"/proc/{p.proc.pid}/stat") if os.path.exists("/proc") else contextlib.nullcontext() as fh:
                if fh is not None:
                    self.assertIn(fh.read().split(")")[1].split()[0], ("T", "t"))
            p.pause(False)
            self.assertFalse(p.paused)
        finally:
            proc = p.proc
            p.stop()
        self.assertIsNotNone(proc.poll())                            # stop() ends a paused one too


# ---------------------------------------------------------------------------- Windows' own player
class FakeMci:
    def __init__(self, fail=()):
        self.sent, self.mode, self.fail = [], "playing", set(fail)

    def __call__(self, command):
        self.sent.append(command)
        verb = command.split()[0]
        if verb in self.fail:
            return 263, "The specified device is not open or is not recognized by MCI."
        if command.startswith("status"):
            return 0, self.mode
        if verb == "pause":
            self.mode = "paused"
        if verb == "resume":
            self.mode = "playing"
        return 0, ""


class TestWindowsPlayer(unittest.TestCase):
    def test_a_track(self):
        mci = FakeMci()
        p = MU.Mci(send=mci)
        p.play("C:\\Music\\a b.mp3", 60, 2.5)
        self.assertEqual(mci.sent, ['open "C:\\Music\\a b.mp3" type mpegvideo alias skydropmusic',
                                    "set skydropmusic time format milliseconds",
                                    "setaudio skydropmusic volume to 867", "play skydropmusic from 2500"])
        self.assertEqual(p.poll(), "playing")
        p.pause(True)
        self.assertEqual(mci.sent[-1], "pause skydropmusic")
        self.assertEqual(p.poll(), "playing")                         # paused isn't ended
        p.pause(False)
        self.assertEqual(mci.sent[-1], "resume skydropmusic")
        self.assertTrue(p.volume(100))
        self.assertEqual(mci.sent[-1], "setaudio skydropmusic volume to 1000")
        mci.mode = "stopped"
        self.assertEqual(p.poll(), "ended")
        p.stop()
        self.assertEqual(mci.sent[-1], "close skydropmusic")
        self.assertEqual(p.poll(), "ended")
        self.assertFalse(p.volume(50))                                # nothing open

    def test_errors(self):
        p = MU.Mci(send=FakeMci(fail={"open"}))
        with self.assertRaises(OSError) as e:
            p.play("C:\\x.mp3", 60)
        self.assertIn("not recognized by MCI", str(e.exception))
        mci = FakeMci()
        p = MU.Mci(send=mci)
        p.play("C:\\x.mp3", 60)
        mci.fail.add("status")
        self.assertEqual(p.poll(), "failed")
        self.assertIn("MCI", p.why())

    def test_mci_send_elsewhere(self):
        if not osdeps.WINDOWS:
            self.assertEqual(osdeps.mci_send("status x mode")[0], 1)

    @unittest.skipUnless(osdeps.WINDOWS, "Windows' own player")
    def test_the_real_one(self):
        """On a Windows runner with sound, one of skydrop's tracks plays, pauses and closes."""
        p = MU.Mci()
        path = os.path.join(MU.OWN_DIR, MU.TRACKS[1][0])
        try:
            p.play(path, 10, 1.0)
        except OSError as e:
            self.skipTest(f"no sound device here: {e}")
        try:
            self.assertEqual(p.poll(), "playing")
            p.pause(True)
            self.assertTrue(p.paused)
            p.pause(False)
        finally:
            p.stop()


# ---------------------------------------------------------------------------- the music's thread, step by step
class FakePlayer:
    name = "fake"
    live_volume = True
    offset = True

    def __init__(self, exe):
        self.exe, self.log, self.status, self.path, self.paused = exe, [], "playing", None, False

    def play(self, path, volume, offset=0.0):
        self.log.append(("play", os.path.basename(path), volume))
        self.path, self.status, self.paused = path, "playing", False

    def poll(self):
        return self.status if self.path else "ended"

    def why(self):
        return "it broke"

    def position(self):
        return 9.0

    def pause(self, on):
        if bool(on) != self.paused:
            self.log.append(("pause", bool(on)))
        self.paused = bool(on)

    def volume(self, value):
        self.log.append(("volume", value))
        return True

    def stop(self):
        if self.path:
            self.log.append(("stop",))
        self.path = None


class TestTheMusic(unittest.TestCase):
    def setUp(self):
        self.folder = Folder(self)
        for name in ("a.mp3", "b.mp3", "c.mp3"):
            self.folder.add(name)
        self.cfg = cfg_with(music_folder=self.folder.path, music_shuffle="off", music_volume=80)
        self.player = ("fake", "/bin/fake", "")
        self.made = []

        def backend(exe):
            p = FakePlayer(exe)
            self.made.append(p)
            return p
        self.m = MU.Music(self.cfg, chooser=lambda cfg: self.player, backends={"fake": backend, "other": backend},
                          rng=random.Random(2))
        self.m.thread = threading.current_thread()           # no thread: the test steps it

    def step(self, n=1, **update):
        if update:
            self.m.update(update.pop("want", True), **update)
        for _ in range(n):
            with self.m.lock:
                self.m._step()

    def plays(self):
        return [e[1] for e in self.made[-1].log if e[0] == "play"]

    def test_it_plays_and_goes_on(self):
        self.step(want=True)
        self.assertEqual(self.m.state, "playing")
        self.assertEqual(self.m.news, "♫ a")
        self.assertEqual(self.m.describe(), "a (fake)")
        v = self.m.version
        self.made[-1].status = "ended"
        self.step()
        self.assertEqual(self.plays(), ["a.mp3", "b.mp3"])
        self.assertGreater(self.m.version, v)
        for _ in range(2):
            self.made[-1].status = "ended"
            self.step()
        self.assertEqual(self.plays(), ["a.mp3", "b.mp3", "c.mp3", "a.mp3"])   # round again
        self.assertEqual(self.made[-1].log[0], ("play", "a.mp3", 80))

    def test_never_the_same_twice_running(self):
        self.cfg["music_shuffle"] = "on"
        self.step(want=True)
        for _ in range(30):
            self.made[-1].status = "ended"
            self.step()
        got = self.plays()
        self.assertTrue(all(a != b for a, b in zip(got, got[1:])), got)

    def test_held_then_on(self):
        self.step(want=True)
        self.step(hold=True)
        self.assertEqual(self.m.state, "held")
        self.assertIn("paused for the alarm", self.m.describe())
        self.assertTrue(self.made[-1].paused)
        self.made[-1].status = "ended"                       # a held track isn't polled
        self.step(hold=True)
        self.assertEqual(self.plays(), ["a.mp3"])
        self.made[-1].status = "playing"
        self.step(hold=False)
        self.assertEqual((self.m.state, self.made[-1].paused), ("playing", False))

    def test_quieter_under_the_voice(self):
        self.step(want=True)
        self.step(duck=True)
        self.assertEqual(self.made[-1].log[-1], ("volume", round(80 * MU.DUCK)))
        self.step(duck=False)
        self.assertEqual(self.made[-1].log[-1], ("volume", 80))
        n = len(self.made[-1].log)
        self.step()
        self.assertEqual(len(self.made[-1].log), n)          # sent once

    def test_stopping(self):
        self.step(want=True)
        self.step(want=False)
        self.assertEqual(self.m.state, "off")
        self.assertEqual(self.made[-1].log[-1], ("stop",))
        self.assertIsNone(self.m.track)
        self.assertEqual(self.m.describe(), "off (~ plays it)")

    def test_next(self):
        self.step(want=True)
        self.m.next()
        self.step()
        self.assertEqual(self.plays(), ["a.mp3", "b.mp3"])

    def test_a_failing_player(self):
        self.step(want=True)
        for _ in range(3):
            self.made[-1].status = "failed"
            self.step()
        self.assertEqual(self.m.state, "error")
        self.assertEqual(self.m.message, "Music: it broke")
        self.assertEqual(self.m.describe(), "Music: it broke")
        tried = len(self.plays())
        self.step(3)
        self.assertEqual(len(self.plays()), tried)           # waits RETRY seconds before trying again
        self.m.retry_at = 0.0
        self.step(2)
        self.assertGreater(len(self.plays()), tried)

    def test_you_can_try_again_at_once(self):
        self.step(want=True)
        for _ in range(3):
            self.made[-1].status = "failed"
            self.step()
        self.assertEqual(self.m.state, "error")
        tried = len(self.plays())
        self.m.next()                                        # Next track, or Settings saved: now
        self.step(2)
        self.assertGreater(len(self.plays()), tried)
        self.assertEqual(self.m.state, "playing")

    def test_a_file_thats_gone(self):
        self.step(want=True)
        os.remove(os.path.join(self.folder.path, "b.mp3"))
        self.made[-1].status = "ended"
        self.step()
        self.step()
        self.assertEqual(self.plays(), ["a.mp3", "c.mp3"])

    def test_no_player(self):
        self.player = (None, None, "No music player found: install mpv or mpg123 (sudo apt install mpv).")
        self.step(want=True)
        self.assertEqual(self.m.state, "needs")
        self.assertIn("sudo apt install mpv", self.m.describe())
        self.assertEqual(self.m.news, "Music: " + self.player[2])
        self.player = ("fake", "/bin/fake", "")
        self.step()
        self.assertEqual(self.m.state, "needs")              # looks again after RETRY seconds
        self.m.retry_at = 0.0
        self.step(2)
        self.assertEqual(self.m.state, "playing")

    def test_nothing_to_play(self):
        self.cfg["music_tracks"] = "mine"
        with mock.patch.object(MU, "own_tracks", return_value=[]):
            empty = Folder(self)
            self.cfg["music_folder"] = empty.path
            self.step(want=True)
        self.assertEqual(self.m.state, "empty")
        self.assertIn("has none", self.m.describe())

    def test_settings_changed(self):
        self.step(want=True)
        first = self.made[-1]
        self.player = ("other", "/bin/other", "")
        self.m.reconfigure()
        self.step()
        self.assertIn(("stop",), first.log)
        self.assertIsNot(self.made[-1], first)
        self.assertEqual(self.plays(), ["a.mp3"])
        self.cfg["music_volume"] = 30
        self.m.reconfigure()
        self.step()
        self.assertEqual(self.made[-1].log[-1], ("volume", 30))

    def test_ctrl_z(self):
        self.step(want=True)
        self.m.suspend(True)
        self.assertTrue(self.made[-1].paused)
        self.made[-1].status = "ended"
        self.step()
        self.assertEqual(self.plays(), ["a.mp3"])            # nothing moves while skydrop is stopped
        self.m.suspend(False)
        self.assertFalse(self.made[-1].paused)

    def test_shutdown(self):
        self.step(want=True)
        self.m.shutdown()
        self.assertEqual(self.made[-1].log[-1], ("stop",))
        self.assertTrue(self.m.closing)

    def test_it_never_takes_skydrop_down(self):
        m = MU.Music(self.cfg, chooser=lambda cfg: 1 / 0)
        m.update(True)
        try:
            for _ in range(100):
                if m.state == "error":
                    break
                threading.Event().wait(0.02)
            self.assertEqual(m.state, "error")
            self.assertIn("ZeroDivisionError", m.message)
            self.assertEqual(m.news, "Music stopped (Settings > Music)")
        finally:
            m.shutdown()
        self.assertFalse(m.thread.is_alive())

    def test_the_thread_tells_the_screen(self):
        woke = threading.Event()
        m = MU.Music(self.cfg, notify=woke.set, chooser=lambda cfg: self.player,
                     backends={"fake": FakePlayer})
        m.update(True)
        try:
            self.assertTrue(woke.wait(5))
            for _ in range(100):
                if m.state == "playing":
                    break
                threading.Event().wait(0.02)
            self.assertEqual(m.state, "playing")
        finally:
            m.shutdown()


# ---------------------------------------------------------------------------- the app
def bare_app(local8s=None, music=None):
    a = AP.App.__new__(AP.App)
    a.cfg = cfg_with()
    a.local8s = local8s
    a.alarm = None
    a.live = None
    a.speech = types.SimpleNamespace(active=False, playing=lambda: False)
    a.flashes = []
    a.flash = lambda msg, secs=3.5: a.flashes.append(msg)
    a.music = music
    a.music_auto = a.music_manual = None
    a.music_seen = 0
    return a


class FakeMusic:
    def __init__(self):
        self.want = self.ducked = self.held = False
        self.calls, self.version, self.news = [], 0, ""

    def update(self, want, duck=False, hold=False):
        self.want, self.ducked, self.held = want, duck, hold
        self.calls.append((want, duck, hold))


class TestTheApp(unittest.TestCase):
    def test_a_problem_in_the_music_goes_to_the_status_line(self):
        """2026-12-07's nightly check: an error in the music code ended the full-screen app."""
        from skydrop.errlog import LOG

        class Broken(FakeMusic):
            def update(self, want, duck=False, hold=False):
                raise AttributeError("'QuietPlayer' object has no attribute 'kind'")

        LOG.resolve("music")
        self.addCleanup(LOG.resolve, "music")
        a = bare_app(music=Broken())
        a.music_tick()                                   # no exception: the app goes on
        self.assertIn("AttributeError", LOG.items["music"]["msg"])
        self.assertEqual(LOG.items["music"]["label"], "Music")
        self.assertTrue(a.music_key())                   # ~ too
        self.assertEqual(LOG.items["music"]["count"], 2)

    def test_local_on_the_8s_plays_it(self):
        a = bare_app(music=FakeMusic())
        a.music_tick()
        self.assertFalse(a.music.want)
        a.local8s = object()
        a.music_tick()
        self.assertTrue(a.music.want)
        a.local8s = None
        a.music_tick()
        self.assertFalse(a.music.want)

    def test_tilde_has_its_say_until_local_on_the_8s_comes_or_goes(self):
        a = bare_app(music=FakeMusic())
        a.music_tick()
        self.assertTrue(a.music_key())
        self.assertTrue(a.music.want)
        self.assertEqual(a.flashes[-1], "Music on (~ stops it)")
        a.music_tick()
        self.assertTrue(a.music.want)                       # stays on
        a.local8s = object()
        a.music_tick()
        self.assertTrue(a.music.want)                       # L wants it too
        a.music_key()
        self.assertFalse(a.music.want)
        self.assertEqual(a.flashes[-1], "Music off (~ plays it)")
        a.music_tick()
        self.assertFalse(a.music.want)                      # off in L, as asked
        a.local8s = None
        a.music_tick()
        self.assertFalse(a.music.want)                      # leaving L hands it back: off
        a.cfg["music_play"] = "always"
        a.music_tick()
        self.assertTrue(a.music.want)

    def test_what_holds_it_and_what_quiets_it(self):
        a = bare_app(music=FakeMusic())
        a.cfg["music_play"] = "always"
        a.music_tick()
        self.assertEqual(a.music.calls[-1], (True, False, False))
        a.alarm = {"kind": "tornado", "ack": False, "phase": "done"}
        a.music_tick()
        self.assertTrue(a.music.held)                       # until it's acknowledged
        a.alarm = {"kind": "tornado", "ack": True, "phase": "voice"}
        a.music_tick()
        self.assertTrue(a.music.held)                       # and while it still sounds
        a.alarm = {"kind": "tornado", "ack": True, "phase": "done"}
        a.music_tick()
        self.assertFalse(a.music.held)
        a.alarm = None
        a.speech = types.SimpleNamespace(active=False, playing=lambda: True)    # a chime, a test alarm
        a.music_tick()
        self.assertTrue(a.music.held)
        a.speech = types.SimpleNamespace(active=True, playing=lambda: False)    # reading aloud
        a.music_tick()
        self.assertEqual((a.music.held, a.music.ducked), (False, True))
        a.speech = types.SimpleNamespace(active=False, playing=lambda: False)
        a.live = types.SimpleNamespace(sounding=lambda: True)
        a.music_tick()
        self.assertTrue(a.music.held)
        a.live = types.SimpleNamespace(sounding=lambda: False)
        a.music_tick()
        self.assertFalse(a.music.held)

    def test_a_new_track_on_the_status_line(self):
        a = bare_app(music=FakeMusic())
        a.cfg["music_play"] = "always"
        a.music_tick()
        a.music.version, a.music.news = 1, "♫ Blue Rain · Alex McCulloch (Pro Sensory)"
        a.music_tick()
        self.assertEqual(a.flashes, ["♫ Blue Rain · Alex McCulloch (Pro Sensory)"])
        a.music_tick()
        self.assertEqual(len(a.flashes), 1)                 # once
        a.music.version, a.music.want = 2, False
        a.music.news = "♫ Old news"
        a.cfg["music_play"] = "off"
        a.music_tick()
        self.assertEqual(len(a.flashes), 1)                 # not after it was stopped

    def key_app(self, screen):
        a = bare_app(music=FakeMusic())
        a.idx = AP.SCREEN_IDX[screen]
        a.prompt = a.card = a.guide = None
        a.help = False
        a.settings = types.SimpleNamespace(capturing=False, card=None, crt_key=lambda k: False,
                                           nav_key=lambda k: False)
        a.renderer = types.SimpleNamespace(crt=types.SimpleNamespace(on=False))
        a.radar_keymap = lambda: {}
        a.radar_key = a.maps_key = a.scen_key = lambda k: False
        a.speech = types.SimpleNamespace(active=False, playing=lambda: False, stop=lambda: None)
        return a

    def test_the_keys(self):
        for screen in ("now", "radar", "maps", "scenarios", "settings"):
            a = self.key_app(screen)
            self.assertTrue(a._on_event("~"), screen)
            self.assertTrue(a.music.want, screen)
            self.assertTrue(a._on_event("~"), screen)
            self.assertFalse(a.music.want, screen)
        a = self.key_app("now")
        a.local8s = object()
        a.local8s_key = lambda k: self.fail("~ is the music's in Local on the 8s too")
        a.music_tick()
        self.assertTrue(a.music.want)                       # L plays it
        self.assertTrue(a._on_event("~"))
        self.assertFalse(a.music.want)
        a = self.key_app("settings")
        a.settings.capturing = True                         # typing a folder's name: ~ is a letter there
        typed = []
        a.settings.edit_key = typed.append
        self.assertTrue(a._on_event("~"))
        self.assertEqual((typed, a.music.want), (["~"], False))
        self.assertIn(("~", "music, on any screen (Local on the 8s plays it); your own MP3s: Settings > Music"),
                      AP.HELP)
        self.assertIn("~ music, Esc leaves", " ".join(w for _k, w in AP.HELP))

    def test_no_music_no_trouble(self):
        a = bare_app(music=None)
        a.music_tick()
        self.assertTrue(a.music_key())

    def test_the_status_line_names_the_key_and_no_screen_takes_it(self):
        self.assertIn('(MU.KEY, "music")', read("skydrop", "app.py"))
        from skydrop import radarapp
        for action, _name, sky, wasd in radarapp.RADAR_ACTIONS:
            self.assertNotIn("~", list(sky) + list(wasd), action)


class TestLocalOnThe8s(unittest.TestCase):
    def hint(self, W, want, music=True):
        from skydrop import local8s
        v = types.SimpleNamespace(cfg=cfg_with(narrate="off"),
                                  music=types.SimpleNamespace(want=want) if music else None)
        l8 = local8s.Local8s.__new__(local8s.Local8s)
        l8.paused = False
        return l8.hint(v, types.SimpleNamespace(active=False), W)

    def test_the_hint_names_the_music(self):
        self.assertEqual(self.hint(110, True), " Esc/L exit   ← → page   space pause   s read this page   "
                                               "n narration off   ~ music on ")
        self.assertTrue(self.hint(110, False).endswith("~ music off "))
        self.assertTrue(self.hint(110, True, music=False).endswith("~ music off "))
        self.assertEqual(len(self.hint(87, True)), 87)
        self.assertEqual(self.hint(85, True), " Esc/L exit  ← → page  space pause  s read this page  "
                                              "n narration off  ~ music on ")
        self.assertEqual(self.hint(80, True), " Esc/L exit  ← → page  space pause  s read  n narration off  "
                                              "~ music on ")
        self.assertLessEqual(len(self.hint(80, True)), 80)


# ---------------------------------------------------------------------------- Settings > Music
class TestSettings(unittest.TestCase):
    def test_the_section(self):
        secs = [f[1] for f in ST.FIELDS if f[0] == "sec"]
        self.assertEqual(secs[secs.index("Live stream") + 1], "Music")
        keys = [f[1] for f in ST.FIELDS if f[0] == "fld" and ST.SECTION_OF.get(f) == "Music"]
        self.assertEqual(keys, ["music_play", "music_volume", "music_tracks", "music_shuffle", "music_folder",
                                "music_player"])
        for k in keys:
            self.assertIn(k, DEFAULTS)
            self.assertIn(k, ST.MUSIC_KEYS)
        btns = [f[1] for f in ST.FIELDS if f[0] == "btn" and ST.SECTION_OF.get(f) == "Music"]
        self.assertEqual(btns, ["music_now", "music_next", "music_open"])
        self.assertIn(("music_now", "music_next", "music_open"), ST.BUTTON_ROWS)
        self.assertIn("~ plays or stops it on any screen", ST.SECTION_HELP["Music"])
        self.assertIn("skydrop --music", ST.SECTION_HELP["Music"])
        self.assertEqual(ST.FIELD_BY_KEY["music_play"][3], "choice:off,local8s,always")
        self.assertEqual(ST.FIELD_BY_KEY["music_player"][3], "choice:" + ",".join(MU.PLAYER_CHOICES))
        self.assertIn("never copies or sends your music", ST.FIELD_BY_KEY["music_folder"][4])
        self.assertIn("public domain", ST.FIELD_BY_KEY["music_tracks"][4])

    def test_defaults(self):
        self.assertEqual({k: DEFAULTS[k] for k in DEFAULTS if k.startswith("music_")},
                         {"music_play": "local8s", "music_volume": 60, "music_tracks": "mine", "music_shuffle": "on",
                          "music_folder": "", "music_player": "auto"})

    def settings(self):
        s = ST.Settings.__new__(ST.Settings)
        said = []
        s.say = lambda msg, style="": said.append((msg, style))
        music = types.SimpleNamespace(want=False, nexts=0)
        music.next = lambda: setattr(music, "nexts", music.nexts + 1)
        s.app = types.SimpleNamespace(cfg=cfg_with(), music=music, flash_msg="")

        def key():
            music.want = not music.want
            s.app.flash_msg = "Music on (~ stops it)" if music.want else "Music off (~ plays it)"
        s.app.music_key = key
        return s, said, music

    def test_the_buttons(self):
        s, said, music = self.settings()
        s.music_next()
        self.assertIn("isn't playing", said[-1][0])
        s.music_now()
        self.assertEqual(said[-1], ("Music on (~ stops it)", "good"))
        s.music_next()
        self.assertEqual(music.nexts, 1)
        home = tempfile.mkdtemp(prefix="sd-conf-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.object(MU, "MUSIC_DIR", os.path.join(home, "music")), \
                mock.patch.object(osdeps, "open_folder", return_value=True) as opened:
            s.music_open()
        opened.assert_called_once_with(os.path.join(home, "music"))
        self.assertTrue(os.path.isfile(os.path.join(home, "music", "README.txt")))
        self.assertIn("put MP3 files there", said[-1][0])
        with mock.patch.object(MU, "MUSIC_DIR", os.path.join(home, "music")), \
                mock.patch.object(osdeps, "open_folder", return_value=False):
            s.music_open()
        self.assertEqual(said[-1][1], "warn")

    def test_saving_tells_the_music(self):
        src = read("skydrop", "settings.py")
        self.assertIn("if music is not None and changed & MUSIC_KEYS:\n            music.reconfigure()", src)

    def test_opening_a_folder(self):
        where = tempfile.mkdtemp(prefix="sd-open-")
        self.addCleanup(shutil.rmtree, where, True)
        for mac, found, want in ((True, {"open": "/usr/bin/open"}, ["/usr/bin/open", where]),
                                 (False, {"xdg-open": "/usr/bin/xdg-open"}, ["/usr/bin/xdg-open", where]),
                                 (False, {"gio": "/usr/bin/gio"}, ["/usr/bin/gio", "open", where])):
            calls = []
            with mock.patch.object(osdeps, "WINDOWS", False), mock.patch.object(osdeps, "MACOS", mac), \
                    mock.patch.object(osdeps.shutil, "which", lambda name: found.get(name)), \
                    mock.patch.object(osdeps.subprocess, "Popen", lambda args, **kw: calls.append(args)):
                self.assertTrue(osdeps.open_folder(where))
            self.assertEqual(calls, [want])
        with mock.patch.object(osdeps, "WINDOWS", False), mock.patch.object(osdeps.shutil, "which", lambda n: None):
            self.assertFalse(osdeps.open_folder(where))              # no file manager
        self.assertFalse(osdeps.open_folder(os.path.join(where, "not-there")))


# ---------------------------------------------------------------------------- the live stream's sound
class TestLiveSounding(unittest.TestCase):
    def stream(self, state, kind="mpv", muted=False, can_mute=True, ffmpeg_sound=True):
        s = LV.LiveStream.__new__(LV.LiveStream)
        s.player = types.SimpleNamespace(kind=kind, can_mute=can_mute) if state else None
        s.state, s.muted = state, muted
        s.tools = types.SimpleNamespace(ffmpeg_sound=ffmpeg_sound)
        return s

    def test_when(self):
        self.assertTrue(self.stream("playing").sounding())
        self.assertTrue(self.stream("starting").sounding())
        self.assertTrue(self.stream("window").sounding())
        self.assertFalse(self.stream(None).sounding())
        self.assertFalse(self.stream("offline").sounding())
        self.assertFalse(self.stream("playing", muted=True).sounding())
        self.assertTrue(self.stream("playing", muted=True, can_mute=False).sounding())
        self.assertFalse(self.stream("playing", kind="ffmpeg", ffmpeg_sound=None).sounding())

    def test_a_player_that_says_little(self):
        """2026-12-07's nightly check: the screenshots' stand-in player had no kind, and the
        music's question ended the app. A player without one counts as mpv."""
        s = self.stream("playing")
        s.player = types.SimpleNamespace()
        self.assertTrue(s.sounding())
        s.muted = True
        self.assertTrue(s.sounding())                    # it can't be muted, so it still sounds


# ---------------------------------------------------------------------------- the command line
class TestCommandLine(unittest.TestCase):
    def test_music(self):
        f = Folder(self)
        f.add("Side A/song.mp3", id3(3, [(b"TIT2", latin("My Song")), (b"TPE1", latin("Me"))]) + FRAME)
        cfg = cfg_with(music_folder=f.path, music_tracks="all", music_shuffle="off")
        finder = lambda cfg, name: "/usr/bin/" + name if name == "mpg123" else None    # noqa: E731
        with mock.patch.object(MU, "ORDER", ("mpv", "mpg123")):
            out = MU.print_music(cfg, finder)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Music plays in Local on the 8s (L); ~ plays or stops it on any screen "
                                   "(Settings > Music).")
        self.assertEqual(lines[1], "Player: mpg123 (/usr/bin/mpg123)")
        self.assertTrue(lines[2].endswith("(1 track)"))
        self.assertEqual(lines[3], "Plays your music and skydrop's, in order:")
        self.assertTrue(lines[4].startswith("  My Song · Me  ("))
        self.assertIn("  Midnight Cruiser · Zane Little", lines)
        self.assertIn("public domain (CC0 1.0)", lines[-1])

    def test_no_player_and_windows(self):
        out = MU.print_music(cfg_with(music_play="off"), lambda cfg, name: None)
        self.assertIn("only when you press ~", out)
        self.assertIn("No music player found", out)
        with mock.patch.object(MU, "ORDER", ("windows", "mpv", "ffplay")):
            out = MU.print_music(cfg_with(), lambda cfg, name: "winmm" if name == "windows" else None)
        import check_exe
        self.assertEqual(check_exe.missing_music(out), [])
        self.assertEqual(check_exe.missing_music("Player: mpv"), list(check_exe.MUSIC_WANT))

    def test_the_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(MU, "find", lambda cfg, name, fp=None: None):
            self.assertEqual(cli.main(["--music"]), 0)
        self.assertIn("Music plays", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"COLUMNS": "100"}), \
                self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("--music", out.getvalue())

    def test_a_console_without_unicode(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="ascii")
        with mock.patch.object(sys, "stdout", out):
            cli.print_safely("♫ Blue Rain · Alex … done")
            out.flush()
        self.assertEqual(raw.getvalue().decode("ascii").strip(), "? Blue Rain - Alex ... done")


# ---------------------------------------------------------------------------- programs for every feature
def install_part():
    readme = read("README.md")
    start = readme.index("### Programs skydrop uses")
    return readme[start:re.compile(r"\n#{2,3} ").search(readme, start + 10).start()]


def nothing_here(system, **kw):
    """skydrop --check's program lines on a system where none of the programs is found."""
    args = dict(system=system, find=lambda name, configured="": None, choose=lambda cfg: (None, None, "x"),
                sound=lambda pref: None, module=lambda name: False, venv=False, app=False)
    args.update(kw)
    return cli.program_lines(cfg_with(), **args)


class TestProgramsForEveryFeature(unittest.TestCase):
    """2026-12-06: the install instructions name every program a feature needs. The music's
    players are in skydrop/programs.py and the README's table, skydrop --check says what each
    feature found and how to install the rest, and the installers point to it."""

    def test_every_music_player_is_listed(self):
        from skydrop import programs as PR
        music = {p.name for p in PR.PROGRAMS if p.feature == "Music"}
        want = {"Windows' own player" if name == "windows" else name for name in MU.BACKENDS}
        self.assertEqual(music, want)
        self.assertEqual(PR.FEATURES.index("Music"), PR.FEATURES.index("Sound") + 1)
        for p in PR.PROGRAMS:          # the same program installs the same way for every feature
            twin = next(q for q in PR.PROGRAMS if q.name == p.name)
            self.assertEqual((p.linux, p.macos, p.windows), (twin.linux, twin.macos, twin.windows), p.name)

    def test_install_commands(self):
        from skydrop import programs as PR
        for name, system, cmd in (("mpv", "windows", "winget install shinchiro.mpv"),
                                  ("mpg123", "linux", "sudo apt install mpg123"),
                                  ("mpg123", "macos", "brew install mpg123"),
                                  ("mpg123", "windows", ""),
                                  ("kitty", "macos", "brew install --cask kitty"),
                                  ("afplay", "macos", ""),
                                  ("espeak", "linux", "sudo apt install espeak-ng"),
                                  ("piper", "linux", "run skydrop's installer again"),
                                  ("deno", "linux", "curl -fsSL https://deno.land/install.sh | sh"),
                                  ("nothing-like-it", "linux", "")):
            self.assertEqual(PR.install_command(name, system), cmd, (name, system))
        block = install_part()
        for how in PR.packages("linux"):
            if how[0] == "web":                        # the same commands as the README's block
                self.assertIn(PR.web_command(how[1]) + "\n", block)
        self.assertIn(PR.here(), ("linux", "macos", "windows"))

    def test_the_readme_has_a_music_row(self):
        part = install_part()
        row = next(line for line in part.splitlines() if line.startswith("| [Music](#music) |"))
        for words in ("mpg123 (`mpg123`)", "libsndfile is 1.1 or later", "afplay, built in",
                      "Windows' own player, built in", "mpv (`shinchiro.mpv`)"):
            self.assertIn(words, row)
        self.assertIn("`skydrop --check` says what each feature found", flat(part))
        readme = read("README.md")
        music = readme[readme.index("## Music"):]
        self.assertIn("(#programs-skydrop-uses)", music[:music.index("\n## ", 5)])
        self.assertIn("skydrop --check            test every data source, and say what each feature found here",
                      readme)

    def test_check_when_everything_is_here(self):
        lines = cli.program_lines(cfg_with(), system="linux", find=lambda name, configured="": "/usr/bin/" + name,
                                  choose=lambda cfg: ("mpv", "/usr/bin/mpv", ""), sound=lambda pref: "pw-play",
                                  module=lambda name: True, venv=True, app=False)
        self.assertEqual(lines, ["Sound (the voice, the alarm): pw-play", "Music (~): mpv",
                                 "Desktop pop-ups: notify-send", "Live stream (&): yt-dlp, deno, mpv, ffmpeg",
                                 "skydrop --window: tkinter, ImageTk",
                                 "Future radar: numpy (it decodes about five times faster)"])

    def test_check_when_nothing_is_here(self):
        linux = "\n".join(nothing_here("linux"))
        for words in ("Sound (the voice, the alarm): needs aplay: sudo apt install alsa-utils",
                      "Music (~): no player; needs mpv: sudo apt install mpv",
                      "Desktop pop-ups: needs notify-send: sudo apt install libnotify-bin",
                      "deno: curl -fsSL https://deno.land/install.sh | sh; mpv: sudo apt install mpv",
                      "ImageTk: sudo apt install python3-pil.imagetk",
                      "to add it: sudo apt install python3-numpy"):
            self.assertIn(words, linux)
        self.assertEqual(linux.splitlines()[-1], cli.PROGRAMS_HELP)
        self.assertIn("to add it: run skydrop's installer again", "\n".join(nothing_here("linux", venv=True)))
        mac = "\n".join(nothing_here("macos"))
        for words in ("needs mpv: brew install mpv", "Desktop pop-ups: osascript, built in",
                      "needs yt-dlp: brew install yt-dlp; deno: brew install deno", "tkinter: brew install python-tk"):
            self.assertIn(words, mac)
        win = "\n".join(nothing_here("windows"))
        for words in ("needs mpv: winget install shinchiro.mpv", "Desktop pop-ups: PowerShell, built in",
                      "needs tkinter and ImageTk (skydrop.exe, the app, has them)",
                      "Sound (the voice, the alarm): none answered"):
            self.assertIn(words, win)
        app = "\n".join(nothing_here("windows", app=True))
        self.assertNotIn("--window", app)
        self.assertNotIn("numpy", app)

    def test_live_stream_needs_one_player(self):
        found = {"yt-dlp", "deno", "ffmpeg"}
        lines = nothing_here("linux", find=lambda name, configured="": name if name in found else None)
        self.assertIn("Live stream (&): yt-dlp, deno, ffmpeg", lines)
        note = "mpv isn't here, so ffplay plays"
        lines = nothing_here("linux", choose=lambda cfg: ("ffplay", "/usr/bin/ffplay", note))
        self.assertIn("Music (~): ffplay (mpv isn't here, so ffplay plays)", lines)

    def test_check_says_it_without_a_location_too(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(cli.DataStore, "_location", lambda self, cfg: None), \
                mock.patch.object(cli, "program_lines", lambda cfg: ["Music (~): mpv"]):
            self.assertEqual(cli.main(["--check"]), 1)
        self.assertIn("info  Music (~): mpv", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"COLUMNS": "200"}), \
                self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("say what each feature found here", flat(out.getvalue()))

    def test_the_music_hint_uses_the_list(self):
        with mock.patch.object(osdeps, "WINDOWS", True), mock.patch.object(osdeps, "MACOS", False):
            self.assertIn("winget install shinchiro.mpv", MU.install_hint())

    def test_the_installers_point_to_it(self):
        sh = read("install.sh")
        self.assertIn("""'  Music:      press %s~%s on any screen; your own MP3s go in %s\\n' "$B" "$N" """
                      """"$(tilde "$CONF_DIR")/music\"""", sh)
        self.assertIn("%sskydrop --check%s says what each feature found here", sh)
        self.assertIn('under "Programs skydrop uses"', sh)
        with open(os.path.join(ROOT, "install.ps1"), "rb") as fh:
            ps1 = fh.read()
        self.assertEqual(ps1.count(b"\n"), ps1.count(b"\r\n"))
        ps1.decode("ascii")
        self.assertIn(b"your own MP3s go in $(Tilde $ConfDir)\\music", ps1)
        self.assertIn(b"skydrop --check says what each feature found here", ps1)
        self.assertIn(b'under ""Programs skydrop uses"""', ps1)


# ---------------------------------------------------------------------------- the release files
class TestArchives(unittest.TestCase):
    def test_gzip_with_stored_parts(self):
        rng = random.Random(5)
        noise = bytes(rng.randrange(256) for _ in range(200000))
        data = b"text " * 30000 + noise + b"more text " * 20000
        a = len(b"text " * 30000)
        out = BR.gzip_bytes(data, 1796558400, [(a, a + len(noise))])
        self.assertEqual(gzip.decompress(out), data)
        self.assertEqual(out[:10], b"\x1f\x8b\x08\x00" + (1796558400).to_bytes(4, "little") + b"\x02\xff")
        # the noise sits in stored blocks: each a 5-byte head (no "last" mark, LEN, NLEN), then its bytes
        pos, got = out.find(noise[:1000]) - 5, b""
        while len(got) < len(noise):
            self.assertEqual(out[pos] & 0x07, 0)                     # stored, and not the last block
            ln, nln = int.from_bytes(out[pos + 1:pos + 3], "little"), int.from_bytes(out[pos + 3:pos + 5], "little")
            self.assertEqual(ln ^ nln, 0xFFFF)
            got += out[pos + 5:pos + 5 + ln]
            pos += 5 + ln
        self.assertEqual(got, noise)
        self.assertEqual(gzip.decompress(BR.gzip_bytes(b"", 0)), b"")
        self.assertEqual(gzip.decompress(BR.gzip_bytes(data, 0)), data)
        self.assertEqual(gzip.decompress(BR.gzip_bytes(noise, 0, [(0, len(noise))])), noise)

    def test_the_tracks_bytes_stay_as_they_are(self):
        work = tempfile.mkdtemp(prefix="sd-rel-")
        self.addCleanup(shutil.rmtree, work, True)
        track = os.path.join(ROOT, "skydrop", "music", MU.TRACKS[1][0])
        with open(track, "rb") as fh:
            mp3 = fh.read()
        entries = [("top/a.txt", b"hello " * 1000, 0o644), ("top/skydrop/music/t.mp3", mp3, 0o644),
                   ("top/z.txt", b"bye " * 1000, 0o644)]
        tgz = os.path.join(work, "t.tar.gz")
        BR.write_tar(tgz, entries, 1796558400)
        with open(tgz, "rb") as fh:
            raw = fh.read()
        with tarfile.open(tgz) as tar:
            self.assertEqual(tar.extractfile("top/skydrop/music/t.mp3").read(), mp3)
        # in stored blocks: every 1000 bytes of it are in the file as they are, but at the blocks' seams
        found = sum(mp3[i:i + 1000] in raw for i in range(0, len(mp3) - 1000, 50000))
        self.assertGreaterEqual(found, len(range(0, len(mp3) - 1000, 50000)) - 2)
        z = os.path.join(work, "t.zip")
        BR.write_zip(z, entries, 1796558400)
        with zipfile.ZipFile(z) as zf:
            info = {i.filename: i for i in zf.infolist()}
            self.assertEqual(info["top/skydrop/music/t.mp3"].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(info["top/a.txt"].compress_type, zipfile.ZIP_DEFLATED)
            self.assertEqual(zf.read("top/skydrop/music/t.mp3"), mp3)
        with open(z, "rb") as fh:
            self.assertIn(mp3, fh.read())

    def test_the_deb_repacked(self):
        body = io.BytesIO()
        with tarfile.open(fileobj=body, mode="w") as tar:
            for name, data in (("./usr/x.txt", b"x" * 5000), ("./usr/lib/skydrop/skydrop/music/m.mp3", b"\xff" * 3001)):
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                tar.addfile(ti, io.BytesIO(data))
        data_tar = body.getvalue()

        def member(name, data):
            head = (name.encode().ljust(16) + b"1796558400".ljust(12) + b"0".ljust(6) + b"0".ljust(6)
                    + b"100644".ljust(8) + str(len(data)).encode().ljust(10) + b"`\n")
            return head + data + (b"\n" if len(data) % 2 else b"")
        deb = b"!<arch>\n" + member("debian-binary", b"2.0\n") + member("control.tar", b"c" * 1025) + \
            member("data.tar", data_tar)
        work = tempfile.mkdtemp(prefix="sd-deb-")
        self.addCleanup(shutil.rmtree, work, True)
        path = os.path.join(work, "t.deb")
        with open(path, "wb") as fh:
            fh.write(deb)
        BR.gzip_deb(path, 1796558400)
        with open(path, "rb") as fh:
            got = BR.ar_members(fh.read())
        self.assertEqual([n for _h, n, _b in got], ["debian-binary", "control.tar.gz", "data.tar.gz"])
        self.assertEqual(gzip.decompress(got[1][2]), b"c" * 1025)
        self.assertEqual(gzip.decompress(got[2][2]), data_tar)
        self.assertIn(b"\xff" * 3001, got[2][2])                  # the music's bytes as they are
        for head, name, body in got:
            self.assertEqual(int(head[48:58]), len(body))
            self.assertEqual(head[16:48], b"1796558400".ljust(12) + b"0".ljust(6) + b"0".ljust(6) + b"100644".ljust(8))

    @unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb is Debian's")
    def test_dpkg_reads_it(self):
        out = tempfile.mkdtemp(prefix="sd-deb-")
        self.addCleanup(shutil.rmtree, out, True)
        deb = BR.build_deb(out, VERSION)
        listing = subprocess.run(["dpkg-deb", "-c", deb], capture_output=True, text=True, check=True).stdout
        for _file, *_rest in MU.TRACKS:
            self.assertIn(f"./usr/lib/skydrop/skydrop/music/{_file}", listing)
        x = os.path.join(out, "x")
        subprocess.run(["dpkg-deb", "-x", deb, x], check=True)
        with open(os.path.join(x, "usr", "lib", "skydrop", "skydrop", "music", MU.TRACKS[0][0]), "rb") as a, \
                open(os.path.join(ROOT, "skydrop", "music", MU.TRACKS[0][0]), "rb") as b:
            self.assertEqual(a.read(), b.read())
        info = subprocess.run(["dpkg-deb", "-I", deb], capture_output=True, text=True, check=True).stdout
        self.assertIn(f"Version: {VERSION}", info)

    def test_the_windows_app_carries_them(self):
        src = read("tools", "build_exe.py")
        self.assertIn('"--add-data", f"{music}{os.pathsep}skydrop/music"', src)
        check = read("tools", "check_exe.py")
        self.assertIn('run(exe, ["--music"], env)', check)
        self.assertIn('"CC0 1.0 Universal"', check)

    def test_an_installed_copy_has_them(self):
        import check_install
        self.assertNotIn("music", " ".join(check_install.problems(ROOT, VERSION)))
        app = tempfile.mkdtemp(prefix="sd-app-")
        self.addCleanup(shutil.rmtree, app, True)
        shutil.copytree(os.path.join(ROOT, "skydrop"), os.path.join(app, "skydrop"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        os.remove(os.path.join(app, "skydrop", "music", MU.TRACKS[2][0]))
        with open(os.path.join(app, "skydrop", "music", MU.TRACKS[3][0]), "r+b") as fh:
            fh.truncate(20)
        run = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "check_install.py"), app, VERSION],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn(f"skydrop's music has no {MU.TRACKS[2][0]}", run.stderr)
        self.assertIn(f"skydrop/music/{MU.TRACKS[3][0]} isn't {MU.TRACKS[3][1]}", run.stderr)



# ---------------------------------------------------------------------------- uninstall
class TestUninstall(unittest.TestCase):
    def test_the_scripts_say_so(self):
        sh = read("uninstall.sh")
        self.assertIn('! -name README.txt', sh)
        self.assertIn("kept your music in", sh)
        with open(os.path.join(ROOT, "uninstall.ps1"), "rb") as fh:
            ps1 = fh.read()
        ps1.decode("ascii")
        self.assertNotIn(b"\n", ps1.replace(b"\r\n", b""))
        self.assertIn(b'Say "deleted your settings; kept your music in $Music"', ps1)
        self.assertIn(b'Where-Object { $_.Name -ne "README.txt" }', ps1)

    def test_home_shows_as_a_tilde_in_every_bash(self):
        """macOS's bash 3.2 keeps the backslash of ${p/#$HOME/\\~} (it printed \\~/.config/...):
        both scripts shorten paths with a case and printf '~%s' instead."""
        for name in ("install.sh", "uninstall.sh"):
            sh = read(name)
            self.assertNotIn("/\\~}", sh, name)
            self.assertIn("""tilde() { case "$1" in "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;""", sh, name)
        if not osdeps.WINDOWS and shutil.which("bash"):      # Windows' bash.exe is WSL's, if any
            fn = read("uninstall.sh").split("\n")
            line = next(ln for ln in fn if ln.startswith("tilde() {"))
            run = subprocess.run(["bash", "-c", line + '; tilde "$HOME/.config/skydrop"; echo; tilde /etc/x'],
                                 env=dict(os.environ, HOME="/tmp/h o*me"), capture_output=True, text=True)
            self.assertEqual(run.stdout.split("\n")[:2], ["~/.config/skydrop", "/etc/x"])

    @unittest.skipIf(osdeps.WINDOWS or not shutil.which("bash") or os.geteuid() == 0,
                     "uninstall.sh runs as a normal user on Linux and macOS")
    def test_purge_keeps_your_music(self):
        home = tempfile.mkdtemp(prefix="sd-home-")
        self.addCleanup(shutil.rmtree, home, True)
        conf = os.path.join(home, ".config", "skydrop")
        for rel, text in (("config.json", "{}"), ("palettes/a.pal", "x"), ("music/README.txt", "note"),
                          ("music/Album/song.mp3", "mp3")):
            p = os.path.join(conf, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)
        env = {"HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        run = subprocess.run(["bash", os.path.join(ROOT, "uninstall.sh"), "--purge"], env=env, capture_output=True,
                             text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("kept your music in ~/.config/skydrop/music", run.stdout)
        left = sorted(os.path.relpath(os.path.join(r, f), conf) for r, _d, fs in os.walk(conf) for f in fs)
        self.assertEqual(left, [os.path.join("music", "Album", "song.mp3")])
        os.remove(os.path.join(conf, "music", "Album", "song.mp3"))
        with open(os.path.join(conf, "config.json"), "w") as fh:
            fh.write("{}")
        run = subprocess.run(["bash", os.path.join(ROOT, "uninstall.sh"), "--purge"], env=env, capture_output=True,
                             text=True)
        self.assertIn("deleted your settings", run.stdout)
        self.assertFalse(os.path.exists(conf))                   # no music: all of it goes


# ---------------------------------------------------------------------------- the texts
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 6, 0))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))

    def test_changelog_readme_and_notes(self):
        self.assertIn("## 4.6.0", read("CHANGELOG.md"))
        readme = flat(read("README.md"))
        for words in ("## Music", "| ~ | plays the background music, or stops it, on any screen",
                      "skydrop --music", "`~/.config/skydrop/music/`", "`%APPDATA%\\skydrop\\music\\`",
                      "Live stream, Music, OpenWeather", "which keeps the music you put in its music folder",
                      "s reads the page, ~ music, Esc leaves", "Zane Little and Alex McCulloch (Pro Sensory)",
                      "[Music](#music)"):
            self.assertIn(words, readme)
        self.assertIn("4.6.0, background music", read("release", "release-notes.md"))


# ---------------------------------------------------------------------------- the screenshots
class TestScreenshots(unittest.TestCase):
    """tools/screenshots.py shows the music playing in Local on the 8s, but nothing plays."""

    def test_the_music_plays_nothing(self):
        import screenshots as SS
        own = MU.Music
        self.addCleanup(setattr, MU, "Music", own)
        SS.simulate_music()
        self.assertIsNot(MU.Music, own)
        cfg = cfg_with(music_tracks="skydrop", music_shuffle="off")
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a player ran")):
            mu = MU.Music(cfg)
            mu.want = True
            for _ in range(3):               # no thread: the steps by hand
                mu._step()
            self.assertEqual(mu.state, "playing")
            self.assertEqual(mu.track.title, MU.TRACKS[0][1])
            self.assertEqual(mu.player_info()[0], "mpv")
            mu.held = True                   # an alarm: it pauses, as a real player would
            mu._step()
            self.assertEqual(mu.state, "held")
            mu.held, mu.want = False, False
            mu._step()
            self.assertEqual(mu.state, "off")

    def test_the_readme_says_so(self):
        text = flat(read("tools", "screenshots.py"))
        self.assertIn("nothing played while the pictures were taken", text)
        self.assertIn('snap("credits", "Credits (? then c): everyone whose work skydrop uses"', text)

    def test_the_stand_ins_are_whole(self):
        """2026-12-07's nightly check: the live stream's stand-in player had no kind, so the
        session ended after live-stream.png; and the credits caption ran into the next one."""
        import screenshots as SS
        saved = LV.LiveStream
        self.addCleanup(setattr, LV, "LiveStream", saved)
        SS.simulate_live_stream()
        sim = LV.LiveStream
        self.assertIsNot(sim, saved)
        import inspect
        src = inspect.getsource(SS.simulate_live_stream)
        self.assertIn('kind = "mpv"', src)
        from PIL import Image, ImageDraw, ImageFont
        d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        font = ImageFont.truetype(os.path.join(ROOT, "skydrop", "fonts", "DejaVuSans.ttf"), 13)
        self.assertEqual(SS.fit_label(d, "Theme: midnight", font, 420), "Theme: midnight")
        long = "Credits (? then c): the data, maps, fonts, code, music, voices and programs skydrop uses"
        cut = SS.fit_label(d, long, font, 420)
        self.assertTrue(cut.endswith("…") and d.textlength(cut, font=font) <= 420, cut)
        self.assertTrue(long.startswith(cut[:-1]))
