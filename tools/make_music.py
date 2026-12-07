"""Make skydrop's own music (skydrop/music/*.mp3) again from the composer's files.

    python3 tools/make_music.py [--out FOLDER] [--keep FOLDER]

The four tracks are smooth jazz by Kevin MacLeod, from incompetech.com, under the Creative Commons
Attribution 4.0 license (CC BY 4.0): anyone may share and change them as long as they credit him, link
the license and say what they changed. What skydrop changes: the silence at each end is trimmed and the
last moments fade out; each is made quieter or louder, all to about -16 LUFS, with a limiter keeping
the loudest peaks under -1.5 dB (only Bossa Antigua and Airport Lounge reach it). Then FFmpeg (with
LAME) encodes it as a variable-bitrate MP3 (about 115 kbit/s, 44.1 kHz stereo) with a plain ID3v2.3 tag:
title, composer, "skydrop" as the album, the credit and license, and the page it came from. Needs ffmpeg
with libmp3lame and soxr; another FFmpeg or LAME version gives files that sound the same but differ in
their bytes. skydrop/music/LICENSE-CC-BY-4.0.txt says the same for whoever gets the files.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = "https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
PAGE = "https://incompetech.com/music/royalty-free/index.html?isrc="
RESAMPLE = "aresample=44100:resampler=soxr:precision=28"
LIMIT = "alimiter=limit=0.8414:attack=5:release=80:level=false:latency=true"      # -1.5 dB
LICENSE = "Creative Commons Attribution 4.0 International (CC BY 4.0)"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CHANGES = "skydrop trimmed it, changed its loudness and encoded it again"

# (file, title, composer, page, source file, filters, gain in dB), in the order they play
TRACKS = [
    ("night-in-venice.mp3", "Night in Venice", "Kevin MacLeod", PAGE + "USUAN1900056", "Night in Venice.mp3",
     "atrim=start=0.55:end=216.75,asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st=216.0:d=0.2", -4.50),
    ("airport-lounge.mp3", "Airport Lounge", "Kevin MacLeod", PAGE + "USUAN1100806", "Airport Lounge.mp3",
     "atrim=end=303.0,afade=t=out:st=302.7:d=0.3", -0.28),
    ("study-and-relax.mp3", "Study And Relax", "Kevin MacLeod", PAGE + "USUAN1900030", "Study And Relax.mp3",
     "atrim=end=218.0,afade=t=out:st=217.5:d=0.5", 2.71),
    ("bossa-antigua.mp3", "Bossa Antigua", "Kevin MacLeod", PAGE + "USUAN1700069", "Bossa Antigua.mp3",
     "atrim=start=0.4:end=281.75,asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st=280.85:d=0.5", 5.58),
]


def fetch(name, folder):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        print(f"  downloading {name}")
        req = urllib.request.Request(FILES + urllib.parse.quote(name), headers={"User-Agent": "skydrop-tools"})
        with urllib.request.urlopen(req, timeout=300) as r, open(path + ".part", "wb") as fh:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
        os.replace(path + ".part", path)
    return path


def encode(src, out, title, composer, page, filters, gain):
    credit = f"{composer} (incompetech.com), licensed under {LICENSE}: {LICENSE_URL}. {CHANGES}."
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                    "-map", "0:a:0", "-af", f"{RESAMPLE},{filters},volume={gain:.2f}dB,{LIMIT}", "-map_metadata", "-1",
                    "-map_chapters", "-1", "-c:a", "libmp3lame", "-q:a", "6", "-ar", "44100", "-ac", "2",
                    "-id3v2_version", "3", "-write_id3v1", "0", "-metadata", f"title={title}",
                    "-metadata", f"artist={composer}", "-metadata", "album=skydrop", "-metadata", f"copyright={credit}",
                    "-metadata", f"comment={page}", "-fflags", "+bitexact", "-flags:a", "+bitexact", out], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make skydrop's own music again from the composer's files.")
    ap.add_argument("--out", default=os.path.join(ROOT, "skydrop", "music"), help="where the MP3s go")
    ap.add_argument("--keep", help="keep the downloads in this folder (default: a temporary one)")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    work = args.keep or tempfile.mkdtemp(prefix="skydrop-music-")
    os.makedirs(work, exist_ok=True)
    for name, title, composer, page, source, filters, gain in TRACKS:
        print(f"{title} ({composer})")
        encode(fetch(source, work), os.path.join(args.out, name), title, composer, page, filters, gain)
    print(f"Done: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
