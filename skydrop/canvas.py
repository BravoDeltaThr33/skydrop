"""Off-screen canvas, image blocks, and a diffing renderer that writes ANSI
escape sequences (truecolor, 256 or 16 colors) plus kitty, sixel or iTerm2 images.
"""

import time
from collections import OrderedDict

from . import gfx
from .crt import CRT
from .errlog import LOG
from .theme import OUTLINED, blend, rgb_to_16, rgb_to_256
from .util import WIDE_OK, safe_text

_ATTR_CODES = {"b": "1", "d": "2", "i": "3", "u": "4", "r": "7", "o": "53"}
COVERED = "\0"  # marks cells owned by a sixel image in the previous frame
# the graphics modes that draw real pixels (the rest draw pictures in text)
PIXEL_MODES = ("kitty", "sixel", "iterm")


class Canvas:
    def __init__(self, w, h, fill="text"):
        self.w, self.h = w, h
        self.chars = [[" "] * w for _ in range(h)]
        self.styles = [[fill] * w for _ in range(h)]
        self.img_rows = {}      # slot -> {row_index: (y, x, width)}
        self.cursor = None      # (y, x) -> show the text cursor there
        self.hotspots = []      # (y, x0, x1, action) for mouse clicks

    def put(self, y, x, line, width=None):
        if y < 0 or y >= self.h or not line:
            return x
        limit = self.w if width is None else min(self.w, x + width)
        row_c, row_s = self.chars[y], self.styles[y]
        col = x
        for text, style in line:
            if not text or col >= limit:
                if col >= limit:
                    break
                continue
            if isinstance(style, tuple) and style and style[0] == "@img":
                n = len(text)
                fill = style[3] if len(style) > 3 else "text"
                if col >= 0 and col + n <= limit:
                    self.img_rows.setdefault(style[1], {})[style[2]] = (y, col, n, fill)
                for k in range(n):
                    c = col + k
                    if 0 <= c < limit:
                        row_c[c] = " "
                        row_s[c] = fill
                col += n
                continue
            if text.isascii() and text.isprintable():
                plain = True
            else:
                text = safe_text(text)
                plain = WIDE_OK.isdisjoint(text)
            if plain and col >= 0:                  # a run of ordinary characters: one step
                end = col + len(text)
                if end > limit:
                    end = limit
                    text = text[:end - col]
                row_c[col:end] = text
                row_s[col:end] = [style] * (end - col)
                col = end
                continue
            for ch in text:
                if col >= limit:
                    break
                if ch in WIDE_OK:
                    if col + 1 >= limit:                 # no room for both halves
                        ch = " "
                    elif col >= 0:
                        row_c[col], row_s[col] = ch, style
                        row_c[col + 1], row_s[col + 1] = "", style   # the glyph's second cell
                        col += 2
                        continue
                if col >= 0:
                    row_c[col] = ch
                    row_s[col] = style
                col += 1
        return col

    def fill(self, y, x, w, h, style="text", ch=" "):
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        for yy in range(max(0, y), min(self.h, y + h)):
            self.chars[yy][x0:x1] = [ch] * (x1 - x0)
            self.styles[yy][x0:x1] = [style] * (x1 - x0)

    def recolor(self, y, x, w, style):
        """Change the style of existing characters (used for highlights)."""
        x0, x1 = max(0, x), min(self.w, x + w)
        if 0 <= y < self.h and x1 > x0:
            self.styles[y][x0:x1] = [style] * (x1 - x0)

    def hotspot(self, y, x0, x1, action):
        self.hotspots.append((y, x0, x1, action))

    def embed(self, inner, oy, ox):
        """Put another canvas inside this one at (oy, ox): text, pictures, click spots and cursor."""
        for y in range(inner.h):
            yy = y + oy
            if 0 <= yy < self.h:
                n = max(0, min(inner.w, self.w - ox))
                self.chars[yy][ox:ox + n] = inner.chars[y][:n]
                self.styles[yy][ox:ox + n] = inner.styles[y][:n]
        for slot, rows in inner.img_rows.items():
            self.img_rows[slot] = {r: (y + oy, x + ox, w, fill) for r, (y, x, w, fill) in rows.items()}
        self.hotspots += [(y + oy, x0 + ox, x1 + ox, act) for (y, x0, x1, act) in inner.hotspots]
        if inner.cursor:
            self.cursor = (inner.cursor[0] + oy, inner.cursor[1] + ox)

    def placements(self, registry):
        """Complete image blocks that nothing was drawn over: [(slot, y, x, cols, rows)].

        A block partly covered by later text (the help box, a dialog) is left out, so the
        text stays visible instead of the picture hiding it. An overlay (the live stream's
        pop-up) is a picture drawn over the others: a block under it stays whole, and the
        overlays come last, to be shown on top."""
        out, over = [], []
        blocks = []
        for slot, rows in self.img_rows.items():
            spec = registry.current.get(slot)
            if not spec:
                continue
            first = rows.get(0)
            if not first:
                continue
            y0, x0, w0, fill = first
            ok = True
            for r in range(spec.rows):
                got = rows.get(r)
                if not got or got[0] != y0 + r or got[1] != x0 or got[2] != w0:
                    ok = False
                    break
            if ok:
                blocks.append((slot, spec, y0, x0, w0, fill))
        # the overlays first: whole ones are the cells the others may lie under
        tops = []
        for slot, spec, y0, x0, w0, fill in blocks:
            if getattr(spec, "overlay", False) and self._blank(y0, x0, w0, spec.rows, fill):
                tops.append((y0, x0, w0, spec.rows, fill))
                over.append((slot, y0, x0, spec.cols, spec.rows))
        for slot, spec, y0, x0, w0, fill in blocks:
            if not getattr(spec, "overlay", False) and self._blank(y0, x0, w0, spec.rows, fill, tops):
                out.append((slot, y0, x0, spec.cols, spec.rows))
        return out + over

    def _blank(self, y0, x0, w0, rows, fill, tops=()):
        """Whether a block's cells are still as it left them (blank, in its fill): where an
        overlay lies over it, the overlay's own blank cells count too."""
        blank_c, blank_s = [" "] * w0, [fill] * w0
        for yy in range(y0, y0 + rows):
            if yy >= self.h:
                return False
            rc, rs = self.chars[yy][x0:x0 + w0], self.styles[yy][x0:x0 + w0]
            if rc == blank_c and rs == blank_s:
                continue
            if not tops:
                return False
            for k in range(w0):
                x = x0 + k
                want = fill
                for ty, tx, tw, th, tfill in tops:
                    if ty <= yy < ty + th and tx <= x < tx + tw:
                        want = tfill
                        break
                if rc[k] != " " or rs[k] != want:
                    return False
        return True


