"""Saved National Weather Service warning texts, for Open file on the Radar screen.

A text product (or a file of several: a warning and the statements that update it) says
what it warns of in its P-VTEC lines, where in its LAT...LON polygon, and how bad in its
impact tags. parse() turns them into the warnings the radar draws, in the same shape as
the Iowa Environmental Mesonet's storm-based warnings (model.build_sbw), each with the
texts that issued and updated it. Every part is read defensively: a file that isn't a
warning gives an empty list, never an error."""

import calendar
import re
import time

SNIFF = 64 * 1024                  # enough of a file to tell a text product from radar data
TEXT_MAX = 4 * 1024 * 1024         # a text file bigger than this isn't a warning

# /O.NEW.KFWD.TO.W.0012.261129T1500Z-261129T1545Z/
VTEC_RE = re.compile(r"/([OTEX])\.([A-Z]{3})\.([A-Z]{4})\.([A-Z]{2})\.([A-Z])\.(\d{4})\."
                     r"(\d{6}T\d{4}Z)-(\d{6}T\d{4}Z)/")
# a product's first line, its WMO heading: WFUS54 KFWD 291500
WMO_RE = re.compile(r"^[ \t]*([A-Z]{4}\d{2}) ([A-Z]{4}) (\d{2})(\d{2})(\d{2})\b", re.M)
# the issuing time under the heading: 900 AM CST Sun Nov 29 2026
MND_RE = re.compile(r"^[ \t]*(\d{3,4}) (AM|PM) ([A-Z]{2,4}) [A-Z]{3} ([A-Z]{3}) (\d{1,2}) (\d{4})[ \t]*$",
                    re.M | re.I)
ZONE_HOURS = {"UTC": 0, "GMT": 0, "Z": 0, "AST": -4, "ADT": -3, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
              "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "AKST": -9, "AKDT": -8, "HST": -10, "SST": -11,
              "CHST": 10, "GST": 10}
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
ACTIONS = {"NEW": "issued", "CON": "continued", "EXT": "extended", "EXA": "extended in area",
           "EXB": "extended in time and area", "UPG": "upgraded", "CAN": "cancelled", "EXP": "expired",
           "COR": "corrected", "ROU": "routine"}


def is_text_product(head):
    """Do these first bytes of a file look like an NWS text product with a P-VTEC line?
    Radar files are binary (even the Level 3 ones that start with a WMO heading)."""
    if not head:
        return False
    if isinstance(head, (bytes, bytearray)):
        if b"\x00" in head[:SNIFF]:
            return False
        head = bytes(head[:SNIFF]).decode("latin-1")
    return VTEC_RE.search(head) is not None


def vtec_time(s):
    """'261129T1500Z' -> seconds since 1970; None for the all-zero 'until further notice'."""
    if not s or s.startswith("000000"):
        return None
    try:
        return float(calendar.timegm(time.strptime(s, "%y%m%dT%H%MZ")))
    except ValueError:
        return None


def product_time(text, hint=None):
    """When a product was issued: its '900 AM CST Sun Nov 29 2026' line, or its WMO
    heading's day and time in the month of `hint` (seconds), or None."""
    m = MND_RE.search(text)
    if m:
        hhmm, ampm, zone, mon, day, year = m.groups()
        off = ZONE_HOURS.get(zone.upper())
        mon = mon.upper()
        if off is not None and mon in MONTHS:
            hh, mm = int(hhmm[:-2]), int(hhmm[-2:])
            hh = hh % 12 + (12 if ampm.upper() == "PM" else 0)
            try:
                t = calendar.timegm((int(year), MONTHS.index(mon) + 1, int(day), hh, mm, 0, 0, 0, 0))
                return float(t - off * 3600)
            except (ValueError, OverflowError):
                pass
    m = WMO_RE.search(text)
    if m and hint:
        y, mo = time.gmtime(hint)[:2]
        try:
            t = calendar.timegm((y, mo, int(m.group(3)), int(m.group(4)), int(m.group(5)), 0, 0, 0, 0))
        except (ValueError, OverflowError):
            return None
        if t > hint + 20 * 86400:        # the heading's day is in the month before
            mo, y = (mo - 1, y) if mo > 1 else (12, y - 1)
            try:
                t = calendar.timegm((y, mo, int(m.group(3)), int(m.group(4)), int(m.group(5)), 0, 0, 0, 0))
            except (ValueError, OverflowError):
                return None
        return float(t)
    return None


