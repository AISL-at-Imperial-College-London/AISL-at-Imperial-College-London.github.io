#!/usr/bin/env python3
"""LIAM (Lab Information & Announcements Manager), the AISL website agent: find new lab papers and propose website updates.

What it does, in order:
  1. Reads agent/config.yaml and the site's CSVs (publications, blog, people).
  2. Looks up recent papers in OpenAlex (by ORCID) and arXiv (by author name).
  3. Drops anything already on the site, or listed under `ignore` in the config.
  4. Asks Claude to format the new entries in the site's house style and to write
     short news posts, grounded only in each paper's title and abstract.
     Without an API key (or with --no-llm) it falls back to plain formatting rules.
  5. Adds rows to data/publications/*.csv and data/blog/blog.csv, newest first,
     and writes a pull-request description summarising the changes.

The GitHub Actions workflow then opens (or updates) a pull request for a person to review.
Nothing is published until someone merges it.

Usage:
  python agent/find_new_papers.py                 # normal run (edits the CSVs)
  python agent/find_new_papers.py --dry-run       # show what would change, edit nothing
  python agent/find_new_papers.py --no-llm        # skip Claude, use rule-based formatting
  python agent/find_new_papers.py --lookback-days 365   # one-off backfill
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import difflib
import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
JOURNALS_CSV = ROOT / "data/publications/journals.csv"
CONFERENCES_CSV = ROOT / "data/publications/conferences.csv"
BLOG_CSV = ROOT / "data/blog/blog.csv"
PEOPLE_DIR = ROOT / "data/people"
CONFIG = ROOT / "agent/config.yaml"
POSTED = ROOT / "agent/posted.json"   # every paper LIAM has already proposed

USER_AGENT = "AISL-LIAM-website-agent (https://github.com/AISL-at-Imperial-College-London)"
CONFERENCE_HINTS = ("proceedings", "conference", "papersonline", "symposium", "workshop",
                    "congress", "computer aided chemical engineering", "turbo expo")


# ----------------------------------------------------------------------------- helpers

def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_title(s: str) -> str:
    s = strip_accents(s or "").lower()
    s = re.sub(r"<[^>]+>", "", s)          # HTML tags (publisher metadata, roundup posts)
    s = html.unescape(s)                   # "P&amp;ID" in a roundup post must match "P&ID"
    return re.sub(r"[^a-z0-9]+", "", s)


def norm_doi(s: str) -> str:
    s = (s or "").strip().lower()
    return re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s)


def similar(a: str, b: str) -> bool:
    a, b = norm_title(a), norm_title(b)
    if not a or not b:
        return False
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.92


def http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def one_line(s: str) -> str:
    """The site's CSV loader splits on newlines, so every field must stay on one line."""
    return re.sub(r"\s+", " ", (s or "")).strip()


def csv_row(fields: list[str]) -> str:
    return ",".join('"' + one_line(f).replace('"', '""') + '"' for f in fields)


def read_csv(path: Path) -> list[list[str]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(text), skipinitialspace=True))
    return [r for r in rows[1:] if any(c.strip() for c in r)]


def insert_rows_after_header(path: Path, new_lines: list[str]) -> None:
    """Insert rows directly under the header (the site lists newest first) and leave
    every existing line byte-for-byte as it was."""
    text = path.read_text(encoding="utf-8")
    header, sep, rest = text.partition("\n")
    block = "\n".join(new_lines)
    if rest:
        path.write_text(header + "\n" + block + "\n" + rest, encoding="utf-8")
    else:
        path.write_text(header + "\n" + block + "\n", encoding="utf-8")