class ImageSpec:
    __slots__ = ("slot", "key", "cols", "rows", "builder", "bg", "back", "overlay")

    def __init__(self, slot, key, cols, rows, builder, bg, back=None, overlay=False):
        self.slot, self.key, self.cols, self.rows, self.builder, self.bg = slot, key, cols, rows, builder, bg
        self.back = back          # the color the picture is drawn on (None: a picture of its own, the radar)
        self.overlay = overlay    # drawn over the other pictures, and new every frame (the live stream)


class ImageRegistry:
    """Screens ask for picture blocks here; how they're drawn depends on the
    graphics mode: real pixels (kitty, sixel, iTerm2) or text (blocks, ascii)."""

    def __init__(self):
        self.mode = "blocks"
        self.art = "halves"               # block art for pictures in text: "halves" or "sextants"
        self.cell = (10, 20)
        self.cell_fn = None               # () -> the terminal's cell size in pixels, when known
        self.current = {}                 # slot -> ImageSpec (this frame)
        self.text_cache = OrderedDict()   # (key, mode, cols, rows) -> lines
        self.text_cells = 0
        self.pix_cache = OrderedDict()    # (key, w, h, tint) -> PIL image
        self.pix_bytes = 0
        self.errors = {}
        self.tint = None                  # img -> img (a CRT phosphor), applied to every picture
        self.tint_key = None
        self.over_cache = {}              # slot -> ((key, w, h, tint), picture): an overlay's newest only

    def _failed(self, slot, e):
        self.errors[slot] = f"{type(e).__name__}: {e}"
        LOG.report(f"image:{slot}", f"Picture ({slot})", self.errors[slot])

    def _worked(self, slot):
        if self.errors.pop(slot, None) is not None:
            LOG.resolve(f"image:{slot}")

    @property
    def pixels(self):
        return self.mode in PIXEL_MODES

    @property
    def sextants(self):
        """Pictures in text are drawn in sextants (2x3 pixels a cell), not half blocks."""
        return self.mode == "blocks" and self.art == "sextants"

    def text_grid(self, cols, rows):
        """The pixels a picture `cols` x `rows` cells big has in block art."""
        sx, sy = gfx.BLOCK_ART.get(self.art, gfx.BLOCK_ART["halves"])[0]
        return cols * sx, rows * sy

    def text_px(self, cols, rows, scale=1):
        """The size to draw a picture at for block art: as wide as its grid (times
        `scale`), as tall as the cells are, so its pixels are square. Half blocks keep the
        size they always had (cols x rows*2)."""
        if not self.sextants:
            return cols * scale, rows * 2 * scale
        cell = self.cell_fn() if self.cell_fn is not None else self.cell
        cw, ch = cell if cell and cell[0] and cell[1] else (10, 20)
        w = cols * 2 * scale
        return w, max(1, round(w * rows * ch / (cols * cw)))

    def begin_frame(self):
        self.current = {}

    def block(self, slot, key, cols, rows, builder, bg="text", back=None, overlay=False):
        """Return `rows` lines that draw the picture.

        builder(kind, w, h) -> PIL image, or a list of lines for text kinds.
        kind is "pixels" (w,h in pixels), "blocks" (w cols, h rows) or "ascii".
        `back`: the color the builder draws the picture on, when it has one (CRT mode
        shows it as the tube shows that background).
        overlay: a picture over the others that changes every frame (the live stream): kept
        out of the caches, and shown on top of the pictures it lies over."""
        cols, rows = max(1, int(cols)), max(1, int(rows))
        if self.pixels and gfx.HAVE_PIL:
            self.current[slot] = ImageSpec(slot, key, cols, rows, builder, bg, back, overlay)
            return [[(" " * cols, ("@img", slot, r, bg))] for r in range(rows)]
        kind = "ascii" if self.mode == "ascii" else "blocks"
        ck = (key, kind if kind == "ascii" else self.art, cols, rows)
        hit = None if overlay else self.text_cache.get(ck)
        if hit is not None:
            self.text_cache.move_to_end(ck)
            return hit
        try:
            res = builder(kind, cols, rows)
            self._worked(slot)
        except Exception as e:  # never let a picture break the screen
            self._failed(slot, e)
            return [[(" " * cols, bg)] for _ in range(rows)]
        if res is None:
            return [[(" " * cols, bg)] for _ in range(rows)]
        hit = res if isinstance(res, list) else gfx.block_lines(res, cols, rows,
                                                                 self.art if kind == "blocks" else "halves")
        if overlay:
            return hit
        self.text_cache[ck] = hit
        self.text_cells += cols * rows
        while len(self.text_cache) > 1 and (len(self.text_cache) > 96 or self.text_cells > 250000):
            (_k, _m, c, r), _v = self.text_cache.popitem(last=False)
            self.text_cells -= c * r
        return hit

    def image(self, slot, w, h):
        spec = self.current.get(slot)
        if spec is None:
            return None
        ck = (spec.key, w, h, self.tint_key)
        if getattr(spec, "overlay", False):
            got = self.over_cache.get(slot)
            if got is not None and got[0] == ck:
                return got[1]
        hit = self.pix_cache.get(ck)
        if hit is not None:
            self.pix_cache.move_to_end(ck)
            return hit
        try:
            img = spec.builder("pixels", w, h)
            if img is not None and not isinstance(img, list):
                self._worked(slot)
        except Exception as e:
            self._failed(slot, e)
            img = None
        if img is None or isinstance(img, list):
            return None
        if img.size != (w, h):
            iw, ih = img.size
            if self.mode == "kitty" and iw <= w and ih <= h and abs(iw / ih - w / h) < 0.02 * (w / h):
                pass  # kitty scales it to the cell area itself; sending the smaller picture is faster
            elif iw >= w and ih >= h:
                img = img.resize((w, h), gfx.LANCZOS)
            else:  # enlarging: NEAREST keeps the palette small, which keeps sixel encoding fast
                img = img.resize((w, h), gfx.NEAREST if self.mode == "sixel" else gfx.BILINEAR)
        if img.mode != "RGB":
            img = img.convert("RGB")
        if self.tint is not None and self.tint_key is not None:
            img = self.tint(img, spec.key, spec.back)
        if getattr(spec, "overlay", False):
            self.over_cache[slot] = (ck, img)
            return img
        self.pix_cache[ck] = img
        self.pix_bytes += img.size[0] * img.size[1] * 3
        while len(self.pix_cache) > 1 and (len(self.pix_cache) > 64 or self.pix_bytes > 128 * 1024 * 1024):
            _k, gone = self.pix_cache.popitem(last=False)
            self.pix_bytes -= gone.size[0] * gone.size[1] * 3
        return img

    def forget(self):
        self.text_cache.clear()
        self.over_cache.clear()
        self.text_cells = 0
        self.pix_cache.clear()
        self.pix_bytes = 0


