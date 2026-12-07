#!/usr/bin/env python3
"""Build skydrop's release files into dist/.

    python3 tools/build_release.py [--screenshots FOLDER] [--out dist]

Makes, for the version in skydrop/__init__.py:

    skydrop-VERSION-linux.tar.gz      Linux: unpack and run ./install.sh
    skydrop_VERSION_all.deb           Debian, Ubuntu, Mint: sudo apt install ./skydrop_VERSION_all.deb
                                      (built only where dpkg-deb is installed)
    skydrop-VERSION-macos.zip         macOS: unzip and run bash install.sh
    skydrop-VERSION-windows.zip       Windows 10 and 11: unzip and double-click install.cmd
    skydrop-VERSION-windows.exe       with --exe: the Windows app, built by tools/build_exe.py
                                      (on Windows: CI's Windows app job)
    skydrop-VERSION-screenshots.zip   with --screenshots: the PNGs in that folder
    SHA256SUMS.txt                    checksums of all of the above

Nothing outside the repository is read except Pillow (to draw the .deb's menu icon).
"""

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = ("README.md", "LICENSE", "CHANGELOG.md", "CREDITS.md")
UNIX_SCRIPTS = ("install.sh", "uninstall.sh")
WINDOWS_SCRIPTS = ("install.cmd", "install.ps1", "uninstall.cmd", "uninstall.ps1")
# already compressed: the archives keep their bytes as they are (stored in the zips, stored
# blocks in the gzip streams), since compressing them again saves next to nothing
STORED = (".mp3",)

RUN_PY = '''"""Starts skydrop from its install folder (keeps the current folder out of sys.path)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skydrop.cli import main  # noqa: E402

sys.exit(main())
'''


def version():
    with open(os.path.join(ROOT, "skydrop", "__init__.py"), encoding="utf-8") as fh:
        return re.search(r'^VERSION = "([^"]+)"', fh.read(), re.M).group(1)


def package_files(dejavu=True):
    """(path in the repository, path in the package) for the program's files (without
    dejavu: no DejaVu fonts, which the .deb takes from the system's fonts-dejavu-core)."""
    out = []
    base = os.path.join(ROOT, "skydrop")
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if name.endswith((".pyc", ".pyo")) or name.startswith("."):
                continue
            if not dejavu and os.path.basename(folder) == "fonts" and "DejaVu" in name:
                continue
            full = os.path.join(folder, name)
            out.append((full, os.path.relpath(full, ROOT).replace(os.sep, "/")))
    return out


def read(path, crlf=False):
    with open(path, "rb") as fh:
        data = fh.read()
    if crlf:
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def release_time():
    """One timestamp for every file (SOURCE_DATE_EPOCH when set, so builds can repeat)."""
    return int(os.environ.get("SOURCE_DATE_EPOCH") or time.time())


# ---------------------------------------------------------------------------- archives
def unix_entries(top):
    entries = []
    for name in UNIX_SCRIPTS:
        entries.append((f"{top}/{name}", read(os.path.join(ROOT, name)), 0o755))
    for name in DOCS:
        entries.append((f"{top}/{name}", read(os.path.join(ROOT, name)), 0o644))
    for full, rel in package_files():
        entries.append((f"{top}/{rel}", read(full), 0o644))
    return entries


def windows_entries(top):
    entries = []
    for name in WINDOWS_SCRIPTS:
        entries.append((f"{top}/{name}", read(os.path.join(ROOT, name), crlf=True), 0o644))
    for name in DOCS:
        entries.append((f"{top}/{name}", read(os.path.join(ROOT, name)), 0o644))
    for full, rel in package_files():
        entries.append((f"{top}/{rel}", read(full), 0o644))
    return entries


def gzip_bytes(data, mtime, stored=()):
    """data gzipped at level 9, except the (start, end) byte ranges in stored, which go in
    stored blocks (one gzip member, as gzip makes, read by every gunzip). The header carries
    the release's time, so the same data always makes the same file."""
    cuts, pos = [], 0
    for a, b in sorted(stored):
        if a > pos:
            cuts.append((pos, a, 9))
        cuts.append((a, b, 0))
        pos = b
    if pos < len(data) or not cuts:
        cuts.append((pos, len(data), 9))
    out = [b"\x1f\x8b\x08\x00" + struct.pack("<I", int(mtime) & 0xFFFFFFFF) + b"\x02\xff"]
    for i, (a, b, level) in enumerate(cuts):
        # each part starts afresh, so none looks back into another; all but the last end on a
        # byte with no "last block" mark, so the stream reads straight on into the next
        c = zlib.compressobj(level, zlib.DEFLATED, -zlib.MAX_WBITS, zlib.DEF_MEM_LEVEL, 0)
        out.append(c.compress(data[a:b]) + c.flush(zlib.Z_FINISH if i == len(cuts) - 1 else zlib.Z_FULL_FLUSH))
    out.append(struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF))
    return b"".join(out)


