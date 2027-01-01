#!/usr/bin/env python3
"""Generate content/pubs/*.md for the conference presentations in the CV.

    uv run --with pyyaml python scripts/conference_pubs.py check --tex <conference.tex>
    uv run --with pyyaml python scripts/conference_pubs.py sync  --tex <conference.tex>

Journal papers and the book keep coming from the Zotero collection "qs-papers"
(scripts/zotero_pubs.py, read-only). Conference presentations are not in that
collection, so their source of truth is the CV's conference.tex (LaTeX,
reverse-chronological, one \\item per presentation).

Output: one markdown file per presentation, pub_type: "conference", named
[year]-[conference-abbr]-[title-slug].md (e.g. 2026-icce-gamified-storybook.md).

Field mapping (site front matter <- CV)
    title      <- title (LaTeX cleaned; text otherwise untouched)
    date       <- start date of "(YYYY, Month D-D)" (missing day -> 01)
    authors    <- "Family, I.I." in CV order; the PI is always written "Qiao, S."
    venue      <- conference name + ", " + location (as printed in the CV)
    abbr       <- short conference badge (table ABBR below; unknown -> error)
    year       <- start year
    pub_type   <- "conference"

Hand-authored keys on an existing file (topics, corresponding_authors,
selected, preview, body text) are preserved on rewrite.
"""
import argparse
import datetime
import re
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PUBS = ROOT / "content" / "pubs"

# default source = the CV this was generated from
DEFAULT_TEX = r"D:\AHome-HOUJ\2026-12-19-02-President-Award-Research-Application\cv\conference.tex"

MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)}

# venue substring (lowercase) -> (badge, file-name token)
ABBR = [
    ("computers in education", ("ICCE", "icce")),
    ("asian conference on education", ("ACE", "ace")),
    ("earli", ("EARLI", "earli")),
    ("american educational research association", ("AERA", "aera")),
    ("aera annual meeting", ("AERA", "aera")),
    ("call research conference", ("CALL", "call")),
    ("bera conference", ("BERA", "bera")),
    ("asiatefl", ("AsiaTEFL", "asiatefl")),
    ("genai literacy", ("ICGAL", "icgal")),
    ("learning and teaching", ("ICLT", "iclt")),
    ("english language education and applied linguistics", ("ICELEAL", "iceleal")),
    ("association for information science and technology", ("ASIS&T", "asist")),
    ("society for the scientific study of reading", ("SSSR", "sssr")),
    ("reading and writing in asia", ("ARWA", "arwa")),
]

STOP = {"a", "an", "the", "of", "on", "for", "and", "in", "to", "with", "using",
        "effects", "effect", "does", "is", "are", "as", "at", "by", "from", "how",
        "what", "its", "their", "among", "between", "into", "or", "use", "based"}

HIS_NAME = "Qiao, S."


