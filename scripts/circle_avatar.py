#!/usr/bin/env python3
"""Circle-avatar gatekeeper for the People page.

The People grid renders every photo in a 132 px circle
(`object-fit: cover`, centred), so the browser keeps the CENTRE SQUARE of the
source file. A portrait whose head sits higher than that square loses the top
of the head to the circle - the classic "scalp glued to the edge" look.

This script measures that headroom and, with --fix, rewrites offending photos
as square, face-centred avatars with a fixed headroom.

  headroom = (y of hair top - y of crop top) / crop side

Detection: the backdrop is modelled per row from the left/right margins (studio
portraits use a vertically graded backdrop), the subject is everything far
from that colour, and the hair top is the first sustained run of subject pixels
inside the head band.

Usage (from the site root):
    python scripts/circle_avatar.py --check "static/images/people/20*.[jp][pn]g"
    python scripts/circle_avatar.py --fix   static/images/people/*.jpg
    python scripts/circle_avatar.py --fix --all          # re-frame everyone
    python scripts/circle_avatar.py --preview out/ --fix ...   # circles for review

Exit code 1 from --check means at least one avatar is below --min.

Photos whose framing was accepted on purpose (the author asked to keep the
original crop) go one-per-line in `scripts/avatar-exceptions.txt`; they are
still measured and printed as EXEMPT instead of failing the gate. Delete the
line to re-frame that photo.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

TARGET = 0.10      # default headroom: hair top sits 10% of the circle below the top
MINIMUM = 0.07     # below this the crop is a violation
AVATAR_PX = 512    # exported square size (132 CSS px @ ~3.9x DPR)
SKIP_BELOW = 160   # images smaller than this are placeholder glyphs, not photos


# --------------------------------------------------------------------------- #
# detection
# --------------------------------------------------------------------------- #
def _load(path):
    im = ImageOps.exif_transpose(Image.open(path))
    return im.convert("RGB")


def detect_head(im):
    """Return (head_top, face_cx, width, height) in pixels."""
    a = np.asarray(im).astype(np.float32)
    h, w = a.shape[:2]
    m = max(6, int(w * 0.07))
    side = np.concatenate([a[:, :m], a[:, w - m:]], axis=1)
    bg_row = np.median(side, axis=1)                       # per-row backdrop colour
    dist = np.sqrt(((a - bg_row[:, None, :]) ** 2).sum(axis=2))
    side_dist = np.sqrt(((side - bg_row[:, None, :]) ** 2).sum(axis=2))
    noise = float(np.percentile(side_dist, 90)) or 1.0
    mask = dist > max(30.0, 3.0 * noise)

    x0, x1 = int(w * 0.18), int(w * 0.82)
    frac = mask[:, x0:x1].mean(axis=1)
    k = max(3, int(h * 0.012) | 1)
    smooth = np.convolve(frac, np.ones(k) / k, mode="same")
    run = max(4, int(h * 0.010))

    head_top = 0
    for y in range(h - run):
        if np.all(smooth[y:y + run] > 0.06):
            head_top = y
            break

    # refine: the smoothed onset fires on the soft hair edge a little early, so
    # walk down until a solid block of hair is present
    limit = min(h - run, head_top + int(h * 0.06))
    for y in range(head_top, limit):
        if np.all(frac[y:y + run] > 0.10):
            head_top = y
            break

    band = mask[head_top:head_top + max(10, int(h * 0.25))]
    ys, xs = np.nonzero(band)
    face_cx = float(np.median(xs)) if len(xs) else w / 2.0
    return head_top, face_cx, w, h


def is_flat_graphic(im):
    """True for generated placeholder discs (initials avatars), not photos.

    A photo carries at least thousands of distinct colours (noise, gradients,
    skin texture); a flat colour disc with initials carries a few hundred.
    """
    probe = im.convert("RGB")
    probe.thumbnail((300, 300))
    return probe.getcolors(maxcolors=8192) is not None


def headroom(im):
    """Headroom of the square object-fit:cover would show today."""
    head_top, face_cx, w, h = detect_head(im)
    side = min(w, h)
    y0 = (h - side) // 2
    return (head_top - y0) / side, head_top, face_cx, side, y0


# --------------------------------------------------------------------------- #
# re-framing
# --------------------------------------------------------------------------- #
def _pad_top(im: Image.Image, px: int) -> Image.Image:
    """Extend the canvas upwards, continuing the backdrop column by column."""
    a = np.asarray(im).astype(np.float32)
    sample = a[: max(4, int(a.shape[0] * 0.01))]
    col = np.median(sample, axis=0)                      # (w, 3)
    band = np.repeat(col[None, :, :], px, axis=0)
    band *= np.linspace(0.97, 1.0, px, dtype=np.float32)[:, None, None]
    out = np.concatenate([band, a], axis=0)
    padded = Image.fromarray(out.clip(0, 255).astype(np.uint8))
    # feather the seam so the join is invisible at any zoom
    seam = padded.crop((0, max(0, px - 6), padded.width, min(padded.height, px + 10)))
    seam = seam.filter(ImageFilter.GaussianBlur(3))
    padded.paste(seam, (0, max(0, px - 6)))
    return padded


def make_avatar(im, head_top, face_cx, target=TARGET, size=AVATAR_PX):
    """Crop a square anchored on the head and export a square avatar."""
    w, h = im.size
    side = min(w, h)
    y0 = int(round(head_top - target * side))
    if y0 < 0:
        im = _pad_top(im, -y0)
        h = im.size[1]
        y0 = 0
    if y0 + side > h:
        y0 = h - side
    x0 = int(round(face_cx - side / 2))
    x0 = max(0, min(w - side, x0))
    square = im.crop((x0, y0, x0 + side, y0 + side))
    return square.resize((size, size), Image.LANCZOS)


# --------------------------------------------------------------------------- #
# reporting helpers
# --------------------------------------------------------------------------- #
def status(ratio, minimum=MINIMUM):
    if ratio < 0:
        return "CUT "
    if ratio < minimum:
        return "TIGHT"
    return "OK   "


def circle_sheet(items, out_path, cell=180):
    """items: list of (label, PIL image) -> side-by-side circles for eyeballing."""
    if not items:
        return
    cols = len(items)
    sheet = Image.new("RGB", (cell * cols, cell + 22), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    for i, (label, im) in enumerate(items):
        mask = Image.new("L", (cell * 4, cell * 4), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, cell * 4 - 1, cell * 4 - 1), fill=255)
        mask = mask.resize((cell - 12, cell - 12), Image.LANCZOS)
        thumb = im.resize((cell - 12, cell - 12), Image.LANCZOS)
        sheet.paste(thumb, (i * cell + 6, 6), mask)
        draw.text((i * cell + 6, cell + 4), label, fill=(230, 230, 230))
    sheet.save(out_path)


def expand(patterns):
    files = []
    for p in patterns:
        hits = glob.glob(p) or ([p] if os.path.exists(p) else [])
        for f in hits:
            if f.lower().endswith((".jpg", ".jpeg", ".png")) and f not in files:
                files.append(f)
    return files


EXCEPTIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "avatar-exceptions.txt")


def load_exceptions(path):
    """One `basename  # reason` per line. Exempt photos are reported, not gated."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)
            name = line[0].strip()
            if not name:
                continue
            reason = line[1].strip() if len(line) > 1 else ""
            out[os.path.basename(name)] = reason
    return out


# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="photos or globs")
    ap.add_argument("--check", action="store_true", help="report only (default)")
    ap.add_argument("--fix", action="store_true", help="rewrite offending photos")
    ap.add_argument("--all", action="store_true", help="re-frame every photo, not just violations")
    ap.add_argument("--target", type=float, default=TARGET)
    ap.add_argument("--min", dest="minimum", type=float, default=MINIMUM)
    ap.add_argument("--size", type=int, default=AVATAR_PX)
    ap.add_argument("--backup-dir", default=None, help="copy originals here before overwriting")
    ap.add_argument("--preview", default=None, help="write circular before/after sheets here")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--exceptions", default=EXCEPTIONS_FILE,
                    help="skip-list of accepted photos (default scripts/avatar-exceptions.txt)")
    args = ap.parse_args(argv)

    files = expand(args.files)
    if not files:
        print("no matching images", file=sys.stderr)
        return 2
    exceptions = load_exceptions(args.exceptions)

    rows, viol, fixed = [], 0, 0
    for path in files:
        im = _load(path)
        w, h = im.size
        if min(w, h) < SKIP_BELOW or is_flat_graphic(im):
            rows.append((path, w, h, None, "SKIP ", "placeholder / not a photo"))
            continue
        ratio, head_top, face_cx, side, y0 = headroom(im)
        if head_top <= 0:
            rows.append((path, w, h, ratio, "FAIL ", "hair top not detected - crop by hand"))
            viol += 1
            continue
        st = status(ratio, args.minimum)
        note = ""
        exempt = st != "OK   " and os.path.basename(path) in exceptions
        if exempt:
            st = "EXEMPT"
            note = exceptions[os.path.basename(path)]
        elif st != "OK   ":
            viol += 1
        rows.append((path, w, h, ratio, st, note))

        needs = args.fix and (args.all or (ratio < args.minimum and not exempt))
        if not needs:
            continue

        if args.preview:
            os.makedirs(args.preview, exist_ok=True)
            x0 = max(0, (w - side) // 2)
            cur = im.crop((x0, y0, x0 + side, y0 + side)).resize((400, 400), Image.LANCZOS)

        avatar = make_avatar(im, head_top, face_cx, args.target, args.size)
        if args.preview:
            os.makedirs(args.preview, exist_ok=True)
            base = os.path.splitext(os.path.basename(path))[0]
            circle_sheet([("before (page today)", cur), ("after (new avatar)", avatar)],
                         os.path.join(args.preview, f"{base}_preview.png"))

        if args.dry_run:
            fixed += 1
            continue

        if args.backup_dir:
            os.makedirs(args.backup_dir, exist_ok=True)
            dst = os.path.join(args.backup_dir, os.path.basename(path))
            if not os.path.exists(dst):
                shutil.copy2(path, dst)

        out = avatar
        if path.lower().endswith((".jpg", ".jpeg")):
            out.save(path, quality=88, optimize=True, progressive=True)
        else:
            out.save(path, optimize=True)
        fixed += 1

    width = max(len(os.path.basename(r[0])) for r in rows) + 2
    print(f"{'photo'.ljust(width)}{'size':>12}  {'headroom':>9}  status  note")
    for path, w, h, ratio, st, note in rows:
        size = f"{w}x{h}"
        hr = "-" if ratio is None else f"{ratio*100:+.1f}%"
        print(f"{os.path.basename(path).ljust(width)}{size:>12}  {hr:>9}  {st}  {note}")

    exempt_n = sum(1 for r in rows if r[4] == "EXEMPT")
    print(f"\n{len(rows)} photo(s), {viol} below {args.minimum*100:.0f}% headroom"
          + (f", {exempt_n} exempted via {os.path.basename(args.exceptions)}" if exempt_n else "")
          + (f", {fixed} rewritten to {args.size}px square @ {args.target*100:.0f}% headroom"
             if args.fix else ""))
    if args.check or not args.fix:
        return 1 if viol else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
