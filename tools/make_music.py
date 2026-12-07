"""Make skydrop's own music (skydrop/music/*.mp3) again from the composers' files.

    python3 tools/make_music.py [--out FOLDER] [--keep FOLDER]

Each track comes from OpenGameArt.org, where its composer dedicated it to the public domain
(CC0 1.0): the composer's own WAV where there is one (Blue Rain has only an MP3). Each is made
quieter, all to about -16 LUFS; the end of a track that stops at full volume fades out, and
silence at the ends is trimmed. Then FFmpeg (with LAME) encodes it as a variable-bitrate MP3
(about 115 kbit/s, 44.1 kHz stereo) with a plain ID3v2.3 tag: title, composer, "skydrop" as the
album, the license and the page it came from. Needs ffmpeg with libmp3lame and soxr; another
FFmpeg or LAME version gives files that sound the same but differ in their bytes.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = "https://opengameart.org/sites/default/files/"
RESAMPLE = "aresample=44100:resampler=soxr:precision=28"
LICENSE = "CC0 1.0 Universal (public domain)"

# (file, title, composer, page, source file, filters, gain in dB)
TRACKS = [
    ("midnight-cruiser.mp3", "Midnight Cruiser", "Zane Little", "https://opengameart.org/content/midnight-cruiser",
     "midnight_cruiser.wav", "afade=t=out:st=139.36:d=5", -3.10),
    ("blue-rain.mp3", "Blue Rain", "Alex McCulloch (Pro Sensory)", "https://opengameart.org/content/blue-rain",
     "blue_rain_0.mp3", "atrim=start=1.8:end=87.5,asetpts=PTS-STARTPTS,afade=t=in:d=0.1", -4.90),
    ("apple-cider.mp3", "Apple Cider", "Zane Little", "https://opengameart.org/content/apple-cider",
     "apple_cider.wav", "atrim=end=197.3", -1.51),
    ("elevator-music-2.mp3", "Elevator Music 2", "Alex McCulloch (Pro Sensory)",
     "https://opengameart.org/content/elevator-music-2", "ElevatorMusic2.wav", "afade=t=out:st=110.0:d=2", -5.10),
]


def fetch(name, folder):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        print(f"  downloading {name}")
        req = urllib.request.Request(FILES + name, headers={"User-Agent": "skydrop-tools"})
        with urllib.request.urlopen(req, timeout=300) as r, open(path + ".part", "wb") as fh:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
        os.replace(path + ".part", path)
    return path


def encode(src, out, title, composer, page, filters, gain):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                    "-af", f"{RESAMPLE},{filters},volume={gain:.2f}dB", "-map_metadata", "-1", "-map_chapters", "-1",
                    "-c:a", "libmp3lame", "-q:a", "6", "-ar", "44100", "-ac", "2", "-id3v2_version", "3",
                    "-write_id3v1", "0", "-metadata", f"title={title}", "-metadata", f"artist={composer}",
                    "-metadata", "album=skydrop", "-metadata", f"copyright={LICENSE}", "-metadata", f"comment={page}",
                    "-fflags", "+bitexact", "-flags:a", "+bitexact", out], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make skydrop's own music again from the composers' files.")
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