def clean_latex(s):
    s = s.replace("\\&", "&")
    s = re.sub(r"\\textsuperscript\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\textit\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\textbf\{([^}]*)\}", r"\1", s)
    s = s.replace("~", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_authors(raw):
    raw = clean_latex(raw)
    raw = re.sub(r"\.\.+", ".", raw)   # "Qiao, S.." -> "Qiao, S."
    raw = raw.replace(" & ", ", ")
    parts = re.findall(r"([A-Z][A-Za-z'’\-]+(?:\s+[A-Z][A-Za-z'’\-]+)?),\s*((?:[A-Z]\.\s*)+)", raw)
    out = []
    for fam, ini in parts:
        ini = ini.replace(" ", "")
        out.append(HIS_NAME if fam == "Qiao" else f"{fam}, {ini}")
    return out


def slug(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    words = re.findall(r"[a-z0-9]+", s.lower())
    picked = [w for w in words if w not in STOP][:3] or words[:3]
    return "-".join(picked)


def abbr_for(venue):
    v = venue.lower()
    for key, val in ABBR:
        if key in v:
            return val
    raise SystemExit(f"no abbreviation for conference venue {venue!r} - add it to ABBR")


def parse_tex(path):
    text = Path(path).read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("\\item"):
            continue
        body = line[len("\\item"):].strip()
        m = re.match(r"^(?P<auth>.*?)\s*\((?P<year>\d{4}),\s*(?P<date>[^)]*)\)\.\s*(?P<rest>.*)$", body)
        if not m:
            raise SystemExit(f"cannot parse CV entry: {body[:120]}")
        year, datestr, rest = m.group("year"), m.group("date").strip(), m.group("rest").strip()
        mm = re.match(r"([A-Z][a-z]+)\s+(\d{1,2})", datestr)
        if not mm:
            raise SystemExit(f"cannot parse CV date {datestr!r}")
        date = f"{year}-{MONTHS[mm.group(1)]:02d}-{int(mm.group(2)):02d}"
        m2 = re.match(r"^(?P<title>.+?)\.\s*\[(?P<ptype>[^\]]+)\]\.\s*\\textit\{(?P<venue>.*?)\}(?:,\s*(?P<loc>.*?))?\.?\s*$", rest)
        if not m2:
            raise SystemExit(f"cannot parse CV entry tail: {rest[:160]}")
        venue = clean_latex(m2.group("venue"))
        loc = clean_latex(m2.group("loc") or "").rstrip(".")
        badge, token = abbr_for(venue)
        title = clean_latex(m2.group("title"))
        fname = f"{year}-{token}-{slug(title)}.md"
        rows.append(dict(fname=fname, title=title, date=date, year=year,
                         authors=parse_authors(m.group("auth")),
                         venue=f"{venue}, {loc}" if loc else venue,
                         abbr=badge, ptype=m2.group("ptype").strip()))
    # file-name collisions: make them explicit instead of silently overwriting
    seen = {}
    for r in rows:
        if r["fname"] in seen:
            raise SystemExit(f"file-name clash {r['fname']}: {seen[r['fname']]} vs {r['title']}")
        seen[r["fname"]] = r["title"]
    return rows


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def read_existing(path):
    txt = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", txt, re.S)
    fm, body = m.group(1), m.group(2).strip()
    keep = {}
    for key in ("topics", "corresponding_authors", "selected", "preview"):
        mm = re.search(rf"^{key}:\s*(.+)$", fm, re.M)
        if mm:
            keep[key] = mm.group(1).strip()
    return keep, body


def write(rows):
    for r in rows:
        path = PUBS / r["fname"]
        keep, body = read_existing(path) if path.exists() else ({}, "")
        lines = ["---", f"title: {q(r['title'])}", f"date: {r['date']}",
                 "authors: [" + ", ".join(q(a) for a in r["authors"]) + "]"]
        if keep.get("corresponding_authors"):
            lines.append(f"corresponding_authors: {keep['corresponding_authors']}")
        lines += [f"venue: {q(r['venue'])}", f"abbr: {q(r['abbr'])}",
                  f"year: {r['year']}"]
        if keep.get("topics"):
            lines.append(f"topics: {keep['topics']}")
        lines.append('pub_type: "conference"')
        if keep.get("preview"):
            lines.append(f"preview: {keep['preview']}")
        if keep.get("selected"):
            lines.append(f"selected: {keep['selected']}")
        lines += ["---", "", body] if body else ["---", ""]
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
        print(f"  wrote {r['fname']:52s} {r['date']}")


def verify(rows):
    files = sorted(p for p in PUBS.glob("*.md")
                   if p.name != "_index.md"
                   and yaml.safe_load(re.match(r"^---\r?\n(.*?)\r?\n---", p.read_text(encoding="utf-8"), re.S).group(1)).get("pub_type") == "conference")
    expected = {r["fname"]: r for r in rows}
    problems, compared = [], 0
    for p in files:
        fm = yaml.safe_load(re.match(r"^---\r?\n(.*?)\r?\n---", p.read_text(encoding="utf-8"), re.S).group(1))
        exp = expected.get(p.name)
        if not exp:
            problems.append(f"{p.name}: no matching CV entry")
            continue
        checks = {
            "title": (fm.get("title"), exp["title"]),
            "venue": (fm.get("venue"), exp["venue"]),
            "abbr": (fm.get("abbr"), exp["abbr"]),
            "authors": (fm.get("authors"), exp["authors"]),
            "year": (str(fm.get("year")), exp["year"]),
            "pub_type": (fm.get("pub_type"), "conference"),
        }
        d = fm.get("date")
        checks["date"] = (d.isoformat() if isinstance(d, (datetime.date, datetime.datetime)) else str(d), exp["date"])
        for k, (got, want) in checks.items():
            if got != want:
                problems.append(f"{p.name}: {k} = {got!r} != CV {want!r}")
        compared += len(checks)
    for name in sorted(set(expected) - {p.name for p in files}):
        problems.append(f"missing file for CV entry {expected[name]['date']} {expected[name]['title'][:60]} -> {name}")
    print(f"conference files checked: {len(files)}  CV entries: {len(rows)}  fields compared: {compared}")
    if problems:
        print("\nMISMATCHES:")
        for pr in problems:
            print(" -", pr)
        raise SystemExit(1)
    print("ALL FIELDS MATCH THE CV conference.tex")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["check", "sync"])
    ap.add_argument("--tex", default=DEFAULT_TEX)
    args = ap.parse_args()
    rows = parse_tex(args.tex)
    if args.mode == "sync":
        write(rows)
    verify(rows)


if __name__ == "__main__":
    main()