class _KittyLayer:
    # Pictures the terminal keeps for us at most (a loop's frames come back without being sent
    # again). Past these the least recently shown picture's id takes the next one: sent into an
    # id the terminal holds, a picture replaces the old one. Never deleted with d=I: kitty (0.32
    # at least) then frees every picture not on screen, not just that one, and a playing loop's
    # other frames go blank.
    MAX_PICTURES = 40
    MAX_BYTES = 160 * 1024 * 1024
    # an overlay (the live stream's pop-up) has two picture numbers of its own, taken in turn:
    # each frame goes into the one not on screen, is shown, and the other is taken away. It is
    # shown over the other pictures (z 1; the CRT glass is at 10 and up).
    OVER_BASE = 500
    OVER_Z = 1

    def __init__(self, caps=None):
        self.ids = OrderedDict()   # (key, w, h) -> image id
        self.sizes = {}            # image id -> bytes the terminal keeps for it
        self.placed = {}           # slot -> (image id, y, x, cols, rows)
        self.pids = {}
        self.next_id = 7000
        self.spare = []            # ids the terminal holds a single pixel for, to take new pictures
        self.over = {}             # an overlay's slot -> (its picture's key, the id it is in)
        self.over_ids = {}         # an overlay's slot -> its two ids
        # how pictures go: in temporary files when the terminal runs on this computer and
        # reads them (no encoding at all), else compressed pixels or PNG through the terminal
        self.folder = getattr(caps, "kitty_dir", "") or ""
        self.z = bool(getattr(caps, "kitty_z", False))

    def reset(self, images=False):
        self.placed = {}
        if images:
            # the terminal no longer holds any of our pictures: send each one again
            self.ids = OrderedDict()
            self.sizes = {}
            self.spare = []
            self.over = {}

    def _new_id(self, need, busy, out):
        """An id for a picture of `need` bytes: a new one while the terminal keeps few, else the
        least recently shown picture's (not on screen, nor about to be). Past the bytes, older
        ones shrink to a pixel and wait as spares."""
        total = sum(self.sizes.values())
        if len(self.ids) < self.MAX_PICTURES and total + need <= self.MAX_BYTES:
            return self._fresh()
        reuse = None
        for ck, iid in list(self.ids.items()):
            if iid in busy:
                continue
            if reuse is not None and total + need <= self.MAX_BYTES:
                break
            del self.ids[ck]
            total -= self.sizes.pop(iid, 0)
            if reuse is None:
                reuse = iid
            else:
                out.append(gfx.kitty_shrink(iid))
                self.sizes[iid] = 4
                self.spare.append(iid)
        return reuse if reuse is not None else self._fresh()

    def _fresh(self):
        if self.spare:
            return self.spare.pop()
        self.next_id += 1
        return self.next_id - 1

    def pid(self, slot):
        if slot not in self.pids:
            self.pids[slot] = len(self.pids) + 1
        return self.pids[slot]

    def _key(self, slot, cols, rows, registry, cell):
        w, h = min(cols * cell[0], 2400), min(rows * cell[1], 1600)
        return (registry.current[slot].key, w, h, registry.tint_key), w, h

    def update(self, wanted, registry, cell, out):
        keep = set()
        # on screen now, or about to be: no new picture may take their ids
        busy = {v[0] for v in self.placed.values()}
        busy |= {self.ids[ck] for ck in (self._key(s, c, r, registry, cell)[0] for s, _y, _x, c, r in wanted)
                 if ck in self.ids}
        for slot, y, x, cols, rows in wanted:
            if getattr(registry.current[slot], "overlay", False):
                if self._overlay(slot, y, x, cols, rows, registry, cell, out):
                    keep.add(slot)
                continue
            ck, w, h = self._key(slot, cols, rows, registry, cell)
            iid = self.ids.get(ck)
            if iid is None:
                img = registry.image(slot, w, h)
                if img is None:
                    continue
                need = img.size[0] * img.size[1] * 4
                iid = self._new_id(need, busy, out)
                busy.add(iid)
                out.append(gfx.kitty_transmit(iid, img, self.folder, self.z))
                self.ids[ck] = iid
                self.sizes[iid] = need
            else:
                self.ids.move_to_end(ck)
            keep.add(slot)
            want = (iid, y, x, cols, rows)
            old = self.placed.get(slot)
            if old != want:
                out.append(f"\x1b[{y + 1};{x + 1}H")
                out.append(gfx.kitty_place(iid, self.pid(slot), cols, rows))
                if old and old[0] != iid:
                    out.append(gfx.kitty_delete_placement(old[0], self.pid(slot)))
                self.placed[slot] = want
        for slot in [s for s in self.placed if s not in keep]:
            old = self.placed.pop(slot)
            out.append(gfx.kitty_delete_placement(old[0], self.pid(slot)))

    def _overlay(self, slot, y, x, cols, rows, registry, cell, out):
        """Show an overlay's newest picture over the others: True when it is on screen."""
        ck, w, h = self._key(slot, cols, rows, registry, cell)
        shown = self.over.get(slot)
        old = self.placed.get(slot)
        if shown is None or shown[0] != ck:
            img = registry.image(slot, w, h)
            if img is None:
                return old is not None          # the last picture stays until there's a new one
            ids = self.over_ids.get(slot)
            if ids is None:
                first = self.OVER_BASE + 2 * len(self.over_ids)
                ids = self.over_ids[slot] = (first, first + 1)
            iid = ids[1] if shown is not None and shown[1] == ids[0] else ids[0]
            out.append(gfx.kitty_transmit(iid, img, self.folder, self.z))
            self.over[slot] = shown = (ck, iid)
        iid = shown[1]
        want = (iid, y, x, cols, rows)
        if old != want:
            out.append(f"\x1b[{y + 1};{x + 1}H")
            out.append(gfx.kitty_place(iid, self.pid(slot), cols, rows, self.OVER_Z))
            if old and old[0] != iid:
                out.append(gfx.kitty_delete_placement(old[0], self.pid(slot)))
            self.placed[slot] = want
        return True


