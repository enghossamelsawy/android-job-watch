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
import re
import smtplib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.mime.text import MIMEText

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assistant  # noqa: E402  (match score, Telegram buttons, cover letters)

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

def with_text(job, *parts):
    """Keep the job description (from the feed) for the match score, so the bot
    doesn't have to open job pages that only work with JavaScript."""
    import html as htmllib
    text = " ".join(assistant.html_to_text(htmllib.unescape(p)) for p in parts if isinstance(p, str) and p)
    if text:
        job["text"] = text[:20000]
    return job


def parse_greenhouse(company, raw):
    data = json.loads(raw)
    return [
        with_text(make_job(company, j["id"], j.get("title"),
                           (j.get("location") or {}).get("name"), j.get("absolute_url")), j.get("content"))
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
        lists = " ".join(f"{x.get('text', '')} {x.get('content', '')}" for x in (j.get("lists") or []))
        jobs.append(with_text(make_job(company, j["id"], j.get("text"), loc, j.get("hostedUrl")),
                              j.get("descriptionPlain") or j.get("description"), lists, j.get("additionalPlain")))
    return jobs


def parse_ashby(company, raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobs", []):
        loc = j.get("location") or ""
        if j.get("isRemote"):
            loc += " (remote)"
        jobs.append(with_text(make_job(company, j["id"], j.get("title"), loc, j.get("jobUrl")),
                              j.get("descriptionPlain") or j.get("descriptionHtml")))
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
        desc = " ".join((d.findtext("value") or "") for d in p.findall("jobDescriptions/jobDescription"))
        jobs.append(with_text(make_job(company, job_id, p.findtext("name"), p.findtext("office"), url),
                              desc, p.findtext("keywords")))
    return jobs


COUNTRY_CODES = {"DE": "Germany", "AT": "Austria", "CH": "Switzerland", "NL": "Netherlands", "PL": "Poland",
                 "ES": "Spain", "PT": "Portugal", "FR": "France", "GB": "United Kingdom", "IE": "Ireland",
                 "SE": "Sweden", "DK": "Denmark", "IT": "Italy", "BE": "Belgium", "CZ": "Czechia", "US": "United States"}


def parse_workday(company, raw, career_site):
    """Workday (big companies). career_site = https://<tenant>.wd<N>.myworkdayjobs.com/<site>"""
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobPostings", []):
        path = j.get("externalPath") or ""
        loc = j.get("locationsText") or ""
        if re.fullmatch(r"\d+ locations?", loc.strip().lower()):
            loc = ""          # "3 Locations": Workday doesn't say which, so we don't filter on it
        jobs.append(make_job(company, path.rsplit("/", 1)[-1] or path, j.get("title"), loc,
                             career_site.rstrip("/") + path))
    return jobs


def parse_recruitee(company, raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("offers", []):
        loc = j.get("location") or ", ".join(x for x in [j.get("city"), j.get("country")] if x)
        if j.get("remote") and "remote" not in loc.lower():
            loc = f"{loc} (remote)".strip()
        jobs.append(with_text(make_job(company, j["id"], j.get("title"), loc, j.get("careers_url") or j.get("url")),
                              j.get("description"), j.get("requirements")))
    return jobs


def parse_workable(company, raw):
    """Workable lists one job once per country; we combine them into one job."""
    data = json.loads(raw)
    merged = {}
    for j in data.get("jobs", []):
        code = j.get("shortcode") or j.get("url")
        places = [", ".join(x for x in [l.get("city"), l.get("country")] if x) for l in (j.get("locations") or [])]
        places = [p for p in places if p] or [", ".join(x for x in [j.get("city"), j.get("country")] if x)]
        if j.get("telecommuting"):
            places = [f"{p} (remote)".strip() for p in places]
        if code in merged:
            merged[code]["places"] += [p for p in places if p not in merged[code]["places"]]
        else:
            merged[code] = {"j": j, "places": places}
    return [with_text(make_job(company, code, m["j"].get("title"), " · ".join(p for p in m["places"] if p),
                               m["j"].get("url") or m["j"].get("shortlink")), m["j"].get("description"))
            for code, m in merged.items()]


def parse_teamtailor(company, raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("items", []):
        url = j.get("url") or ""
        m = re.search(r"/jobs/(\d+)", url)
        places = []
        for place in (j.get("_jobposting") or {}).get("jobLocation") or []:
            a = (place or {}).get("address") or {}
            country = COUNTRY_CODES.get((a.get("addressCountry") or "").upper(), a.get("addressCountry") or "")
            places.append(", ".join(x for x in [a.get("addressLocality"), country] if x))
        jobs.append(with_text(make_job(company, m.group(1) if m else j.get("id"), j.get("title"),
                                       " · ".join(p for p in places if p), url),
                              (j.get("_jobposting") or {}).get("description") or j.get("content_html")))
    return jobs


def http_post_json(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "User-Agent": "android-job-watch/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def fetch_company(c):
    """Download and parse all open jobs of one company."""
    name, ats, slug = c["name"], c["ats"], c["slug"]

    if ats == "greenhouse":
        raw = http_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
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

    if ats == "workday":
        # slug = the career site address, e.g. https://zeissgroup.wd3.myworkdayjobs.com/External
        m = re.match(r"https?://([^/]+)/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)", slug)
        if not m:
            raise ValueError(f"Workday slug must be the career site URL, got {slug}")
        host, site = m.group(1), m.group(2)
        tenant = host.split(".")[0]
        api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
        jobs = []
        for word in ("android", "mobile"):
            payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": word}
            try:
                raw = http_post_json(api, payload)
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                time.sleep(10)               # "too many requests": wait a moment, try once more
                raw = http_post_json(api, payload)
            jobs += parse_workday(name, raw, f"https://{host}/{site}")
            time.sleep(2)
        return jobs

    if ats == "recruitee":
        return parse_recruitee(name, http_get(f"https://{slug}.recruitee.com/api/offers/"))

    if ats == "workable":
        return parse_workable(name, http_get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}"))

    if ats == "teamtailor":
        return parse_teamtailor(name, http_get(f"https://{slug}.teamtailor.com/jobs.json"))

    raise ValueError(f"Unknown ats '{ats}' for {name}")


# ---------------------------------------------------------------------------
# 2b. Job boards (many companies in one feed)
# ---------------------------------------------------------------------------

def parse_arbeitnow(raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("data", []):
        loc = j.get("location") or ""
        if "arbeitnow.com/" in (j.get("url") or ""):   # .com = Germany (.nl = Netherlands)
            loc += ", Germany"
        if j.get("remote"):
            loc += " (remote)"
        title = f"{j.get('title', '')}"
        job = with_text(make_job("Arbeitnow", j["slug"], title, loc, j.get("url")), j.get("description"))
        job["company"] = f"{j.get('company_name', '?')} (via Arbeitnow)"
        jobs.append(job)
    return jobs


def fetch_arbeitnow(board):
    jobs = []
    for page in range(1, board.get("pages", 2) + 1):   # newest first, 300 per page
        raw = http_get(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
        jobs += parse_arbeitnow(raw)
    return jobs


# Remote job boards ---------------------------------------------------------

DACH = {"germany", "austria", "switzerland", "deutschland", "österreich", "schweiz"}


def parse_remotive(raw):
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobs", []):
        where = j.get("candidate_required_location") or "Worldwide"
        job = with_text(make_job("Remotive", j["id"], j.get("title"), f"{where} (remote)", j.get("url")),
                        j.get("description"))
        job["company"] = f"{j.get('company_name') or '?'} (via Remotive)"
        jobs.append(job)
    return jobs


def parse_remoteok(raw):
    data = json.loads(raw)
    jobs = []
    for j in data:
        if not isinstance(j, dict) or not j.get("id") or not j.get("position"):
            continue          # the first item is Remote OK's terms notice, not a job
        job = with_text(make_job("RemoteOK", j["id"], j.get("position"), f"{j.get('location') or 'Worldwide'} (remote)",
                                 j.get("url")), j.get("description"))
        job["company"] = f"{(j.get('company') or '?').strip()} (via Remote OK)"
        jobs.append(job)
    return jobs


def parse_himalayas(raw):
    data = json.loads(raw, strict=False)
    jobs = []
    for j in data.get("jobs", []):
        allowed = j.get("locationRestrictions") or []
        dach = [c for c in allowed if c.lower() in DACH]
        if not allowed:
            where = "Worldwide"
        elif dach:
            where = ", ".join(dach) + (" + more" if len(allowed) > len(dach) else "")
        else:
            where = ", ".join(allowed[:3]) + (" + more" if len(allowed) > 3 else "")
        url = j.get("guid") or j.get("applicationLink")
        job = with_text(make_job("Himalayas", url, j.get("title"), f"{where} (remote)", url),
                        j.get("description") or j.get("excerpt"))
        job["company"] = f"{j.get('companyName') or '?'} (via Himalayas)"
        jobs.append(job)
    return jobs


def fetch_remote_board(board):
    term = urllib.parse.quote(board.get("search", "android"))
    if board["type"] == "remotive":
        return parse_remotive(http_get(f"https://remotive.com/api/remote-jobs?search={term}&limit=100"))
    if board["type"] == "remoteok":
        return parse_remoteok(http_get(f"https://remoteok.com/api?tag={term}"))
    if board["type"] == "himalayas":
        jobs = []
        for page in (1, 2):
            jobs += parse_himalayas(http_get(f"https://himalayas.app/jobs/api/search?q={term}&page={page}"))
        return jobs
    raise ValueError(board["type"])


def parse_arbeitsagentur(raw):
    """Bundesagentur für Arbeit. In 2026 the API renamed its fields (v6):
    ergebnisliste / referenznummer / stellenangebotsTitel / firma / stellenlokationen.
    The old names (stellenangebote / refnr / titel / arbeitgeber / arbeitsort) still work too."""
    data = json.loads(raw)
    jobs = []
    for j in data.get("ergebnisliste") or data.get("stellenangebote") or []:
        ref = j.get("referenznummer") or j.get("refnr") or j.get("hashId")
        if not ref:
            continue
        title = (j.get("stellenangebotsTitel") or j.get("titel") or j.get("freieBezeichnung")
                 or j.get("hauptberuf") or j.get("beruf") or "")
        places = []
        for p in j.get("stellenlokationen") or []:
            a = (p or {}).get("adresse") or p or {}
            if a.get("ort"):
                places.append(f"{a['ort']}, {(a.get('land') or 'Deutschland').title()}")
        if not places:
            old = j.get("arbeitsort") or (j.get("arbeitsorte") or [{}])[0] or {}
            if old.get("ort"):
                places.append(f"{old['ort']}, {(old.get('land') or 'Deutschland').title()}")
        loc = " · ".join(dict.fromkeys(places)) or "Deutschland"
        url = j.get("externeUrl") or f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
        job = make_job("Arbeitsagentur", ref, title, loc, url)
        job["company"] = f"{j.get('firma') or j.get('arbeitgeber') or '?'} (via Arbeitsagentur)"
        jobs.append(job)
    return jobs


def fetch_arbeitsagentur(board):
    base = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
    params = urllib.parse.urlencode({
        "was": board.get("search", "Android"),
        "angebotsart": 1,             # 1 = normal job (no internships / Ausbildung)
        "veroeffentlichtseit": 7,     # published in the last 7 days
        "size": 100,
    })
    headers = {"X-API-Key": "jobboerse-jobsuche"}   # public key from the official docs
    last_error = None
    for path in ("/pc/v6/jobs", "/pc/v4/app/jobs"):  # v6 is the current API; v4 as a fallback
        try:
            req = urllib.request.Request(f"{base}{path}?{params}",
                                         headers={**headers, "User-Agent": "android-job-watch/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
            jobs = parse_arbeitsagentur(raw)
            if not jobs:
                print(f"   Arbeitsagentur {path}: 0 jobs, answer starts with: {raw[:200]}")
                last_error = RuntimeError("empty answer")
                continue
            return jobs
        except Exception as e:
            last_error = e
    if isinstance(last_error, RuntimeError):
        return []          # the API answered, there were just no jobs
    raise last_error


# ---------------------------------------------------------------------------
# 2b2. JobSpy: searches LinkedIn and Indeed directly (no login).
#      Faster than the alert emails, but those sites sometimes block it.
#      If that happens, the run just skips it and the emails are the backup.
# ---------------------------------------------------------------------------

JOBSPY_ID_PREFIX = {"linkedin": ("li-", "Linkedin"), "indeed": ("in-", "Indeed"), "google": ("go-", "Google")}


def _clean(value):
    """pandas gives NaN (a float) for empty cells; turn those into ''."""
    if value is None or (isinstance(value, float) and value != value):
        return ""
    return str(value)


def parse_jobspy_rows(site, rows):
    prefix, key_name = JOBSPY_ID_PREFIX.get(site, ("", site.capitalize()))
    jobs = []
    for r in rows:
        raw_id = _clean(r.get("id")) or _clean(r.get("job_url"))
        job_id = raw_id[len(prefix):] if prefix and raw_id.startswith(prefix) else raw_id
        loc = _clean(r.get("location"))
        if str(r.get("is_remote")).lower() == "true" and "remote" not in loc.lower():
            loc = f"{loc} (remote)".strip()
        # same key as the alert emails, so one job is never sent twice
        job = make_job(key_name, job_id, _clean(r.get("title")), loc, _clean(r.get("job_url")))
        job["company"] = f"{_clean(r.get('company')) or '?'} (via {key_name})"
        jobs.append(job)
    return jobs


def fetch_jobspy(site, board):
    from jobspy import scrape_jobs   # installed by the workflow (pip install python-jobspy)
    jobs = []
    for search in board.get("searches", [{"term": "Android", "location": "Germany"}]):
        kwargs = dict(
            site_name=[site],
            search_term=search["term"],
            location=search["location"],
            results_wanted=board.get("results_wanted", 50),
            hours_old=board.get("hours_old", 24),
            verbose=0,
        )
        if site == "indeed":
            kwargs["country_indeed"] = search.get("country_indeed", search["location"])
        df = scrape_jobs(**kwargs)
        jobs += parse_jobspy_rows(site, df.to_dict("records"))
    return jobs


# ---------------------------------------------------------------------------
# 2c. Job-alert emails (LinkedIn, StepStone, Indeed, ...)
#     These sites have no public feed and block scraping, so we read the alert
#     emails they send you. Needs GMAIL_USER + GMAIL_APP_PASSWORD.
# ---------------------------------------------------------------------------

EMAIL_PRESETS = {
    "linkedin":  {"from": "jobalerts-noreply@linkedin.com",
                  "link": r"https?://(?:[a-z]+\.)?linkedin\.com/(?:comm/)?jobs/view/(\d+)"},
    "stepstone": {"from": "stepstone",
                  "link": r"https?://www\.stepstone\.de/stellenangebote--[^\s\"'<>]*?--(\d+)-[^\s\"'<>]*?\.html"},
    "indeed":    {"from": "indeed",
                  "link": r"https?://[a-z.]*indeed\.com/[^\s\"'<>]*?jk=([0-9a-f]{16})"},
    "xing":      {"from": "xing",
                  "link": r"https?://www\.xing\.com/(?:m/)?jobs/[^\s\"'<>]*?-(\d{6,})"},
}


def clean_text(html_fragment):
    import html as htmllib
    import re
    text = re.sub(r"<[^>]+>", " ", html_fragment)
    return re.sub(r"\s+", " ", htmllib.unescape(text)).strip()


def parse_alert_email(site, html_body, link_pattern):
    """Find every job link in one alert email. The link's text is used as title."""
    import re
    jobs = {}
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html_body, re.S | re.I):
        href = m.group(1).replace("&amp;", "&")
        found = re.search(link_pattern, href)
        if not found:
            continue
        job_id = found.group(1)
        text = clean_text(m.group(2))
        old = jobs.get(job_id)
        # one job usually has several links (logo, title, button): keep the best text
        if old is None or (len(text) > len(old["title"]) and len(text) < 150):
            jobs[job_id] = make_job(site.capitalize(), job_id, text, "", found.group(0))
    # Plain-text emails: links without <a> tags
    for found in re.finditer(link_pattern, html_body):
        jobs.setdefault(found.group(1), make_job(site.capitalize(), found.group(1), "", "", found.group(0)))
    for j in jobs.values():
        j["title"] = j["title"] or "(open link for details)"
        j["company"] = f"{site.capitalize()} alert"
    return list(jobs.values())


def fetch_email_alerts(sites, days_back=2):
    import email
    import imaplib
    user = os.environ.get("GMAIL_USER")
    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not (user and app_password):
        raise RuntimeError("GMAIL_USER / GMAIL_APP_PASSWORD not set")

    since = (__import__("datetime").date.today()
             - __import__("datetime").timedelta(days=days_back)).strftime("%d-%b-%Y")
    results = {}
    with imaplib.IMAP4_SSL("imap.gmail.com") as imap:
        imap.login(user, app_password)
        # read-only: your emails stay unread. "All Mail" also finds alerts that a
        # Gmail filter moved out of the inbox; its name depends on Gmail's language.
        for folder in ('"[Gmail]/All Mail"', '"[Gmail]/Alle Nachrichten"', "INBOX"):
            if imap.select(folder, readonly=True)[0] == "OK":
                break
        for site in sites:
            preset = EMAIL_PRESETS[site]
            _, ids = imap.search(None, "FROM", f'"{preset["from"]}"', "SINCE", since)
            jobs = []
            for msg_id in ids[0].split():
                _, parts = imap.fetch(msg_id, "(RFC822)")
                msg = email.message_from_bytes(parts[0][1])
                for part in msg.walk():
                    if part.get_content_type() in ("text/html", "text/plain"):
                        body = part.get_payload(decode=True)
                        if body:
                            charset = part.get_content_charset() or "utf-8"
                            jobs += parse_alert_email(site, body.decode(charset, "replace"), preset["link"])
            results[site] = jobs
    return results


# ---------------------------------------------------------------------------
# 3. Filter: is this job interesting for me?
# ---------------------------------------------------------------------------

def is_match(job, filters):
    title = job["title"].lower()
    location = job["location"].lower()

    # whole words: "mobile" matches "Mobile Engineer", not "Automobile" or "mobiler"
    if not any(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9äöüß])", title)
               for word in filters["title_must_have_any"]):
        return False
    # whole words only, so "intern" does not block "international"
    if any(re.search(rf"\b{re.escape(word)}\b", title) for word in filters.get("title_must_not_have", [])):
        return False
    wanted_places = filters.get("location_must_have_any", [])
    if wanted_places and not any(place in location for place in wanted_places):
        # Plain "Remote" with no country at all is allowed. "Vietnam (remote)" is not.
        leftover = re.sub(r"\b(remote|anywhere|worldwide|home ?office|fully)\b|[()\-–,/|]", " ", location)
        if leftover.strip():
            return False
    return True


# ---------------------------------------------------------------------------
# 3b. Same job from two sources (e.g. SumUp's own page AND LinkedIn)
#     We compare company + title, ignoring things like "(m/w/d)" or "GmbH".
# ---------------------------------------------------------------------------

UNKNOWN_COMPANIES = {"", "?", "linkedin alert", "indeed alert", "stepstone alert", "xing alert"}
TITLE_NOISE = r"\((?:m|w|f|d|x|gn|all genders?|div|in|\*|/|\s|,)+\)|\b(?:m/w/d|f/m/d|m/f/d|w/m/d|all genders|gn)\b"
COMPANY_NOISE = r"\b(?:gmbh|ag|se|kg|ug|co|inc|ltd|llc|bv|sa|sas|plc|group|germany|deutschland)\b"


def fingerprint(job):
    company = re.sub(r"\s*\(via [^)]*\)\s*$", "", job["company"]).lower()
    company = re.sub(COMPANY_NOISE, " ", company)
    company = re.sub(r"[^a-z0-9äöüß]+", "", company)
    if company in UNKNOWN_COMPANIES or not company or company.endswith("alert"):
        return None          # alert emails don't tell us the company: can't compare safely
    title = re.sub(TITLE_NOISE, " ", job["title"].lower())
    title = re.sub(r"[^a-z0-9äöüß]+", " ", title).strip()
    return f"__fp__:{company}|{title}" if title else None


def title_fingerprint(job):
    """For alert emails (no company name): a specific title (4+ words) is enough to spot
    the same job we already got from the company's own page. Short titles are never compared."""
    title = re.sub(TITLE_NOISE, " ", job["title"].lower())
    words = re.sub(r"[^a-z0-9äöüß]+", " ", title).split()
    return "__tfp__:" + " ".join(words) if len(words) >= 4 else None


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

def merge_same_job(jobs):
    """Some companies post one job per country. Show it once, with all places."""
    merged = {}
    for j in jobs:
        k = (j["company"], " ".join(j["title"].lower().split()))
        if k in merged:
            m = merged[k]
            if j["location"] and j["location"] not in m["location"]:
                m["location"] = f"{m['location']} · {j['location']}" if m["location"] else j["location"]
        else:
            merged[k] = dict(j)
    return list(merged.values())


def format_message(new_jobs):
    new_jobs = merge_same_job(new_jobs)
    lines = [f"🤖 {len(new_jobs)} Android job(s):", ""]
    for j in new_jobs:
        lines.append(f"• {j['company']}: {j['title']}")
        if j["location"]:
            lines.append(f"  📍 {j['location']}")
        sl = assistant.score_line(j)
        if sl:
            lines.append("  " + sl)
        lines.append(f"  🔗 {j['url']}")
        lines.append("")
    return "\n".join(lines)


def send_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    # Telegram allows ~4000 characters per message, so send long lists in parts
    chunks, current = [], ""
    for block in text.split("\n\n"):
        if len(current) + len(block) > 3800:
            chunks.append(current)
            current = ""
        current += block + "\n\n"
    chunks.append(current)
    for chunk in chunks:
        if not chunk.strip():
            continue
        body = urllib.parse.urlencode({
            "chat_id": chat_id, "text": chunk[:4000], "disable_web_page_preview": "true",
        }).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=30)
    return True


EMAIL_NOTIFICATIONS = True   # set from config.json ("email_notifications")


def send_email(text, count):
    if not EMAIL_NOTIFICATIONS:
        return False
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


def notify(new_jobs, config=None, tracker=None):
    """Score the jobs, then send them. With tracking on, each job is its own
    Telegram message with buttons; email (if set up) still gets one list."""
    config = config or {}
    new_jobs = merge_same_job(new_jobs)
    if config.get("match_profile"):
        started = time.time()
        new_jobs = assistant.add_scores(new_jobs, config["match_profile"], http_get)
        print(f"Match score: read {len(new_jobs)} job pages in {time.time() - started:.0f}s")
    can_button = tracker is not None and os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")
    if not can_button:
        notify_text(format_message(new_jobs), len(new_jobs))
        return
    assistant.tg("sendMessage", chat_id=os.environ["TELEGRAM_CHAT_ID"],
                 text=f"🤖 {len(new_jobs)} Android job(s), best match first:")
    for j in new_jobs:
        assistant.send_job_with_buttons(j, tracker)
    try:
        send_email(format_message(new_jobs), len(new_jobs))
    except Exception as e:
        print(f"Notification error: {e}")
    print(format_message(new_jobs))


def notify_text(text, count=0):
    sent = False
    for sender in (lambda: send_telegram(text), lambda: send_email(text, count)):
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

def collect_sources(config):
    """Yield (source_name, list_of_jobs, apply_filters) for every source in config.
    A source that fails is skipped with a warning; the others still run."""
    for company in config.get("companies", []):
        yield company["name"], (lambda c=company: fetch_company(c)), True

    for board in config.get("job_boards", []):
        if board.get("enabled", True) is False:
            continue
        if board["type"] == "arbeitnow":
            yield "Arbeitnow", (lambda b=board: fetch_arbeitnow(b)), True
        elif board["type"] == "jobspy":
            # one source per site: if LinkedIn blocks us, Indeed still runs
            for site in board.get("sites", ["linkedin", "indeed"]):
                yield f"{site.capitalize()} (JobSpy)", (lambda s=site, b=board: fetch_jobspy(s, b)), True
        elif board["type"] in ("remotive", "remoteok", "himalayas"):
            names = {"remotive": "Remotive", "remoteok": "Remote OK", "himalayas": "Himalayas"}
            yield names[board["type"]], (lambda b=board: fetch_remote_board(b)), True
        elif board["type"] == "arbeitsagentur":
            yield "Arbeitsagentur", (lambda b=board: fetch_arbeitsagentur(b)), True

    alerts = config.get("email_alerts", {})
    if alerts.get("enabled") and alerts.get("sites"):
        if not (os.environ.get("GMAIL_USER") and os.environ.get("GMAIL_APP_PASSWORD")):
            print("ℹ️  Email alerts skipped: add GMAIL_USER and GMAIL_APP_PASSWORD secrets to use them.")
        else:
            try:
                by_site = fetch_email_alerts(alerts["sites"], alerts.get("days_back", 2))
            except Exception as e:
                print(f"⚠️  Email alerts: could not read Gmail ({e})")
                by_site = {}
            for site, jobs in by_site.items():
                # Emails have no location, so only the title rules are used.
                # (LinkedIn also mixes in "suggested" jobs, which the title check removes.)
                yield f"{site.capitalize()} emails", (lambda j=jobs: j), "title_only"


def main():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        config = json.load(f)

    global EMAIL_NOTIFICATIONS
    EMAIL_NOTIFICATIONS = config.get("email_notifications", True)

    # Your button taps and commands from Telegram (only when tracking is set up)
    tracker = assistant.load_tracker() if assistant.tracking_enabled() else None
    if tracker is not None:
        assistant.handle_updates(tracker, lambda job: assistant.make_cover_letter(job, config.get("cover_letter", {})))
    elif "--inbox" in sys.argv:
        print("ℹ️  Buttons are off: add the TRACKER_KEY secret to use them.")
    if "--inbox" in sys.argv:            # quick run: only answer buttons, don't look for jobs
        if tracker is not None:
            assistant.save_tracker(tracker)
        return

    seen = load_seen()
    # A copy of this repo (fork or template) brings the owner's seen_jobs.json along.
    # If that file belongs to another repo, start fresh, as on a first run.
    repo = os.environ.get("GITHUB_REPOSITORY")
    repo_marker = f"__repo__:{repo}" if repo else None
    if seen and repo_marker and any(k.startswith("__repo__:") for k in seen) and repo_marker not in seen:
        print("This seen_jobs.json came from another repo: starting fresh (no alerts this run).")
        seen = None
    first_run = seen is None
    seen = seen or set()
    filters = config["filters"]
    light_filters = {"title_must_have_any": [""],
                     "title_must_not_have": filters.get("title_must_not_have", []),
                     "location_must_have_any": []}

    matches, quiet_keys, ready_sources = [], set(), set()
    for name, fetch, apply_filters in collect_sources(config):
        started = time.time()
        try:
            jobs = fetch()
        except Exception as e:
            print(f"⚠️  {name}: could not fetch ({e}) [{time.time() - started:.0f}s]")
            continue
        took = f" [{time.time() - started:.0f}s]" if time.time() - started >= 5 else ""
        if apply_filters is True:
            rules = filters
        elif apply_filters == "title_only":
            rules = {**filters, "location_must_have_any": []}
        else:
            rules = light_filters
        found = [j for j in jobs if is_match(j, rules)]
        print(f"{name}: {len(jobs)} jobs checked, {len(found)} match{took}")
        if jobs and not found:
            print("   examples of titles seen: " + " | ".join(j["title"][:50] for j in jobs[:3]))

        # A source we have never checked before: save its current jobs quietly,
        # so adding a new source does not flood you with old jobs.
        marker = f"__source__:{name}"
        ready_sources.add(marker)
        if marker not in seen and "--alert-on-first-run" not in sys.argv:
            quiet_keys |= {j["key"] for j in found}
            if not first_run:
                print(f"   (new source: saved {len(found)} current jobs quietly)")
        matches += found

    # Same job can appear twice (e.g. SmartRecruiters "android" + "mobile" search)
    unique = {}
    for j in matches:
        unique.setdefault(j["key"], j)

    # Same job from two different sources: keep the first one. Company career
    # pages come first in the list, so their direct link wins over LinkedIn etc.
    known_fps = {fingerprint(j) for k, j in unique.items() if k in seen or k in quiet_keys} - {None}
    # titles of jobs whose company we know (to catch the same job in an alert email)
    known_titles = {title_fingerprint(j) for j in unique.values() if fingerprint(j)} - {None}
    new_jobs, run_fps = [], set()
    for k, j in unique.items():
        if k in seen or k in quiet_keys:
            continue
        fp = fingerprint(j)
        if fp and (fp in seen or fp in known_fps or fp in run_fps):
            continue
        if not fp:                                   # alert email: compare the title instead
            tfp = title_fingerprint(j)
            if tfp and (tfp in seen or tfp in known_titles or tfp in run_fps):
                continue
            if tfp:
                run_fps.add(tfp)
        if fp:
            run_fps.add(fp)
        new_jobs.append(j)

    if "--send-all-current" in sys.argv:
        # Manual button: send every job that matches right now, even ones sent before.
        if unique:
            shown, fps = [], set()
            titles = {title_fingerprint(j) for j in unique.values() if fingerprint(j)} - {None}
            for j in unique.values():
                fp = fingerprint(j)
                if fp and fp in fps:
                    continue
                if not fp and title_fingerprint(j) in titles:
                    continue                           # same job as one from the company's own page
                fps.add(fp)
                shown.append(j)
            notify(shown, config, tracker)
        else:
            notify_text("🤖 Job watch is running. No matching Android jobs are open right now.")
    elif first_run and "--alert-on-first-run" not in sys.argv:
        print(f"First run: saved {len(unique)} current matches. You will be alerted about NEW ones from now on.")
    elif new_jobs:
        notify(new_jobs, config, tracker)
    else:
        print("No new jobs.")

    all_fps = ({fingerprint(j) for j in unique.values()} |
               {title_fingerprint(j) for j in unique.values() if fingerprint(j)}) - {None}
    save_seen(seen | set(unique) | all_fps | ready_sources | ({repo_marker} if repo_marker else set()))
    if tracker is not None:
        assistant.save_tracker(tracker)


if __name__ == "__main__":
    main()
