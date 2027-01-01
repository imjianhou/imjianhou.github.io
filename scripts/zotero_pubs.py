#!/usr/bin/env python3
"""Sync content/pubs/*.md from the Zotero collection "qs-papers" (read-only).

    uv run --with pyyaml python scripts/zotero_pubs.py check   # verify only
    uv run --with pyyaml python scripts/zotero_pubs.py sync    # write + verify

One markdown file per Zotero item, named [year]-[journal abbr].md, exactly like
the pre-existing 2026-eait.md / 2026-ile.md.

Field mapping (site front matter <- Zotero)
    title      <- title (HTML tags stripped; text otherwise untouched)
    date       <- date normalised to YYYY-MM-DD (missing month/day -> 01)
    authors    <- creators in Zotero order, "Family, I.I." (initials per given-name word)
    venue      <- publicationTitle (books: publisher)
    abbr       <- table below (Zotero's journalAbbreviation is the full title for most of them)
    full_text  <- url
    topics     <- tags (only when the item has tags, in Zotero's order)
    pub_type   <- "book" / "conference" only; everything else is a journal paper

The single deliberate deviation from Zotero is the PI's own name: three records
store "Maggie Shen", which would render "Qiao, M.S."; she publishes as
"Qiao, S.", and that is also profileMode.nameInPub, so those are normalised.
Nothing is ever written back to Zotero.

Hand-authored keys on an existing file (topics when Zotero has no tags,
corresponding_authors, selected, preview, body text) are preserved.
"""
import argparse
import datetime
import html as html_mod
import json
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path

import yaml

LIB_ID = 21207391          # the PI's user library
COLLECTION = "XBUKSEQX"    # "qs-papers"
API = "http://localhost:23119/api/users/{lib}/collections/{col}/items/top?format=json&limit=100"

ROOT = Path(__file__).resolve().parents[1]
PUBS = ROOT / "content" / "pubs"

ABBR = {
    "Interactive Learning Environments": "ILE",
    "Education and Information Technologies": "E&IT",
    "International Journal of Applied Linguistics": "IJAL",
    "Language Learning & Technology": "LLT",
    "The International Journal of Management Education": "IJME",
    "Computers and Education: Artificial Intelligence": "CAE:AI",
    "Proceedings of the Association for Information Science and Technology": "ASIS&T",
    "RELC Journal": "RELC",
    "Reading and Writing": "R&W",
    "Computers and Education Open": "CAEO",
    "British Journal of Educational Technology": "BJET",
    "Language Teaching Research": "LTR",
    "Research in Developmental Disabilities": "RIDD",
    "Foreign Language Annals": "FLA",
    "Computer Assisted Language Learning": "CALL",
    "IEEE Transactions on Education": "IEEE ToE",
    "Journal of Research in Reading": "JRR",
    "Journal of Computer Assisted Learning": "JCAL",
    "Language Awareness": "LA",
}
# abbr -> file-name stem where a plain slug would read badly
STEM = {"E&IT": "eait", "R&W": "rw", "CAE:AI": "caeai", "ASIS&T": "asist", "IEEE ToE": "ieeetoe"}
# the one documented deviation from Zotero
HIS_NAME = {"Qiao, M.S.": "Qiao, S."}


def strip_html(s):
    return re.sub(r"<[^>]+>", "", s).strip()


def norm_date(d):
    d = d.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        return d
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", d)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}-01"
    if re.fullmatch(r"\d{4}", d):
        return f"{d}-01-01"
    raise SystemExit(f"unparsable Zotero date: {d!r}")


def initials(given):
    return "".join(t[0].upper() + "." for t in given.split() if t)


def author_str(c):
    fam, giv = c["lastName"].strip(), c.get("firstName", "").strip()
    s = fam if not giv else f"{fam}, {initials(giv)}"
    return HIS_NAME.get(s, s)


def corresponding_from_extra(extra, authors, key):
    """Read "Corresponding author: Qiao, S." (semicolon-separated for several).
    A bare "Corresponding author: yes" / "✉" means the PI herself."""
    if not extra:
        return []
    m = re.search(r"^\s*Corresponding author\s*[:：]\s*(.+)$", extra, re.I | re.M)
    if not m:
        return []
    val = m.group(1).strip()
    if val.lower() in ("yes", "y", "true", "x", "✉") or val == "✉":
        return [HIS_NAME.get("Qiao, S.", "Qiao, S.")]
    out = [p.strip() for p in re.split(r"[;；]", val) if p.strip()]
    bad = [p for p in out if p not in authors]
    if bad:
        raise SystemExit(f"item {key}: Extra names {bad} are not in the author list {authors}")
    return out


def slug(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fetch():
    url = API.format(lib=LIB_ID, col=COLLECTION)
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"cannot reach the local Zotero API at {url}: {e}\n"
                         "Start Zotero (its local API must be enabled) and retry.")


