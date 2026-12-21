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


class NewJobTests(unittest.TestCase):
    """Runs main() with fake data: first run stays quiet, second run alerts only the new job."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.orig_seen = jobwatch.SEEN_FILE
        jobwatch.SEEN_FILE = os.path.join(self.tmp, "seen.json")
        self.orig_fetch = jobwatch.fetch_company
        self.orig_notify = jobwatch.notify
        self.sent = []
        jobwatch.notify = lambda jobs: self.sent.append(jobs)

    def tearDown(self):
        jobwatch.SEEN_FILE = self.orig_seen
        jobwatch.fetch_company = self.orig_fetch
        jobwatch.notify = self.orig_notify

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
