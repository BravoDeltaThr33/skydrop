"""Where this computer is, from a GPS: gpsd (Linux, macOS), a GPS on a serial or USB port
that speaks NMEA (any system), or Windows' own location service. Each is read on a
background thread; .fix holds the newest position and .status says how it's going."""

import json
import os
import socket
import subprocess
import threading
import time

from . import osdeps


def start(kind, cfg, sig):
    """A reader for Settings > Radar > Location (GPS), already running (None: off)."""
    cls = {"gpsd": GpsdReader, "serial": SerialReader, "windows": WindowsReader}.get(kind)
    if cls is None:
        return None
    reader = cls(cfg, sig)
    reader.thread.start()
    return reader


class Reader:
    def __init__(self, cfg, sig):
        self.sig = sig
        self.fix = {}             # {lat, lon, t, sats, speed (mph), course}
        self.status = "starting…"
        self.cfg = dict(cfg)
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def stop(self):
        self._stop.set()

    def stopped(self):
        return self._stop.is_set()

    def _loop(self):
        wait = 2.0
        while not self.stopped():
            try:
                self.run()
                wait = 2.0
            except Exception as e:  # a GPS that goes away: say so, try again later
                self.status = f"{type(e).__name__}: {e}"
                wait = min(30.0, wait * 1.6)
            self._stop.wait(wait)

    def run(self):
        raise NotImplementedError

    def take(self, lat, lon, **more):
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return
        fix = {"lat": lat, "lon": lon, "t": time.time()}
        for k, val in more.items():
            if val is not None:
                fix[k] = val
        if "sats" not in fix and self.fix.get("sats"):
            fix["sats"] = self.fix["sats"]
        self.fix = fix
        self.status = "fix"


# -- gpsd ----------------------------------------------------------------------------------