def build_rows(items):
    rows, seen = [], {}
    for it in items:
        d = it["data"]
        date = norm_date(d["date"])
        year = date[:4]
        if d["itemType"] == "book":
            venue, abbr, fname = d.get("publisher", ""), "", f"{year}-book.md"
        else:
            venue = d.get("publicationTitle", "")
            if venue not in ABBR:
                raise SystemExit(f"no abbreviation for venue {venue!r} (item {d['key']}) - add it to ABBR")
            abbr = ABBR[venue]
            fname = f"{year}-{STEM.get(abbr, slug(abbr))}.md"
        if fname in seen:
            raise SystemExit(f"file-name clash {fname}: {seen[fname]} vs {d['key']}")
        seen[fname] = d["key"]
        rows.append(dict(
            key=d["key"], fname=fname, title=strip_html(d["title"]), date=date, year=year,
            authors=[author_str(c) for c in d.get("creators", []) if c.get("creatorType") == "author"],
            venue=venue, abbr=abbr,
            url=d.get("url") or (f"https://doi.org/{d['DOI']}" if d.get("DOI") else ""),
            tags=[t["tag"] for t in d.get("tags", [])], type=d["itemType"],
            corresponding=corresponding_from_extra(d.get("extra"), [author_str(c) for c in d.get("creators", []) if c.get("creatorType") == "author"], d["key"]),
        ))
    return rows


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
                 f"authors: [" + ", ".join(q(a) for a in r["authors"]) + "]"]
        corr = r["corresponding"]
        if corr:
            lines.append("corresponding_authors: [" + ", ".join(q(a) for a in corr) + "]")
        elif keep.get("corresponding_authors"):
            lines.append(f"corresponding_authors: {keep['corresponding_authors']}")
        lines.append(f"venue: {q(r['venue'])}")
        if r["abbr"]:
            lines.append(f"abbr: {q(r['abbr'])}")
        lines.append(f"year: {r['year']}")
        if r["tags"]:
            lines.append("topics: [" + ", ".join(q(t) for t in r["tags"]) + "]")
        elif keep.get("topics"):
            lines.append(f"topics: {keep['topics']}")
        if r["type"] == "book":
            lines.append('pub_type: "book"')
        elif r["type"] == "conferencePaper":
            lines.append('pub_type: "conference"')
        lines.append(f"full_text: {q(r['url'])}")
        if keep.get("preview"):
            lines.append(f"preview: {keep['preview']}")
        if keep.get("selected"):
            lines.append(f"selected: {keep['selected']}")
        lines += ["---", "", body] if body else ["---", ""]
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
        print(f"  wrote {r['fname']:26s} {r['key']}")


def verify(rows):
    files = sorted(p for p in PUBS.glob("*.md") if p.name != "_index.md")
    expected = {r["fname"]: r for r in rows}
    problems, compared, conf_skipped = [], 0, 0
    for p in files:
        txt = p.read_text(encoding="utf-8")
        fm = yaml.safe_load(re.match(r"^---\r?\n(.*?)\r?\n---", txt, re.S).group(1))
        if fm.get("pub_type") == "conference":
            # conference papers are not in Zotero: their source is the CV,
            # checked by scripts/conference_pubs.py
            conf_skipped += 1
            continue
        exp = expected.get(p.name)
        if not exp:
            problems.append(f"{p.name}: no matching Zotero item")
            continue
        checks = {
            "title": (fm.get("title"), exp["title"]),
            "venue": (fm.get("venue"), exp["venue"]),
            "full_text": (fm.get("full_text"), exp["url"]),
            "authors": (fm.get("authors"), exp["authors"]),
            "year": (str(fm.get("year")), exp["year"]),
        }
        d = fm.get("date")
        checks["date"] = (d.isoformat() if isinstance(d, (datetime.date, datetime.datetime)) else str(d), exp["date"])
        if exp["abbr"]:
            checks["abbr"] = (fm.get("abbr"), exp["abbr"])
        if exp["tags"]:
            checks["topics"] = (fm.get("topics"), exp["tags"])
        if exp["type"] == "book":
            checks["pub_type"] = (fm.get("pub_type"), "book")
        if exp["corresponding"]:
            checks["corresponding_authors"] = (fm.get("corresponding_authors"), exp["corresponding"])
        for k, (got, want) in checks.items():
            if got != want:
                problems.append(f"{p.name}: {k} = {got!r} != Zotero {want!r}")
        compared += len(checks)
    missing = set(expected) - {p.name for p in files}
    for m_ in sorted(missing):
        problems.append(f"missing file for Zotero item {expected[m_]['key']} -> {m_}")
    print(f"files checked: {len(files) - conf_skipped}  Zotero items: {len(rows)}  fields compared: {compared}"
          + (f"  (conference files skipped, checked by conference_pubs.py: {conf_skipped})" if conf_skipped else ""))
    if problems:
        print("\nMISMATCHES:")
        for pr in problems:
            print(" -", pr)
        raise SystemExit(1)
    print("ALL FIELDS MATCH ZOTERO (only the documented Qiao, M.S. -> Qiao, S. rewrite)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["check", "sync"])
    args = ap.parse_args()
    rows = build_rows(fetch())
    if args.mode == "sync":
        write(rows)
    verify(rows)


if __name__ == "__main__":
    main()
