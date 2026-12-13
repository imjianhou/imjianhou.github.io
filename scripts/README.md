# scripts/

Small maintenance tools. Each one needs Pillow + numpy; run them through `uv`
so no virtualenv has to be maintained:

```bash
uv run --with pillow --with numpy python scripts/<tool>.py ...
```

## circle_avatar.py — circular-avatar headroom gate

The People grid renders photos in a 132 px circle with `object-fit: cover`, so
the browser keeps the **centre square** of the source file. A portrait whose
head sits higher than that square loses the top of the head to the circle — the
"scalp glued to the edge" look.

```
headroom = (hair-top y − crop-top y) / crop side
```

| ratio | meaning | status |
|---|---|---|
| < 0 | hair top is above the crop → clipped by the circle | `CUT` |
| 0 – 7 % | hair top visible but pressing the rim | `TIGHT` |
| ≥ 7 % | safe; the tool aims for 10 % | `OK` |

```bash
# report (exit code 1 if any photo is below --min)
uv run --with pillow --with numpy python scripts/circle_avatar.py --check \
    "static/images/people/20*.jpg" "static/images/people/20*.png"

# rewrite only the offenders: 512 px square, face-centred, 10 % headroom
uv run --with pillow --with numpy python scripts/circle_avatar.py --fix \
    --backup-dir ~/photo-source "static/images/people/20*.jpg"

# heavy-handed: re-frame every photo so the grid has one headroom value
uv run --with pillow --with numpy python scripts/circle_avatar.py --fix --all "static/images/people/20*.jpg"

# write before/after circle sheets to review
uv run --with pillow --with numpy python scripts/circle_avatar.py --fix --all \
    --preview /tmp/avatars "static/images/people/20*.jpg"
```

What `--fix` does per photo: detects the hair top and the face centre, crops a
square anchored on the head (`crop_top = hair_top − 0.10 × side`, clamped to the
frame), slides the window horizontally so the face is centred, and exports
512 × 512 JPEG q=88. If the head is closer to the top edge than 10 %, the canvas
is extended upwards first, continuing the backdrop column by column and
feathering the seam, so no hair is duplicated.

Rules of thumb:

- Flat graphics (fewer than 8192 distinct colours) are auto-skipped — the People
  template renders its own initials discs now, so no PNG placeholders exist.
- Real photos are named `YYYY-<name>.jpg` or `.png`; BOTH extensions are gated by
  CI. Prefer `.jpg` — a 1085×1450 phone photo is 2.3 MB as PNG and ~60 KB at
  512 px JPEG, and every visitor pays for it.
- Keep the originals out of the repo (they are 8–10 MB): back them up with
  `--backup-dir` somewhere outside the working tree.
- CI (`.github/workflows/gh-pages.yml`) runs `--check` before the Hugo build, so
  a clipped avatar fails the deploy instead of shipping. Fix with `--fix`, or
  lower `--min` deliberately if a photo genuinely cannot be re-framed.
- When the author wants the ORIGINAL framing kept, add the file to
  `scripts/avatar-exceptions.txt` (one basename + `# reason` per line) instead of
  weakening `--min`: the photo is still measured and printed as `EXEMPT`, every
  other photo keeps the hard gate, and deleting the line re-arms it.

## zotero_pubs.py — publications from Zotero

`content/pubs/` is generated from the Zotero collection **qs-papers** (key
`XBUKSEQX`, read through Zotero's local API on `localhost:23119`; nothing is
ever written back). One markdown file per item, named `[year]-[journal abbr].md`
like the pre-existing `2026-eait.md` / `2026-ile.md`.

```bash
# verify every pubs file against Zotero, field by field (no writes)
uv run --with pyyaml python scripts/zotero_pubs.py check

# after the PI adds/edits a record in Zotero: rewrite from Zotero, then verify
uv run --with pyyaml python scripts/zotero_pubs.py sync
```

`check` compares title / date / year / authors (order and initials) / venue /
abbr / full_text / topics / pub_type against the Zotero record and exits 1 on
any difference, so "it looks right" never replaces "it is identical".

- Journals are mapped to a short badge in `ABBR` (Zotero's own
  `journalAbbreviation` is the full title for most of them); a new venue aborts
  the run with its name, so the table is always the place to add one.
- `STEM` holds the few file stems that read badly as a plain slug
  (`E&IT`→`eait`, `R&W`→`rw`, `CAE:AI`→`caeai`, `ASIS&T`→`asist`,
  `IEEE ToE`→`ieeetoe`).
- Hand-authored keys on an existing file survive a `sync`: `topics` when the
  item has no Zotero tags, `corresponding_authors`, `selected`, `preview` and the
  body paragraph. Everything Zotero knows is overwritten with Zotero's value.
- `extra` is the only place Zotero can hold a corresponding-author mark (it has
  no such field or creator type). Put `Corresponding author: Qiao, S.` in it —
  several names separated by `;`, or just `✉` for the PI — and the script writes
  `corresponding_authors` from it. A hand-written `corresponding_authors` is kept
  untouched when no Extra line exists.
- The one deliberate deviation is the PI's name: three records store "Maggie
  Shen", which would render `Qiao, M.S.`; she publishes as `Qiao, S.` (and that
  string is `profileMode.nameInPub`), so `HIS_NAME` rewrites it.
- A book has no journal: it becomes `[year]-book.md` with `pub_type: "book"` and
  the Publications page's **Books** tab (which only appears when such a file
  exists).