def stored_ranges(tar_bytes):
    """Where the STORED files' bytes sit in a tar."""
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as tar:
        return [(m.offset_data, m.offset_data + m.size) for m in tar.getmembers()
                if m.isfile() and m.name.endswith(STORED)]


def write_tar(path, entries, mtime):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        made = set()
        for name, data, mode in entries:
            parts = name.split("/")
            for i in range(1, len(parts)):
                d = "/".join(parts[:i])
                if d not in made:
                    made.add(d)
                    info = tarfile.TarInfo(d)
                    info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, mtime
                    info.uid = info.gid = 0
                    info.uname = info.gname = "root"
                    tar.addfile(info)
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), mode, mtime
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(data))
    data = buf.getvalue()
    with open(path, "wb") as fh:
        fh.write(gzip_bytes(data, mtime, stored_ranges(data)))


def write_zip(path, entries, mtime):
    stamp = time.localtime(mtime)[:6]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        made = set()
        for name, data, mode in entries:
            parts = name.split("/")
            for i in range(1, len(parts)):
                d = "/".join(parts[:i]) + "/"
                if d not in made:
                    made.add(d)
                    zi = zipfile.ZipInfo(d, stamp)
                    zi.external_attr = (0o40755 << 16) | 0x10
                    zi.create_system = 3
                    zf.writestr(zi, b"")
            zi = zipfile.ZipInfo(name, stamp)
            zi.external_attr = ((0o100000 | mode) << 16)
            zi.create_system = 3                       # Unix: keeps the scripts executable
            zi.compress_type = zipfile.ZIP_STORED if name.endswith(STORED) else zipfile.ZIP_DEFLATED
            zf.writestr(zi, data)


# ---------------------------------------------------------------------------- the .deb
CONTROL = """Package: skydrop
Version: {version}
Section: utils
Priority: optional
Architecture: all
Maintainer: skydrop maintainers <maintainers@skydrop.invalid>
Installed-Size: {size}
Depends: python3 (>= 3.8), python3-pil, fonts-dejavu-core
Recommends: python3-numpy, espeak-ng, pipewire-bin | pulseaudio-utils | alsa-utils, libnotify-bin, tzdata
Suggests: kitty, python3-tk, python3-pil.imagetk
Description: retro Weather Channel style weather dashboard for the terminal
 skydrop brings the look of the 1990s Weather Channel "Local on the 8s" to the
 terminal, with serious weather tools: single-site NEXRAD radar, future radar
 from NOAA's HRRR model, a live warnings crawl and county warnings map, a NOAA
 Weather Radio style tornado alarm for your ZIP code, a feed from the weather
 stations around you, and forecasts read aloud.
 .
 It draws real pictures in terminals that can show them (kitty, Ghostty,
 WezTerm, Konsole, foot and other sixel terminals) and a block-character
 version everywhere else; skydrop --window opens it in a window of its own,
 drawn as Ghostty draws it (with python3-tk and python3-pil.imagetk). No
 account or API key is needed.
"""

POSTINST = """#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
  /usr/bin/python3 -m compileall -q /usr/lib/skydrop/skydrop >/dev/null 2>&1 || true
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
  fi
  if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
  fi
fi
exit 0
"""

PRERM = """#!/bin/sh
set -e
find /usr/lib/skydrop -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
exit 0
"""

LAUNCHER = """#!/bin/sh
# skydrop (the Debian package): the program lives in /usr/lib/skydrop
exec /usr/bin/python3 /usr/lib/skydrop/run.py "$@"
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=skydrop
GenericName=Terminal Weather
Comment=Retro Weather Channel style forecasts, NEXRAD radar, warnings and a tornado alarm
Exec=skydrop
Icon=skydrop
Terminal=true
Categories=Utility;
Keywords=weather;forecast;radar;terminal;
"""

