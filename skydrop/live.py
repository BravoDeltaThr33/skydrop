"""The live stream (&): a pop-up over the top-left corner of the screen that plays a
YouTube channel's live broadcast, Ryan Hall, Y'all's unless Settings > Live stream names
another, with its sound.

skydrop draws the pictures itself, in the pop-up, as it draws its own: kitty, sixel or
iTerm2 pictures where the terminal shows them, sextants, half blocks or plain text
elsewhere. Programs of their own do the rest, run beside skydrop:

* yt-dlp finds the stream's address (YouTube gives it only to a program that speaks
  YouTube's language, and yt-dlp keeps up with it);
* mpv (0.36 or later) plays the stream and its sound and hands skydrop each picture
  through a pipe as a kitty picture (its vo=kitty output, read by skydrop: the terminal
  never sees it), and takes Mute and the volume while it plays;
* or ffmpeg hands over plain pictures (rgb24) and plays the sound where it can (PulseAudio
  or ALSA on Linux, AudioToolbox on macOS; on Windows its pictures come without sound);
* or mpv plays in a window of its own (Settings: Play in: window; also where mpv is older
  than 0.36 and ffmpeg isn't there).

None of them comes with skydrop. Without them the pop-up says what to install, and
Browser opens the stream in the web browser. Whether the channel is live, the stream's
title and since when come from the channel's live page: one request, when the pop-up
opens. Nothing is fetched while the pop-up is closed.
"""

import base64
import calendar
import html
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import unicodedata

from . import osdeps
from .util import log

CHANNEL = "https://www.youtube.com/@RyanHallYall/live"
NAME = "Ryan Hall, Y'all"
KEY = "&"                                    # opens and closes the pop-up, on every screen
MUTE_KEY = "|"                               # mutes it, and turns the sound back on
PLAY_CHOICES = ("auto", "popup", "window", "browser")
SIZE_SHARE = {"small": 0.30, "medium": 0.40, "large": 0.50}   # of the screen's width
QUALITIES = (360, 480, 720)
FPS_RANGE = (2, 30)
MIN_WIDTH = 30                               # the pop-up's narrowest, in cells
YTDLP_TIMEOUT = 90                           # seconds yt-dlp may take to find the stream
FIRST_PICTURE_WAIT = 40                      # seconds before the pop-up says the stream is slow to start
TAIL = 30                                    # lines of a player's messages kept, for what went wrong
PIXEL_SIZE = {"pixels": (640, 360), "text": (320, 180)}   # the size a player hands pictures over at


# -- the channel's live page ---------------------------------------------------------------------

class LiveInfo:
    """What the channel's live page says. live is True (on the air), False (not live: the page
    shows the last stream, the next one or the channel) or None (the page didn't say: YouTube
    asked for a sign-in, or it has changed)."""
    __slots__ = ("live", "video_id", "title", "channel", "started", "upcoming", "note")

    def __init__(self, live=None, video_id="", title="", channel="", started=None, upcoming=None, note=""):
        self.live, self.video_id, self.title, self.channel = live, video_id, title, channel
        self.started, self.upcoming, self.note = started, upcoming, note

    @property
    def watch_url(self):
        return f"https://www.youtube.com/watch?v={self.video_id}" if self.video_id else ""

    def __repr__(self):
        return (f"LiveInfo(live={self.live!r}, video_id={self.video_id!r}, title={self.title!r}, "
                f"channel={self.channel!r}, started={self.started!r}, upcoming={self.upcoming!r})")


_WATCH = r"https://www\.youtube\.com/watch\?v=([\w-]{11})"
_CANONICAL = re.compile(r'<link rel="canonical" href="([^"]*)"')
_OG_URL = re.compile(r'<meta property="og:url" content="' + _WATCH)
_DETAILS = re.compile(r'"videoDetails":\{"videoId":"([\w-]{11})","title":"((?:[^"\\]|\\.)*)"')
_DETAIL_LIVE = re.compile(r'"videoDetails":\{[^{}]*?"isLive":true')
_DETAIL_UPCOMING = re.compile(r'"videoDetails":\{[^{}]*?"isUpcoming":true')
_LIVE_NOW = re.compile(r'"liveBroadcastDetails":\{"isLiveNow":(true|false)')
_START = re.compile(r'"liveBroadcastDetails":\{[^{}]*?"startTimestamp":"([^"]+)"')
_SCHEDULED = re.compile(r'"scheduledStartTime":"(\d{9,11})"')
_META_TITLE = re.compile(r'<meta name="title" content="([^"]*)"')
_OVERLAY_TITLE = re.compile(r'"playerOverlayVideoDetailsRenderer":\{"title":\{"simpleText":"((?:[^"\\]|\\.)*)"')
_OWNER = re.compile(r'"ownerChannelName":"((?:[^"\\]|\\.)*)"')
_AUTHOR = re.compile(r'"videoDetails":\{[^{}]*?"author":"((?:[^"\\]|\\.)*)"')
_SIGN_IN = re.compile(r'"playabilityStatus":\{"status":"LOGIN_REQUIRED"')


def _json_text(s):
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def iso_epoch(text):
    """'2026-12-05T20:43:20+00:00' (or Z, or another offset) -> epoch seconds, or None."""
    m = re.match(r"\s*(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?\s*(Z|[+-]\d\d:?\d\d)?\s*$",
                 str(text or ""))
    if not m:
        return None
    y, mo, d, hh, mm, ss = (int(x or 0) for x in m.groups()[:6])
    try:
        t = calendar.timegm((y, mo, d, hh, mm, ss, 0, 0, 0))
    except (ValueError, OverflowError):
        return None
    zone = m.group(7)
    if zone and zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        digits = zone[1:].replace(":", "")
        t -= sign * (int(digits[:2]) * 3600 + int(digits[2:4]) * 60)
    return t


def clean_title(text):
    """A stream's title as the pop-up shows it: no emoji or symbols (a terminal shows them two
    cells wide, or not at all), no leading "LIVE -" (the pop-up says LIVE itself), one line."""
    s = " ".join(str(text or "").split())
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] not in ("C", "S") or ch in "&$%+<=>|~^`#@*")
    s = " ".join(s.split())
    s = re.sub(r"^(?:LIVE|Live|live)\s*(?:NOW|Now|now)?\s*[-:|·–—]+\s*", "", s).strip(" -:|·–—")
    return s


