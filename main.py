"""Buscador de empleo (mercado chileno) con alertas.

Fuentes: API de Jooble, alertas por correo (LinkedIn, Computrabajo, Indeed,
Laborum...) leídas por IMAP, páginas web públicas y feeds RSS. Filtra según
config.yaml, avisa por Telegram y/o correo solo de las ofertas nuevas, y genera
docs/index.html para revisarlas.
"""
import datetime as dt
import email
import html
import imaplib
import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urljoin

import feedparser
import requests
import yaml

ROOT = Path(__file__).parent
STATE = ROOT / "state.json"
DOCS = ROOT / "docs"
HEADERS = {"User-Agent": "job-alert-personal/1.0"}
MAX_JOBS_KEPT = 400


# ---------- utilidades ----------
def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def make_job(source, uid, title, company, location, url, description, date=""):
    return {
        "id": f"{source}:{uid}",
        "source": source,
        "title": clean(title),
        "company": clean(company),
        "location": clean(location),
        "url": url,
        "description": clean(description)[:600],
        "date": date,
    }


# ---------- fuentes ----------
LINK_RE = re.compile(r'<a\b[^>]*?href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.I | re.S)
GENERIC_TEXTS = {
    "ver empleo", "ver oferta", "ver más", "ver mas", "ver todos", "view job",
    "view jobs", "apply", "postular", "postula", "ver empleos", "see all jobs",
    "ver todos los empleos", "ver detalles", "más información", "unsubscribe",
}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fetch_jooble(cfg):
    key = os.getenv("JOOBLE_API_KEY")
    if not key:
        print("Jooble: sin JOOBLE_API_KEY, se omite")
        return []
    jobs = []
    for loc in cfg.get("jooble_locations", ["Chile"]):
        for q in cfg["queries"]:
            try:
                r = requests.post(
                    f"https://jooble.org/api/{key}",
                    json={"keywords": q, "location": loc, "page": "1"},
                    headers=HEADERS, timeout=30,
                )
                r.raise_for_status()
                for it in r.json().get("jobs", []):
                    jobs.append(make_job(
                        "jooble", it.get("id") or it.get("link"), it.get("title", ""),
                        it.get("company", ""), it.get("location", ""),
                        it.get("link", ""), it.get("snippet", ""),
                        (it.get("updated") or "")[:10],
                    ))
            except Exception as e:  # una fuente caída no debe tumbar todo
                print(f"Jooble {loc}/{q}: {e}")
    return jobs


def _html_body(msg):
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def parse_alert_email(msg, sender, patterns):
    """Extrae ofertas (título + link) de un correo de alerta de empleo."""
    jobs, seen = [], set()
    label = sender.split("@")[-1].split(".")[0]
    date = ""
    try:
        date = email.utils.parsedate_to_datetime(msg["Date"]).strftime("%Y-%m-%d")
    except Exception:
        pass
    for href, inner in LINK_RE.findall(_html_body(msg)):
        href = html.unescape(href)
        if not any(p in href.lower() for p in patterns):
            continue
        text = clean(inner)
        if len(text) < 6 or text.lower() in GENERIC_TEXTS:
            continue
        m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d{6,})", href)
        if m and "linkedin" in href.lower():
            uid, url = m.group(1), f"https://www.linkedin.com/jobs/view/{m.group(1)}"
        else:
            url = href
            uid = href.split("?")[0]
        if uid in seen:
            continue
        seen.add(uid)
        job = make_job(f"mail-{label}", uid, text, "", "", url, "", date)
        job["trusted"] = True  # la alerta ya viene filtrada por tu búsqueda
        jobs.append(job)
    return jobs


def fetch_email_alerts(cfg):
    ec = cfg.get("email_alerts") or {}
    if not ec.get("enabled"):
        return []
    user = os.getenv("IMAP_USER") or os.getenv("SMTP_USER")
    pwd = os.getenv("IMAP_PASSWORD") or os.getenv("SMTP_PASSWORD")
    if not (user and pwd):
        print("Alertas por correo: sin credenciales IMAP, se omite")
        return []
    patterns = [p.lower() for p in ec.get("link_patterns", [])]
    d = dt.date.today() - dt.timedelta(days=ec.get("days_back", 7))
    since = f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"
    jobs = []
    try:
        box = imaplib.IMAP4_SSL(os.getenv("IMAP_HOST", "imap.gmail.com"))
        box.login(user, pwd)
        box.select("INBOX", readonly=True)  # no marca nada como leído
        for sender in ec.get("senders", []):
            _, data = box.search(None, "SINCE", since, "FROM", f'"{sender}"')
            for num in data[0].split():
                _, raw = box.fetch(num, "(BODY.PEEK[])")
                msg = email.message_from_bytes(raw[0][1])
                found = parse_alert_email(msg, sender, patterns)
                jobs += found
            print(f"Correo {sender}: {len(data[0].split())} mensajes")
        box.logout()
    except Exception as e:
        print(f"Alertas por correo: {e}")
    return jobs