class Outlines:
    """The buttons as blocks of their own (the chip* styles, theme.OUTLINED): under each, a
    kitty picture placed below the text and over the cells' backgrounds (z=-1), see-through
    inside a thin line in the button's own colors (its fill part of the way to its
    lettering), its corners rounded, and round that a hair of the background around it, so
    buttons side by side or stacked never touch. For terminals that show pictures under the
    text (kitty, Ghostty, the window); in the rest buttons are the plain chips. One picture
    for each look (a width, its colors), shown wherever a button has that look."""

    BASE = 600              # its picture numbers (the CRT glass's start at 900, the rest at 7000)
    MOST = 280
    Z = -1

    def __init__(self, folder="", z=False):
        self.folder, self.z = folder, z
        self.ids = {}       # look -> picture number, while a button shows it
        self.free = []      # numbers the terminal holds a picture in that no button shows
        self.placed = {}    # (y, x, cols, look) -> (picture number, placement number)
        self.uses = {}      # picture number -> its placements on screen
        self.next_id = self.BASE
        self.next_pid = 1
        self.keys = frozenset()
        self.colors = {}    # (style, the style beside it) -> (line, gap)

    def reset(self):
        """After the terminal dropped every picture (the screen erased, another theme): none
        shown, none held."""
        self.ids, self.free, self.placed, self.uses, self.colors = {}, [], {}, {}, {}
        self.next_id = self.BASE

    @staticmethod
    def styles():
        """Every style a button is drawn in: as it is, inside a card, on a table's stripe."""
        return frozenset(k for name in OUTLINED for k in (name, ("onpanel", name), ("stripe", name)))

    def find(self, canvas):
        """[(y, x, cols, style, the style beside it)]: each run of cells in a button's style."""
        keys = self.keys or self.styles()
        self.keys = keys
        out, W = [], canvas.w
        for y in range(canvas.h):
            row = canvas.styles[y]
            if keys.isdisjoint(row):
                continue
            x = 0
            while x < W:
                st = row[x]
                if st not in keys:
                    x += 1
                    continue
                end = x + 1
                while end < W and row[end] == st:
                    end += 1
                beside = row[x - 1] if x > 0 else row[end] if end < W else "text"
                out.append((y, x, end - x, st, beside))
                x = end
        return out

    def look(self, theme, style, beside, page_known):
        hit = self.colors.get((style, beside))
        if hit is None:
            name = style[1] if isinstance(style, tuple) else style
            fg, bg = theme.spec(style)[:2]
            line = blend(bg, fg, OUTLINED.get(name, 0.45))
            gap = tuple(theme.spec(beside)[1])
            if theme.default_bg and not page_known and gap == tuple(theme.pal["bg"]):
                gap = None          # the terminal's own background, its color unknown: left alone
            hit = self.colors[(style, beside)] = (tuple(line), gap)
            if len(self.colors) > 400:
                self.colors.clear()
        return hit

    def update(self, canvas, theme, cell, out, page_known=True):
        """Place, move and take away the outlines to match the buttons on `canvas` (None:
        none)."""
        cw, ch = cell
        want = {}
        if canvas is not None and cw > 0 and ch > 0:
            for y, x, cols, style, beside in self.find(canvas):
                line, gap = self.look(theme, style, beside, page_known)
                want[(y, x, cols, (cols, line, gap, cw, ch))] = True
        gone = [k for k in self.placed if k not in want]
        for key in want:
            if key in self.placed:
                continue
            y, x, cols, look = key
            iid = self.ids.get(look)
            if iid is None:
                n, line, gap = look[:3]
                t = max(1, round(ch / 24))          # a pixel wide on cells up to 35 pixels tall
                img = gfx.outline_picture(n * cw, ch, line, gap, t, max(2, round(ch * 0.22)))
                if img is None:
                    continue
                if self.free:
                    iid = self.free.pop()
                elif self.next_id < self.BASE + self.MOST:
                    iid, self.next_id = self.next_id, self.next_id + 1
                else:
                    continue
                out.append(gfx.kitty_transmit(iid, img, self.folder, self.z))
                self.ids[look] = iid
            pid, self.next_pid = self.next_pid, self.next_pid + 1
            out.append(f"\x1b[{y + 1};{x + 1}H")
            out.append(gfx.kitty_place(iid, pid, cols, 1, self.Z))
            self.placed[key] = (iid, pid)
            self.uses[iid] = self.uses.get(iid, 0) + 1
        for key in gone:            # after the new ones, so a look that moved keeps its picture
            iid, pid = self.placed.pop(key)
            out.append(gfx.kitty_delete_placement(iid, pid))
            self.uses[iid] -= 1
            if not self.uses[iid]:
                del self.uses[iid]
                self.ids.pop(key[3], None)
                self.free.append(iid)