def parse_page(text):
    """What a channel's live page (https://www.youtube.com/@NAME/live) says: a LiveInfo."""
    text = text if isinstance(text, str) else bytes(text or b"").decode("utf-8", "replace")
    info = LiveInfo()
    vid, title = "", ""
    m = _DETAILS.search(text)
    if m:
        vid, title = m.group(1), _json_text(m.group(2))
    canon = _CANONICAL.search(text)
    if not vid and canon:
        w = re.match(_WATCH, canon.group(1))
        if w:
            vid = w.group(1)
    if not vid:
        m = _OG_URL.search(text)
        if m:
            vid = m.group(1)
    if not title:
        m = _META_TITLE.search(text) or _OVERLAY_TITLE.search(text)
        if m:
            title = html.unescape(_json_text(m.group(1)) if m.re is _OVERLAY_TITLE else m.group(1))
    m = _OWNER.search(text) or _AUTHOR.search(text)
    info.channel = _json_text(m.group(1)) if m else ""
    info.video_id, info.title = vid, clean_title(title)
    now = _LIVE_NOW.search(text)
    if now:
        info.live = now.group(1) == "true"
    elif _DETAIL_LIVE.search(text):
        info.live = True
    m = _START.search(text)
    if m:
        info.started = iso_epoch(m.group(1))
    if _DETAIL_UPCOMING.search(text):
        info.live = False
        m = _SCHEDULED.search(text)
        if m:
            info.upcoming = int(m.group(1))
    if info.live is None:
        if _SIGN_IN.search(text) and not (canon and "/watch?v=" in canon.group(1)):
            info.note = "YouTube asked for a sign-in"     # it does that to some addresses now and then
        elif vid:
            info.live = False                             # the last stream, over
        elif canon and canon.group(1).startswith("https://www.youtube.com/"):
            info.live = False                             # the channel's own page: nothing live
        else:
            info.note = "the page didn't say"
    return info


# -- the programs ------------------------------------------------------------------------------

def find_program(name, configured=""):
    """A program's path: the one Settings names (a path, or a name to look for), else the one
    on the PATH, else one in the usual places a package manager puts it. None if not found."""
    want = os.path.expanduser(str(configured or "").strip().strip('"'))
    if want:
        if os.path.isfile(want):
            return want
        return shutil.which(want)
    found = shutil.which(name)
    if found:
        return found
    exts = (".exe", ".com", "") if osdeps.WINDOWS else ("",)
    for folder in osdeps.program_dirs():
        for ext in exts:
            path = os.path.join(folder, name + ext)
            if os.path.isfile(path) and (osdeps.WINDOWS or os.access(path, os.X_OK)):
                return path
    return None


def _quiet():
    """Popen arguments for a helper program: no console window of its own on Windows."""
    return {"creationflags": osdeps.CREATE_NO_WINDOW} if osdeps.WINDOWS else {}