def split_products(text):
    """The products in a file: each starts at a WMO heading (the whole text when none)."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x01", "\n").replace("\x03", "\n")
    starts = [m.start() for m in WMO_RE.finditer(text)]
    if not starts:
        return [text.strip()] if text.strip() else []
    out = []
    if text[:starts[0]].strip() and VTEC_RE.search(text[:starts[0]]):
        out.append(text[:starts[0]].strip())
    for a, b in zip(starts, starts[1:] + [len(text)]):
        part = text[a:b].strip()
        if part:
            out.append(part)
    return out


def polygon(seg):
    """The LAT...LON polygon of a segment as a ring of (lon, lat), or None. Latitudes and
    longitudes are in hundredths of a degree, longitudes west and positive (5 digits past
    100 W; an old 4-digit habit drops that 1, so anything under 40 has it put back)."""
    i = seg.find("LAT...LON")
    if i < 0:
        return None
    nums = []
    for k, ln in enumerate(seg[i + 9:].split("\n")):
        s = ln.strip()
        if not s or not re.fullmatch(r"\d{4,5}(\s+\d{4,5})*", s):
            if k == 0 and not s:
                continue
            break
        nums += s.split()
    if len(nums) % 2:
        nums = nums[:-1]
    ring = []
    for a, b in zip(nums[0::2], nums[1::2]):
        lat, lon = int(a) / 100.0, int(b) / 100.0
        if lon < 40:
            lon += 100.0
        if not (-90 <= lat <= 90 and 0 <= lon <= 180):
            return None
        ring.append((-lon, lat))
    if len(ring) < 3:
        return None
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


def _tag(seg, *names):
    for name in names:
        m = re.search(r"^[ \t]*" + re.escape(name) + r"\.\.\.[ \t]*([A-Z0-9][A-Z0-9 .]*?)[ \t]*$", seg, re.M)
        if m:
            return m.group(1).strip()
    return None


def _number(text):
    m = re.match(r"(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


def tags(seg):
    """The impact tags of a segment, named as build_sbw names them."""
    up = seg.upper()
    out = {"tornado": _tag(up, "TORNADO"),
           "damage": _tag(up, "TORNADO DAMAGE THREAT", "THUNDERSTORM DAMAGE THREAT"),
           "flood_damage": _tag(up, "FLASH FLOOD DAMAGE THREAT"),
           "squall": _tag(up, "SNOW SQUALL IMPACT"),
           "hail": _number(_tag(up, "MAX HAIL SIZE", "HAIL")),
           "wind": _number(_tag(up, "MAX WIND GUST", "WIND")),
           "windthreat": _tag(up, "WIND THREAT"), "hailthreat": _tag(up, "HAIL THREAT")}
    out["emergency"] = "TORNADO EMERGENCY" in up or "FLASH FLOOD EMERGENCY" in up
    out["pds"] = "PARTICULARLY DANGEROUS SITUATION" in up
    return out


def parse(text, now=None):
    """The warnings in a text file, oldest first: one entry for each event (office, type,
    significance and number), with the polygon, times and tags of its latest text, and every
    text about it in `parts` [(UTC time, text)] for the Alerts card's reader."""
    from .alerts import office3
    from .model import SBW_STYLE
    from .wxmath import VTEC_PHEN, VTEC_SIG
    events = {}
    order = []
    for prod in split_products(text):
        first = VTEC_RE.search(prod)
        if first is None:
            continue
        issued = product_time(prod, vtec_time(first.group(8)) or vtec_time(first.group(7)) or now or time.time())
        seen = set()
        for seg in prod.split("$$"):
            for m in VTEC_RE.finditer(seg):
                _kind, action, office, phen, sig, etn, begin, end = m.groups()
                b, e = vtec_time(begin), vtec_time(end)
                year = time.gmtime(b or issued or e or now or time.time()).tm_year
                key = (office, phen, sig, int(etn))
                ev = events.get(key)
                if ev is None:
                    ev = events[key] = {"office": office, "phen": phen, "sig": sig, "etn": int(etn), "year": year,
                                        "issue": b or issued, "parts": [], "rings": None, "tags": {}}
                    order.append(key)
                ev["action"] = action
                if e is not None:
                    ev["expire"] = e
                if action == "NEW" and b:
                    ev["issue"] = b
                ring = polygon(seg)
                if ring:
                    ev["rings"] = [ring]
                found = tags(seg)
                for k, v in found.items():
                    if v or k not in ev["tags"]:
                        ev["tags"][k] = v
                if key not in seen:
                    seen.add(key)
                    when = time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(issued)) if issued else ""
                    ev["parts"].append((when, prod))
    out = []
    for key in order:
        ev = events[key]
        phen, sig = ev["phen"], ev["sig"]
        wfo = office3(ev["office"]) or ev["office"]
        if sig == "W" and phen in SBW_STYLE:
            name, rgb = SBW_STYLE[phen]
        else:
            name = f"{VTEC_PHEN.get(phen, phen)} {VTEC_SIG.get(sig, '')}".strip()
            rgb = (255, 255, 255)
        rings = ev["rings"] or []
        lons = [p[0] for r in rings for p in r]
        lats = [p[1] for r in rings for p in r]
        t = ev["tags"]
        out.append({"phen": phen, "name": name, "rgb": rgb, "rings": rings, "wfo": wfo,
                    "expire": ev.get("expire"), "issue": ev.get("issue"), "dist": None, "inside": False,
                    "bbox": (min(lons), min(lats), max(lons), max(lats)) if rings else None, "bearing": None,
                    "wind": t.get("wind"), "hail": t.get("hail"), "tornado": t.get("tornado"),
                    "damage": t.get("damage"), "sig": sig, "status": ev.get("action"), "eventid": ev["etn"],
                    "year": ev["year"], "product_id": None, "begin": None, "end": None,
                    "flood_damage": t.get("flood_damage"), "squall": t.get("squall"),
                    "windthreat": t.get("windthreat"), "hailthreat": t.get("hailthreat"),
                    "id": f"{wfo}.{phen}.{sig}.{ev['etn']}.{ev['year']}", "emergency": bool(t.get("emergency")),
                    "pds": bool(t.get("pds")), "opened": True, "parts": ev["parts"]})
    return out


def describe(w):
    """'Tornado Warning 12 from FWD, cancelled' for the flash line."""
    act = ACTIONS.get(str(w.get("status") or ""), "")
    return f"{w.get('name')} {w.get('eventid')} from {w.get('wfo')}" + (f", {act}" if act and act != "issued" else "")