def fetch_html_pages(cfg):
    """Lector genérico: toma los enlaces de páginas públicas de convocatorias."""
    jobs = []
    for page in cfg.get("html_pages", []) or []:
        name, url = page.get("name", "web"), page["url"]
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            seen = set()
            for href, inner in LINK_RE.findall(r.text):
                text = clean(inner)
                link = urljoin(url, html.unescape(href))
                if len(text) < 15 or link in seen or link.startswith(("javascript", "mailto")):
                    continue
                seen.add(link)
                jobs.append(make_job(name, link, text, name, "", link, ""))
            print(f"Página {name}: {len(seen)} enlaces")
        except Exception as e:
            print(f"Página {name}: {e}")
    return jobs


def fetch_rss(cfg):
    jobs = []
    for url in cfg.get("rss_feeds", []) or []:
        try:
            feed = feedparser.parse(url, request_headers=HEADERS)
            for e in feed.entries:
                jobs.append(make_job(
                    "rss", e.get("id") or e.get("link"), e.get("title", ""),
                    e.get("author", ""), "", e.get("link", ""),
                    e.get("summary", ""), (e.get("published") or "")[:16],
                ))
        except Exception as ex:
            print(f"RSS {url}: {ex}")
    return jobs


# ---------- filtro ----------
def matches(job, cfg):
    text = f"{job['title']} {job['company']} {job['location']} {job['description']}".lower()
    if any(w.lower() in text for w in cfg.get("exclude", [])):
        return False
    if job.get("trusted"):
        return True
    include = cfg.get("include", [])
    return not include or any(w.lower() in text for w in include)


# ---------- alertas ----------
def digest(new_jobs, page_url):
    lines = [f"🔔 {len(new_jobs)} oferta(s) nueva(s)\n"]
    for j in new_jobs[:20]:
        lines.append(f"• {j['title']} — {j['company']} ({j['location']})\n{j['url']}\n")
    if len(new_jobs) > 20:
        lines.append(f"... y {len(new_jobs) - 20} más.")
    if page_url:
        lines.append(f"\nTodas: {page_url}")
    return "\n".join(lines)[:4000]


def send_telegram(text):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat, "text": text, "disable_web_page_preview": True},
        timeout=30,
    )
    print("Telegram:", r.status_code)


def send_email(subject, text):
    user, pwd = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    to = os.getenv("EMAIL_TO") or user
    if not (user and pwd):
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), 465,
                          context=ssl.create_default_context()) as s:
        s.login(user, pwd)
        s.send_message(msg)
    print("Correo enviado")


# ---------- página ----------
def render_page(jobs):
    rows = "\n".join(
        f"""<article data-t="{html.escape((j['title'] + ' ' + j['company'] + ' ' + j['location']).lower())}">
<h3><a href="{html.escape(j['url'])}" target="_blank" rel="noopener">{html.escape(j['title'])}</a></h3>
<p class="m">{html.escape(j['company'])} · {html.escape(j['location'])} · {html.escape(j['date'])} · {j['source']}</p>
<p>{html.escape(j['description'][:250])}…</p></article>"""
        for j in jobs
    )
    updated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(f"""<!doctype html><html lang="es"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mis ofertas</title><link rel="manifest" href="manifest.json">
<meta name="theme-color" content="#1f6feb">
<style>body{{font-family:system-ui,sans-serif;max-width:760px;margin:0 auto;padding:12px;background:#fafafa;color:#222}}
input{{width:100%;padding:10px;font-size:16px;margin:8px 0;box-sizing:border-box}}
article{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px 14px;margin:10px 0}}
h3{{margin:4px 0}}.m{{color:#666;font-size:13px}}a{{color:#1f6feb;text-decoration:none}}</style></head><body>
<h2>Ofertas ({len(jobs)})</h2><p class="m">Actualizado: {updated}</p>
<input id="q" placeholder="Filtrar…" oninput="f()">
{rows}
<script>function f(){{const v=document.getElementById('q').value.toLowerCase();
document.querySelectorAll('article').forEach(a=>a.style.display=a.dataset.t.includes(v)?'':'none')}}</script>
</body></html>""", encoding="utf-8")
    (DOCS / "manifest.json").write_text(json.dumps({
        "name": "Mis ofertas", "short_name": "Ofertas", "start_url": ".",
        "display": "standalone", "background_color": "#fafafa", "theme_color": "#1f6feb",
        "icons": [],
    }), encoding="utf-8")


# ---------- principal ----------
def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text()) if STATE.exists() else {"seen": [], "jobs": []}
    first_run = not STATE.exists()
    seen = set(state["seen"])

    found = (fetch_jooble(cfg) + fetch_email_alerts(cfg)
             + fetch_html_pages(cfg) + fetch_rss(cfg))
    print(f"Descargadas: {len(found)}")
    matched = [j for j in found if matches(j, cfg)]
    new = []
    for j in matched:
        if j["id"] not in seen:
            seen.add(j["id"])
            new.append(j)
    print(f"Con match: {len(matched)} | nuevas: {len(new)}")

    if new:
        page_url = os.getenv("PAGES_URL", "")
        text = digest(new, page_url)
        if first_run:
            text = "ℹ️ Primera ejecución (se listan las ofertas actuales).\n\n" + text
        send_telegram(text)
        send_email(f"{len(new)} oferta(s) nueva(s)", text)

    all_jobs = (new + state["jobs"])[:MAX_JOBS_KEPT]
    STATE.write_text(json.dumps({"seen": sorted(seen), "jobs": all_jobs}, ensure_ascii=False))
    render_page(all_jobs)


if __name__ == "__main__":
    main()