class GpsdReader(Reader):
    def run(self):
        host, _, port = str(self.cfg.get("gps_host") or "localhost:2947").strip().rpartition(":")
        if not host:
            host, port = port or "localhost", "2947"
        try:
            port = int(port)
        except ValueError:
            port = 2947
        self.status = f"connecting to gpsd at {host}:{port}…"
        sock = socket.create_connection((host, port), timeout=5)
        try:
            sock.settimeout(1.0)
            sock.sendall(b'?WATCH={"enable":true,"json":true};\n')
            self.status = "connected to gpsd; waiting for a position…"
            buf = b""
            quiet = time.time()
            while not self.stopped():
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    if time.time() - quiet > 60:
                        raise OSError("gpsd sent nothing for a minute")
                    continue
                if not data:
                    raise OSError("gpsd closed the connection")
                quiet = time.time()
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.line(line)
                if len(buf) > 1 << 20:
                    buf = b""
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def line(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        cls = msg.get("class")
        if cls == "SKY":
            sats = msg.get("uSat")
            if sats is None and isinstance(msg.get("satellites"), list):
                sats = sum(1 for s in msg["satellites"] if isinstance(s, dict) and s.get("used"))
            if sats is not None:
                self.fix = dict(self.fix, sats=int(sats))
        elif cls == "TPV" and (msg.get("mode") or 0) >= 2:
            speed = msg.get("speed")
            self.take(_num(msg.get("lat")), _num(msg.get("lon")),
                      speed=_num(speed) * 2.23694 if _num(speed) is not None else None, course=_num(msg.get("track")))
        elif cls == "TPV":
            self.status = "gpsd has no position yet (the GPS needs a view of the sky)"


# -- NMEA on a serial port -------------------------------------------------------------------

def nmea_ok(sentence):
    """A sentence's checksum (when it has one) is right."""
    s = sentence.strip()
    if not s.startswith("$"):
        return False
    if "*" not in s:
        return True
    body, _, check = s[1:].partition("*")
    want = 0
    for ch in body:
        want ^= ord(ch)
    try:
        return int(check[:2], 16) == want
    except ValueError:
        return False


def _coord(val, hemi):
    """ddmm.mmmm (or dddmm.mmmm) and N/S/E/W -> degrees."""
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    deg = int(v // 100)
    out = deg + (v - deg * 100) / 60.0
    return -out if hemi in ("S", "W") else out


def parse_nmea(sentence):
    """A $..RMC or $..GGA sentence -> {lat, lon, ...} (None: no position in it)."""
    if not nmea_ok(sentence):
        return None
    f = sentence.strip().split("*")[0].split(",")
    kind = f[0][3:] if len(f[0]) >= 6 else ""
    if kind == "RMC" and len(f) >= 9:
        if f[2] != "A":
            return {}
        out = {"lat": _coord(f[3], f[4]), "lon": _coord(f[5], f[6])}
        if _num(f[7]) is not None:
            out["speed"] = _num(f[7]) * 1.15078
        if _num(f[8]) is not None:
            out["course"] = _num(f[8])
        return out
    if kind == "GGA" and len(f) >= 8:
        if f[6] in ("", "0"):
            return {}
        out = {"lat": _coord(f[2], f[3]), "lon": _coord(f[4], f[5])}
        if f[7].isdigit():
            out["sats"] = int(f[7])
        return out
    return None


class SerialReader(Reader):
    def run(self):
        dev = str(self.cfg.get("gps_device") or "").strip()
        if not dev:
            self.status = "no serial port set (Settings > Radar > Location)"
            self._stop.wait(5)
            return
        baud = int(_num(self.cfg.get("gps_baud")) or 4800)
        self.status = f"opening {dev}…"
        if osdeps.WINDOWS:
            self._windows(dev, baud)
        else:
            self._posix(dev, baud)

    def feed(self, text, buf):
        buf += text
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            got = parse_nmea(line)
            if got is None:
                continue
            if not got:
                self.status = "the GPS is talking but has no position yet"
                continue
            self.take(got.get("lat"), got.get("lon"), sats=got.get("sats"), speed=got.get("speed"),
                      course=got.get("course"))
        return buf[-4096:]

    def _posix(self, dev, baud):
        import select
        import termios
        fd = os.open(dev, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            try:
                a = termios.tcgetattr(fd)
                speed = getattr(termios, f"B{baud}", termios.B4800)
                a[0] &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP | termios.INLCR |
                          termios.IGNCR | termios.ICRNL | termios.IXON)
                a[1] &= ~termios.OPOST
                a[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
                a[2] &= ~(termios.CSIZE | termios.PARENB)
                a[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
                a[4] = a[5] = speed
                termios.tcsetattr(fd, termios.TCSANOW, a)
            except termios.error:
                pass             # not a tty (a pipe or a file of sentences): read it as it is
            self.status = f"reading {dev}; waiting for a position…"
            buf = ""
            quiet = time.time()
            while not self.stopped():
                r, _w, _x = select.select([fd], [], [], 1.0)
                if not r:
                    if time.time() - quiet > 30:
                        raise OSError(f"nothing from {dev} for 30 seconds")
                    continue
                data = os.read(fd, 4096)
                if not data:
                    raise OSError(f"{dev} closed")
                quiet = time.time()
                buf = self.feed(data.decode("ascii", "replace"), buf)
        finally:
            os.close(fd)

    def _windows(self, dev, baud):
        port = dev.upper().replace("\\\\.\\", "")
        try:
            subprocess.run(["mode", f"{port}:", f"BAUD={baud}", "PARITY=n", "DATA=8", "STOP=1"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                           **osdeps.background())
        except (OSError, subprocess.SubprocessError):
            pass
        with open("\\\\.\\" + port, "rb", buffering=0) as fh:
            self.status = f"reading {port}; waiting for a position…"
            buf = ""
            while not self.stopped():
                data = fh.read(256)
                if not data:
                    raise OSError(f"{port} closed")
                buf = self.feed(data.decode("ascii", "replace"), buf)


# -- Windows location -------------------------------------------------------------------------

WINDOWS_SCRIPT = r"""
Add-Type -AssemblyName System.Device
$w = New-Object System.Device.Location.GeoCoordinateWatcher
$w.Start()
for ($i = 0; $i -lt 150; $i++) {
  Start-Sleep -Milliseconds 100
  if ($w.Status -eq 'Ready' -and -not $w.Position.Location.IsUnknown) { break }
}
$l = $w.Position.Location
$c = [Globalization.CultureInfo]::InvariantCulture
if ($l.IsUnknown) { 'NONE ' + $w.Permission + ' ' + $w.Status }
else { [string]::Format($c, 'FIX {0} {1} {2} {3}', $l.Latitude, $l.Longitude, $l.Speed, $l.Course) }
$w.Stop()
"""


class WindowsReader(Reader):
    def run(self):
        if not osdeps.WINDOWS:
            self.status = "Windows location works on Windows only"
            self._stop.wait(30)
            return
        self.status = "asking Windows for the location…"
        out = subprocess.run(osdeps.powershell_command(WINDOWS_SCRIPT), capture_output=True, timeout=60,
                             **osdeps.background()).stdout.decode("utf-8", "replace").strip()
        last = out.splitlines()[-1] if out else ""
        parts = last.split()
        if parts[:1] == ["FIX"] and len(parts) >= 3:
            speed = _num(parts[3]) if len(parts) > 3 else None
            course = _num(parts[4]) if len(parts) > 4 else None
            self.take(_num(parts[1]), _num(parts[2]),
                      speed=speed * 2.23694 if speed is not None and speed == speed and speed >= 0 else None,
                      course=course if course is not None and course == course and course >= 0 else None)
        elif parts[:1] == ["NONE"]:
            why = " ".join(parts[1:])
            self.status = ("Windows won't share the location: Settings > Privacy > Location" if "Denied" in why
                           else f"Windows has no location yet ({why})")
        else:
            self.status = "Windows location didn't answer"
        self._stop.wait(30)


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None