def pretty_date(d: dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"     # "December 8, 2026", as on the site


# ----------------------------------------------------------------------------- sources

def openalex_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    words = sorted((pos, w) for w, positions in inv.items() for pos in positions)
    return " ".join(w for _, w in words)


def fetch_openalex(orcids: list[str], since: dt.date) -> list[dict]:
    papers = []
    for orcid in orcids:
        cursor = "*"
        while cursor:
            params = {
                "filter": f"author.orcid:{orcid},from_publication_date:{since.isoformat()}",
                "sort": "publication_date:desc",
                "per-page": "100",
                "cursor": cursor,
                "select": "id,doi,title,publication_date,type,primary_location,"
                          "authorships,abstract_inverted_index,locations",
                "mailto": os.environ.get("OPENALEX_MAILTO", ""),
            }
            data = json.loads(http_get("https://api.openalex.org/works?" + urllib.parse.urlencode(params)))
            for w in data.get("results", []):
                papers.append(paper_from_openalex(w))
            cursor = data.get("meta", {}).get("next_cursor") if data.get("results") else None
    log(f"OpenAlex: {len(papers)} works since {since}")
    return papers


def paper_from_openalex(w: dict) -> dict:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    doi = w.get("doi") or ""
    url = doi or loc.get("landing_page_url") or w.get("id", "")
    return {
        "source": "openalex",
        "title": one_line(re.sub(r"<[^>]+>", "", w.get("title") or "")),
        "authors": [a.get("author", {}).get("display_name", "") for a in w.get("authorships", [])],
        "date": w.get("publication_date") or "",
        "oa_type": w.get("type") or "",
        "venue": src.get("display_name") or "",
        "venue_type": src.get("type") or "",
        "doi": doi,
        "url": url,
        "abstract": one_line(openalex_abstract(w.get("abstract_inverted_index"))),
    }


ATOM = "{http://www.w3.org/2005/Atom}"


def fetch_arxiv(author_queries: list[str], since: dt.date) -> list[dict]:
    if not author_queries:
        return []
    query = " OR ".join(f"au:{a}" for a in author_queries)
    params = {"search_query": query, "sortBy": "submittedDate", "sortOrder": "descending",
              "max_results": "50"}
    root = ET.fromstring(http_get("http://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)))
    papers = []
    for e in root.findall(f"{ATOM}entry"):
        published = (e.findtext(f"{ATOM}published") or "")[:10]
        if published and published < since.isoformat():
            continue
        abs_url = (e.findtext(f"{ATOM}id") or "").strip()
        arxiv_id = re.sub(r"v\d+$", "", abs_url.rsplit("/abs/", 1)[-1])
        papers.append({
            "source": "arxiv",
            "title": one_line(e.findtext(f"{ATOM}title") or ""),
            "authors": [one_line(a.findtext(f"{ATOM}name") or "") for a in e.findall(f"{ATOM}author")],
            "date": published,
            "oa_type": "preprint",
            "venue": "arXiv",
            "venue_type": "repository",
            "doi": f"https://doi.org/10.48550/arXiv.{arxiv_id}",
            "url": f"https://arxiv.org/abs/{arxiv_id}",
            "abstract": one_line(e.findtext(f"{ATOM}summary") or ""),
        })
    keep = [p for p in papers if any(author_matches(p["authors"], q) for q in author_queries)]
    log(f"arXiv: {len(keep)} matching preprints since {since}")
    return keep


def author_matches(authors: list[str], query: str) -> bool:
    """arXiv's 'Mercangoz_M' style query: surname + first initial, accents ignored."""
    surname, _, initial = query.partition("_")
    surname, initial = strip_accents(surname).lower(), strip_accents(initial).lower()
    for a in authors:
        parts = strip_accents(a).lower().replace(".", " ").split()
        if parts and parts[-1] == surname and (not initial or parts[0].startswith(initial)):
            return True
    return False


# ----------------------------------------------------------------------------- logic

def classify(p: dict) -> str:
    venue = (p["venue"] or "").lower()
    if p["oa_type"] in ("preprint", "posted-content") or p["venue_type"] == "repository" or "arxiv" in venue:
        return "preprint"
    if p["oa_type"] in ("proceedings-article", "conference-paper") or p["venue_type"] == "conference":
        return "conference"
    if any(h in venue for h in CONFERENCE_HINTS):
        return "conference"
    if p["oa_type"] in ("article", "review", "letter", "editorial") and venue:
        return "journal"
    return "skip"     # books, datasets, dissertations, untitled records


def merge_sources(papers: list[dict]) -> list[dict]:
    """One record per paper. A published version wins over its preprint, and OpenAlex
    wins over arXiv for the same preprint (it has cleaner metadata)."""
    rank = {"journal": 0, "conference": 0, "preprint": 1, "skip": 9}
    for p in papers:
        p["kind"] = classify(p)
    papers.sort(key=lambda p: (rank[p["kind"]], p["source"] != "openalex"))
    merged: list[dict] = []
    for p in papers:
        if p["kind"] == "skip" or not p["title"]:
            continue
        twin = next((m for m in merged if (p["doi"] and norm_doi(p["doi"]) == norm_doi(m["doi"]))
                     or similar(p["title"], m["title"])), None)
        if twin is None:
            merged.append(p)
        elif p["kind"] == "preprint" and twin["kind"] != "preprint":
            twin.setdefault("preprint_url", p["url"])
            if not twin["abstract"]:
                twin["abstract"] = p["abstract"]
    return merged


def site_inventory() -> dict:
    pubs = read_csv(JOURNALS_CSV) + read_csv(CONFERENCES_CSV)
    blog = read_csv(BLOG_CSV)
    return {
        "pub_titles": [r[0] for r in pubs if r],
        "pub_dois": {norm_doi(r[4]) for r in pubs if len(r) > 4 and r[4]},
        "blog_text": " ".join(norm_title(" ".join(r)) for r in blog),
        "posted": load_posted(),
        "blog_links": {norm_doi(r[4]) for r in blog if len(r) > 4 and r[4]}
                      | {r[4].strip().lower() for r in blog if len(r) > 4 and r[4]},
    }


def load_posted() -> set[str]:
    if not POSTED.exists():
        return set()
    items = json.loads(POSTED.read_text(encoding="utf-8"))
    return {norm_doi(x.get("doi", "")) for x in items if x.get("doi")} | {norm_title(x.get("title", "")) for x in items}


def record_posted(papers: list[dict], today: dt.date) -> None:
    items = json.loads(POSTED.read_text(encoding="utf-8")) if POSTED.exists() else []
    items += [{"title": p["title"], "doi": p["doi"], "kind": p["kind"], "proposed": today.isoformat()} for p in papers]
    POSTED.write_text(json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def already_on_site(p: dict, inv: dict) -> bool:
    # Proposed before (and merged, since posted.json only reaches main through a merged PR).
    # A published version of a paper that was only posted as a preprint is still new.
    if p["kind"] == "preprint" and (norm_doi(p["doi"]) in inv["posted"] or norm_title(p["title"]) in inv["posted"]):
        return True
    in_pubs = norm_doi(p["doi"]) in inv["pub_dois"] or any(similar(p["title"], t) for t in inv["pub_titles"])
    blogged = (norm_doi(p["doi"]) in inv["blog_links"] or p["url"].lower() in inv["blog_links"]
               or (len(norm_title(p["title"])) > 25 and norm_title(p["title"]) in inv["blog_text"]))
    if p["kind"] == "preprint":
        return in_pubs or blogged       # published version already listed, or preprint already posted
    return in_pubs


def lab_members() -> list[str]:
    names = []
    for f in sorted(PEOPLE_DIR.glob("*.csv")):
        if f.stem == "alumni":
            continue
        for r in read_csv(f):
            if len(r) >= 2 and r[0].strip():
                names.append(f"{r[0].strip()} {r[1].strip()}")
    return names


def style_examples() -> dict:
    return {
        "journal": [r[:4] for r in read_csv(JOURNALS_CSV)[:6]],
        "conference": [r[:4] for r in read_csv(CONFERENCES_CSV)[:8]],
        "blog": prose_posts()[:3],
    }


def prose_posts() -> list[list[str]]:
    """Existing posts to use as writing examples; templated roundups (HTML) are left out."""
    return [r[:3] for r in read_csv(BLOG_CSV) if len(r) > 2 and not r[2].lstrip().startswith("<")]


# ----------------------------------------------------------------------------- formatting

PARTICLES = {"de", "del", "della", "der", "di", "da", "van", "von", "la", "le", "du", "dos", "das"}


def format_name(full: str) -> str:
    """'Ehecatl Antonio del Rio Chanona' -> 'E. A. del Rio Chanona' (rule-based fallback)."""
    full = re.sub(r"\(.*?\)", " ", full).replace(".", ". ")
    parts = full.split()
    if len(parts) < 2:
        return full.strip()
    i = len(parts) - 1
    for j in range(1, len(parts) - 1):      # surname starts at the first particle ("de", "van", ...)
        if parts[j].lower() in PARTICLES:
            i = j
            break
    given, surname = parts[:i], " ".join(parts[i:])
    initials = []
    for g in given:
        initials.append("-".join(x[0] + "." for x in g.split("-") if x))
    return " ".join(initials + [surname])


def join_authors(names: list[str], style: str) -> str:
    if len(names) <= 1:
        return "".join(names)
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    last = ", & " if style == "journal" else ", and "
    return ", ".join(names[:-1]) + last + names[-1]


def fix_pi_name(s: str) -> str:
    return re.sub(r"Mercangoz", "Mercangöz", s)


def keyword_topic(p: dict, topics: list[dict]) -> str:
    """Pick a topic without Claude: most keyword matches in the title wins, ties go to the
    topic lower in the list, and papers matching nothing go to the last topic."""
    best, best_hits = topics[-1]["name"], 0
    for t in topics:
        hits = sum(bool(re.search(r"\b" + re.escape(k.lower()), p["title"].lower())) for k in t.get("keywords") or [])
        if hits and hits >= best_hits:
            best, best_hits = t["name"], hits
    return best


def roundup_post(papers: list[dict], entries: dict, cfg: dict) -> dict:
    """Fill in the `roundup` template from agent/config.yaml. Empty topics are left out."""
    tpl = cfg["roundup"]
    intro = tpl["intro_single"] if len(papers) == 1 else tpl["intro"]
    parts = [f"<p>{intro}</p>"]
    for t in tpl["topics"]:
        items = [f'<li><a href="{html.escape(p["url"])}" target="_blank" rel="noopener">{html.escape(p["title"], quote=False)}</a> '
                 f'<span class="paper-venue">{html.escape(entries[i]["venue"], quote=False)}</span></li>'
                 for i, p in enumerate(papers) if entries[i]["topic"] == t["name"]]
        if items:
            parts.append(f'<h4>{html.escape(t["name"], quote=False)}</h4><ul class="paper-list">{"".join(items)}</ul>')
    if tpl.get("outro"):
        parts.append(f"<p>{tpl['outro']}</p>")
    return {"title": tpl["title"], "text": "".join(parts), "link": "", "paper_ids": list(range(len(papers)))}


def rule_based(papers: list[dict], mode: str, cfg: dict) -> dict:
    entries = {}
    for i, p in enumerate(papers):
        entries[i] = {
            "authors": fix_pi_name(join_authors([format_name(a) for a in p["authors"]], p["kind"])),
            "venue": p["venue"],
            "topic": keyword_topic(p, cfg["roundup"]["topics"]),
        }
    posts = []
    if mode == "roundup":
        posts.append(roundup_post(papers, entries, cfg))
    else:
        for i, p in enumerate(papers):
            what = "New preprint" if p["kind"] == "preprint" else f"New paper in {p['venue']}"
            posts.append({"title": f"{what}: {p['title']}", "text": f"{entries[i]['authors']}. {p['title']}.",
                          "link": p["url"], "paper_ids": [i]})
    return {"entries": entries, "posts": posts}


SYSTEM_PROMPT = """You maintain the website of the Autonomous Industrial Systems Lab (AISL) at Imperial College London, led by Prof. Mehmet Mercangöz.
You receive metadata for new papers by the lab and return (1) publication-list entries in the site's existing style and (2) short news posts.

Rules:
- Authors: initials then surname, e.g. "E. A. del Rio Chanona", "S. J. Qin", "M. Á. de Carvalho Servia". Keep every author, in the given order. Two authors: "A and B". Journal entries with 3+ authors: "A, B, & C". Conference entries with 3+ authors: "A, B, and C". Always spell the PI "M. Mercangöz".
- Spanish/Latin American double surnames stay together (e.g. "G. Guillén-Gosálbez" if that is the person's usual form; when unsure, keep both surnames as given).
- Venue: for journals use the full journal name. For conferences follow the site's examples (e.g. "IEEE ETFA 2026", "IEEE CCTA 2026", "IFAC-PapersOnLine", "ASME Turbo Expo").
- News posts: plain, friendly, factual English for a general audience; 2–3 sentences, at most about 70 words. Name the lab members involved (first and last name) when they are authors. Base every statement ONLY on the title and abstract provided; never invent results, numbers, collaborators, funding or significance claims. If there is no abstract, describe only what the title says. No hashtags, no emojis, no exclamation marks.
- Post titles: short and descriptive (under ~12 words), not just the paper title repeated.
- For a preprint, say it is a preprint on arXiv. For a published paper that also has a preprint, just describe the published paper.
- Topic: give every paper the one topic from `topics` that best describes its main contribution, using the topic descriptions.
- Roundup mode: return an empty `posts` list. The post is built from a fixed template using your topics."""

TOOL = {
    "name": "submit_website_update",
    "description": "Return formatted publication entries and news posts.",
    "input_schema": {
        "type": "object",
        "properties": {
            "entries": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "integer"},
                "authors": {"type": "string"},
                "venue": {"type": "string"},
                "topic": {"type": "string", "description": "Exact name of one of the given topics"}},
                "required": ["id", "authors", "venue", "topic"]}},
            "posts": {"type": "array", "items": {"type": "object", "properties": {
                "title": {"type": "string"},
                "text": {"type": "string"},
                "paper_ids": {"type": "array", "items": {"type": "integer"}}},
                "required": ["title", "text", "paper_ids"]}},
        },
        "required": ["entries", "posts"],
    },
}