# the .deb's copyright file (Debian's machine-readable format): skydrop's own license, and the
# fonts and code from others it carries (its DejaVu fonts come from fonts-dejavu-core)
COPYRIGHT = """Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: skydrop
Source: https://github.com/BravoDeltaThr33/skydrop
Comment: Everyone skydrop credits, and the terms of the data, maps and voices it
 uses: /usr/share/doc/skydrop/CREDITS.md.gz (skydrop --credits prints it).

Files: *
Copyright: 2026 BravoDeltaThr33
License: MIT

Files: skydrop/fonts/JetBrainsMono-Regular.ttf skydrop/fonts/JetBrainsMono-Bold.ttf
Copyright: 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono)
License: OFL-1.1
Comment: JetBrains Mono 2.304, unchanged.

Files: skydrop/fonts/emoji-1f4a7.png
Copyright: 2022 Google Inc.
License: OFL-1.1
Comment: The droplet emoji from Noto Color Emoji 2.047, unchanged.

Files: skydrop/paint.py
Copyright: 2026 BravoDeltaThr33
 2024 Mitchell Hashimoto, Ghostty contributors
License: MIT
Comment: The cell size and the box-drawing, block and braille characters follow
 Ghostty's font code (https://github.com/ghostty-org/ghostty), rewritten in Python.

Files: skydrop/music/*
Copyright: {music_who}
License: CC-BY-4.0
Comment: Background music, smooth jazz by Kevin MacLeod (incompetech.com),
 licensed under Creative Commons: By Attribution 4.0 License
 (https://creativecommons.org/licenses/by/4.0/):
{music_tracks}
 skydrop trimmed the silence at their ends, made them all the same loudness,
 with a limiter on the loudest peaks, and encoded them again as MP3
 (tools/make_music.py). skydrop/music/LICENSE-CC-BY-4.0.txt says the same.

License: MIT
{mit}

License: OFL-1.1
{ofl}

License: CC-BY-4.0
{ccby}
"""


def copyright_file():
    """The .deb's copyright file, its license texts taken from LICENSE and skydrop/fonts."""
    def field(text):                      # a field's lines: each indented, a blank one as " ."
        return "\n".join(" " + (line.rstrip() if line.strip() else ".") for line in text.strip().splitlines())

    mit = read(os.path.join(ROOT, "LICENSE")).decode("utf-8")
    mit = mit[mit.index("Permission is hereby granted"):]            # the terms, without whose copyright
    ofl = read(os.path.join(ROOT, "skydrop", "fonts", "OFL-JetBrainsMono.txt")).decode("utf-8")
    ofl = ofl[ofl.index("SIL OPEN FONT LICENSE Version 1.1"):]
    ccby = read(os.path.join(ROOT, "skydrop", "music", "LICENSE-CC-BY-4.0.txt")).decode("utf-8")
    ccby = ccby.replace("\r\n", "\n")                                # a checkout with CRLF lines too
    ccby = ccby[ccby.index("Attribution 4.0 International\n"):]      # its legal code
    sys.path.insert(0, ROOT)
    from skydrop.music import TRACKS
    who = []
    for _file, _title, artist, _page in TRACKS:
        if f"{artist} (incompetech.com)" not in who:
            who.append(f"{artist} (incompetech.com)")
    tracks = "\n".join(f"  {title}, by {artist}:\n    {page}" for _file, title, artist, page in TRACKS)
    return COPYRIGHT.format(mit=field(mit), ofl=field(ofl), ccby=field(ccby), music_who="\n ".join(who),
                            music_tracks=tracks)


def icon_png(size=256):
    sys.path.insert(0, ROOT)
    from skydrop import icons
    buf = io.BytesIO()
    icons.raindrop_icon(size).save(buf, "PNG")
    return buf.getvalue()


def ar_members(data):
    """[(header, name, body)] of an ar archive (a .deb)."""
    if data[:8] != b"!<arch>\n":
        raise ValueError("not an ar archive")
    out, pos = [], 8
    while pos + 60 <= len(data):
        head = data[pos:pos + 60]
        size = int(head[48:58])
        out.append((head, head[:16].decode("ascii").strip(), data[pos + 60:pos + 60 + size]))
        pos += 60 + size + (size & 1)
    return out


def gzip_deb(path, mtime):
    """The .deb dpkg-deb made with -Znone, again with control.tar.gz and data.tar.gz: gzip at
    level 9, with the music's bytes in stored blocks (STORED)."""
    with open(path, "rb") as fh:
        members = ar_members(fh.read())
    out = [b"!<arch>\n"]
    for head, name, body in members:
        if name in ("control.tar", "data.tar"):
            body = gzip_bytes(body, mtime, stored_ranges(body) if name == "data.tar" else ())
            name += ".gz"
        head = name.encode("ascii").ljust(16) + head[16:48] + str(len(body)).encode("ascii").ljust(10) + head[58:]
        out.append(head + body + (b"\n" if len(body) % 2 else b""))
    with open(path, "wb") as fh:
        fh.write(b"".join(out))


