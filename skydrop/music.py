"""Background music (~): skydrop's own tracks and the music in your music folder, while Local
on the 8s runs, all the time, or whenever ~ asks for it.

skydrop's own tracks (skydrop/music) are smooth jazz by Kevin MacLeod (incompetech.com), under the
Creative Commons Attribution 4.0 license, which asks for the credit TRACKS and the credits give. Your
own files stay where they are: skydrop only reads them, from the music folder (Settings > Music >
Music folder; empty is the folder `music` beside skydrop's settings, which skydrop makes).

The players, the first found here plays: mpv (it goes quieter under the voice), Windows' own
player (MCI, inside skydrop), afplay (macOS's own), mpg123, ffplay (FFmpeg's) and PipeWire's
pw-play or PulseAudio's paplay (MP3 needs libsndfile 1.1 or later). One track plays at a time;
when it ends, the next one starts. Nothing here may take the app down: a player that fails is
a message on the status line and in Settings."""

import os
import random
import re
import signal
import subprocess
import threading
import time

from . import osdeps
from .paths import MUSIC_DIR, ensure, pretty_path

KEY = "~"                                      # plays or stops the music, on every screen
MODES = ("off", "local8s", "always")           # Play music: when it plays on its own
TRACK_SETS = ("mine", "all", "skydrop")        # Tracks: which ones
OWN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music")
LICENSE = "Creative Commons Attribution 4.0 International (CC BY 4.0)"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
LICENSE_FILE = "LICENSE-CC-BY-4.0.txt"

# skydrop's own tracks: (file, title, composer, where it was published), in the order they
# play with Shuffle off. Their ID3 tags say the same (a test checks).
TRACKS = [
    ("night-in-venice.mp3", "Night in Venice", "Kevin MacLeod",
     "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1900056"),
    ("airport-lounge.mp3", "Airport Lounge", "Kevin MacLeod",
     "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1100806"),
    ("study-and-relax.mp3", "Study And Relax", "Kevin MacLeod",
     "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1900030"),
    ("bossa-antigua.mp3", "Bossa Antigua", "Kevin MacLeod",
     "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1700069"),
]

DUCK = 0.35          # the share of the volume left while skydrop reads aloud (mpv, Windows' own player)
RETRY = 30.0         # seconds before looking again for a player or for tracks that weren't there
MAX_FILES = 3000     # the most files read from your folder
MAX_DEPTH = 4        # folders inside folders, at most