def llm_format(papers: list[dict], today: dt.date, mode: str, cfg: dict) -> dict:
    import anthropic

    topics = cfg["roundup"]["topics"]
    payload = {
        "mode": mode,
        "today": today.isoformat(),
        "lab_members": lab_members(),
        "topics": [{"name": t["name"], "description": t.get("description", "")} for t in topics],
        "style_examples_from_site": style_examples(),
        "papers": [{"id": i, "kind": p["kind"], "title": p["title"], "authors": p["authors"],
                    "venue": p["venue"], "date": p["date"], "abstract": p["abstract"][:2500]}
                   for i, p in enumerate(papers)],
    }
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=cfg.get("model", "claude-sonnet-5-5"), max_tokens=8000, system=SYSTEM_PROMPT,
        tools=[TOOL], tool_choice={"type": "tool", "name": TOOL["name"]},
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    out = next(b.input for b in msg.content if b.type == "tool_use")

    fallback = rule_based(papers, mode, cfg)
    entries = {}
    for i, p in enumerate(papers):
        e = next((x for x in out.get("entries", []) if x.get("id") == i), None)
        # Sanity check: the author count must match, otherwise use the rule-based version.
        if e and e.get("authors") and author_count(e["authors"]) == len(p["authors"]):
            entries[i] = {"authors": fix_pi_name(one_line(e["authors"])), "venue": one_line(e.get("venue") or p["venue"])}
        else:
            log(f"  using rule-based authors for: {p['title'][:60]}")
            entries[i] = fallback["entries"][i]
        topic = (e or {}).get("topic")
        entries[i]["topic"] = topic if topic in {t["name"] for t in topics} else fallback["entries"][i]["topic"]
    if mode == "roundup":
        return {"entries": entries, "posts": [roundup_post(papers, entries, cfg)]}
    posts = []
    for post in out.get("posts", []):
        ids = [i for i in post.get("paper_ids", []) if 0 <= i < len(papers)]
        if not ids or not post.get("text"):
            continue
        link = papers[ids[0]]["url"] if len(ids) == 1 else ""
        posts.append({"title": one_line(post["title"]), "text": one_line(post["text"]), "link": link, "paper_ids": ids})
    covered = {i for p in posts for i in p["paper_ids"]}
    for missing in sorted(set(range(len(papers))) - covered):
        posts.extend(x for x in fallback["posts"] if x["paper_ids"] == [missing])
    return {"entries": entries, "posts": posts}


