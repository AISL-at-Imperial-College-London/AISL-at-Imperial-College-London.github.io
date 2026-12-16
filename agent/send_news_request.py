#!/usr/bin/env python3
"""LIAM (Lab Information & Announcements Manager), the AISL website agent: monthly "any news?" email to the group.

The email is built from agent/templates/news_request_email.md. It always says it is an
automated message sent on behalf of the AISL group; please keep it that way if you edit it.

Ways to send (set `news_request.backend` in agent/config.yaml, or pass --backend):
  preview  Don't send anything. Write the email to news_request_preview.html/.txt (default).
  graph    Send through Microsoft 365 (Outlook) with the Microsoft Graph API. Needs an
           Entra ID app registration with Mail.Send permission; see agent/README.md.
           Env: MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET, MAIL_SENDER
  smtp     Send through any mailbox that allows SMTP sign-in.
           Env: SMTP_HOST, SMTP_PORT (587 or 465), SMTP_USERNAME, SMTP_PASSWORD, MAIL_SENDER

Recipients come from the NEWS_RECIPIENTS environment variable (a GitHub secret), never from
the repository, because the repository is public. One address per line or comma-separated;
a single group or distribution-list address works well.

Usage:
  python agent/send_news_request.py                       # uses the backend in config.yaml
  python agent/send_news_request.py --backend preview     # just render it
  python agent/send_news_request.py --to me@imperial.ac.uk  # send a test to one address only
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from find_new_papers import BLOG_CSV, CONFIG, ROOT, log, pretty_date, read_csv  # noqa: E402

TEMPLATE = ROOT / "agent/templates/news_request_email.md"


# ----------------------------------------------------------------------------- content

def recent_updates(days: int, today: dt.date) -> str:
    items = []
    for row in read_csv(BLOG_CSV):
        if len(row) < 2:
            continue
        try:
            d = dt.datetime.strptime(row[1].strip(), "%B %d, %Y").date()
        except ValueError:
            continue
        if 0 <= (today - d).days <= days:
            items.append(f"- {row[0].strip()}")
    if not items:
        return ""
    return "Recently on the website:\n\n" + "\n".join(items[:8])


def render(cfg: dict, today: dt.date) -> tuple[str, str, str]:
    """Return (subject, plain_text, html)."""
    repo = os.environ.get("GITHUB_REPOSITORY", "AISL-at-Imperial-College-London/AISL-at-Imperial-College-London.github.io")
    owner = repo.split("/")[0]
    values = {
        "month": f"{today:%B %Y}",
        "deadline": pretty_date(today + dt.timedelta(days=int(cfg.get("deadline_days", 10)))),
        "form_url": cfg.get("form_url") or f"https://github.com/{repo}/issues/new?template=news.yml",
        "site_url": cfg.get("site_url") or f"https://{owner.lower()}.github.io/",
        "contact": cfg.get("contact") or "the AISL website team",
        "recent_updates": recent_updates(int(cfg.get("recent_updates_days", 45)), today),
    }
    text = TEMPLATE.read_text(encoding="utf-8")
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    first, _, rest = text.partition("\n")
    subject = first.removeprefix("Subject:").strip()
    body_md = re.sub(r"\n{3,}", "\n\n", rest.strip()) + "\n"
    return subject, md_to_text(body_md), md_to_html(body_md)


def inline_html(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|mailto:[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"(?<![\w*])_(.+?)_(?!\w)", r"<em>\1</em>", s)


def md_to_html(md: str) -> str:
    out = []
    for block in md.strip().split("\n\n"):
        lines = block.splitlines()
        if all(l.startswith("- ") for l in lines):
            out.append("<ul>" + "".join(f"<li>{inline_html(l[2:])}</li>" for l in lines) + "</ul>")
        else:
            out.append("<p>" + "<br>".join(inline_html(l) for l in lines) + "</p>")
    return ('<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;line-height:1.5;color:#222">'
            + "\n".join(out) + "</div>")


def md_to_text(md: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 (\2)", md)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    return re.sub(r"(?<![\w*])_(.+?)_(?!\w)", r"\1", s)


def recipients(override: list[str] | None) -> list[str]:
    raw = ",".join(override) if override else os.environ.get("NEWS_RECIPIENTS", "")
    addrs = [a.strip() for a in re.split(r"[,;\n]", raw) if a.strip()]
    bad = [a for a in addrs if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", a)]
    if bad:
        raise SystemExit(f"These don't look like email addresses: {', '.join(bad)}")
    return addrs


# ----------------------------------------------------------------------------- backends

def send_graph(subject: str, text: str, body_html: str, to: list[str], reply_to: str) -> None:
    tenant, client, secret, sender = (os.environ.get(k) for k in
                                      ("MS_TENANT_ID", "MS_CLIENT_ID", "MS_CLIENT_SECRET", "MAIL_SENDER"))
    if not all((tenant, client, secret, sender)):
        raise SystemExit("Graph backend needs MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET and MAIL_SENDER.")
    token_req = urllib.request.Request(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data=urllib.parse.urlencode({"client_id": client, "client_secret": secret, "grant_type": "client_credentials",
                                     "scope": "https://graph.microsoft.com/.default"}).encode())
    token = json.loads(urllib.request.urlopen(token_req, timeout=60).read())["access_token"]
    message = {
        "subject": subject,
        "body": {"contentType": "HTML", "content": body_html},
        "toRecipients": [{"emailAddress": {"address": sender}}],
        "bccRecipients": [{"emailAddress": {"address": a}} for a in to],
    }
    if reply_to and "@" in reply_to:
        message["replyTo"] = [{"emailAddress": {"address": reply_to}}]
    req = urllib.request.Request(
        f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(sender)}/sendMail", method="POST",
        data=json.dumps({"message": message, "saveToSentItems": True}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Microsoft Graph refused the email ({e.code}): {e.read().decode(errors='replace')[:500]}")


def send_smtp(subject: str, text: str, body_html: str, to: list[str], reply_to: str) -> None:
    host, port, user, pw, sender = (os.environ.get(k) for k in
                                    ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_SENDER"))
    if not all((host, user, pw)):
        raise SystemExit("SMTP backend needs SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD (and usually MAIL_SENDER).")
    sender = sender or user
    port = int(port or 587)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, sender
    msg["Bcc"] = ", ".join(to)
    msg["Auto-Submitted"] = "auto-generated"
    if reply_to and "@" in reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text)
    msg.add_alternative(body_html, subtype="html")
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=60) as s:
            s.login(user, pw)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.starttls(context=ctx)
            s.login(user, pw)
            s.send_message(msg)


# ----------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["preview", "graph", "smtp"], help="override news_request.backend")
    ap.add_argument("--to", action="append", help="send only to this address (repeatable); for tests")
    ap.add_argument("--today", help="override today's date, YYYY-MM-DD (testing)")
    ap.add_argument("--out", type=Path, default=Path("."), help="folder for preview files")
    args = ap.parse_args()

    cfg = (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("news_request", {}) or {}
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    backend = args.backend or cfg.get("backend", "preview")
    subject, text, body_html = render(cfg, today)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "news_request_preview.html").write_text(
        f"<html><head><meta charset='utf-8'><title>{html.escape(subject)}</title></head><body>"
        f"<p><b>Subject:</b> {html.escape(subject)}</p><hr>{body_html}</body></html>", encoding="utf-8")
    (args.out / "news_request_preview.txt").write_text(f"Subject: {subject}\n\n{text}", encoding="utf-8")

    if backend == "preview" and args.to:
        raise SystemExit(
            "Test send skipped: news_request.backend in agent/config.yaml is 'preview', so no email "
            "can be sent. Set up a sending method first (agent/README.md, section 6), then set "
            "backend to 'graph' or 'smtp'. The preview was still saved under Artifacts.")
    if backend == "preview":
        print(f"Subject: {subject}\n\n{text}")
        log(f"Preview only, nothing sent. Wrote {args.out / 'news_request_preview.html'}")
        return 0

    to = recipients(args.to)
    if not to:
        raise SystemExit("No recipients. Set the NEWS_RECIPIENTS secret, or pass --to for a test.")
    reply_to = cfg.get("contact", "")
    log(f"Sending '{subject}' via {backend} to {len(to)} recipient(s) (as Bcc).")
    (send_graph if backend == "graph" else send_smtp)(subject, text, body_html, to, reply_to)
    log("Sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
