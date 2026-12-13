"""4.6.1: smooth jazz. The four tracks that come with skydrop are now Kevin MacLeod's Night in
Venice, Airport Lounge, Study And Relax and Bossa Antigua (incompetech.com), under the Creative
Commons Attribution 4.0 license, in place of 4.6.0's public-domain tracks.

Here: the tracks, their tags and the loudness they play at; the credit CC BY asks for (in the
license file, the credits, CREDITS.md, skydrop --music, skydrop --licenses, Settings and the
.deb's copyright file) and what skydrop changed; the license's text as Creative Commons wrote it;
the tool that makes the tracks; what the Windows app's check looks for; the texts."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp(prefix="sd-cache-"))
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="sd-config-"))

from skydrop import VERSION, cli, credits  # noqa: E402
from skydrop import music as MU  # noqa: E402
from skydrop import settings as ST  # noqa: E402
from skydrop.config import DEFAULTS  # noqa: E402

import build_release as BR  # noqa: E402

TITLES = ["Night in Venice", "Airport Lounge", "Study And Relax", "Bossa Antigua"]
PAGE = "https://incompetech.com/music/royalty-free/index.html?isrc="
ISRC = ["USUAN1900056", "USUAN1100806", "USUAN1900030", "USUAN1700069"]
CREDIT = "Licensed under Creative Commons: By Attribution 4.0 License"
# the legal code, from "Attribution 4.0 International" on, as creativecommons.org/licenses/by/4.0/legalcode.txt
# has it (its two curly quotes, in Creative Commons' note after the license, made straight)
LEGAL_SHA256 = "50bfbf25300f4b6c06f5c286bc9f63b2fe43a548233d633a6798a78a785bdb98"


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def flat(s):
    return re.sub(r"\s+", " ", s)


def music_rows():
    return dict(credits.SECTIONS)["Music"]


# ---------------------------------------------------------------------------- the tracks
class TestTheTracks(unittest.TestCase):
    def test_four_by_kevin_macleod_in_this_order(self):
        self.assertEqual([t[1] for t in MU.TRACKS], TITLES)
        self.assertEqual([t[0] for t in MU.TRACKS],
                         ["night-in-venice.mp3", "airport-lounge.mp3", "study-and-relax.mp3", "bossa-antigua.mp3"])
        self.assertEqual({t[2] for t in MU.TRACKS}, {"Kevin MacLeod"})
        self.assertEqual([t[3] for t in MU.TRACKS], [PAGE + i for i in ISRC])
        self.assertEqual([t.title for t in MU.own_tracks()], TITLES)
        self.assertEqual(MU.LICENSE, "Creative Commons Attribution 4.0 International (CC BY 4.0)")
        self.assertEqual(MU.LICENSE_URL, "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(MU.LICENSE_FILE, "LICENSE-CC-BY-4.0.txt")

    def test_4_6_0s_tracks_are_gone(self):
        names = os.listdir(os.path.join(ROOT, "skydrop", "music"))
        for old in ("midnight-cruiser.mp3", "blue-rain.mp3", "apple-cider.mp3", "elevator-music-2.mp3",
                    "LICENSE-CC0.txt"):
            self.assertNotIn(old, names)

    def test_their_tags_give_the_credit(self):
        for file, title, artist, page in MU.TRACKS:
            with open(os.path.join(ROOT, "skydrop", "music", file), "rb") as fh:
                head = fh.read(4096)
            for words in (title, "Kevin MacLeod (incompetech.com)", MU.LICENSE, MU.LICENSE_URL, page,
                          "skydrop trimmed it, changed its loudness and encoded it again"):
                self.assertIn(words.encode("latin-1"), head, file)

    def test_their_size(self):
        sizes = [os.path.getsize(os.path.join(ROOT, "skydrop", "music", t[0])) for t in MU.TRACKS]
        for size in sizes:
            self.assertTrue(2_000_000 < size < 5_000_000, size)           # 3.5 to 5 minutes at ~90-120 kbit/s
        self.assertLess(sum(sizes), 14_000_000)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_all_as_loud_as_4_6_0s_and_none_clips(self):
        for file, *_rest in MU.TRACKS:
            out = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i",
                                  os.path.join(ROOT, "skydrop", "music", file), "-af", "ebur128=peak=sample",
                                  "-f", "null", "-"], capture_output=True, text=True).stderr
            summary = out[out.rindex("Summary:"):]
            loud = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1))
            peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary).group(1))
            self.assertTrue(-16.5 <= loud <= -15.5, (file, loud))
            self.assertLess(peak, -1.0, file)


# ---------------------------------------------------------------------------- the license file
class TestTheLicenseFile(unittest.TestCase):
    def setUp(self):
        self.text = read("skydrop", "music", MU.LICENSE_FILE)

    def test_the_credit_as_he_asks_for_it(self):
        for _file, title, _artist, page in MU.TRACKS:
            self.assertIn(f'"{title}" Kevin MacLeod (incompetech.com)\n  {page}\n', self.text)
        self.assertIn(f"{CREDIT}\nhttps://creativecommons.org/licenses/by/4.0/\n", self.text)

    def test_what_skydrop_changed(self):
        said = flat(self.text)
        for words in ("What skydrop changed: it trimmed the silence and near-silence from the ends of the tracks",
                      "all four play at the same loudness (about -16 LUFS)",
                      "a limiter holding the loudest peaks of Airport Lounge and Bossa Antigua under -1.5 dB",
                      "encoded them again as MP3", "tools/make_music.py makes them again",
                      "The music is copyright Kevin MacLeod."):
            self.assertIn(words, said)

    def test_the_license_as_creative_commons_wrote_it(self):
        legal = self.text[self.text.index("Attribution 4.0 International\n"):]
        self.assertEqual(hashlib.sha256(legal.encode("ascii")).hexdigest(), LEGAL_SHA256)
        for words in ("Creative Commons Attribution 4.0 International Public License", "Section 1 -- Definitions.",
                      "Section 3 -- License Conditions.", "Section 8 -- Interpretation."):
            self.assertIn(words, legal)

    def test_plain_ascii_and_unix_lines(self):
        with open(os.path.join(ROOT, "skydrop", "music", MU.LICENSE_FILE), "rb") as fh:
            data = fh.read()
        data.decode("ascii")
        self.assertNotIn(b"\r", data)
        self.assertNotIn(b"CC0 1.0 Universal", data)                      # 4.6.0's dedication

    def test_git_checks_it_out_with_unix_lines_on_windows_too(self):
        # without a rule, Git for Windows (core.autocrlf) gives .txt files CRLF lines: CI's Windows
        # runners did, and the Windows app would carry the license with other lines than the downloads
        rules = [line.split() for line in read(".gitattributes").splitlines()]
        self.assertIn(["*.txt", "text", "eol=lf"], rules)

    def test_skydrop_licenses_prints_it(self):
        lic = cli.licenses_text()
        self.assertIn('"Night in Venice" Kevin MacLeod (incompetech.com)', lic)
        self.assertIn("Creative Commons Attribution 4.0 International Public License", lic)
        self.assertNotIn("CC0 1.0 Universal", lic)


# ---------------------------------------------------------------------------- the credits
class TestTheCredits(unittest.TestCase):
    def test_the_music_section(self):
        rows = music_rows()
        intro = flat(rows[0][1])
        self.assertEqual(rows[0][0], "")
        for words in ("four smooth jazz tracks by Kevin MacLeod (incompetech.com)",
                      "licensed under Creative Commons: By Attribution 4.0 License "
                      "(https://creativecommons.org/licenses/by/4.0/)",
                      "skydrop trimmed the silence at their ends, made them all the same loudness",
                      "encoded them again as MP3", "skydrop/music/LICENSE-CC-BY-4.0.txt"):
            self.assertIn(words, intro)
        self.assertEqual(rows[1:5], [(title, f"Kevin MacLeod (incompetech.com), {page}")
                                     for _file, title, _artist, page in MU.TRACKS])
        self.assertEqual(rows[5][0], "Your own music")
        words = flat(" ".join(w + " " + t for w, t in rows))
        for gone in ("public domain", "CC0", "OpenGameArt", "Zane Little", "McCulloch"):
            self.assertNotIn(gone, words)

    def test_credits_md_has_it(self):
        md = read("CREDITS.md")
        self.assertEqual(md, credits.markdown())
        for _file, title, _artist, page in MU.TRACKS:
            self.assertIn(f"- **{title}**: Kevin MacLeod (incompetech.com),\n  {page}\n", md)

    def test_skydrop_credits_prints_it(self):
        out = flat(credits.text(100))
        for _file, title, _artist, page in MU.TRACKS:
            self.assertIn(f"{title} Kevin MacLeod (incompetech.com), {page}", out)
        self.assertIn("licensed under Creative Commons: By Attribution 4.0 License "
                      "(https://creativecommons.org/licenses/by/4.0/)", out)

    def test_skydrop_music_names_the_credit(self):
        out = MU.print_music(dict(DEFAULTS, music_tracks="skydrop", music_shuffle="off"), lambda cfg, name: None)
        lines = out.splitlines()
        for title in TITLES:
            self.assertIn(f"  {title} · Kevin MacLeod", lines)
        self.assertEqual(lines[-1], "skydrop's own tracks: Kevin MacLeod (incompetech.com), licensed under Creative "
                                    "Commons: By Attribution 4.0 (CC BY 4.0); skydrop --credits says more.")

    def test_settings_says_whose_they_are(self):
        said = ST.FIELD_BY_KEY["music_tracks"][4]
        self.assertIn("smooth jazz by Kevin MacLeod (incompetech.com)", said)
        self.assertIn("Creative Commons: By Attribution 4.0", said)
        self.assertNotIn("public domain", said)

    def test_the_debs_copyright_file(self):
        text = BR.copyright_file()
        self.assertIn("Files: skydrop/music/*\nCopyright: Kevin MacLeod (incompetech.com)\nLicense: CC-BY-4.0\n"
                      "Comment: Background music, smooth jazz by Kevin MacLeod (incompetech.com),\n"
                      " licensed under Creative Commons: By Attribution 4.0 License\n"
                      " (https://creativecommons.org/licenses/by/4.0/):\n", text)
        self.assertIn(" (tools/make_music.py). skydrop/music/LICENSE-CC-BY-4.0.txt says the same.\n", text)
        self.assertIn("\nLicense: CC-BY-4.0\n Attribution 4.0 International\n .\n ====", text)
        self.assertIn(" Creative Commons may be contacted at creativecommons.org.\n", text)
        self.assertNotIn("CC0-1.0", text)                                  # 4.6.0's
        self.assertEqual(text.count("\nLicense: CC-BY-4.0\n"), 2)        # the music's, and the license's text

    def test_the_debs_copyright_file_from_a_checkout_with_crlf_lines(self):
        want = BR.copyright_file()
        real = BR.read
        with mock.patch.object(BR, "read", lambda path, crlf=False: real(path, crlf=True)):
            self.assertEqual(BR.copyright_file(), want)


# ---------------------------------------------------------------------------- the tools
class TestTheTools(unittest.TestCase):
    def test_make_music(self):
        import make_music
        self.assertEqual(make_music.FILES, "https://incompetech.com/music/royalty-free/mp3-royaltyfree/")
        self.assertEqual([t[4] for t in make_music.TRACKS], [f"{t}.mp3" for t in TITLES])
        self.assertEqual(make_music.LICENSE, MU.LICENSE)
        self.assertEqual(make_music.LICENSE_URL, MU.LICENSE_URL)
        for _f, _t, _c, _p, _src, filters, gain in make_music.TRACKS:
            self.assertTrue(-6 < gain < 6, gain)
            self.assertIn("afade=t=out", filters)
        self.assertIn("alimiter=limit=0.8414", make_music.LIMIT)          # -1.5 dB
        self.assertIn("level=false", make_music.LIMIT)                    # no make-up gain
        self.assertIn("{LIMIT}", read("tools", "make_music.py"))

    def test_the_windows_apps_check(self):
        import check_exe
        self.assertEqual(check_exe.MUSIC_WANT, ("Player: Windows' own player",) + tuple(TITLES))
        self.assertIn("Kevin MacLeod (incompetech.com)", check_exe.CREDITS_WANT)
        self.assertEqual(check_exe.missing_credits(credits.text(100)), [])
        self.assertIn('"Attribution 4.0 International"', read("tools", "check_exe.py"))


# ---------------------------------------------------------------------------- the texts
class TestRelease(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in VERSION.split(".")), (4, 6, 1))
        self.assertIn(f'VERSION="{VERSION}"', read("install.sh"))
        self.assertIn(f'$Version = "{VERSION}"', read("install.ps1"))

    def test_changelog(self):
        log = read("CHANGELOG.md")
        self.assertIn("## 4.6.1\n\nSmooth jazz in place of the music skydrop came with.", log)
        entry = flat(log[log.index("## 4.6.1"):log.index("## 4.6.0")])
        for words in ("Night in Venice", "Airport Lounge", "Study And Relax", "Bossa Antigua",
                      "Kevin MacLeod (incompetech.com)", "Creative Commons Attribution 4.0",
                      "about 6 MB bigger"):
            self.assertIn(words, entry)

    def test_readme(self):
        readme = flat(read("README.md"))
        for words in ("skydrop's own smooth jazz, or the MP3s you put in your music folder",
                      "Four smooth jazz tracks come with skydrop: Night in Venice, Airport Lounge, Study And "
                      "Relax and Bossa Antigua, by Kevin MacLeod (incompetech.com), licensed under Creative "
                      "Commons: By Attribution 4.0 (CC BY 4.0).",
                      "The music is by Kevin MacLeod (incompetech.com), licensed under Creative Commons: By "
                      "Attribution 4.0"):
            self.assertIn(words, readme)
        for gone in ("Zane Little", "McCulloch", "OpenGameArt", "public-domain tracks"):
            self.assertNotIn(gone, readme)

    def test_release_notes(self):
        notes = read("release", "release-notes.md")
        self.assertRegex(notes.splitlines()[0], r"^skydrop 4\.6\.\d+ .*4\.6\.1 brought \*\*smooth jazz\*\*|"
                                                r"^skydrop 4\.6\.1 brings \*\*smooth jazz\*\*")
        self.assertIn("* **4.6.1, smooth jazz**", notes)
        self.assertIn("| Screenshots | `skydrop-4.6.0-screenshots.zip` |", notes)   # 4.6.0's, kept
        self.assertIn("taken with 4.6.0 (before the smooth jazz)", notes)
        for line in notes.splitlines():                     # no line of a list item starts a quote or a list
            if line.startswith("  "):
                self.assertFalse(line.lstrip().startswith((">", "- ", "+ ", "* ", "#")), line)

    def test_the_old_tracks_are_named_only_in_the_history(self):
        for path in (("skydrop", "music.py"), ("skydrop", "credits.py"), ("skydrop", "settings.py"),
                     ("tools", "make_music.py"), ("tools", "build_release.py"), ("tools", "check_exe.py"),
                     ("CREDITS.md",), ("README.md",)):
            text = read(*path)
            for gone in ("Zane Little", "McCulloch", "Midnight Cruiser", "opengameart"):
                self.assertNotIn(gone, text, path)


if __name__ == "__main__":
    unittest.main()