class _SixelLayer:
    """Pictures drawn into the cells under them (sixel): text written there later takes
    their place, so each is drawn again whenever it may have been overwritten."""

    def __init__(self):
        self.shown = {}            # slot -> (key, y, x, cols, rows, w, h)
        self.cache = OrderedDict() # (key, w, h) -> sixel string
        self.over = {}             # an overlay's slot -> ((key, w, h), its newest sixel string)

    def encode(self, img, cols, rows):
        return gfx.sixel_encode(img, 255)

    def reset(self):
        self.shown = {}

    def update(self, wanted, registry, cell, out, force=False):
        cw, ch = cell
        keep = set()
        drawn = []                 # where pictures were drawn this time: an overlay over one goes again
        for slot, y, x, cols, rows in wanted:
            spec = registry.current[slot]
            w, h = cols * cw, rows * ch
            want = (spec.key, y, x, cols, rows, w, h, registry.tint_key)
            keep.add(slot)
            over = getattr(spec, "overlay", False)
            under = over and any(y < dy + dr and dy < y + rows and x < dx + dc and dx < x + cols
                                 for dy, dx, dc, dr in drawn)
            if not force and not under and self.shown.get(slot) == want:
                continue
            ck = (spec.key, w, h, registry.tint_key)
            if over:
                got = self.over.get(slot)
                data = got[1] if got is not None and got[0] == ck else None
            else:
                data = self.cache.get(ck)
            if data is None:
                img = registry.image(slot, w, h)
                if img is None:
                    continue
                data = self.encode(img, cols, rows)
                if over:
                    self.over[slot] = (ck, data)
                else:
                    self.cache[ck] = data
                while len(self.cache) > 1 and (len(self.cache) > 24 or
                                               sum(len(v) for v in self.cache.values()) > 64 * 1024 * 1024):
                    self.cache.popitem(last=False)
            out.append(f"\x1b[{y + 1};{x + 1}H")
            out.append(data)
            self.shown[slot] = want
            drawn.append((y, x, cols, rows))
        for slot in [s for s in self.shown if s not in keep]:
            del self.shown[slot]