def author_count(s: str) -> int:
    s = re.sub(r",?\s*(&|\band\b)\s*", ", ", s)
    return len([x for x in s.split(",") if x.strip()])


# ----------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the proposed changes; edit nothing")
    ap.add_argument("--no-llm", action="store_true", help="skip Claude; use rule-based formatting")
    ap.add_argument("--lookback-days", type=int, help="override lookback_days from config")
    ap.add_argument("--fixtures", type=Path, help="read papers from a JSON file instead of the APIs (testing)")
    ap.add_argument("--today", help="override today's date, YYYY-MM-DD (testing)")
    ap.add_argument("--pr-body", type=Path, help="write a pull-request description here")
    args = ap.parse_args()

    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    since = today - dt.timedelta(days=args.lookback_days or cfg.get("lookback_days", 60))

    # 1. fetch
    if args.fixtures:
        raw = json.loads(args.fixtures.read_text(encoding="utf-8"))
        found = [paper_from_openalex(w) if "authorships" in w else w for w in raw]
        found = [p for p in found if p["date"] >= since.isoformat()]
    else:
        found = []
        try:
            found += fetch_openalex(cfg.get("orcids", []), since)
        except Exception as e:  # keep going with whatever source works
            log(f"OpenAlex lookup failed: {e}")
        try:
            found += fetch_arxiv(cfg.get("arxiv_authors", []), since)
        except Exception as e:
            log(f"arXiv lookup failed: {e}")

    # 2. dedupe and filter
    ignore = {norm_title(x) for x in cfg.get("ignore", []) or []} | {norm_doi(x) for x in cfg.get("ignore", []) or []}
    inv = site_inventory()
    papers = [p for p in merge_sources(found)
              if not already_on_site(p, inv)
              and norm_title(p["title"]) not in ignore and norm_doi(p["doi"]) not in ignore
              and (p["kind"] != "preprint" or cfg.get("post_preprints", True))]
    papers.sort(key=lambda p: p["date"], reverse=True)

    if not papers:
        log("No new papers. Nothing to do.")
        set_output("changes", "false")
        return 0
    log(f"{len(papers)} new paper(s):")
    for p in papers:
        log(f"  [{p['kind']}] {p['date']}  {p['title']}")

    # 3. format + write news text
    mode = cfg.get("blog_mode", "auto")
    if mode == "auto":
        mode = "roundup" if len(papers) > int(cfg.get("roundup_threshold", 3)) else "per_paper"
    used_llm = False
    if not args.no_llm and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            result = llm_format(papers, today, mode, cfg)
            used_llm = True
        except Exception as e:
            log(f"Claude call failed ({e}); using rule-based formatting instead.")
            result = rule_based(papers, mode, cfg)
    else:
        log("No ANTHROPIC_API_KEY (or --no-llm): using rule-based formatting.")
        result = rule_based(papers, mode, cfg)

    # 4. build rows
    journal_rows, conf_rows, blog_rows = [], [], []
    for i, p in enumerate(papers):
        e, year = result["entries"][i], p["date"][:4]
        if p["kind"] == "journal":
            journal_rows.append(csv_row([p["title"], e["authors"], e["venue"], year, p["doi"] or p["url"]]))
        elif p["kind"] == "conference":
            conf_rows.append(csv_row([p["title"], e["authors"], e["venue"], year, p["doi"] or p["url"]]))
    for post in result["posts"]:
        blog_rows.append(csv_row([post["title"], pretty_date(today), post["text"], "", post["link"]]))

    # 5. write
    body = pr_body(papers, result, journal_rows, conf_rows, used_llm, since)
    if args.dry_run:
        print(body)
        set_output("changes", "false")
        return 0
    if journal_rows:
        insert_rows_after_header(JOURNALS_CSV, journal_rows)
    if conf_rows:
        insert_rows_after_header(CONFERENCES_CSV, conf_rows)
    if blog_rows:
        ensure_blog_link_column()
        insert_rows_after_header(BLOG_CSV, blog_rows)
    record_posted(papers, today)
    if args.pr_body:
        args.pr_body.write_text(body, encoding="utf-8")
    set_output("changes", "true")
    set_output("count", str(len(papers)))
    log("CSV files updated.")
    return 0