ANY = (".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".wav", ".wma")
SNDFILE = (".mp3", ".ogg", ".oga", ".opus", ".flac", ".wav")
FORMATS = {"mpv": ANY, "ffplay": ANY, "windows": (".mp3", ".wav", ".wma"),
           "afplay": (".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".caf"),
           "mpg123": (".mp3",), "pw-play": SNDFILE, "paplay": SNDFILE}
NAMES = {"windows": "Windows' own player", "mpv": "mpv", "afplay": "afplay", "mpg123": "mpg123",
         "ffplay": "ffplay", "pw-play": "PipeWire (pw-play)", "paplay": "PulseAudio (paplay)"}
if osdeps.WINDOWS:
    ORDER = ("windows", "mpv", "ffplay")
elif osdeps.MACOS:
    ORDER = ("mpv", "afplay", "ffplay", "mpg123")
else:
    ORDER = ("mpv", "mpg123", "ffplay", "pw-play", "paplay")
PLAYER_CHOICES = ("auto",) + ORDER


def player_help():
    """What Settings says about Player here."""
    if osdeps.WINDOWS:
        return ("auto: Windows' own player, which is always there; or mpv or ffplay where installed (Settings > "
                "Live stream says where they are).")
    if osdeps.MACOS:
        return ("auto: mpv where it's installed (it goes quieter while skydrop reads aloud), else afplay, macOS's "
                "own; ffplay and mpg123 work too.")
    return ("auto: the first found of mpv (it goes quieter while skydrop reads aloud), mpg123, ffplay, and "
            "PipeWire's pw-play or PulseAudio's paplay, which play MP3 with libsndfile 1.1 or later (Ubuntu "
            "24.04, Debian 12). Where none is there: sudo apt install mpv.")


def install_hint():
    from .programs import install_command
    if osdeps.WINDOWS:
        return f"Windows' own player didn't answer; install mpv ({install_command('mpv', 'windows')}) and pick it."
    if osdeps.MACOS:
        return f"afplay is missing; install mpv ({install_command('mpv', 'macos')})."
    return f"install mpv or mpg123 ({install_command('mpv', 'linux')})."


# -- settings -------------------------------------------------------------------------------------

def mode(cfg):
    m = str(cfg.get("music_play") or "local8s").lower()
    return m if m in MODES else "local8s"


def auto_wanted(cfg, in_local8s):
    """Does Play music want it now (before ~ has its say)?"""
    m = mode(cfg)
    return m == "always" or (m == "local8s" and bool(in_local8s))


def volume_of(cfg):
    try:
        v = int(float(cfg.get("music_volume") if cfg.get("music_volume") is not None else 60))
    except (TypeError, ValueError):
        v = 60
    return max(0, min(100, v))


def gain(volume):
    """A volume in percent as a share of full loudness, on mpv's curve (its cube), so every
    player sounds about as loud at the same setting."""
    return (max(0.0, min(100.0, float(volume))) / 100.0) ** 3


def mci_volume(volume):
    """Windows' own player takes 0 to 1000, a tenth of a decibel a step below 1000."""
    import math
    g = gain(volume)
    if g <= 0:
        return 0
    return max(0, min(1000, int(round(1000 + 200 * math.log10(g)))))


def folder(cfg):
    """Your music folder: the one Settings names, else skydrop's own music folder."""
    own = os.path.expanduser(str(cfg.get("music_folder") or "").strip().strip('"'))
    return own or MUSIC_DIR


README = """skydrop's music folder
======================

Put MP3 files here (and folders of them): skydrop plays them as background music, in
Local on the 8s (L) or as Settings > Music says, with its own tracks or in place of them.
~ plays or stops the music on any screen. skydrop only reads this folder.

mpv and ffplay also play Ogg, Opus, FLAC, M4A, AAC, WAV and WMA files; Windows' own player
plays MP3, WAV and WMA; afplay (macOS) MP3, M4A, AAC, WAV, AIFF and FLAC.
"""


def make_folder(cfg):
    """Make skydrop's own music folder, with a note on what it's for (a folder you named in
    Settings is yours: skydrop doesn't write there). Returns the folder."""
    where = folder(cfg)
    if where == MUSIC_DIR:
        ensure(where)
        note = os.path.join(where, "README.txt")
        if os.path.isdir(where) and not os.path.exists(note):
            try:
                with open(note, "w", encoding="utf-8", newline="\r\n" if osdeps.WINDOWS else "\n") as fh:
                    fh.write(README)
            except OSError:
                pass
    return where


# -- tracks ---------------------------------------------------------------------------------------

class Track:
    __slots__ = ("path", "title", "artist", "own")

    def __init__(self, path, title="", artist="", own=False):
        self.path, self.title, self.artist, self.own = path, title, artist, own

    def label(self):
        return f"{self.title} · {self.artist}" if self.artist else self.title

    def __repr__(self):
        return f"Track({self.label()!r})"


def own_tracks():
    out = []
    for name, title, artist, _url in TRACKS:
        path = os.path.join(OWN_DIR, name)
        if os.path.isfile(path):
            out.append(Track(path, title, artist, True))
    return out


def folder_files(where, exts=ANY, limit=MAX_FILES):
    """The music files in a folder and the folders inside it (MAX_DEPTH deep), by name."""
    out = []
    if not where or not os.path.isdir(where):
        return out
    base = os.path.abspath(where).rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(where):
        depth = os.path.abspath(root).rstrip(os.sep).count(os.sep) - base
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if depth < MAX_DEPTH else []
        for name in sorted(files, key=str.lower):
            if not name.startswith(".") and os.path.splitext(name)[1].lower() in exts:
                out.append(os.path.join(root, name))
                if len(out) >= limit:
                    return out
    return out


def file_track(path):
    title, artist = tags(path)
    if not title:
        title = re.sub(r"[_]+", " ", os.path.splitext(os.path.basename(path))[0]).strip() or os.path.basename(path)
    return Track(path, title, artist, False)


def playlist(cfg, exts=ANY, rng=None):
    """The tracks to play, in order (shuffled when Shuffle is on): (tracks, note), the note
    saying where they come from."""
    which = str(cfg.get("music_tracks") or "mine").lower()
    which = which if which in TRACK_SETS else "mine"
    mine = [] if which == "skydrop" else [file_track(p) for p in folder_files(folder(cfg), exts)]
    own = [t for t in own_tracks() if os.path.splitext(t.path)[1].lower() in exts]
    if which == "skydrop":
        tracks, note = own, "skydrop's tracks"
    elif which == "all":
        tracks, note = mine + own, "your music and skydrop's"
    elif mine:
        tracks, note = mine, "your music"
    else:
        tracks, note = own, "skydrop's tracks (your folder has none)"
    if str(cfg.get("music_shuffle") or "on").lower() != "off":
        tracks = list(tracks)
        (rng or random).shuffle(tracks)
    return tracks, note


# ID3 tags: the title and artist of an MP3 (ID3v2.2 to 2.4, then ID3v1), read defensively
_FRAMES = {b"TIT2": "title", b"TT2": "title", b"TPE1": "artist", b"TP1": "artist"}


def _syncsafe(b):
    return (b[0] & 0x7F) << 21 | (b[1] & 0x7F) << 14 | (b[2] & 0x7F) << 7 | (b[3] & 0x7F)


def _text(data):
    """An ID3 text frame's first string."""
    if not data:
        return ""
    enc, body = data[0], data[1:]
    try:
        if enc == 1:
            s = body.decode("utf-16")
        elif enc == 2:
            s = body.decode("utf-16-be")
        elif enc == 3:
            s = body.decode("utf-8", "replace")
        else:
            s = body.decode("latin-1")
    except (UnicodeDecodeError, ValueError):
        return ""
    return s.split("\0")[0].strip()


def _id3v2(head, body):
    ver, flags = head[3], head[5]
    if flags & 0x80 and ver < 4:
        body = body.replace(b"\xff\x00", b"\xff")       # the whole tag unsynchronised (2.2, 2.3)
    pos = 0
    if flags & 0x40 and ver >= 3 and len(body) >= 4:      # an extended header: skip it
        pos = _syncsafe(body[:4]) if ver == 4 else int.from_bytes(body[:4], "big") + 4
    out = {}
    idlen, hdr = (3, 6) if ver == 2 else (4, 10)
    while pos + hdr <= len(body) and len(out) < 2:
        fid = body[pos:pos + idlen]
        if not fid.strip(b"\0") or not re.fullmatch(rb"[A-Z0-9]+", fid):
            break
        raw = body[pos + idlen:pos + idlen + (3 if ver == 2 else 4)]
        size = (int.from_bytes(raw, "big") if ver != 4 else _syncsafe(raw))
        if size <= 0 or pos + hdr + size > len(body):
            break
        key = _FRAMES.get(fid)
        fmt = body[pos + 9] if ver != 2 else 0
        packed = fmt & (0x0C if ver == 4 else 0xC0)        # compressed or encrypted: not read
        if key and key not in out and not packed:
            data = body[pos + hdr:pos + hdr + size]
            if fmt & (0x40 if ver == 4 else 0x20):            # a group byte first
                data = data[1:]
            if ver == 4 and fmt & 0x01:                      # then its length (2.4)
                data = data[4:]
            if ver == 4 and fmt & 0x02:                      # this frame unsynchronised (2.4)
                data = data.replace(b"\xff\x00", b"\xff")
            text = _text(data)
            if text:
                out[key] = text
        pos += hdr + size
    return out.get("title", ""), out.get("artist", "")


def tags(path):
    """(title, artist) from a file's ID3 tag; empty where it has none or can't be read."""
    title = artist = ""
    try:
        with open(path, "rb") as fh:
            head = fh.read(10)
            if len(head) == 10 and head[:3] == b"ID3" and head[3] in (2, 3, 4):
                size = _syncsafe(head[6:10])
                title, artist = _id3v2(head, fh.read(min(size, 1 << 20)))
            if not title:
                fh.seek(0, os.SEEK_END)
                if fh.tell() >= 128:
                    fh.seek(-128, os.SEEK_END)
                    tail = fh.read(128)
                    if tail[:3] == b"TAG":
                        title = tail[3:33].split(b"\0")[0].decode("latin-1").strip()
                        artist = artist or tail[33:63].split(b"\0")[0].decode("latin-1").strip()
    except (OSError, ValueError, IndexError):
        pass
    return title, artist


# -- finding a player -----------------------------------------------------------------------------

_SNDFILE = []


def sndfile_mp3():
    """Can pw-play and paplay read MP3 here? libsndfile does from version 1.1."""
    if not _SNDFILE:
        ok = False
        try:
            import ctypes
            import ctypes.util
            name = ctypes.util.find_library("sndfile")
            if name:
                lib = ctypes.CDLL(name)
                lib.sf_version_string.restype = ctypes.c_char_p
                m = re.search(rb"(\d+)\.(\d+)", lib.sf_version_string() or b"")
                ok = bool(m) and (int(m.group(1)), int(m.group(2))) >= (1, 1)
        except (OSError, AttributeError, ValueError, TypeError):
            ok = False
        _SNDFILE.append(ok)
    return _SNDFILE[0]


def find(cfg, name, find_program=None):
    """Where a player is (a path; "winmm" for Windows' own), or None."""
    if find_program is None:
        from .live import find_program
    if name == "windows":
        return "winmm" if osdeps.WINDOWS else None
    if name == "mpv":
        return find_program("mpv", cfg.get("live_mpv_path"))
    if name == "ffplay":
        ff = os.path.expanduser(str(cfg.get("live_ffmpeg_path") or "").strip().strip('"'))
        if ff and os.path.isfile(ff):                    # it sits beside the ffmpeg Settings names
            near = os.path.join(os.path.dirname(ff), "ffplay" + (".exe" if osdeps.WINDOWS else ""))
            if os.path.isfile(near):
                return near
        return find_program("ffplay")
    if name in ("pw-play", "paplay"):
        exe = find_program(name)
        return exe if exe and sndfile_mp3() else None
    if name in ("afplay", "mpg123"):
        return find_program(name)
    return None


def choose(cfg, finder=find):
    """(player, where it is, note): the player Settings asks for when it's here, else the first
    found; (None, None, what to install) when there's none."""
    pref = str(cfg.get("music_player") or "auto").lower()
    note = ""
    if pref != "auto":
        exe = finder(cfg, pref) if pref in ORDER else None
        if exe:
            return pref, exe, ""
        note = f"{NAMES.get(pref, pref)} isn't here; "
    for name in ORDER:
        exe = finder(cfg, name)
        if exe:
            return name, exe, note.rstrip("; ") + (f", so {NAMES[name]} plays" if note else "")
    return None, None, "No music player found: " + install_hint()


# -- the players ----------------------------------------------------------------------------------

class Proc:
    """A player program for each track. Pausing stops the program (POSIX signals) where it can;
    the volume is set when a track starts."""
    name = ""
    live_volume = False      # can change the volume while it plays (so it can go quieter under the voice)
    offset = False           # can start a track part way in

    def __init__(self, exe):
        self.exe = exe
        self.proc = None
        self.path = None
        self.vol = 0
        self.tail = []
        self.paused = False
        self.played = 0.0        # seconds of this track played before the last start or resume
        self.since = 0.0         # when it last started or resumed

    def args(self, path, volume, offset=0.0):
        raise NotImplementedError

    def popen_extra(self):
        return {}

    def play(self, path, volume, offset=0.0):
        self.stop()
        kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if osdeps.WINDOWS:
            kw["creationflags"] = osdeps.CREATE_NO_WINDOW
        args = self.args(path, volume, offset)        # first: mpv's makes the IPC that popen_extra passes
        kw.update(self.popen_extra())
        self.proc = subprocess.Popen(args, **kw)
        self.path, self.vol, self.paused = path, volume, False
        self.played, self.since, self.tail = offset, time.time(), []
        self.started()
        threading.Thread(target=self._messages, args=(self.proc,), daemon=True).start()

    def started(self):
        pass

    def _messages(self, proc):
        try:
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.tail = (self.tail + [line])[-6:]
        except (OSError, ValueError):
            pass

    def position(self):
        return self.played + (0.0 if self.paused or not self.since else time.time() - self.since)

    def poll(self):
        """playing, ended (it played to the end) or failed (it stopped with an error)."""
        p = self.proc
        if p is None:
            return "ended"
        rc = p.poll()
        if rc is None:
            return "playing"
        return "ended" if rc == 0 else "failed"

    def why(self):
        p = self.proc
        rc = p.poll() if p is not None else None
        last = self.tail[-1] if self.tail else ""
        return (last or f"{NAMES.get(self.name, self.name)} stopped (exit code {rc})")[:200]

    def pause(self, on):
        if bool(on) == self.paused or self.proc is None or self.proc.poll() is not None:
            return
        if not osdeps.WINDOWS:
            try:
                os.kill(self.proc.pid, signal.SIGSTOP if on else signal.SIGCONT)
            except OSError:
                return
            if on:
                self.played = self.position()
            else:
                self.since = time.time()
            self.paused = bool(on)
            return
        # Windows: no stopping a program, so it ends, and starts again where it was
        if on:
            self.played = self.position()
            path, vol, at = self.path, self.vol, self.played
            self.stop()
            self.path, self.vol, self.played, self.paused = path, vol, at, True
        else:
            at = self.played if self.offset else 0.0
            self.play(self.path, self.vol, at)

    def volume(self, value):
        """Change the volume now: False where the player can't (the next track has it)."""
        return False

    def stop(self):
        p, self.proc = self.proc, None
        self.paused = False
        if p is None:
            return
        try:
            if not osdeps.WINDOWS:
                os.kill(p.pid, signal.SIGCONT)       # a paused one must be able to hear it
            p.terminate()
            p.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            try:
                p.kill()
                p.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        for f in (p.stderr,):
            try:
                f.close()
            except (OSError, AttributeError):
                pass


class Afplay(Proc):
    name = "afplay"

    def args(self, path, volume, offset=0.0):
        return [self.exe, "-v", f"{gain(volume):.4f}", path]


class Mpg123(Proc):
    name = "mpg123"
    offset = True

    def args(self, path, volume, offset=0.0):
        a = [self.exe, "-q", "-f", str(int(round(32768 * gain(volume))))]
        if offset > 0:
            a += ["-k", str(int(round(offset * 44100 / 1152)))]  # frames of 1152 samples at 44.1 kHz
        return a + ["--", path]


class Ffplay(Proc):
    name = "ffplay"
    offset = True

    def args(self, path, volume, offset=0.0):
        a = [self.exe, "-nodisp", "-autoexit", "-loglevel", "error", "-volume",
             str(int(round(100 * gain(volume))))]
        if offset > 0:
            a += ["-ss", f"{offset:.2f}"]
        return a + ["-i", path]


class PwPlay(Proc):
    name = "pw-play"

    def args(self, path, volume, offset=0.0):
        return [self.exe, f"--volume={gain(volume):.4f}", "--media-role=Music", path]


class Paplay(Proc):
    name = "paplay"

    def args(self, path, volume, offset=0.0):
        # PulseAudio's volume is on the same cubic curve: 65536 is full
        return [self.exe, f"--volume={int(round(65536 * max(0, min(100, volume)) / 100))}", path]


class Mpv(Proc):
    """mpv: the volume and pausing go over its IPC, and it quits when skydrop goes (Linux and
    macOS: its IPC is a socket skydrop holds)."""
    name = "mpv"
    live_volume = True
    offset = True

    def __init__(self, exe):
        super().__init__(exe)
        self.ipc = None

    def args(self, path, volume, offset=0.0):
        from .live import _Ipc
        self.ipc = _Ipc("music")
        a = [self.exe, "--no-config", "--no-terminal", "--really-quiet", "--no-video", "--audio-display=no",
             "--idle=no", "--keep-open=no", "--force-window=no", "--ytdl=no", f"--volume={max(0, min(100, volume))}"]
        if offset > 0:
            a.append(f"--start={offset:.2f}")
        return a + self.ipc.args()[0] + ["--", path]

    def popen_extra(self):
        return self.ipc.args()[1] if self.ipc is not None else {}

    def started(self):
        if self.ipc is not None:
            self.ipc.started()

    def pause(self, on):
        if bool(on) == self.paused or self.proc is None or self.ipc is None:
            return
        if self.ipc.send("set_property", "pause", bool(on)):
            if on:
                self.played = self.position()
            else:
                self.since = time.time()
            self.paused = bool(on)

    def volume(self, value):
        if self.ipc is not None and self.proc is not None and self.ipc.send("set_property", "volume",
                                                                           max(0, min(100, int(value)))):
            self.vol = value
            return True
        return False

    def stop(self):
        if self.ipc is not None:
            self.ipc.send("quit")
        super().stop()
        if self.ipc is not None:
            self.ipc.close()
            self.ipc = None


class Mci:
    """Windows' own player (MCI, through winmm), inside skydrop: every call is made from the
    music's own thread."""
    name = "windows"
    live_volume = True
    offset = True
    ALIAS = "skydropmusic"

    def __init__(self, exe=None, send=None):
        self.send = send or osdeps.mci_send
        self.path = None
        self.opened = False
        self.paused = False
        self.vol = 0
        self.played = 0.0
        self.since = 0.0
        self.error = ""

    def _do(self, command):
        code, text = self.send(command)
        if code:
            raise OSError(text or f"MCI error {code}")
        return text

    def play(self, path, volume, offset=0.0):
        self.stop()
        self._do(f'open "{path}" type mpegvideo alias {self.ALIAS}')
        self.opened, self.path, self.paused, self.error = True, path, False, ""
        self._do(f"set {self.ALIAS} time format milliseconds")
        self.volume(volume)
        self._do(f"play {self.ALIAS}" + (f" from {int(offset * 1000)}" if offset > 0 else ""))
        self.played, self.since = offset, time.time()

    def position(self):
        return self.played + (0.0 if self.paused or not self.since else time.time() - self.since)

    def poll(self):
        if not self.opened:
            return "ended"
        code, text = self.send(f"status {self.ALIAS} mode")
        if code:
            self.error = text or f"MCI error {code}"
            return "failed"
        return "ended" if text.strip().lower() == "stopped" and not self.paused else "playing"

    def why(self):
        return self.error or "Windows' own player stopped"

    def pause(self, on):
        if bool(on) == self.paused or not self.opened:
            return
        code, _t = self.send(f"{'pause' if on else 'resume'} {self.ALIAS}")
        if not code:
            if on:
                self.played = self.position()
            else:
                self.since = time.time()
            self.paused = bool(on)

    def volume(self, value):
        if not self.opened:
            return False
        code, _t = self.send(f"setaudio {self.ALIAS} volume to {mci_volume(value)}")
        if not code:
            self.vol = value
        return not code

    def stop(self):
        if self.opened:
            self.send(f"close {self.ALIAS}")
        self.opened, self.paused = False, False


BACKENDS = {"mpv": Mpv, "windows": Mci, "afplay": Afplay, "mpg123": Mpg123, "ffplay": Ffplay,
            "pw-play": PwPlay, "paplay": Paplay}


# -- the music ------------------------------------------------------------------------------------

class Music:
    """What plays, on a thread of its own. The app says what it wants with update() on every
    turn of its loop; the thread starts players, steps through the tracks and keeps the volume.
    state: off, starting, playing, held (paused for an alarm or the live stream), needs (no
    player), empty (no tracks) or error. version goes up whenever what the screen shows changes."""

    def __init__(self, cfg, notify=None, chooser=choose, backends=None, rng=None):
        self.cfg = cfg
        self.notify = notify
        self.chooser = chooser
        self.backends = backends or BACKENDS
        self.rng = rng or random.Random()
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.thread = None
        self.closing = False
        self.want = False
        self.ducked = False
        self.held = False
        self.skip = False
        self.dirty = True          # Settings changed: look for the player and the tracks again
        self.backend = None
        self.player = None         # the player's name
        self.queue = []
        self.track = None
        self.source = ""           # where the tracks come from, in words
        self.state = "off"
        self.message = ""
        self.news = ""             # what the status line says once, when version moves
        self.version = 0
        self.retry_at = 0.0
        self.fails = 0
        self.sent_vol = None
        self.suspended = False
        self.urgent = False        # you asked (Settings, Next track): try again now, not in RETRY s
        self._info = None          # (when, choose()'s answer), for Settings

    # -- what the app calls (its own thread)
    def update(self, want, duck=False, hold=False):
        want, duck, hold = bool(want), bool(duck), bool(hold)
        if (want, duck, hold) != (self.want, self.ducked, self.held):
            self.want, self.ducked, self.held = want, duck, hold
            self._kick()
        if want and self.thread is None and not self.closing:
            self.thread = threading.Thread(target=self._run, name="skydrop-music", daemon=True)
            self.thread.start()

    def next(self):
        self.skip = self.urgent = True
        self._kick()

    def reconfigure(self):
        """Settings changed: the volume now, the player and tracks from the next track on."""
        self.dirty = self.urgent = True
        self._kick()

    def suspend(self, on):
        """Ctrl-Z: the player pauses while skydrop is stopped, and goes on after."""
        with self.lock:
            self.suspended = bool(on)
            b = self.backend
            if b is not None and self.track is not None:
                try:
                    b.pause(on or self.held)
                except OSError:
                    pass

    def shutdown(self, wait=2.0):
        self.closing = True
        self._kick()
        t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(wait)
        with self.lock:
            self._stop_player()

    def playing(self):
        return self.state == "playing"

    def player_info(self):
        """(player, where, note) as choose() finds them: looked up at most every 15 seconds."""
        now = time.time()
        got = self._info
        if got is None or now - got[0] > 15 or self.dirty:
            got = self._info = (now, self.chooser(self.cfg))
        return got[1]

    def describe(self):
        """One line for Settings and --music: what plays, or why nothing does."""
        if self.state == "playing" and self.track is not None:
            return f"{self.track.label()} ({NAMES.get(self.player, self.player)})"
        if self.state == "held" and self.track is not None:
            return f"{self.track.label()}, paused for the alarm or the live stream"
        if self.state in ("needs", "empty", "error"):
            return self.message
        if self.state == "starting":
            return "starting…"
        return f"off ({KEY} plays it)"

    # -- the thread
    def _kick(self):
        self.wake.set()

    def _bump(self, news=""):
        self.version += 1
        self.news = news
        if self.notify is not None:
            try:
                self.notify()
            except Exception:   # noqa: a window that's closing
                pass

    def _set(self, state, message="", news=""):
        if state != self.state or message != self.message:
            self.state, self.message = state, message
            self._bump(news)

    def _run(self):
        while not self.closing:
            self.wake.wait(0.5)
            self.wake.clear()
            if self.closing:
                break
            with self.lock:
                try:
                    self._step()
                except Exception as e:    # noqa: the music must never take skydrop down
                    self._stop_player()
                    self.retry_at = time.time() + RETRY
                    self._set("error", f"Music stopped: {type(e).__name__}: {e}"[:200], "Music stopped (Settings > Music)")
        with self.lock:
            self._stop_player()

    def _stop_player(self):
        b = self.backend
        if b is not None:
            try:
                b.stop()
            except Exception:   # noqa
                pass
        self.track = None
        self.sent_vol = None

    def _target_volume(self):
        v = volume_of(self.cfg)
        return int(round(v * DUCK)) if self.ducked else v

    def _step(self):
        now = time.time()
        if not self.want:
            if self.track is not None:
                self._stop_player()
            self.queue = []
            self._set("off")
            return
        if self.suspended:
            return
        if self.urgent:
            self.urgent = False
            self.retry_at, self.fails = 0.0, 0
        if self.dirty:
            self.dirty = False
            name, exe, note = self.chooser(self.cfg)
            if name != self.player or self.backend is None or getattr(self.backend, "exe", exe) != exe:
                self._stop_player()
                self.backend = self.backends[name](exe) if name else None
                self.player = name
            self.queue = []
            if name is None:
                self.retry_at = now + RETRY
                self._set("needs", note, "Music: " + note)
                return
            if self.state == "needs":
                self.retry_at = 0.0               # a player is here now: no waiting
        if self.backend is None:
            if now >= self.retry_at:
                self.dirty = True
                self._kick()
            return
        b = self.backend
        if self.held:
            if self.track is not None:
                b.pause(True)
                self._set("held")
            return
        if self.track is not None and b.paused:
            b.pause(False)
        status = b.poll() if self.track is not None else "ended"
        if self.skip:
            self.skip = False
            status = "ended"
        if status == "failed":
            self.fails += 1
            why = b.why()
            if self.fails >= 3:
                self._stop_player()
                self.retry_at = now + RETRY
                self.dirty = True
                self._set("error", f"Music: {why}", f"Music: {why}")
                return
            status = "ended"
        if status == "ended":
            if self.state in ("needs", "empty", "error") and now < self.retry_at:
                return
            self._start_next(now)
            return
        self.fails = 0 if status == "playing" and b.position() > 5 else self.fails
        vol = self._target_volume()
        if b.live_volume and vol != self.sent_vol:
            if b.volume(vol):
                self.sent_vol = vol
        if self.state != "playing":
            self._set("playing")

    def _start_next(self, now):
        b = self.backend
        if not self.queue:
            tracks, self.source = playlist(self.cfg, FORMATS.get(self.player, ANY), self.rng)
            if self.track is not None and len(tracks) > 1 and tracks[0].path == self.track.path:
                tracks.append(tracks.pop(0))           # not the same track twice in a row
            self.queue = tracks
        if not self.queue:
            self._stop_player()
            self.retry_at = now + RETRY
            where = pretty_path(folder(self.cfg))
            self._set("empty", f"No music to play: {where} has none, and skydrop's own tracks are off "
                               f"(Settings > Music > Tracks).")
            return
        track = self.queue.pop(0)
        if self.track is not None:
            b.stop()
        self.track = None
        vol = self._target_volume()
        try:
            if not os.path.isfile(track.path):
                raise OSError(f"{pretty_path(track.path)} is gone")
            b.play(track.path, vol)
        except OSError as e:
            self.fails += 1
            self.track = None
            if self.fails >= 3:
                self.retry_at = now + RETRY
                self.dirty = True
                self._set("error", f"Music: {e}"[:200], f"Music: {e}"[:120])
            else:
                self._kick()
            return
        self.track = track
        self.sent_vol = vol if b.live_volume else None
        self.state, self.message = "playing", ""
        self._bump(f"♫ {track.label()}")


# -- skydrop --music ------------------------------------------------------------------------------

def print_music(cfg, finder=find):
    """skydrop --music: when the music plays, the player, your folder and the tracks."""
    lines = []
    m = mode(cfg)
    when = {"off": f"only when you press {KEY}", "local8s": "in Local on the 8s (L)",
            "always": "whenever skydrop is open"}[m]
    lines.append(f"Music plays {when}; {KEY} plays or stops it on any screen (Settings > Music).")
    name, exe, note = choose(cfg, finder)
    if name:
        where = "" if name == "windows" else f" ({exe})"
        lines.append(f"Player: {NAMES[name]}{where}" + (f". {note[0].upper() + note[1:]}." if note else ""))
    else:
        lines.append(note)
    where = make_folder(cfg)
    mine = folder_files(where, FORMATS.get(name, ANY))
    exists = os.path.isdir(where)
    lines.append(f"Your music folder: {pretty_path(where)}" +
                 (f" ({len(mine)} track{'s' if len(mine) != 1 else ''})" if exists else " (not there)"))
    tracks, source = playlist(dict(cfg, music_shuffle="off"), FORMATS.get(name, ANY))
    lines.append(f"Plays {source}, {'shuffled' if str(cfg.get('music_shuffle') or 'on') != 'off' else 'in order'}:")
    for t in tracks[:20]:
        lines.append(f"  {t.label()}" + ("" if t.own else f"  ({pretty_path(t.path)})"))
    if len(tracks) > 20:
        lines.append(f"  … and {len(tracks) - 20} more")
    if any(t.own for t in tracks):
        lines.append("skydrop's own tracks: Kevin MacLeod (incompetech.com), licensed under Creative Commons: "
                     "By Attribution 4.0 (CC BY 4.0); skydrop --credits says more.")
    return "\n".join(lines)