class _ItermLayer(_SixelLayer):
    """iTerm2's inline images: drawn into the cells like sixel, but as PNGs, so a picture
    keeps every color it has."""

    def encode(self, img, cols, rows):
        return gfx.iterm_image(img, cols, rows)


def _cell_layer(graphics):
    """The layer for pictures that live in the cells under them, or None."""
    return _SixelLayer() if graphics == "sixel" else _ItermLayer() if graphics == "iterm" else None


_ASCII = {"°": "o", "·": ".", "…": ".", "−": "-", "–": "-", "—": "-", "‒": "-", "•": "*", "●": "*", "○": "o",
          "◉": "*", "◎": "@", "◆": "*", "◇": "o", "■": "#", "□": "o", "▪": "#", "▫": ".", "◀": "<", "▶": ">",
          "◂": "<", "▸": ">", "▲": "^", "▼": "v", "↑": "^", "↓": "v", "←": "<", "→": ">", "↳": ">", "↗": "/",
          "↘": "\\", "↙": "/", "↖": "\\", "⚠": "!", "✓": "v", "✔": "v", "✗": "x", "✘": "x", "❚": "|", "‹": "<",
          "›": ">", "«": "<", "»": ">", "“": '"', "”": '"', "‘": "'", "’": "'", "″": '"', "′": "'", "×": "x",
          "÷": "/", "±": "+", "≈": "~", "≤": "<", "≥": ">", "½": "h", "¼": "q", "¾": "t", "µ": "u", "²": "2",
          "³": "3", "⁄": "/", "★": "*", "☆": "*", "⚡": "!", "♪": "~", "♫": "~", "▏": "|", "▕": "|"}
_ASCII_CACHE = {}


def to_ascii(ch):
    """A plain stand-in for a character a plain-text terminal can't show (Graphics: ascii)."""
    hit = _ASCII_CACHE.get(ch)
    if hit is None:
        hit = _ASCII.get(ch)
        if hit is None:
            import unicodedata
            o = ord(ch)
            if 0x2500 <= o <= 0x257F:      # box drawing
                name = unicodedata.name(ch, "")
                hit = "-" if "HORIZONTAL" in name and "VERTICAL" not in name else \
                    "|" if "VERTICAL" in name and "HORIZONTAL" not in name else "+"
            elif 0x2580 <= o <= 0x259F:    # blocks and shades
                hit = "#" if o in (0x2588, 0x2589, 0x258A, 0x2593) else ":"
            elif 0x2800 <= o <= 0x28FF:    # braille dots (charts)
                hit = "." if o != 0x2800 else " "
            else:                          # é -> e, and so on
                base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
                hit = base[:1] if base else "?"
        _ASCII_CACHE[ch] = hit
    return hit