def ensure_blog_link_column() -> None:
    """blog.js already reads a 5th 'Link' column; add it to the header if it's missing."""
    text = BLOG_CSV.read_text(encoding="utf-8")
    header, sep, rest = text.partition("\n")
    if "link" not in header.lower():
        BLOG_CSV.write_text(header.rstrip() + ", Link" + sep + rest, encoding="utf-8")


def pr_body(papers, result, journal_rows, conf_rows, used_llm, since) -> str:
    kinds = {"journal": "Journal article", "conference": "Conference paper", "preprint": "Preprint (news post only)"}
    lines = [
        "LIAM, the weekly AISL website agent, found new papers that are not on the site yet.",
        "",
        "**Please check before merging.** Merging publishes these changes to the website. "
        "Edit any wording directly in this pull request (Files changed → ⋯ → Edit file), "
        "or close it to reject. To stop a paper from being suggested again, add its title or DOI "
        "under `ignore:` in `agent/config.yaml`.",
        "",
        f"### New papers ({len(papers)})",
        "",
    ]
    for i, p in enumerate(papers):
        e = result["entries"][i]
        lines.append(f"- **{p['title']}**  ")
        lines.append(f"  {e['authors']}. *{e['venue']}*, {p['date']}. {kinds[p['kind']]}. Topic: {e['topic']}. [link]({p['url']})")
    lines += ["", f"### News posts ({len(result['posts'])})", ""]
    for post in result["posts"]:
        lines.append(f"> **{post['title']}**  ")
        # a blank quoted line lets GitHub render a roundup's HTML as it will look on the site
        lines.append(">\n> " + post["text"].replace("</h4>", "</h4>\n> ").replace("</ul>", "</ul>\n> "))
        lines.append("")
    lines += [
        "### Checklist for the reviewer",
        "- [ ] Each paper really is AISL work (OpenAlex occasionally mixes up authors)",
        "- [ ] Journal vs. conference placement is right",
        "- [ ] Author names and venue names look right",
        "- [ ] Each paper is under the right topic",
        "- [ ] News text is accurate and says nothing the paper doesn't",
        "",
        f"<sub>Searched OpenAlex and arXiv for papers since {since}. "
        f"{'Text drafted by Claude' if used_llm else 'Rule-based formatting (no Claude API key was available)'}. "
        "— LIAM, Lab Information & Announcements Manager (lurks in arXiv, mostly)</sub>",
    ]
    return "\n".join(lines)


def set_output(name: str, value: str) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


if __name__ == "__main__":
    sys.exit(main())
