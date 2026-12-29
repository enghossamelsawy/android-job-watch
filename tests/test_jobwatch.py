"""Offline tests: they use sample responses, so no internet is needed.
Run with:  python -m unittest discover tests
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import jobwatch  # noqa: E402

FILTERS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json")))["filters"]


class ParserTests(unittest.TestCase):
    def test_greenhouse(self):
        raw = json.dumps({"jobs": [{"id": 111, "title": "Senior Android Engineer",
                                    "location": {"name": "Berlin, Germany"},
                                    "absolute_url": "https://n26.com/jobs/111"}]})
        jobs = jobwatch.parse_greenhouse("N26", raw)
        self.assertEqual(jobs[0]["key"], "N26:111")
        self.assertEqual(jobs[0]["location"], "Berlin, Germany")

    def test_lever(self):
        raw = json.dumps([{"id": "abc", "text": "Android Developer", "workplaceType": "remote",
                           "categories": {"location": "Munich", "allLocations": ["Munich"]},
                           "hostedUrl": "https://jobs.lever.co/x/abc"}])
        job = jobwatch.parse_lever("X", raw)[0]
        self.assertEqual(job["location"], "Munich (remote)")

    def test_ashby(self):
        raw = json.dumps({"jobs": [{"id": "z1", "title": "Android Engineer", "location": "Berlin",
                                    "isRemote": False, "jobUrl": "https://jobs.ashbyhq.com/y/z1"}]})
        self.assertEqual(jobwatch.parse_ashby("Y", raw)[0]["url"], "https://jobs.ashbyhq.com/y/z1")

    def test_smartrecruiters(self):
        raw = json.dumps({"content": [{"id": "744", "name": "Senior Android Engineer",
                                       "location": {"fullLocation": "Berlin, Germany", "remote": False}}]})
        job = jobwatch.parse_smartrecruiters("Delivery Hero", raw, "DeliveryHero")
        self.assertEqual(job[0]["url"], "https://jobs.smartrecruiters.com/DeliveryHero/744")

    def test_personio(self):
        raw = ("<workzag-jobs><position><id>9</id><name>Android Developer (m/w/d)</name>"
               "<office>München</office></position></workzag-jobs>")
        job = jobwatch.parse_personio("Acme", raw, "acme")[0]
        self.assertEqual(job["url"], "https://acme.jobs.personio.de/job/9")


class NewHiringToolTests(unittest.TestCase):
    def test_workday(self):
        raw = json.dumps({"total": 2, "jobPostings": [
            {"title": "Senior Android Developer", "externalPath": "/job/Munich/Senior-Android-Developer_JR123",
             "locationsText": "Munich, Germany", "postedOn": "Posted Today"},
            {"title": "Android Engineer", "externalPath": "/job/x/Android-Engineer_JR9", "locationsText": "3 Locations"}]})
        a, b = jobwatch.parse_workday("ZEISS", raw, "https://zeissgroup.wd3.myworkdayjobs.com/External")
        self.assertEqual(a["key"], "ZEISS:Senior-Android-Developer_JR123")
        self.assertEqual(a["url"], "https://zeissgroup.wd3.myworkdayjobs.com/External/job/Munich/Senior-Android-Developer_JR123")
        self.assertEqual(b["location"], "")                       # "3 Locations" -> unknown
        self.assertTrue(jobwatch.is_match(a, FILTERS) and jobwatch.is_match(b, FILTERS))

    def test_workday_url_with_language_part(self):
        calls = []
        orig = jobwatch.http_post_json
        jobwatch.http_post_json = lambda url, payload: (calls.append(url), json.dumps({"jobPostings": []}))[1]
        try:
            jobwatch.fetch_company({"name": "X", "ats": "workday", "slug": "https://acme.wd5.myworkdayjobs.com/en-US/Careers"})
        finally:
            jobwatch.http_post_json = orig
        self.assertEqual(calls[0], "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/jobs")

    def test_recruitee(self):
        raw = json.dumps({"offers": [{"id": 77, "title": "Android Developer", "location": "Berlin, Germany",
                                      "remote": True, "careers_url": "https://circula.recruitee.com/o/android"}]})
        job = jobwatch.parse_recruitee("Circula", raw)[0]
        self.assertEqual(job["location"], "Berlin, Germany (remote)")
        self.assertEqual(job["url"], "https://circula.recruitee.com/o/android")

    def test_workable_combines_countries(self):
        base = {"title": "Senior Mobile Engineer iOS & Android (m/f/d)", "shortcode": "A3981964F7",
                "url": "https://apply.workable.com/j/A3981964F7", "telecommuting": False}
        raw = json.dumps({"name": "Hilo", "jobs": [
            dict(base, locations=[{"country": "Germany", "city": "Berlin"}]),
            dict(base, locations=[{"country": "Switzerland", "city": "Neuchâtel"}])]})
        jobs = jobwatch.parse_workable("Hilo", raw)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["location"], "Berlin, Germany · Neuchâtel, Switzerland")
        self.assertTrue(jobwatch.is_match(jobs[0], FILTERS))

    def test_teamtailor(self):
        raw = json.dumps({"items": [{"id": "uuid-1", "title": "Senior Android Developer (m/f/d)",
            "url": "https://appsfactory.teamtailor.com/jobs/8532903-senior-android-developer-m-f-d",
            "_jobposting": {"jobLocation": [{"address": {"addressLocality": "Leipzig", "addressCountry": "DE"}}]}},
            {"id": "uuid-2", "title": "Android Embedded Developer (m/f/d)",
             "url": "https://appsfactory.teamtailor.com/jobs/8532719-android-embedded-developer-m-f-d",
             "_jobposting": {"jobLocation": [{"address": {"addressLocality": "Zapopan", "addressCountry": "MX"}}]}}]})
        a, b = jobwatch.parse_teamtailor("Appsfactory", raw)
        self.assertEqual(a["key"], "Appsfactory:8532903")
        self.assertEqual(a["location"], "Leipzig, Germany")
        self.assertTrue(jobwatch.is_match(a, FILTERS))
        self.assertFalse(jobwatch.is_match(b, FILTERS))            # Mexico


class RemoteBoardTests(unittest.TestCase):
    def test_remotive(self):
        raw = json.dumps({"0-legal-notice": "x", "jobs": [
            {"id": 1, "url": "https://remotive.com/remote-jobs/x/android-1", "title": "Senior Android Engineer",
             "company_name": "Acme", "candidate_required_location": "Europe"},
            {"id": 2, "url": "u", "title": "Android Engineer", "company_name": "B", "candidate_required_location": "USA"}]})
        a, b = jobwatch.parse_remotive(raw)
        self.assertEqual(a["location"], "Europe (remote)")
        self.assertTrue(jobwatch.is_match(a, FILTERS))
        self.assertFalse(jobwatch.is_match(b, FILTERS))     # USA only

    def test_remoteok_skips_terms_notice(self):
        raw = json.dumps([{"last_updated": 1, "legal": "API Terms of Service ..."},
                          {"id": "1135486", "position": "Android Developer", "company": "Bjak ", "location": "Austria",
                           "url": "https://remoteOK.com/remote-jobs/remote-android-developer-bjak-1135486"}])
        jobs = jobwatch.parse_remoteok(raw)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "Bjak (via Remote OK)")
        self.assertTrue(jobwatch.is_match(jobs[0], FILTERS))

    def test_himalayas_countries(self):
        raw = json.dumps({"jobs": [
            {"title": "Android Engineer", "companyName": "A", "guid": "https://himalayas.app/companies/a/jobs/1",
             "locationRestrictions": ["Albania", "Austria", "Germany", "Spain"]},
            {"title": "Android Engineer", "companyName": "B", "guid": "https://himalayas.app/companies/b/jobs/2",
             "locationRestrictions": ["United States", "Canada"]},
            {"title": "Android Engineer", "companyName": "C", "guid": "https://himalayas.app/companies/c/jobs/3",
             "locationRestrictions": []}]})
        a, b, c = jobwatch.parse_himalayas(raw)
        self.assertEqual(a["location"], "Austria, Germany + more (remote)")
        self.assertTrue(jobwatch.is_match(a, FILTERS))
        self.assertFalse(jobwatch.is_match(b, FILTERS))     # not open to DACH
        self.assertTrue(jobwatch.is_match(c, FILTERS))      # worldwide


class DescriptionTests(unittest.TestCase):
    def test_greenhouse_content_is_kept(self):
        raw = json.dumps({"jobs": [{"id": 1, "title": "Android Engineer", "location": {"name": "Berlin"},
                                    "absolute_url": "u", "content": "&lt;p&gt;Kotlin and &lt;b&gt;Jetpack Compose&lt;/b&gt;&lt;/p&gt;"}]})
        self.assertEqual(jobwatch.parse_greenhouse("TR", raw)[0]["text"], "Kotlin and Jetpack Compose")

    def test_ashby_description_is_kept(self):
        raw = json.dumps({"jobs": [{"id": "x", "title": "Senior Android Engineer", "location": "Berlin",
                                    "jobUrl": "u", "descriptionPlain": "We use Kotlin, Compose and Coroutines."}]})
        self.assertIn("Coroutines", jobwatch.parse_ashby("voize", raw)[0]["text"])

    def test_personio_description_is_kept(self):
        raw = ("<workzag-jobs><position><id>9</id><name>Android Developer</name><office>Karlsruhe</office>"
               "<jobDescriptions><jobDescription><name>Profile</name><value><![CDATA[<li>Kotlin</li><li>Hilt</li>]]>"
               "</value></jobDescription></jobDescriptions></position></workzag-jobs>")
        self.assertIn("Hilt", jobwatch.parse_personio("Chrono24", raw, "chrono24")[0]["text"])

    def test_linkedin_email_link_is_rewritten_for_reading(self):
        seen = []
        assistant_mod = jobwatch.assistant
        assistant_mod.fetch_job_text("https://www.linkedin.com/comm/jobs/view/4505288080/?trackingId=x",
                                     lambda u: seen.append(u) or "")
        self.assertEqual(seen, ["https://www.linkedin.com/jobs/view/4505288080"])


class BoardTests(unittest.TestCase):
    def test_arbeitnow(self):
        raw = json.dumps({"data": [
            {"slug": "android-dev-123", "company_name": "Acme", "title": "Senior Android Developer (m/w/d)",
             "remote": False, "url": "https://www.arbeitnow.com/jobs/companies/acme/android-dev-123",
             "location": "Stuttgart", "created_at": 1797846015},
            {"slug": "nl-1", "company_name": "NL Co", "title": "Android Developer", "remote": False,
             "url": "https://www.arbeitnow.nl/jobs/companies/nl/nl-1", "location": "Amsterdam"}]})
        jobs = jobwatch.parse_arbeitnow(raw)
        self.assertEqual(jobs[0]["company"], "Acme (via Arbeitnow)")
        self.assertTrue(jobwatch.is_match(jobs[0], FILTERS))       # Stuttgart, Germany
        self.assertFalse(jobwatch.is_match(jobs[1], FILTERS))      # Amsterdam

    def test_arbeitsagentur_v6_format(self):
        raw = json.dumps({"ergebnisliste": [
            {"referenznummer": "12265-534367_JB5328019-S", "stellenangebotsTitel": "Android Entwickler Mobile (m/w/d)",
             "firma": "FERCHAU GmbH", "stellenlokationen": [{"adresse": {"ort": "Frankfurt am Main", "plz": "60311",
             "region": "HESSEN", "land": "DEUTSCHLAND"}}]},
            {"referenznummer": "11949-1-S", "stellenangebotsTitel": "Senior Android Developer", "firma": "AT GmbH",
             "stellenlokationen": [{"adresse": {"ort": "Linz", "land": "OESTERREICH"}}]}]})
        a, b = jobwatch.parse_arbeitsagentur(raw)
        self.assertEqual(a["title"], "Android Entwickler Mobile (m/w/d)")
        self.assertEqual(a["location"], "Frankfurt am Main, Deutschland")
        self.assertEqual(a["company"], "FERCHAU GmbH (via Arbeitsagentur)")
        self.assertEqual(a["url"], "https://www.arbeitsagentur.de/jobsuche/jobdetail/12265-534367_JB5328019-S")
        self.assertTrue(jobwatch.is_match(a, FILTERS))
        self.assertTrue(jobwatch.is_match(b, FILTERS))   # Austria is accepted too

    def test_arbeitsagentur_old_and_new_field_names(self):
        old = json.dumps({"stellenangebote": [{"refnr": "10000-1-S", "titel": "Android Entwickler (m/w/d)",
                          "arbeitgeber": "Firma GmbH", "arbeitsort": {"ort": "München", "land": "Deutschland"}}]})
        new = json.dumps({"stellenangebote": [{"referenznummer": "10000-2-S", "titel": "Kotlin Developer",
                          "arbeitgeber": "X AG", "arbeitsorte": [{"ort": "Berlin"}]}]})
        a = jobwatch.parse_arbeitsagentur(old)[0]
        b = jobwatch.parse_arbeitsagentur(new)[0]
        self.assertEqual(a["url"], "https://www.arbeitsagentur.de/jobsuche/jobdetail/10000-1-S")
        self.assertEqual(b["location"], "Berlin, Deutschland")
        self.assertTrue(jobwatch.is_match(a, FILTERS) and jobwatch.is_match(b, FILTERS))


class EmailAlertTests(unittest.TestCase):
    def test_linkedin_alert(self):
        html = """
        <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc&amp;refId=x"><img src="logo"></a>
        <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc">Senior Android Engineer</a>
        <a href="https://www.linkedin.com/comm/jobs/view/4099999999/?x=1">Android Developer - Kotlin</a>
        <a href="https://www.linkedin.com/comm/jobs/search/?keywords=android">See all jobs</a>
        """
        p = jobwatch.EMAIL_PRESETS["linkedin"]["link"]
        jobs = {j["key"]: j for j in jobwatch.parse_alert_email("linkedin", html, p)}
        self.assertEqual(set(jobs), {"Linkedin:4012345678", "Linkedin:4099999999"})
        self.assertEqual(jobs["Linkedin:4012345678"]["title"], "Senior Android Engineer")

    def test_stepstone_and_indeed_links(self):
        st = '<a href="https://www.stepstone.de/stellenangebote--Android-Developer-Muenchen-Firma--12345678-inline.html?x=1">Android Developer</a>'
        ind = '<a href="https://de.indeed.com/rc/clk?jk=0123456789abcdef&amp;from=ja">Android Entwickler</a>'
        self.assertEqual(jobwatch.parse_alert_email("stepstone", st, jobwatch.EMAIL_PRESETS["stepstone"]["link"])[0]["key"], "Stepstone:12345678")
        self.assertEqual(jobwatch.parse_alert_email("indeed", ind, jobwatch.EMAIL_PRESETS["indeed"]["link"])[0]["key"], "Indeed:0123456789abcdef")


class JobSpyTests(unittest.TestCase):
    def test_rows_get_same_keys_as_alert_emails(self):
        rows = [{"id": "li-4503958207", "job_url": "https://www.linkedin.com/jobs/view/4503958207",
                 "title": "Android Engineer", "company": "Acme", "location": "Munich, Bavaria, Germany", "is_remote": True},
                {"id": "in-54803ee6fd78d375", "job_url": "https://de.indeed.com/viewjob?jk=54803ee6fd78d375",
                 "title": "Android Developer", "company": float("nan"), "location": "Berlin, Germany", "is_remote": float("nan")}]
        li = jobwatch.parse_jobspy_rows("linkedin", rows[:1])[0]
        ind = jobwatch.parse_jobspy_rows("indeed", rows[1:])[0]
        self.assertEqual(li["key"], "Linkedin:4503958207")          # same as the LinkedIn email key
        self.assertEqual(li["location"], "Munich, Bavaria, Germany (remote)")
        self.assertEqual(ind["key"], "Indeed:54803ee6fd78d375")      # same as the Indeed email key
        self.assertEqual(ind["company"], "? (via Indeed)")           # empty company does not crash

    def test_google_rows(self):
        rows = [{"id": "go-abc123", "job_url": "https://www.stepstone.de/stellenangebote--x--1.html",
                 "title": "Android Developer (m/w/d)", "company": "Acme", "location": "München, Bayern, Germany"}]
        job = jobwatch.parse_jobspy_rows("google", rows)[0]
        self.assertEqual(job["key"], "Google:abc123")
        self.assertEqual(job["company"], "Acme (via Google)")

    def test_one_blocked_site_does_not_stop_the_others(self):
        board = {"type": "jobspy", "sites": ["linkedin", "indeed"], "searches": [{"term": "Android", "location": "Germany"}]}
        names = [n for n, _, _ in jobwatch.collect_sources({"companies": [], "job_boards": [board]})]
        self.assertEqual(names, ["Linkedin (JobSpy)", "Indeed (JobSpy)"])


class MessageTests(unittest.TestCase):
    def test_same_job_in_two_countries_is_one_line(self):
        a = jobwatch.make_job("Doit", "1", "Android Developer - AI Finance Agent", "Germany (remote)", "u1")
        b = jobwatch.make_job("Doit", "2", "Android Developer - AI Finance Agent", "Austria (remote)", "u2")
        text = jobwatch.format_message([a, b])
        self.assertIn("1 Android job(s)", text)
        self.assertIn("Germany (remote) · Austria (remote)", text)


class EmailFilterTests(unittest.TestCase):
    def test_linkedin_suggestions_are_removed(self):
        rules = {**FILTERS, "location_must_have_any": []}
        mk = lambda t: jobwatch.make_job("Linkedin", 1, t, "", "u")
        for t in ["Software Engineer", "Software Developer Java / Spring Boot", "(open link for details)"]:
            self.assertFalse(jobwatch.is_match(mk(t), rules), t)
        for t in ["Android Engineer - 100% Remote", "Software Engineer Mobile Application  Android (m/w/d)",
                  "Android Entwickler* #11264", "Senior Mobile Engineer"]:
            self.assertTrue(jobwatch.is_match(mk(t), rules), t)


class FilterTests(unittest.TestCase):
    def job(self, title, location):
        return jobwatch.make_job("C", 1, title, location, "")

    def test_matches(self):
        self.assertTrue(jobwatch.is_match(self.job("Senior Android Engineer", "Munich, Germany"), FILTERS))
        self.assertTrue(jobwatch.is_match(self.job("Android Developer (m/w/d)", "München"), FILTERS))
        self.assertTrue(jobwatch.is_match(self.job("Senior Mobile Engineer", "Remote - Europe"), FILTERS))

    def test_rejects(self):
        self.assertFalse(jobwatch.is_match(self.job("Backend Engineer", "Berlin"), FILTERS))
        self.assertFalse(jobwatch.is_match(self.job("Android Engineer", "Singapore"), FILTERS))
        self.assertFalse(jobwatch.is_match(self.job("Werkstudent Android", "Berlin"), FILTERS))
        self.assertFalse(jobwatch.is_match(self.job("Android Intern", "Berlin"), FILTERS))

    def test_real_examples_from_first_send_all(self):
        keep = [("Android Developer - AI Finance Agent", "Germany (remote)"),
                ("Senior Software Engineer Android (Kotlin) (F/M/D)", "Munich Hybrid (NavVis GmbH)"),
                ("Senior Android Engineer - Kotlin (m/f/d)", "Berlin (remote)"),
                ("Senior Android Engineer", "Remote")]
        drop = [("Android Software Engineer - AI Neobank App", "United States (remote)"),
                ("Senior Android Engineer - Poland (m/f/d)", "Krakow, Poland (remote)"),
                ("Product Manager – Android Ecosystem & Partnership", "Munich Office"),
                ("Freelance Senior Backend Engineer - Kotlin (m/f/d)", "Berlin (remote)"),
                ("PHP Entwickler (gn) für ein modernes MDM (iOS & Android)", "Remote"),
                ("Mobile Engineer, React Native (m/w/d)", "Remote")]
        for t, l in keep:
            self.assertTrue(jobwatch.is_match(self.job(t, l), FILTERS), (t, l))
        for t, l in drop:
            self.assertFalse(jobwatch.is_match(self.job(t, l), FILTERS), (t, l))

    def test_all_levels_and_mobile_titles_pass(self):
        for title in ["Junior Android Developer", "Android Developer", "Mid Android Developer (m/w/d)",
                      "Mobile Engineer (iOS/Android)", "Senior Mobile Developer", "App-Entwickler (m/w/d)",
                      "Software Engineer Mobile"]:
            self.assertTrue(jobwatch.is_match(self.job(title, "Berlin"), FILTERS), title)
        for title in ["Werkstudent Android", "Android Intern", "Mobile Sales Manager", "Product Manager Mobile",
                      "Automobile Engineer", "Mobile Device Management Administrator"]:
            self.assertFalse(jobwatch.is_match(self.job(title, "Berlin"), FILTERS), title)

    def test_real_examples_from_second_send_all(self):
        drop = [("Graduate Specialist Program (Trainee) - Research & Development mit Schwerpunkt Entwicklung mobiler Arbeitsmaschinen", "Elchingen, BY, Germany"),
                ("Staff Mobile Engineer - Session Replay | US | Remote", "")]
        for t, l in drop:
            self.assertFalse(jobwatch.is_match(self.job(t, l), {**FILTERS, "location_must_have_any": []}), t)
        self.assertTrue(jobwatch.is_match(self.job("Software Developer, Mobile Apps (m/w/d)", "Innsbruck, T, Austria"), FILTERS))

    def test_intern_does_not_block_international(self):
        self.assertTrue(jobwatch.is_match(self.job("Android Engineer - International Payments", "Berlin"), FILTERS))


class NewJobTests(unittest.TestCase):
    """Runs main() with fake data: first run stays quiet, second run alerts only the new job."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.orig_seen = jobwatch.SEEN_FILE
        jobwatch.SEEN_FILE = os.path.join(self.tmp, "seen.json")
        self.orig_fetch = jobwatch.fetch_company
        self.orig_notify = jobwatch.notify
        self.orig_boards = (jobwatch.fetch_arbeitnow, jobwatch.fetch_arbeitsagentur)
        self.sent = []
        jobwatch.notify = lambda jobs, *a: self.sent.append(jobs)
        self.board_jobs = []
        jobwatch.fetch_arbeitnow = lambda b: self.board_jobs
        jobwatch.fetch_arbeitsagentur = lambda b: []
        self.orig_jobspy = jobwatch.fetch_jobspy
        jobwatch.fetch_jobspy = lambda site, b: []
        self.orig_remote = jobwatch.fetch_remote_board
        jobwatch.fetch_remote_board = lambda b: []
        os.environ.pop("GMAIL_USER", None)

    def tearDown(self):
        jobwatch.SEEN_FILE = self.orig_seen
        jobwatch.fetch_company = self.orig_fetch
        jobwatch.notify = self.orig_notify
        jobwatch.fetch_arbeitnow, jobwatch.fetch_arbeitsagentur = self.orig_boards
        jobwatch.fetch_jobspy = self.orig_jobspy
        jobwatch.fetch_remote_board = self.orig_remote

    def test_same_job_from_two_sources_is_sent_once(self):
        old = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        direct = jobwatch.make_job("SumUp", 2, "Senior Android Engineer - KMP", "Berlin, Germany", "sumup.com/x")
        via_li = jobwatch.make_job("Linkedin", 99, "Senior Android Engineer – KMP (m/f/d)", "Berlin", "linkedin/99")
        via_li["company"] = "SumUp GmbH (via Linkedin)"
        jobwatch.fetch_company = lambda c: [old]
        jobwatch.main()                                   # first run
        jobwatch.fetch_company = lambda c: [old, direct]
        self.board_jobs = [via_li]                        # LinkedIn copy arrives in the same run
        jobwatch.main()
        self.assertEqual([j["key"] for j in self.sent[0]], ["SumUp:2"])   # only the direct link
        self.sent.clear()
        jobwatch.fetch_company = lambda c: [old]          # next day: only LinkedIn still lists it
        via_li2 = dict(via_li, key="Linkedin:100")
        self.board_jobs = [via_li2]
        jobwatch.main()
        self.assertEqual(self.sent, [])                   # recognized as the same job

    def test_alert_email_copy_of_company_job_is_skipped(self):
        old = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        navvis = jobwatch.make_job("NavVis", 5, "Senior Software Engineer Android (Kotlin) (F/M/D)", "Munich", "gh")
        mail = jobwatch.make_job("Linkedin", 77, "Senior Software Engineer Android (Kotlin) (F/M/D)", "", "li")
        mail["company"] = "Linkedin alert"
        short = jobwatch.make_job("Linkedin", 78, "Android Developer", "", "li2")
        short["company"] = "Linkedin alert"
        jobwatch.fetch_company = lambda c: [old]
        jobwatch.main()                                   # first run
        jobwatch.fetch_company = lambda c: [old, navvis]
        self.board_jobs = [mail, short]
        jobwatch.main()
        keys = [j["key"] for j in self.sent[0]]
        self.assertIn("NavVis:5", keys)
        self.assertNotIn("Linkedin:77", keys)             # same specific title: skipped
        self.assertIn("Linkedin:78", keys)                # short title: never merged

    def test_different_jobs_are_not_merged(self):
        a = jobwatch.make_job("Linkedin", 1, "Android Developer", "", "u")
        a["company"] = "Linkedin alert"
        self.assertIsNone(jobwatch.fingerprint(a))         # unknown company: never merged
        b = jobwatch.make_job("SumUp", 1, "Senior Android Engineer - Hardware", "", "u")
        c = jobwatch.make_job("SumUp", 2, "Senior Android Engineer - KMP", "", "u")
        self.assertNotEqual(jobwatch.fingerprint(b), jobwatch.fingerprint(c))

    def test_copied_repo_starts_fresh(self):
        a = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        b = jobwatch.make_job("N26", 2, "Senior Android Engineer", "Berlin", "u2")
        jobwatch.fetch_company = lambda c: [a]
        os.environ["GITHUB_REPOSITORY"] = "owner/android-job-watch"
        try:
            jobwatch.main()                                  # owner's run, saves owner marker
            jobwatch.fetch_company = lambda c: [a, b]
            os.environ["GITHUB_REPOSITORY"] = "someone/android-job-watch"
            jobwatch.main()                                  # the copy: quiet first run, no flood
            self.assertEqual(self.sent, [])
            jobwatch.fetch_company = lambda c: [a, b, jobwatch.make_job("N26", 3, "Android Dev", "Berlin", "u3")]
            jobwatch.main()                                  # then only really new jobs
            self.assertEqual([j["key"] for j in self.sent[0]], ["N26:3"])
        finally:
            os.environ.pop("GITHUB_REPOSITORY", None)

    def test_send_all_current_button(self):
        a = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        jobwatch.fetch_company = lambda c: [a]
        jobwatch.main()                                   # first run: quiet
        self.assertEqual(self.sent, [])
        sys.argv.append("--send-all-current")
        try:
            jobwatch.main()                               # button: sends the already-seen job
        finally:
            sys.argv.remove("--send-all-current")
        self.assertEqual([j["key"] for j in self.sent[0]], ["N26:1"])

    def test_long_telegram_message_is_split(self):
        calls = []
        orig = jobwatch.urllib.request.urlopen
        jobwatch.urllib.request.urlopen = lambda url, body=None, timeout=0: calls.append(body)
        os.environ.update(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
        try:
            jobs = [jobwatch.make_job("C", i, f"Senior Android Engineer {i} " * 3, "Berlin", "https://x/" + "y" * 60)
                    for i in range(60)]
            jobwatch.send_telegram(jobwatch.format_message(jobs))
        finally:
            jobwatch.urllib.request.urlopen = orig
            os.environ.pop("TELEGRAM_BOT_TOKEN"); os.environ.pop("TELEGRAM_CHAT_ID")
        self.assertGreater(len(calls), 1)
        self.assertTrue(all(len(c) < 12000 for c in calls))

    def test_new_source_is_added_quietly(self):
        old = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        jobwatch.fetch_company = lambda c: [old]
        jobwatch.main()                                   # first run
        # Simulate: Arbeitnow was added to config later (remove its marker)
        seen = set(json.load(open(jobwatch.SEEN_FILE))) - {"__source__:Arbeitnow"}
        json.dump(sorted(seen), open(jobwatch.SEEN_FILE, "w"))
        self.board_jobs = [jobwatch.make_job("Arbeitnow", "x1", "Android Dev", "Munich, Germany", "u")]
        jobwatch.main()                                   # new source: quiet
        self.assertEqual(self.sent, [])
        self.board_jobs.append(jobwatch.make_job("Arbeitnow", "x2", "Senior Android Dev", "Berlin, Germany", "u"))
        jobwatch.main()                                   # now a real new job: alert
        self.assertEqual([j["key"] for j in self.sent[0]], ["Arbeitnow:x2"])

    def test_only_new_jobs_are_sent(self):
        old = jobwatch.make_job("N26", 1, "Android Engineer", "Berlin", "u1")
        new = jobwatch.make_job("N26", 2, "Senior Android Engineer", "Berlin", "u2")

        jobwatch.fetch_company = lambda c: [old]
        jobwatch.main()                      # first run: no alert
        self.assertEqual(self.sent, [])

        jobwatch.fetch_company = lambda c: [old, new]
        jobwatch.main()                      # second run: only the new one
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.sent[0]), 1)
        self.assertEqual(self.sent[0][0]["key"], "N26:2")

        self.sent.clear()
        jobwatch.main()                      # third run: nothing new
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