class Renderer:
    def __init__(self, term, theme, color_mode="truecolor", graphics="blocks"):
        self.term = term
        self.theme = theme
        self.color_mode = color_mode
        self.graphics = graphics
        self.prev_c = None
        self.prev_s = None
        self.sgr_cache = {}
        self.sgr_crt = False
        self.kitty = _KittyLayer(getattr(term, "caps", None)) if graphics == "kitty" else None
        self.outlines = self._outlines()
        self.sixel = _cell_layer(graphics)     # sixel or iTerm2 pictures
        self.frames = 0
        self.last_present = 0.0
        self.crt = CRT()                   # CRT mode: off until the settings say otherwise
        self.crt_cfg = None
        self.last = None                   # (canvas, registry, cell) of the last frame, for repaint()
        self.cursor = None                 # where the text cursor is shown, False hidden, None not known
        self.sync = False                  # wrap each frame in synchronized output (mode 2026)
        self.sgr_split = False             # attributes, foreground and background as three short codes

    def configure(self, theme=None, color_mode=None, graphics=None, cfg=None):
        if theme is not None:
            self.theme = theme
        if color_mode is not None:
            self.color_mode = color_mode
        if graphics is not None and graphics != self.graphics:
            if self.graphics == "kitty":
                self.term.write(gfx.KITTY_CLEAR_ALL)
                self.crt.lost()
            self.graphics = graphics
            self.kitty = _KittyLayer(getattr(self.term, "caps", None)) if graphics == "kitty" else None
            self.outlines = self._outlines()
            self.sixel = _cell_layer(graphics)
        if cfg is not None:
            self.crt_cfg = cfg
        if self.crt_cfg is not None:
            self.crt.configure(self.crt_cfg, self.theme, self.graphics, self.color_mode)
        self.sgr_cache = {}
        self.invalidate()

    def _outlines(self):
        """The buttons' outlines, where the terminal shows kitty pictures under the text."""
        caps = getattr(self.term, "caps", None)
        if self.graphics != "kitty" or not getattr(caps, "under_text", False):
            return None
        return Outlines(getattr(caps, "kitty_dir", "") or "", bool(getattr(caps, "kitty_z", False)))

    def repaint(self):
        """Draw the last frame again (the CRT's effects move on with time)."""
        if self.last is not None:
            self.present(*self.last)

    def invalidate(self):
        self.prev_c = None
        self.prev_s = None
        self.cursor = None

    def reset_graphics(self):
        """Forget every image the terminal holds (after Ctrl-Z/fg or Ctrl-L) and redraw."""
        if self.graphics == "kitty":
            self.term.write(gfx.KITTY_CLEAR_ALL)
            self.kitty = _KittyLayer(getattr(self.term, "caps", None))
            self.outlines = self._outlines()
            self.crt.lost()
        elif self.graphics in ("sixel", "iterm"):
            self.sixel = _cell_layer(self.graphics)
        self.invalidate()

    # -- colors ---------------------------------------------------------------
    def sgr(self, style):
        hit = self.sgr_cache.get(style)
        if hit is not None:
            return hit
        th = self.theme
        fg, bg, attrs, f16, b16, a16 = th.spec(style)
        # Background: the terminal's own - the page is left to the terminal (not under CRT
        # mode: a tube paints its own raised black)
        own = th.default_bg and not self.crt.on and tuple(bg) == th.pal["bg"]
        codes = ["0"]
        if self.color_mode == "16":
            for a in (a16 if f16 is not None else attrs) or "":
                if a in _ATTR_CODES:
                    codes.append(_ATTR_CODES[a])
            fi = f16 if f16 is not None else rgb_to_16(fg)
            bi = b16 if b16 is not None else rgb_to_16(bg)
            codes.append(str(30 + fi) if fi < 8 else str(90 + fi - 8))
            codes.append("49" if own else str(40 + bi) if bi < 8 else str(100 + bi - 8))
        else:
            for a in attrs or "":
                if a in _ATTR_CODES:
                    codes.append(_ATTR_CODES[a])
            if self.color_mode == "256":
                codes.append(f"38;5;{rgb_to_256(fg)}")
                codes.append("49" if own else f"48;5;{rgb_to_256(bg)}")
            else:
                codes.append(f"38;2;{fg[0]};{fg[1]};{fg[2]}")
                codes.append("49" if own else f"48;2;{bg[0]};{bg[1]};{bg[2]}")
        if self.sgr_split:
            # a terminal that takes ten numbers to a code at most (mlterm): reset and
            # attributes, then each color (always the last two) on its own
            s = "\x1b[" + ";".join(codes[:-2]) + "m" + "".join(f"\x1b[{c}m" for c in codes[-2:])
        else:
            s = "\x1b[" + ";".join(codes) + "m"
        self.sgr_cache[style] = s
        if len(self.sgr_cache) > 20000:
            self.sgr_cache.clear()
        return s

    # -- output -----------------------------------------------------------------
    def present(self, canvas, registry, cell=(10, 20)):
        out = []
        H, W = canvas.h, canvas.w
        now = time.time()
        self.last = (canvas, registry, cell)
        crt = self.crt
        if crt.on != self.sgr_crt:
            self.sgr_cache, self.sgr_crt = {}, crt.on      # the terminal's own background: not under a tube
        registry.tint, registry.tint_key = (crt.tint_picture, crt.tint_key) if crt.on else (None, None)
        src = canvas
        if crt.on:
            canvas = crt.process(canvas, now)     # the phosphor and the text-layer effects
        full = (self.prev_c is None or len(self.prev_c) != H or (H and len(self.prev_c[0]) != W))
        if full:
            out.append("\x1b[0m\x1b[H\x1b[2J")
            if self.kitty:
                # Erasing the screen makes Ghostty (and some other terminals) drop every
                # kitty image, data and all - not just where it was shown. Free them
                # everywhere and transmit each picture again, or a picture whose content
                # didn't change (the radar after a theme switch or resize) stays blank.
                out.append(gfx.KITTY_CLEAR_ALL)
                self.kitty.reset(images=True)
                if self.outlines is not None:
                    self.outlines.reset()
                crt.lost()
            if self.sixel:
                self.sixel.reset()
            prev_c = [[COVERED] * W for _ in range(H)]
            prev_s = [[None] * W for _ in range(H)]
        else:
            prev_c, prev_s = self.prev_c, self.prev_s
        wanted = src.placements(registry) if (self.kitty or self.sixel) and not crt.hide_pictures else []
        covered = set()
        if self.sixel:
            cw, ch = cell
            wanted = [wnt for wnt in wanted if registry.image(wnt[0], wnt[3] * cw, wnt[4] * ch) is not None]
            for slot, y, x, cols, rows in wanted:
                for yy in range(y, min(H, y + rows)):
                    for xx in range(x, min(W, x + cols)):
                        covered.add((yy, xx))
        cur_style = None
        sgr = self.sgr
        for y in range(H):
            rc, rs = canvas.chars[y], canvas.styles[y]
            pc, ps = prev_c[y], prev_s[y]
            if rc == pc and rs == ps:
                continue
            x = 0
            while x < W:
                if (rc[x] == pc[x] and rs[x] == ps[x]) or (y, x) in covered:
                    x += 1
                    continue
                # start of a changed run
                out.append(f"\x1b[{y + 1};{x + 1}H")
                run_end = x
                gap = 0
                while run_end < W and gap < 4:
                    if (y, run_end) in covered:
                        break
                    if rc[run_end] == pc[run_end] and rs[run_end] == ps[run_end]:
                        gap += 1
                    else:
                        gap = 0
                    run_end += 1
                run_end -= gap
                plain = self.graphics == "ascii"
                for xx in range(x, run_end):
                    st = rs[xx]
                    if st != cur_style:
                        out.append(sgr(st))
                        cur_style = st
                    ch = rc[xx]
                    out.append(to_ascii(ch) if plain and ch >= "\x80" else ch)
                x = run_end
        if self.kitty:
            self.kitty.update(wanted, registry, cell, out)
            if self.outlines is not None:
                # none under a tube (its text moves and takes its colors), nor in 256 or 16
                # colors (the cells' colors are near the theme's, the outline's would show the gap)
                caps = getattr(self.term, "caps", None)
                try:
                    self.outlines.update(None if crt.on or self.color_mode != "truecolor" else src, self.theme,
                                         cell, out, getattr(caps, "bg_rgb", None) is not None)
                except Exception as e:          # an outline is never worth the screen: plain chips
                    LOG.report("outlines", "Button outlines", f"{type(e).__name__}: {e}")
                    for iid, pid in self.outlines.placed.values():
                        out.append(gfx.kitty_delete_placement(iid, pid))
                    self.outlines = None
            if crt.on and crt.pictures:
                crt.glass_frame(out, now, W, H, cell)              # the glass over the text
            elif crt.glass.any:
                crt.glass.off(out)
            elif crt.glass.pending:
                out.append(crt.glass.take())                       # the glass taken away
        elif self.sixel:
            self.sixel.update(wanted, registry, cell, out, force=full)
        if canvas.cursor:
            cy, cx = canvas.cursor
            if out or self.cursor != (cy, cx):
                out.append(f"\x1b[{cy + 1};{cx + 1}H\x1b[?25h")
                self.cursor = (cy, cx)
        elif self.cursor is not False:
            out.append("\x1b[?25l")
            self.cursor = False
        if out:                                  # nothing to change: nothing to send, nothing to redraw
            if self.sync:                        # the terminal shows the frame once it is whole
                out.insert(0, "\x1b[?2026h")
                out.append("\x1b[?2026l")
            self.term.write("".join(out))
            self.term.flush()
        # remember what's on screen; sixel-owned cells become "unknown"
        self.prev_c = [list(r) for r in canvas.chars]
        self.prev_s = [list(r) for r in canvas.styles]
        if covered:
            for (yy, xx) in covered:
                self.prev_c[yy][xx] = COVERED
        self.frames += 1
        self.last_present = time.time()
        wait = crt.next_wake(now) if crt.on else None
        crt.wake_at = now + wait if wait is not None else None
