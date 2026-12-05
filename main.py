"""Buscador de empleo con alertas.

Consulta fuentes de ofertas, filtra según config.yaml, avisa por Telegram y/o
correo solo de las ofertas nuevas, y genera docs/index.html para revisarlas.
"""
import datetime as dt
import html
import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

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
def fetch_adzuna(cfg):
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        print("Adzuna: sin credenciales, se omite")
        return []
    jobs = []
    for country in cfg.get("adzuna_countries", ["nl"]):
        for q in cfg["queries"]:
            try:
                r = requests.get(
                    f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                    params={
                        "app_id": app_id,
                        "app_key": app_key,
                        "what": q,
                        "results_per_page": 50,
                        "max_days_old": cfg.get("max_days_old", 14),
                        "sort_by": "date",
                    },
                    headers=HEADERS,
                    timeout=30,
                )
                r.raise_for_status()
                for it in r.json().get("results", []):
                    jobs.append(make_job(
                        "adzuna", it["id"], it.get("title", ""),
                        it.get("company", {}).get("display_name", ""),
                        it.get("location", {}).get("display_name", ""),
                        it.get("redirect_url", ""), it.get("description", ""),
                        it.get("created", "")[:10],
                    ))
            except Exception as e:  # una fuente caída no debe tumbar todo
                print(f"Adzuna {country}/{q}: {e}")
    return jobs


def fetch_remoteok(cfg):
    if not cfg.get("remoteok", True):
        return []
    try:
        r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=30)
        r.raise_for_status()
        jobs = []
        for it in r.json():
            if not isinstance(it, dict) or "position" not in it:
                continue
            jobs.append(make_job(
                "remoteok", it.get("id"), it["position"], it.get("company", ""),
                it.get("location") or "Remote", it.get("url", ""),
                it.get("description", "") + " " + " ".join(it.get("tags", [])),
                (it.get("date") or "")[:10],
            ))
        return jobs
    except Exception as e:
        print(f"RemoteOK: {e}")
        return []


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
    include = cfg.get("include", [])
    if include and not any(w.lower() in text for w in include):
        return False
    locs = cfg.get("locations", [])
    if locs and job["source"] != "remoteok":
        loc_text = f"{job['location']} {job['title']}".lower()
        if not any(l.lower() in loc_text for l in locs):
            return False
    return True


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

    found = fetch_adzuna(cfg) + fetch_remoteok(cfg) + fetch_rss(cfg)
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