def build_deb(out_dir, ver):
    if not shutil.which("dpkg-deb"):
        print("  (no dpkg-deb here: skipping the .deb)")
        return None
    stage = tempfile.mkdtemp(prefix="skydrop-deb-")
    try:
        def put(rel, data, mode=0o644):
            path = os.path.join(stage, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
            os.chmod(path, mode)
            return path

        files = []
        for full, rel in package_files(dejavu=False):      # the system's DejaVu (fonts-dejavu-core)
            files.append(put("usr/lib/skydrop/" + rel, read(full)))
        files.append(put("usr/lib/skydrop/run.py", RUN_PY.encode()))
        files.append(put("usr/bin/skydrop", LAUNCHER.encode(), 0o755))
        files.append(put("usr/share/applications/skydrop.desktop", DESKTOP.encode()))
        files.append(put("usr/share/icons/hicolor/256x256/apps/skydrop.png", icon_png(256)))
        files.append(put("usr/share/doc/skydrop/copyright", copyright_file().encode()))
        for doc in ("README.md", "CREDITS.md"):
            files.append(put(f"usr/share/doc/skydrop/{doc}.gz", gzip.compress(read(os.path.join(ROOT, doc)), mtime=0)))
        size_kb = sum((os.path.getsize(f) + 1023) // 1024 for f in files)
        md5 = []
        for f in sorted(files):
            with open(f, "rb") as fh:
                md5.append(f"{hashlib.md5(fh.read()).hexdigest()}  {os.path.relpath(f, stage)}")
        put("DEBIAN/control", CONTROL.format(version=ver, size=size_kb).encode())
        put("DEBIAN/md5sums", ("\n".join(md5) + "\n").encode())
        put("DEBIAN/postinst", POSTINST.encode(), 0o755)
        put("DEBIAN/prerm", PRERM.encode(), 0o755)
        os.chmod(stage, 0o755)
        for folder, dirs, _files in os.walk(stage):
            for d in dirs:
                os.chmod(os.path.join(folder, d), 0o755)
        # every file and folder gets the release's time, so the same tree builds the same .deb
        # (dpkg-deb only lowers times later than SOURCE_DATE_EPOCH: a build before it kept the clock's)
        when = release_time()
        for folder, dirs, names in os.walk(stage):
            for name in dirs + names:
                os.utime(os.path.join(folder, name), (when, when))
        os.utime(stage, (when, when))
        out = os.path.join(out_dir, f"skydrop_{ver}_all.deb")
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Znone", "--build", stage, out], check=True,
                       stdout=subprocess.DEVNULL)
        gzip_deb(out, when)
        return out
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ---------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Build skydrop's release files.")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="where to put them (default: dist/)")
    ap.add_argument("--screenshots", metavar="FOLDER", help="also zip the PNG screenshots in FOLDER")
    ap.add_argument("--exe", metavar="FILE", help="also take this skydrop.exe (from tools/build_exe.py)")
    args = ap.parse_args()
    ver = version()
    mtime = release_time()
    os.makedirs(args.out, exist_ok=True)
    made = []

    path = os.path.join(args.out, f"skydrop-{ver}-linux.tar.gz")
    write_tar(path, unix_entries(f"skydrop-{ver}"), mtime)
    made.append(path)

    deb = build_deb(args.out, ver)
    if deb:
        made.append(deb)

    path = os.path.join(args.out, f"skydrop-{ver}-macos.zip")
    write_zip(path, unix_entries(f"skydrop-{ver}-macos"), mtime)
    made.append(path)

    path = os.path.join(args.out, f"skydrop-{ver}-windows.zip")
    write_zip(path, windows_entries(f"skydrop-{ver}-windows"), mtime)
    made.append(path)

    if args.exe:
        path = os.path.join(args.out, f"skydrop-{ver}-windows.exe")
        if os.path.abspath(args.exe) != os.path.abspath(path):
            shutil.copyfile(args.exe, path)
        made.append(path)

    if args.screenshots:
        shots = []
        for folder, _dirs, files in os.walk(args.screenshots):
            for name in sorted(files):
                if name.lower().endswith((".png", ".md", ".txt")):
                    full = os.path.join(folder, name)
                    rel = os.path.relpath(full, args.screenshots).replace(os.sep, "/")
                    shots.append((f"skydrop-{ver}-screenshots/{rel}", read(full), 0o644))
        path = os.path.join(args.out, f"skydrop-{ver}-screenshots.zip")
        write_zip(path, sorted(shots), mtime)
        made.append(path)

    sums = []
    for path in made:
        with open(path, "rb") as fh:
            sums.append(f"{hashlib.sha256(fh.read()).hexdigest()}  {os.path.basename(path)}")
    with open(os.path.join(args.out, "SHA256SUMS.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(sums) + "\n")
    for path in made + [os.path.join(args.out, "SHA256SUMS.txt")]:
        print(f"  {os.path.basename(path):40} {os.path.getsize(path) / 1024:8.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