def _run(args, timeout):
    """(exit code, stdout, stderr) of a short run; (None, "", why) when it couldn't run."""
    try:
        p = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, **_quiet())
    except subprocess.TimeoutExpired:
        return None, "", f"took longer than {timeout} s"
    except OSError as e:
        return None, "", str(e)
    return (p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace"))


def mpv_version(text):
    """'mpv 0.37.0 Copyright...' or 'mpv v0.39.0-12-g...' -> (0, 37), or None."""
    m = re.search(r"\bmpv v?(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def ffmpeg_outputs(text):
    """The output devices `ffmpeg -devices` lists (the ones marked E)."""
    out = set()
    for line in (text or "").splitlines():
        m = re.match(r"^\s([D ])([E ])\s+(\S+)", line)
        if m and m.group(2) == "E":
            out.update(m.group(3).split(","))
    return out


def sound_device(outputs):
    """The ffmpeg output that plays sound here: [-f name, options..., target], or None."""
    if osdeps.MACOS and "audiotoolbox" in outputs:
        return ["-f", "audiotoolbox", "default"]
    if "pulse" in outputs and not osdeps.WINDOWS:
        return ["-f", "pulse", "-name", "skydrop", "live stream"]
    if "alsa" in outputs and osdeps.LINUX:
        return ["-f", "alsa", "default"]
    return None


class Tools:
    """The programs the pop-up uses, found when it first opens (each runs once, briefly)."""

    def __init__(self, cfg, run=_run, find=find_program):
        self.ytdlp = find("yt-dlp", cfg.get("live_ytdlp_path"))
        self.mpv = find("mpv", cfg.get("live_mpv_path"))
        self.ffmpeg = find("ffmpeg", cfg.get("live_ffmpeg_path"))
        self.deno = find("deno") if self.ytdlp else None
        self.mpv_version = None
        self.mpv_kitty = False
        self.ffmpeg_sound = None
        self.versions = {}
        self.ytdlp_problem = ""               # why yt-dlp didn't run, when it didn't
        self.ytdlp_python = ""                # the Python it says it needs, when this one is too old
        if self.ytdlp:
            code, out, err = run([self.ytdlp, "--version"], 20)
            if code == 0 and out.strip():
                self.versions["yt-dlp"] = out.strip().splitlines()[0]
            else:
                self.versions["yt-dlp"] = "?"
                self.ytdlp_problem = (ytdlp_error(err) if code is not None else err) or f"exit code {code}"
            self.ytdlp_python = ytdlp_python(err)
        if self.mpv:
            code, out, _err = run([self.mpv, "--version"], 10)
            self.mpv_version = mpv_version(out)
            self.versions["mpv"] = ".".join(map(str, self.mpv_version)) if self.mpv_version else "?"
            code, out, _err = run([self.mpv, "--vo=help"], 10)
            self.mpv_kitty = bool(re.search(r"^\s*kitty\b", out, re.M))
        if self.ffmpeg:
            code, out, _err = run([self.ffmpeg, "-hide_banner", "-version"], 10)
            m = re.search(r"ffmpeg version (\S+)", out)
            self.versions["ffmpeg"] = m.group(1) if m else "?"
            code, out, err = run([self.ffmpeg, "-hide_banner", "-devices"], 10)
            self.ffmpeg_sound = sound_device(ffmpeg_outputs(out + "\n" + err))

    def player(self, play):
        """Which player plays it, for Settings' Play in: "mpv" (pictures in the pop-up),
        "ffmpeg" (the same), "window" (mpv's own window) or None (nothing that can)."""
        if play == "window":
            return "window" if self.mpv else None
        if self.mpv and self.mpv_kitty:
            return "mpv"
        if self.ffmpeg:
            return "ffmpeg"
        if self.mpv and play == "auto":
            return "window"            # an mpv without kitty pictures (before 0.36): its own window
        return None

    def missing(self, play):
        """What to install for Play in `play`, in words ("" when nothing is missing)."""
        need = []
        if not self.ytdlp:
            need.append("yt-dlp")
        if self.player(play) is None:
            if play == "window" or not self.ffmpeg:
                need.append("mpv" if not self.mpv else "mpv 0.36 or later")
        return " and ".join(need)

    def describe(self):
        """The programs found, for the pop-up and --live: "yt-dlp 2026.12.06, mpv 0.37"."""
        parts = []
        for name, path in (("yt-dlp", self.ytdlp), ("mpv", self.mpv), ("ffmpeg", self.ffmpeg)):
            if path:
                parts.append(f"{name} {self.versions.get(name, '')}".strip())
        return ", ".join(parts) or "none of yt-dlp, mpv or ffmpeg"


def ytdlp_format(quality):
    """yt-dlp's format choice: the best stream with both pictures and sound up to `quality`
    lines (YouTube's live streams come that way), else the best there is."""
    q = int(quality)
    return f"best[height<={q}][vcodec!=none][acodec!=none]/best[height<={q}]/best"


def ytdlp_args(tools, url, quality):
    args = [tools.ytdlp, "-J", "--no-playlist", "--no-progress", "-f", ytdlp_format(quality)]
    if tools.deno and not shutil.which("deno"):
        args += ["--js-runtimes", f"deno:{tools.deno}"]     # one the PATH doesn't reach (~/.deno/bin)
    return args + [url]


def ytdlp_python(stderr):
    """The Python yt-dlp says it needs when the one it runs on is too old for it: "3.11" from its
    refusal to start (a yt-dlp after 2026.10.21 on Python 3.10) or from its warning that it won't
    update there (2026.10.21 itself, the last for 3.10); else ""."""
    m = re.search(r"Only Python versions (\d+(?:\.\d+)+) and above|Please update to Python (\d+(?:\.\d+)+) or above",
                  stderr or "")
    return (m.group(1) or m.group(2)) if m else ""


def ytdlp_error(stderr):
    """yt-dlp's last ERROR line, shortened for the pop-up (or why it didn't start)."""
    if "unsupported version of Python" in (stderr or ""):
        need = ytdlp_python(stderr)
        return f"this yt-dlp needs Python {need} or later" if need else "this yt-dlp needs a newer Python"
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    errs = [ln for ln in lines if ln.startswith("ERROR")] or lines[-1:]
    if not errs:
        return ""
    msg = re.sub(r"^ERROR:\s*(\[[^\]]*\]\s*)?([\w-]{11}:\s*)?", "", errs[-1])
    msg = re.sub(r"\s*(Use --cookies|See\s+https?://|Also see\s+https?://).*$", "", msg)
    return msg.strip()


def offline_reason(msg):
    """Whether yt-dlp's error means the channel isn't live (as opposed to something wrong)."""
    low = (msg or "").lower()
    return any(s in low for s in ("not currently live", "is not live", "will begin", "premieres in",
                                  "this live event", "no live", "is offline"))


def parse_ytdlp(text):
    """yt-dlp's -J answer -> {url, headers, title, channel, live, started, id}; raises ValueError."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("yt-dlp's answer isn't a video")
    if data.get("_type") == "playlist":
        entries = [e for e in data.get("entries") or [] if isinstance(e, dict)]
        if not entries:
            raise ValueError("nothing live on the channel")
        data = entries[0]
    url = data.get("url") or ""
    headers = data.get("http_headers") or {}
    if not url:
        parts = [f for f in data.get("requested_formats") or [] if isinstance(f, dict) and f.get("url")]
        if not parts:
            raise ValueError("yt-dlp gave no address for the stream")
        url = parts[0]["url"]                 # a stream with pictures and sound apart: the pictures'
        headers = parts[0].get("http_headers") or headers
    status = data.get("live_status") or ("is_live" if data.get("is_live") else "")
    return {"url": url, "headers": {str(k): str(v) for k, v in headers.items()},
            "title": clean_title(data.get("title") or data.get("fulltitle") or ""),
            "channel": str(data.get("channel") or data.get("uploader") or ""),
            "live": status == "is_live", "status": status,
            "started": data.get("release_timestamp") or data.get("timestamp"),
            "id": str(data.get("id") or "")}


# -- reading pictures from a player ---------------------------------------------------------------

class KittyReader:
    """Pulls kitty pictures (a=T, f=24 or 32, s, v, sent in m=1 pieces) out of what mpv's
    vo=kitty writes; everything else it writes (the cursor, clearing) is passed over."""

    def __init__(self, put):
        self.put = put                    # put(width, height, mode, pixels)
        self.buf = bytearray()
        self.head = None                  # (width, height, mode) of the picture coming in
        self.parts = []

    def feed(self, data):
        buf = self.buf
        buf += data
        pos, n = 0, len(buf)
        while True:
            s = buf.find(b"\x1b_G", pos)
            if s < 0:
                pos = max(pos, n - 2)         # an ESC _ cut off at the end waits for the rest
                break
            e = buf.find(b"\x1b\\", s + 3)
            if e < 0:
                pos = s
                break
            self._command(bytes(buf[s + 3:e]))
            pos = e + 2
        del buf[:pos]

    def _command(self, body):
        ctrl, _sep, payload = body.partition(b";")
        keys = {}
        for kv in ctrl.split(b","):
            k, eq, v = kv.partition(b"=")
            if eq:
                keys[k] = v
        if b"s" in keys and b"v" in keys and keys.get(b"a", b"T") in (b"T", b"t"):
            try:
                w, h = int(keys[b"s"]), int(keys[b"v"])
            except ValueError:
                self.head = None
                return
            fmt = keys.get(b"f", b"32")
            if keys.get(b"t", b"d") != b"d" or fmt not in (b"24", b"32") or keys.get(b"o"):
                self.head = None              # only pictures sent in the escapes themselves
                return
            self.head, self.parts = (w, h, "RGB" if fmt == b"24" else "RGBA"), [payload]
        elif self.head is not None and b"m" in keys:
            self.parts.append(payload)
        else:
            return
        if keys.get(b"m", b"0") == b"0" and self.head is not None:
            w, h, mode = self.head
            self.head = None
            try:
                data = base64.b64decode(b"".join(self.parts))
            except (ValueError, TypeError):
                return
            finally:
                self.parts = []
            if len(data) == w * h * (3 if mode == "RGB" else 4):
                self.put(w, h, mode, data)


# -- players ---------------------------------------------------------------------------------------

class _Ipc:
    """mpv's JSON commands: through a socket pair it inherits (Linux and macOS: mpv quits when
    skydrop goes), or through a named pipe it serves (Windows)."""

    def __init__(self, name="live"):
        self.sock = None
        self.child = None
        self.pipe_name = ""
        self.pipe = None
        if hasattr(socket, "socketpair") and not osdeps.WINDOWS:
            try:
                self.sock, self.child = socket.socketpair()
            except OSError:
                self.sock = self.child = None
        elif osdeps.WINDOWS:
            self.pipe_name = rf"\\.\pipe\skydrop-{name}-{os.getpid()}-{int(time.time() * 1000) % 100000}"

    def args(self):
        if self.child is not None:
            return [f"--input-ipc-client=fd://{self.child.fileno()}"], {"pass_fds": (self.child.fileno(),)}
        if self.pipe_name:
            return [f"--input-ipc-server={self.pipe_name}"], {}
        return [], {}

    def started(self):
        if self.child is not None:
            self.child.close()
            self.child = None
            threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        """Read and drop mpv's answers and events, so its side never fills up."""
        try:
            while self.sock is not None and self.sock.recv(65536):
                pass
        except OSError:
            pass

    def send(self, *command):
        line = (json.dumps({"command": list(command)}) + "\n").encode("utf-8")
        try:
            if self.sock is not None:
                self.sock.sendall(line)
                return True
            if self.pipe_name:
                if self.pipe is None:
                    self.pipe = open(self.pipe_name, "r+b", buffering=0)
                    # nothing reads the pipe's other way: mpv mustn't send its events there
                    self.pipe.write(b'{"command": ["disable_event", "all"]}\n')
                self.pipe.write(line)
                return True
        except OSError:
            pass
        return False

    def close(self):
        for thing in (self.sock, self.child, self.pipe):
            try:
                if thing is not None:
                    thing.close()
            except OSError:
                pass
        self.sock = self.child = self.pipe = None


class Player:
    """A player program and what it hands back: the newest picture, and why it stopped."""
    kind = ""
    pictures = True          # hands pictures to skydrop (the window player doesn't)
    can_mute = False

    def __init__(self, tools, stream, cfg, on_picture, on_exit):
        self.tools, self.stream, self.cfg = tools, stream, cfg
        self.on_picture, self.on_exit = on_picture, on_exit
        self.proc = None
        self.tail = []           # its last lines of messages
        self.stopping = False
        self.size = PIXEL_SIZE["pixels"]
        self.fps = 12

    # what each player runs
    def command(self):
        raise NotImplementedError

    def popen_extra(self):
        return {}

    def start(self, size, fps, volume, muted):
        self.size, self.fps = size, fps
        args = self.command_for(volume, muted)
        env = dict(os.environ)
        for k in ("TMUX", "STY"):        # mpv would wrap its pictures for the multiplexer
            env.pop(k, None)
        kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if self.pictures else subprocess.DEVNULL,
                  stderr=subprocess.PIPE, env=env)
        kw.update(_quiet())
        kw.update(self.popen_extra())
        self.proc = subprocess.Popen(args, **kw)
        self.started()
        threading.Thread(target=self._messages, daemon=True).start()
        threading.Thread(target=self._pictures if self.pictures else self._wait, daemon=True).start()

    def command_for(self, volume, muted):
        return self.command()

    def started(self):
        pass

    def _messages(self):
        try:
            for raw in iter(self.proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.tail = (self.tail + [line])[-TAIL:]
        except (OSError, ValueError):
            pass

    def _pictures(self):
        raise NotImplementedError

    def _wait(self):
        try:
            self.proc.wait()
        except OSError:
            pass
        self._ended()

    def _ended(self):
        if not self.stopping:
            self.on_exit(self.reason())

    def reason(self):
        """Why it stopped, from its last message."""
        code = self.proc.poll() if self.proc is not None else None
        last = next((ln for ln in reversed(self.tail) if ln and not ln.startswith("[")), "") or \
            (self.tail[-1] if self.tail else "")
        if last:
            return last[:200]
        return f"it stopped (exit code {code})" if code not in (None, 0) else "the stream ended"

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        self.stopping = True
        p = self.proc
        if p is None:
            return
        try:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=1.5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for f in (p.stdout, p.stderr):
            try:
                if f is not None:
                    f.close()
            except OSError:
                pass

    def mute(self, on):
        return False

    def volume(self, value):
        return False


def _headers(stream):
    h = stream.get("headers") or {}
    ua = h.get("User-Agent", "")
    extra = [(k, v) for k, v in h.items() if k.lower() in ("referer", "origin", "cookie")]
    return ua, extra


class MpvPictures(Player):
    """mpv plays the stream and its sound; its pictures come through a pipe as kitty pictures."""
    kind = "mpv"
    can_mute = True

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.ipc = _Ipc()

    def popen_extra(self):
        return self.ipc.args()[1]

    def command_for(self, volume, muted):
        w, h = self.size
        ua, extra = _headers(self.stream)
        args = [self.tools.mpv, "--no-config", "--no-terminal", "--really-quiet", "--ytdl=no",
                "--vo=kitty", f"--vo-kitty-width={w}", f"--vo-kitty-height={h}",
                f"--vo-kitty-cols={max(1, w // 8)}", f"--vo-kitty-rows={max(1, h // 16)}",
                "--vo-kitty-left=1", "--vo-kitty-top=1", "--vo-kitty-config-clear=no",
                "--vo-kitty-alt-screen=no", f"--vf=fps={self.fps}", "--sws-scaler=fast-bilinear",
                "--osd-level=0", "--sid=no", "--sub-auto=no", "--keep-open=no",
                f"--volume={volume}", f"--mute={'yes' if muted else 'no'}",
                "--force-media-title=" + (self.stream.get("title") or NAME)]
        if ua:
            args.append("--user-agent=" + ua)
        for k, v in extra:
            args.append(f"--http-header-fields-append={k}: {v}")
        return args + self.ipc.args()[0] + ["--", self.stream["url"]]

    def started(self):
        self.ipc.started()

    def _pictures(self):
        reader = KittyReader(self.on_picture)
        fd = self.proc.stdout
        try:
            while True:
                chunk = fd.read1(1 << 20) if hasattr(fd, "read1") else fd.read(1 << 16)
                if not chunk:
                    break
                reader.feed(chunk)
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self._ended()

    def mute(self, on):
        return self.ipc.send("set_property", "mute", bool(on))

    def volume(self, value):
        return self.ipc.send("set_property", "volume", int(value))

    def stop(self):
        self.ipc.send("quit")
        super().stop()
        self.ipc.close()


class FfmpegPictures(Player):
    """ffmpeg hands over plain pictures (rgb24, the pop-up's size) and plays the sound where it
    has a way to (Linux, macOS)."""
    kind = "ffmpeg"

    def command_for(self, volume, muted):
        w, h = self.size
        ua, extra = _headers(self.stream)
        args = [self.tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-re"]
        if ua:
            args += ["-user_agent", ua]
        if extra:
            args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in extra)]
        args += ["-i", self.stream["url"], "-map", "0:v:0",
                 "-vf", f"fps={self.fps},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
                 "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        sound = self.tools.ffmpeg_sound
        if sound and volume > 0 and not muted:
            args += ["-map", "0:a:0?", "-af", f"volume={volume / 100:.2f}"] + list(sound)
        return args

    def _pictures(self):
        w, h = self.size
        n = w * h * 3
        fd = self.proc.stdout
        try:
            while True:
                data = fd.read(n)
                if not data or len(data) < n:
                    break
                self.on_picture(w, h, "RGB", data)
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self._ended()


class MpvWindow(Player):
    """mpv in a window of its own, near the top-left corner of the screen (pictures at the
    stream's own quality; skydrop shows the stream's name and the buttons)."""
    kind = "window"
    pictures = False
    can_mute = True

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.ipc = _Ipc()
        self.where = (0, 0)

    def popen_extra(self):
        return self.ipc.args()[1]

    def command_for(self, volume, muted):
        w, h = self.size
        x, y = self.where
        ua, extra = _headers(self.stream)
        args = [self.tools.mpv, "--no-config", "--no-terminal", "--really-quiet", "--ytdl=no",
                "--force-window=yes", f"--geometry={w}x{h}+{x}+{y}", "--ontop", "--keep-open=no",
                f"--volume={volume}", f"--mute={'yes' if muted else 'no'}",
                "--title=" + (self.stream.get("title") or NAME)]
        if ua:
            args.append("--user-agent=" + ua)
        for k, v in extra:
            args.append(f"--http-header-fields-append={k}: {v}")
        return args + self.ipc.args()[0] + ["--", self.stream["url"]]

    def started(self):
        self.ipc.started()

    def mute(self, on):
        return self.ipc.send("set_property", "mute", bool(on))

    def volume(self, value):
        return self.ipc.send("set_property", "volume", int(value))

    def stop(self):
        self.ipc.send("quit")
        super().stop()
        self.ipc.close()


PLAYERS = {"mpv": MpvPictures, "ffmpeg": FfmpegPictures, "window": MpvWindow}


def window_place(size):
    """Where mpv's window goes: over the top-left corner of the terminal's window where that can
    be found (X11, with xdotool), else the screen's top-left corner."""
    if not osdeps.LINUX or not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return (0, 0)
    exe = shutil.which("xdotool")
    if not exe:
        return (0, 0)
    code, out, _err = _run([exe, "getactivewindow", "getwindowgeometry", "--shell"], 3)
    if code != 0:
        return (0, 0)
    vals = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
    try:
        return (int(vals.get("X", 0)) + 8, int(vals.get("Y", 0)) + 48)
    except ValueError:
        return (0, 0)


# -- the stream, from the key to the pictures ----------------------------------------------------

class LiveStream:
    """One opening of the pop-up: finds the stream, starts the player and keeps the newest
    picture. Every step runs in the background; the screen reads state, message, info and
    picture(), and redraws when version changes (notify wakes it)."""

    # state: looking -> (offline | resolving) -> starting -> playing | window; or needs (programs
    # missing), browser (opened there), error, ended
    def __init__(self, cfg, fetch, notify=None, tools=None, players=None):
        self.cfg = cfg
        self.fetch = fetch                    # fetch(url) -> the page's bytes (raises when it can't)
        self.notify = notify
        self.tools = tools                    # found in the background when None
        self.players = players or PLAYERS
        self.state = "looking"
        self.message = f"Looking for {NAME}'s live stream…" if self.channel() == CHANNEL else \
            "Looking for the channel's live stream…"
        self.info = LiveInfo()
        self.stream = None
        self.player = None
        self.version = 1                      # changes with every picture and everything else
        self.look = 1                         # changes with what the pop-up says (not its pictures)
        self.muted = False                    # Mute (the button)
        self.ducked = False                   # quiet while skydrop speaks or a tornado alarm sounds
        self.sent_mute = False
        self.since = time.time()
        self.picture_at = 0.0
        self._pic = None                      # (count, width, height, mode, pixels)
        self._count = 0
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self.size = PIXEL_SIZE["pixels"]
        self.thread = None
        self.ytdlp_python = ""                # the Python yt-dlp said it needs, when it failed on an old one

    # -- settings
    def channel(self):
        url = str(self.cfg.get("live_channel") or "").strip()
        return channel_url(url) if url else CHANNEL

    def play_in(self):
        p = str(self.cfg.get("live_play") or "auto").lower()
        return p if p in PLAY_CHOICES else "auto"

    def fps(self):
        try:
            v = int(float(self.cfg.get("live_fps") or 12))
        except (TypeError, ValueError):
            v = 12
        return max(FPS_RANGE[0], min(FPS_RANGE[1], v))

    def volume_setting(self):
        try:
            v = int(float(self.cfg.get("live_volume") if self.cfg.get("live_volume") is not None else 100))
        except (TypeError, ValueError):
            v = 100
        return max(0, min(100, v))

    def quality(self):
        try:
            q = int(str(self.cfg.get("live_quality") or 480).rstrip("p"))
        except ValueError:
            q = 480
        return min(QUALITIES, key=lambda x: abs(x - q))

    # -- life
    def open(self, size=None):
        if size:
            self.size = size
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def close(self, wait=False):
        """The pop-up closed: its player stops (in the background, so the screen doesn't wait for
        it, unless `wait`: skydrop is on its way out)."""
        self._closed.set()
        p = self.player
        self.player = None
        if p is None:
            return

        def stop():
            try:
                p.stop()
            except Exception as e:  # stopping must never take the app down
                log(f"live: stopping the player: {type(e).__name__}: {e}")
        if wait:
            stop()
        else:
            threading.Thread(target=stop, daemon=True).start()

    @property
    def closed(self):
        return self._closed.is_set()

    def _bump(self, look=True):
        self.version += 1
        if look:
            self.look += 1
        if self.notify is not None:
            try:
                self.notify()
            except Exception:
                pass

    def _set(self, state, message=""):
        if self.closed:
            return
        self.state, self.message = state, message
        self._bump()

    def _run(self):
        try:
            self._steps()
        except Exception as e:  # never let the pop-up take the app down: say what happened
            log(f"live: {type(e).__name__}: {e}")
            self._set("error", f"{type(e).__name__}: {e}")

    def _steps(self):
        url = self.channel()
        try:
            page = self.fetch(url)
            self.info = parse_page(page)
        except Exception as e:
            self.info = LiveInfo(note=f"the page didn't load ({str(e)[:80]})")
        if self.closed:
            return
        info = self.info
        if info.live is False:
            if info.upcoming:
                self._set("offline", "upcoming")
            else:
                self._set("offline", "")
            return
        self._bump()
        play = self.play_in()
        if play == "browser":
            self.open_browser()
            return
        if self.tools is None:
            self._set(self.state, "Finding the player…")
            self.tools = Tools(self.cfg)
        if self.closed:
            return
        missing = self.tools.missing(play)
        if missing:
            self._set("needs", missing)
            return
        self._set("resolving", "Asking YouTube for the stream…")
        code, out, err = _run(ytdlp_args(self.tools, url, self.quality()), YTDLP_TIMEOUT)
        if self.closed:
            return
        if code != 0:
            msg = ytdlp_error(err) if code is not None else f"yt-dlp {err}"
            self.ytdlp_python = ytdlp_python(err)
            if code is not None and offline_reason(msg):
                self.info.live = False
                self._set("offline", "")
            else:
                self._set("error", "yt-dlp: " + (msg or f"exit code {code}"))
            return
        try:
            self.stream = parse_ytdlp(out)
        except ValueError as e:
            self._set("error", f"yt-dlp: {e}")
            return
        st = self.stream
        if st.get("title") and not self.info.title:
            self.info.title = st["title"]                 # the page's own, when it had one
        if st.get("channel") and not self.info.channel:
            self.info.channel = st["channel"]
        if st.get("id") and not self.info.video_id:
            self.info.video_id = st["id"]
        if st.get("status") and st["status"] != "is_live":
            self.info.live = False
            self._set("offline", "upcoming" if st["status"] == "is_upcoming" else "")
            return
        self.info.live = True
        if not self.info.started and isinstance(st.get("started"), (int, float)):
            self.info.started = int(st["started"])
        self.start_player()

    def start_player(self):
        kind = self.tools.player(self.play_in())
        cls = self.players.get(kind) if kind else None
        if cls is None:
            self._set("needs", self.tools.missing(self.play_in()) or "mpv")
            return
        player = cls(self.tools, self.stream, self.cfg, self._picture, self._player_ended)
        size = self.size
        if kind == "window":
            share = SIZE_SHARE.get(str(self.cfg.get("live_size") or "medium"), 0.4)
            size = (int(1280 * share) // 2 * 2, int(720 * share) // 2 * 2)
            player.where = window_place(size)
        self._set("starting", "Starting the stream…" if kind != "window" else "Opening mpv's window…")
        try:
            player.start(size, self.fps(), self.volume_setting(), self.muted or self.ducked)
        except OSError as e:
            self._set("error", f"{kind}: {e}")
            return
        self.sent_mute = self.muted or self.ducked
        if self.closed:
            player.stop()
            return
        self.player = player
        if kind == "window":
            self._set("window", "Playing in mpv's window")

    def _picture(self, w, h, mode, data):
        if self.closed:
            return
        with self._lock:
            self._count += 1
            self._pic = (self._count, w, h, mode, data)
        self.picture_at = time.time()
        changed = self.state != "playing"
        if changed:
            self.state, self.message = "playing", ""
        self._bump(look=changed)

    def _player_ended(self, why):
        if self.closed:
            return
        self.player = None
        self._set("ended", why)

    def picture(self):
        """(count, width, height, mode, pixels) of the newest picture, or None."""
        with self._lock:
            return self._pic

    # -- what the buttons do
    def toggle_mute(self):
        self.muted = not self.muted
        self.apply_mute()
        self._bump()
        return self.muted

    def duck(self, on):
        """Quiet while skydrop speaks or sounds a tornado alarm (mpv only)."""
        if bool(on) != self.ducked:
            self.ducked = bool(on)
            self.apply_mute()

    def apply_mute(self):
        want = self.muted or self.ducked
        p = self.player
        if p is not None and p.can_mute and want != self.sent_mute and p.mute(want):
            self.sent_mute = want

    def set_volume(self, value):
        p = self.player
        if p is not None and p.can_mute:
            p.volume(value)

    def sounding(self):
        """Is the stream's sound playing? (The music pauses for it.)"""
        p = self.player
        if p is None or self.state not in ("starting", "playing", "window"):
            return False
        if getattr(p, "kind", "") == "ffmpeg" and not getattr(self.tools, "ffmpeg_sound", None):
            return False                      # ffmpeg with no way to play sound here (Windows)
        return not (self.muted and getattr(p, "can_mute", False))

    def link(self):
        """The address the browser opens: the stream, or the channel's live page."""
        return self.info.watch_url or self.channel()

    def open_browser(self):
        ok = osdeps.open_url(self.link())
        if self.player is None and self.state in ("looking", "needs", "error", "ended"):
            self._set("browser" if ok else self.state, "" if ok else self.message)
        else:
            self._bump()
        return ok

    def waiting_long(self):
        return self.state == "starting" and time.time() - self.since > FIRST_PICTURE_WAIT


def channel_url(text):
    """A channel as Settings takes it (@handle, a channel's address, or a video's) -> the address
    of its live page."""
    s = str(text or "").strip()
    if not s:
        return CHANNEL
    if re.fullmatch(r"@[\w.-]+", s):
        return f"https://www.youtube.com/{s}/live"
    if s.startswith(("youtube.com/", "www.youtube.com/")):
        s = "https://" + s
    m = re.match(r"https?://(?:www\.|m\.)?youtube\.com/(@[\w.-]+|channel/[\w-]+|c/[\w.-]+|user/[\w.-]+)"
                 r"(?:/live|/streams|/featured|/videos)?/?$", s)
    if m:
        return f"https://www.youtube.com/{m.group(1)}/live"
    return s


# -- the pop-up's size and what it says ------------------------------------------------------------

def card_size(W, top, bottom, cell, share):
    """The pop-up's (width, height, picture rows) in cells: `share` of the screen's width, the
    picture 16:9 inside its borders, and no taller than the rows between `top` and `bottom`."""
    bw = max(MIN_WIDTH, min(W - 2, int(round(W * share))))
    inner = bw - 4
    cw, ch = cell if cell and cell[0] and cell[1] else (10, 20)
    vr = max(3, int(round(inner * cw * 9 / 16 / ch)))
    room = bottom - top
    if vr + 3 > room:
        vr = max(1, room - 3)
    return bw, vr + 3, vr


def when_text(fmt, epoch):
    """'since 2:43 PM' style times, in the place's time."""
    try:
        return fmt.time(epoch)
    except Exception:
        return time.strftime("%H:%M", time.localtime(epoch))


def status_lines(live, fmt, ascii_only=False):
    """What the pop-up says where there's no picture: [(text, style)], a few short lines."""
    st, msg, info = live.state, live.message, live.info
    who = info.channel or (NAME if live.channel() == CHANNEL else "The channel")
    dots = "..." if ascii_only else "…"
    if st == "looking":
        return [(msg.replace("…", dots), "text")]
    if st == "offline":
        if msg == "upcoming" and info.upcoming:
            return [(f"{who} isn't live yet.", "value"),
                    (f"The next stream starts at {when_text(fmt, info.upcoming)}.", "text")]
        return [(f"{who} isn't live right now.", "value"),
                ("This shows the live stream whenever the channel is on the air.", "dim")]
    if st == "needs":
        lines = [(f"To watch here, install {msg}.", "value")]
        if "yt-dlp" in msg:
            lines.append(("yt-dlp finds YouTube's stream; it also wants deno.", "dim"))
        if "mpv" in msg:
            lines.append(("mpv plays it (ffmpeg can too; on Windows without sound).", "dim"))
        lines.append(("Browser opens it in your web browser now.", "dim"))
        return lines
    if st == "browser":
        return [("Opened in your web browser.", "text")]
    if st in ("resolving", "starting"):
        lines = [(msg.replace("…", dots), "text")]
        if live.waiting_long():
            lines.append(("The stream is slow to start; it may still come.", "dim"))
        return lines
    if st == "window":
        return [("Playing in mpv's window.", "text"), ("Close it with & here, or in the window.", "dim")]
    if st == "ended":
        return [("The stream stopped.", "value"), (msg[:160], "dim"), ("& twice starts it again.", "dim")]
    if st == "error":
        lines = [("Couldn't play the stream.", "bad"), (msg[:160], "dim")]
        if getattr(live, "ytdlp_python", ""):              # yt-dlp -U can't help on an old Python
            lines.append(("yt-dlp's own build brings the Python it needs: skydrop --live gives the command.", "dim"))
        elif msg.startswith("yt-dlp"):
            lines.append(("A new yt-dlp fixes most of these (yt-dlp -U).", "dim"))
        return lines + [("Browser opens it in your web browser.", "dim")]
    return [(msg.replace("…", dots), "text")] if msg else []


def buttons(live, ascii_only=False):
    """The pop-up's buttons: [(label, action)]."""
    out = []
    p = live.player
    if p is not None and p.can_mute:
        out.append(("Sound" if live.muted else "Mute", "mute"))
    out.append(("Browser", "browser"))
    out.append(("Close", "close"))
    return out


def print_live(cfg, fetch, width=80):
    """--live: whether the channel is live, its stream's title and address, and what plays it
    here. Returns the text."""
    url = channel_url(cfg.get("live_channel") or "")
    lines = []
    try:
        info = parse_page(fetch(url))
    except Exception as e:
        info = LiveInfo(note=f"the page didn't load: {e}")
    who = info.channel or (NAME if url == CHANNEL else url)
    if info.live:
        since = f" since {time.strftime('%-I:%M %p' if not osdeps.WINDOWS else '%I:%M %p', time.localtime(info.started))}" \
            if info.started else ""
        lines.append(f"{who}: LIVE{since}")
        if info.title:
            lines.append(info.title)
        lines.append(info.watch_url or url)
    elif info.live is False:
        if info.upcoming:
            lines.append(f"{who}: not live; the next stream starts "
                         f"{time.strftime('%a %b %d, %H:%M', time.localtime(info.upcoming))}")
        else:
            lines.append(f"{who}: not live right now")
    else:
        lines.append(f"{who}: couldn't tell whether it's live ({info.note or 'no answer'})")
    tools = Tools(cfg)
    play = str(cfg.get("live_play") or "auto")
    kind = tools.player(play)
    found = tools.describe()
    if play == "browser":
        how = "the web browser (Settings > Live stream > Play in)"
    elif tools.missing(play):
        how = f"the web browser: install {tools.missing(play)} to watch in skydrop"
    else:
        how = {"mpv": "mpv, in the pop-up (& on any screen)", "ffmpeg": "ffmpeg, in the pop-up (& on any screen)"
               + ("" if tools.ffmpeg_sound else ", without sound"),
               "window": "mpv, in its own window (& on any screen)"}.get(kind, "the web browser")
    lines.append(f"Plays with {how}.")
    lines.append(f"Found: {found}.")
    lines += ytdlp_python_lines(tools)
    if tools.ytdlp and not tools.deno:
        lines.append("yt-dlp works best for YouTube with deno installed (deno.com).")
    return "\n".join(lines)


def ytdlp_python_lines(tools, run=None):
    """--live: what's wrong when the yt-dlp found didn't run, or runs on a Python too old for its
    updates (yt-dlp after 2026.10.21 needs Python 3.11 or later), and the command that puts its
    own build, which brings its own Python, in its place. [] when it's fine."""
    from . import programs
    run = run or _run
    path = tools.ytdlp
    problem = getattr(tools, "ytdlp_problem", "")
    need = getattr(tools, "ytdlp_python", "")
    if not path:
        return []
    if not problem and not need:                         # it runs: does it warn about its Python?
        need = ytdlp_python(run([path, "--ignore-config"], 20)[2])
    lines = []
    if problem:
        lines.append(f"yt-dlp didn't run ({path}): {problem}.")
    elif need:
        ver = tools.versions.get("yt-dlp") or "?"
        lines.append(("This yt-dlp" if ver == "?" else f"yt-dlp {ver}")
                     + f" won't update on this Python: newer ones need Python {need} or later.")
    if need or "Exec format error" in problem:            # too old a Python, or another machine's build
        if programs.here() == "linux":
            lines.append(f"yt-dlp's own build for this machine brings its own Python; to put it in place of {path}:")
            lines.append("  " + programs.web_command(programs.ytdlp_download(), path))
        else:
            lines.append("To get a yt-dlp that runs here: " + programs.install_command("yt-dlp"))
    return lines


# -- drawing the pop-up ----------------------------------------------------------------------------

def _ellipsize(text, room, ascii_only=False):
    text = str(text or "")
    if room <= 0:
        return ""
    if len(text) <= room:
        return text
    dots = "..." if ascii_only else "…"
    return (text[:max(0, room - len(dots))].rstrip() + dots) if room > len(dots) else text[:room]


def head_parts(live, fmt, ascii_only=False):
    """The pop-up's title bar: (chip text, chip style, who, since, keys)."""
    info = live.info
    if info.live:
        chip, style = ("LIVE" if ascii_only else "● LIVE"), "alert"
    elif info.live is False:
        chip, style = "OFF AIR", "chipopt"
    else:
        chip, style = "LIVE STREAM", "chipopt"
    who = info.channel or (NAME if live.channel() == CHANNEL else "")
    since = f"since {when_text(fmt, info.started)}" if info.live and info.started else ""
    return chip, style, who, since, f"{KEY} closes"


def caption_layout(width, title, btns, ascii_only=False):
    """The row under the picture: the stream's title on the left, the buttons on the right.
    -> (title, [(label, action, start, end)]), positions counted from the row's first cell."""
    labels = [(f" {lbl} ", act) for lbl, act in btns]
    while labels and sum(len(t) + 1 for t, _a in labels) - 1 > width:
        labels.pop(0)                       # narrow: Mute goes first, then Browser
    total = sum(len(t) + 1 for t, _a in labels) - 1 if labels else 0
    x = width - total
    out = []
    for t, a in labels:
        out.append((t, a, x, x + len(t)))
        x += len(t) + 1
    room = width - total - (2 if labels else 0)
    return _ellipsize(title, room, ascii_only), out


def caption(live, bw, ascii_only=False):
    """The pop-up's row under the picture for a pop-up bw cells wide: (title, buttons)."""
    return caption_layout(bw - 4, live.info.title or (live.link() if live.state == "playing" else ""),
                          buttons(live, ascii_only), ascii_only)


def button_hits(btns, vr):
    """Where the buttons are, counted from the pop-up's top-left cell: [(row, start, end, action)]."""
    return [(vr + 1, 2 + start, 2 + end, action) for _label, action, start, end in btns]


def fit(img, size, grid=(1, 1), cell=(1, 1)):
    """The picture on black, as big as fits in `size`, its shape on screen kept. `size` is in
    grid pixels: a cell of the screen (`cell`, its size in pixels) holds grid[0] x grid[1] of
    them (block art: 2 x 3 for sextants, 1 x 2 for half blocks, 1 x 1 for ASCII). The defaults
    are a picture's own square pixels."""
    from .gfx import BILINEAR, Image
    gw, gh = size
    cw, ch = cell if cell and cell[0] and cell[1] else (1, 1)
    pxw, pxh = cw / grid[0], ch / grid[1]               # a grid pixel's size on screen
    iw, ih = img.size
    scale = min(gw * pxw / iw, gh * pxh / ih)           # screen pixels per picture pixel
    w = max(1, min(gw, int(round(iw * scale / pxw))))
    h = max(1, min(gh, int(round(ih * scale / pxh))))
    if (w, h) == (gw, gh) and img.size == (gw, gh):
        return img
    out = Image.new("RGB", (gw, gh), (0, 0, 0))
    out.paste(img.resize((w, h), BILINEAR), ((gw - w) // 2, (gh - h) // 2))
    return out


def picture_of(pic):
    """A player's picture (count, width, height, mode, pixels) as a Pillow image."""
    from .gfx import Image
    _n, w, h, mode, data = pic
    img = Image.frombuffer(mode, (w, h), data, "raw", mode, 0, 1)
    return img.convert("RGB") if mode != "RGB" else img


def text_card(live, fmt, bw, vr, video, ascii_only=False):
    """The pop-up in text: [line], [(row, start, end, action)] for its buttons. `video` is
    vr lines of the picture (block art or ASCII), or None for the words of status_lines."""
    from .text import BOX, BOX_ASCII, on_panel
    b = BOX_ASCII if ascii_only else BOX
    inner = bw - 4
    chip, chip_style, who, since, keys = head_parts(live, fmt, ascii_only)
    right = [(f" {keys} ", "keyhint"), (b["h"] + b["tr"], "card")]
    room = bw - 2 - sum(len(t) for t, _s in right) - 1
    head = [(b["tl"] + b["h"], "card"), (f" {chip} ", chip_style)]
    used = 2 + len(chip) + 2
    if who and room - used > 4:
        name = _ellipsize(who, room - used - 1, ascii_only)
        head.append((" " + name, "title"))
        used += 1 + len(name)
    if since and room - used >= len(since) + 2:
        head.append(("  " + since, "dim"))
        used += 2 + len(since)
    head.append((" " + b["h"] * max(0, bw - used - 1 - sum(len(t) for t, _s in right)), "card"))
    head += right
    out = [head]
    rows = []
    if video is not None:
        rows = [list(ln) for ln in video[:vr]]
    else:
        words = status_lines(live, fmt, ascii_only)
        lines = []
        import textwrap
        for text, style in words:
            for part in textwrap.wrap(text, inner) or [""]:
                lines.append((part, style))
        lines = lines[:vr]
        pad = max(0, (vr - len(lines)) // 2)
        rows = [[] for _ in range(pad)] + [[(t.center(inner).rstrip(), s)] for t, s in lines]
    rows += [[] for _ in range(vr - len(rows))]
    for ln in rows[:vr]:
        width = sum(len(t) for t, _s in ln)
        out.append([(b["v"] + " ", "card")] + ln + [(" " * max(0, inner - width), "text"), (" " + b["v"], "card")])
    title, btns = caption(live, bw, ascii_only)
    cap = [(b["v"] + " ", "card"), (title, "text")]
    x = len(title)
    for label, _action, start, end in btns:
        if start > x:
            cap.append((" " * (start - x), "text"))
        cap.append((label, "chipopt"))
        x = end
    cap += [(" " * max(0, inner - x), "text"), (" " + b["v"], "card")]
    out.append(cap)
    out.append([(b["bl"] + b["h"] * max(0, bw - 2) + b["br"], "card")])
    return [on_panel(ln) for ln in out], button_hits(btns, vr)


_CHROME = {}


def picture_card(live, fmt, theme, w, h, bw, vr, frame):
    """The pop-up as one picture, w x h pixels for bw x (vr + 3) cells: its edge, title bar,
    the stream's picture (or what's happening, in words), the stream's title and buttons. The
    same places as text_card, so the buttons' cells match."""
    from . import gfx
    from .gfx import Image, ImageDraw
    bh = vr + 3
    cw, ch = w / bw, h / bh
    chip, chip_style, who, since, keys = head_parts(live, fmt)
    title, btns = caption(live, bw)
    look = (w, h, bw, vr, theme.name, theme.pal.get("card_bg"), chip, chip_style, who, since, keys, title,
            tuple(btns), None if frame is not None else tuple(status_lines(live, fmt)))
    base = _CHROME.get("card")
    if base is None or base[0] != look:
        base = (look, _chrome(live, fmt, theme, w, h, bw, vr, cw, ch, look, frame is None))
        _CHROME["card"] = base
    img = base[1].copy()
    if frame is not None:
        x0, y0 = int(round(2 * cw)), int(round(ch))
        x1, y1 = int(round((bw - 2) * cw)), int(round((1 + vr) * ch))
        img.paste(fit(frame, (max(1, x1 - x0), max(1, y1 - y0))), (x0, y0))
    del gfx, Image, ImageDraw
    return img


def _rgb(theme, style):
    fg, bg = theme.spec(("onpanel", style))[:2]
    return tuple(fg), tuple(bg)


def _chrome(live, fmt, theme, w, h, bw, vr, cw, ch, look, words):
    from . import gfx
    from .gfx import Image, ImageDraw
    _w, _h, _bw, _vr, _name, _bg, chip, chip_style, who, since, keys, title, btns, lines = look
    fill = tuple(theme.pal.get("card_bg") or theme.spec("panel")[1])
    img = Image.new("RGB", (w, h), fill)
    d = ImageDraw.Draw(img)
    edge = _rgb(theme, "card")[0]
    lw = max(1, int(round(ch / 18)))
    r = max(2, int(round(min(cw, ch) * 0.6)))
    half_w, half_h = cw / 2, ch / 2
    try:
        d.rounded_rectangle([half_w, half_h, w - half_w, h - half_h], radius=r, outline=edge, width=lw)
    except AttributeError:                      # Pillow before 8.2
        d.rectangle([half_w, half_h, w - half_w, h - half_h], outline=edge, width=lw)
    fsize = max(8, int(round(ch * 0.72)))
    bold, plain = gfx.font(fsize, bold=True), gfx.font(fsize, bold=False)
    mid = ch / 2

    def words_at(x, y, text, style, fnt, right=False):
        fg = _rgb(theme, style)[0]
        tw = gfx.text_width(d, text, fnt)
        if right:
            x -= tw
        gfx.draw_text(d, (x, y), text, fnt, fg, anchor="lm")
        return x + tw

    # the title bar: the chip, who, since; the keys at the right, the edge broken under them
    x = 2 * cw
    pad = cw * 0.5
    cfg_, cbg = _rgb(theme, chip_style)
    tw = gfx.text_width(d, chip, bold)
    d.rectangle([x - pad, 0, w - 2 * cw + pad, ch], fill=fill)
    d.rounded_rectangle([x, mid - ch * 0.42, x + tw + 2 * pad, mid + ch * 0.42], radius=max(2, int(ch * 0.2)),
                        fill=cbg) if hasattr(d, "rounded_rectangle") else \
        d.rectangle([x, mid - ch * 0.42, x + tw + 2 * pad, mid + ch * 0.42], fill=cbg)
    gfx.draw_text(d, (x + pad, mid), chip, bold, cfg_, anchor="lm")
    x += tw + 2 * pad + cw
    right_x = w - 2 * cw
    kw = gfx.text_width(d, keys, bold)
    room = right_x - kw - cw - x
    if who:
        name = who
        while name and gfx.text_width(d, name, bold) > room:
            name = name[:-2] + "…" if len(name) > 2 else ""
        if name:
            x = words_at(x, mid, name, "title", bold) + cw
    if since and gfx.text_width(d, since, plain) <= right_x - kw - cw - x:
        words_at(x, mid, since, "dim", plain)
    words_at(right_x, mid, keys, "keyhint", bold, right=True)
    # the picture's place: black, or what's happening in words
    x0, y0 = int(round(2 * cw)), int(round(ch))
    x1, y1 = int(round((bw - 2) * cw)), int(round((1 + vr) * ch))
    if not words:
        d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(0, 0, 0))
    else:
        import textwrap
        rows = []
        for text, style in lines or ():
            for part in textwrap.wrap(text, max(8, bw - 6)) or [""]:
                rows.append((part, style))
        rows = rows[:max(1, vr)]
        y = (y0 + y1) / 2 - (len(rows) - 1) * ch / 2
        for text, style in rows:
            fnt = bold if style in ("value", "bad") else plain
            words_at((x0 + x1) / 2 - gfx.text_width(d, text, fnt) / 2, y, text, style, fnt)
            y += ch
    # the row under it: the stream's title, the buttons
    cy = (1 + vr) * ch + mid
    if title:
        words_at(2 * cw, cy, title, "text", plain)
    bfg, bbg = _rgb(theme, "chipopt")
    for label, _action, start, end in btns:
        bx0, bx1 = (2 + start) * cw, (2 + end) * cw
        box = [bx0 + cw * 0.15, cy - ch * 0.42, bx1 - cw * 0.15, cy + ch * 0.42]
        if hasattr(d, "rounded_rectangle"):
            d.rounded_rectangle(box, radius=max(2, int(ch * 0.2)), fill=bbg)
        else:
            d.rectangle(box, fill=bbg)
        text = label.strip()
        gfx.draw_text(d, ((bx0 + bx1) / 2 - gfx.text_width(d, text, plain) / 2, cy), text, plain, bfg, anchor="lm")
    return img
