"""
Android Job Watch
-----------------
Checks company career pages (through their hiring tool's public job feed),
finds NEW Android jobs, and sends you a Telegram message and/or an email.

Run it on a schedule (GitHub Actions, cron, ...). It remembers which jobs it
already saw in seen_jobs.json, so you only get each job once.

Only the Python standard library is used. No pip install needed.
"""

import json
import os
import smtplib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.mime.text import MIMEText

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "config.json")
SEEN_FILE = os.path.join(HERE, "seen_jobs.json")


# ---------------------------------------------------------------------------
# 1. Download helpers
# ---------------------------------------------------------------------------

def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "android-job-watch/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def make_job(company, job_id, title, location, url):
    """Every hiring tool returns a different shape. We turn them all into this one."""
    return {
        "key": f"{company}:{job_id}",   # unique across all companies
        "company": company,
        "title": (title or "").strip(),
        "location": (location or "").strip(),
        "url": url or "",
    }


# ---------------------------------------------------------------------------
# 2. One small function per hiring tool (ATS)
#    Each one: take the raw response, return a list of jobs.
# ---------------------------------------------------------------------------

def parse_greenhouse(company, raw):
    data = json.loads(raw)
    return [
        make_job(company, j["id"], j.get("title"),
                 (j.get("location") or {}).get("name"), j.get("absolute_url"))
        for j in data.get("jobs", [])
    ]


def parse_lever(company, raw):
    data = json.loads(raw)
    jobs = []
    for j in data:
        cat = j.get("categories") or {}
        loc = ", ".join(cat.get("allLocations") or [cat.get("location") or ""])
        if j.get("workplaceType") == "remote":
            loc += " (remote)"
        jobs.append(make_job(company, j["id"], j.get("text"), loc, j.get("hostedUrl")))
    return jobs


def parse_ashby(company, raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobs", []):
        loc = j.get("location") or ""
        if j.get("isRemote"):
            loc += " (remote)"
        jobs.append(make_job(company, j["id"], j.get("title"), loc, j.get("jobUrl")))
    return jobs


def parse_smartrecruiters(company, raw, slug):
    data = json.loads(raw)
    jobs = []
    for j in data.get("content", []):
        loc = (j.get("location") or {})
        loc_text = loc.get("fullLocation") or loc.get("city") or ""
        if loc.get("remote"):
            loc_text += " (remote)"
        url = f"https://jobs.smartrecruiters.com/{slug}/{j['id']}"
        jobs.append(make_job(company, j["id"], j.get("name"), loc_text, url))
    return jobs


def parse_personio(company, raw, slug):
    root = ET.fromstring(raw)
    jobs = []
    for p in root.findall("position"):
        job_id = p.findtext("id")
        url = f"https://{slug}.jobs.personio.de/job/{job_id}"
        jobs.append(make_job(company, job_id, p.findtext("name"), p.findtext("office"), url))
    return jobs


def fetch_company(c):
    """Download and parse all open jobs of one company."""
    name, ats, slug = c["name"], c["ats"], c["slug"]

    if ats == "greenhouse":
        raw = http_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        return parse_greenhouse(name, raw)

    if ats == "lever":
        host = "api.eu.lever.co" if c.get("region") == "eu" else "api.lever.co"
        raw = http_get(f"https://{host}/v0/postings/{slug}?mode=json")
        return parse_lever(name, raw)

    if ats == "ashby":
        raw = http_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        return parse_ashby(name, raw)

    if ats == "smartrecruiters":
        # Big companies have hundreds of jobs; ask SmartRecruiters to search for us.
        jobs = []
        for word in ("android", "mobile"):
            q = urllib.parse.quote(word)
            raw = http_get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?q={q}&limit=100")
            jobs += parse_smartrecruiters(name, raw, slug)
        return jobs

    if ats == "personio":
        raw = http_get(f"https://{slug}.jobs.personio.de/xml?language=en")
        return parse_personio(name, raw, slug)

    raise ValueError(f"Unknown ats '{ats}' for {name}")


# ---------------------------------------------------------------------------
# 3. Filter: is this job interesting for me?
# ---------------------------------------------------------------------------

def is_match(job, filters):
    title = job["title"].lower()
    location = job["location"].lower()

    if not any(word in title for word in filters["title_must_have_any"]):
        return False
    if any(word in title for word in filters.get("title_must_not_have", [])):
        return False
    wanted_places = filters.get("location_must_have_any", [])
    if wanted_places and not any(place in location for place in wanted_places):
        return False
    return True


# ---------------------------------------------------------------------------
# 4. Remember what we already saw
# ---------------------------------------------------------------------------

def load_seen():
    if not os.path.exists(SEEN_FILE):
        return None  # None = first run ever
    with open(SEEN_FILE, encoding="utf-8") as f:
        return set(json.load(f))


def save_seen(keys):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(keys), f, indent=0)


# ---------------------------------------------------------------------------
# 5. Notifications (Telegram and/or email). Configure with env variables.
# ---------------------------------------------------------------------------

def format_message(new_jobs):
    lines = [f"🤖 {len(new_jobs)} new Android job(s):", ""]
    for j in new_jobs:
        lines.append(f"• {j['company']}: {j['title']}")
        lines.append(f"  📍 {j['location']}")
        lines.append(f"  🔗 {j['url']}")
        lines.append("")
    return "\n".join(lines)


def send_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    body = urllib.parse.urlencode({
        "chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": "true",
    }).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=30)
    return True


def send_email(text, count):
    user = os.environ.get("GMAIL_USER")
    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    to = os.environ.get("EMAIL_TO") or user
    if not (user and app_password):
        return False
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"] = f"{count} new Android job(s)"
    msg["From"] = user
    msg["To"] = to
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, app_password)
        s.send_message(msg)
    return True


def notify(new_jobs):
    text = format_message(new_jobs)
    sent = False
    for sender in (lambda: send_telegram(text), lambda: send_email(text, len(new_jobs))):
        try:
            sent = sender() or sent
        except Exception as e:  # one channel failing should not stop the other
            print(f"Notification error: {e}")
    if not sent:
        print("(No Telegram or email settings found — printing only.)")
    print(text)


# ---------------------------------------------------------------------------
# 6. Main: put it all together
# ---------------------------------------------------------------------------

def main():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        config = json.load(f)

    seen = load_seen()
    first_run = seen is None
    seen = seen or set()

    matches = []
    for company in config["companies"]:
        try:
            jobs = fetch_company(company)
        except Exception as e:
            print(f"⚠️  {company['name']}: could not fetch ({e})")
            continue
        found = [j for j in jobs if is_match(j, config["filters"])]
        print(f"{company['name']}: {len(jobs)} jobs checked, {len(found)} match")
        matches += found

    # Same job can appear twice (e.g. SmartRecruiters "android" + "mobile" search)
    unique = {j["key"]: j for j in matches}
    new_jobs = [j for k, j in unique.items() if k not in seen]

    if first_run and "--alert-on-first-run" not in sys.argv:
        print(f"First run: saved {len(unique)} current matches. You will be alerted about NEW ones from now on.")
    elif new_jobs:
        notify(new_jobs)
    else:
        print("No new jobs.")

    save_seen(seen | set(unique))


if __name__ == "__main__":
    main()
