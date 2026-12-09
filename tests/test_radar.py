"""Offline tests: python -m unittest discover tests"""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from jobradar import filters, pipeline, sources
from jobradar.filters import Filters, min_years

NOW = int(time.time())
CFG = pipeline.load_config(os.path.join(os.path.dirname(__file__), "..", "config.toml"))


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ts))


GH_LIST = {"jobs": [
    {"id": 111, "title": "Software Engineer, New Grad", "location": {"name": "San Francisco, CA"},
     "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/111", "updated_at": iso(NOW - 3600),
     "first_published": iso(NOW - 7200)},
    {"id": 112, "title": "Senior Software Engineer", "location": {"name": "Remote"},
     "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/112", "updated_at": iso(NOW)},
    {"id": 113, "title": "Backend Engineer", "location": {"name": "London, UK"},
     "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/113", "updated_at": iso(NOW)},
    {"id": 114, "title": "Backend Engineer", "location": {"name": "New York, NY"},
     "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/114", "updated_at": iso(NOW)},
]}
GH_DETAIL = {
    111: {"content": "&lt;p&gt;We want 0-2 years of experience building backend services in Python.&lt;/p&gt;"},
    114: {"content": "&lt;p&gt;Acme has been around for over 20 years.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;5+ years of professional software experience&lt;/li&gt;&lt;/ul&gt;"},
}
LEVER = [{"id": "aaaaaaaa-1111-2222-3333-444444444444", "text": "Software Engineer I",
          "categories": {"location": "Austin, TX", "commitment": "Full-time", "team": "Platform"},
          "createdAt": (NOW - 3600) * 1000, "hostedUrl": "https://jobs.lever.co/beta/aaaaaaaa-1111-2222-3333-444444444444",
          "descriptionPlain": "Build APIs with Node and Express. Must be a U.S. citizen with an active security clearance.",
          "lists": [{"text": "Requirements", "content": "<li>1+ years of experience</li>"}]},
         {"id": "bbbbbbbb-1111-2222-3333-444444444444", "text": "Software Engineering Intern",
          "categories": {"location": "Austin, TX", "commitment": "Intern"}, "createdAt": NOW * 1000,
          "hostedUrl": "x", "descriptionPlain": ""}]
ASHBY = {"jobs": [
    {"id": "c1", "title": "Machine Learning Engineer", "location": "Remote", "isRemote": True,
     "publishedAt": iso(NOW - 600), "jobUrl": "https://jobs.ashbyhq.com/gamma/c1",
     "descriptionPlain": "Two or more years of industry experience with PyTorch.", "isListed": True},
    {"id": "c2", "title": "Software Engineer", "location": "Toronto, Canada", "publishedAt": iso(NOW),
     "jobUrl": "https://jobs.ashbyhq.com/gamma/c2", "descriptionPlain": "", "isListed": True},
]}


def fake_http(url, **kw):
    if "greenhouse.io/v1/boards/acme/jobs/" in url:
        return GH_DETAIL[int(url.rsplit("/", 1)[1])]
    if "greenhouse.io/v1/boards/acme/jobs" in url:
        return GH_LIST
    if "lever.co/v0/postings/beta" in url:
        return LEVER
    if "ashbyhq.com/posting-api/job-board/gamma" in url:
        return ASHBY
    if "raw.githubusercontent.com" in url:
        return [{"id": "s1", "company_name": "Acme", "title": "Software Engineer, New Grad", "active": True,
                 "is_visible": True, "category": "Software", "date_posted": NOW - 7200,
                 "url": "https://job-boards.greenhouse.io/acme/jobs/111", "locations": ["San Francisco, CA"],
                 "sponsorship": "Does Not Offer Sponsorship"},
                {"id": "s2", "company_name": "Delta", "title": "Associate Software Developer", "active": True,
                 "is_visible": True, "category": "Software", "date_posted": NOW - 3600,
                 "url": "https://delta.wd1.myworkdayjobs.com/x/job/123", "locations": ["Chicago, IL"],
                 "sponsorship": "Other"},
                {"id": "s3", "company_name": "Beta", "title": "SWE", "active": True, "is_visible": True,
                 "category": "Software", "date_posted": NOW, "url": "https://jobs.lever.co/beta/zzz",
                 "locations": ["Austin, TX"], "sponsorship": "Other"}]
    return None


class T(unittest.TestCase):
    def test_parse_ats_url(self):
        p = sources.parse_ats_url
        self.assertEqual(p("https://job-boards.greenhouse.io/2k/jobs/7659495003"), ("greenhouse", "2k", "7659495003"))
        self.assertEqual(p("https://boards.greenhouse.io/embed/job_app?for=stripe&token=123"), ("greenhouse", "stripe", "123"))
        self.assertEqual(p("https://jobs.lever.co/CesiumAstro/ebd5004f-aaa5-4e9c-b5db-d17a406eb182/apply")[:2], ("lever", "cesiumastro"))
        self.assertEqual(p("https://jobs.ashbyhq.com/jerry.ai/ae391882-ae86-495d-84a2-90f35b0e806d/application")[:2], ("ashby", "jerry.ai"))
        self.assertIsNone(p("https://jobs.ashbyhq.com/f7d8749a-72d6-407c-bf98-292ea630c73a/x"))
        self.assertIsNone(p("https://careers-ice.icims.com/jobs/14039/job"))

    def test_min_years(self):
        self.assertEqual(min_years("0-2 years of experience"), None)  # 0 ignored -> no hard minimum
        self.assertEqual(min_years("3+ years of professional experience"), 3)
        self.assertEqual(min_years("Requires 5+ years software engineering experience; 2+ years with Go"), 2)
        self.assertEqual(min_years("Two or more years of industry experience"), 2)
        self.assertEqual(min_years("Founded over 20 years ago. 1+ year of experience."), 1)
        self.assertIsNone(min_years("Great benefits and a 401k."))

    def test_title_location(self):
        f = Filters(CFG["filters"])
        for t in ["Software Engineer, New Grad", "Backend Engineer", "Software Engineer I", "ML Engineer",
                  "Associate Software Developer", "Software Engineer - Early Career"]:
            self.assertTrue(f.title_ok(t), t)
        for t in ["Senior Software Engineer", "Software Engineer II", "Staff Backend Engineer",
                  "Software Engineering Intern", "Engineering Manager", "Sr. SWE", "Solutions Engineer",
                  "Software Engineer 2"]:
            self.assertFalse(f.title_ok(t), t)
        for loc in ["San Francisco, CA", "Remote", "Remote - US", "New York; London", "Chicago, IL", ""]:
            self.assertTrue(f.location_ok(loc), loc)
        for loc in ["London, UK", "Toronto, Canada", "Remote - Europe", "Bengaluru"]:
            self.assertFalse(f.location_ok(loc), loc)

    def test_pipeline_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(CFG)
            cfg_path = os.path.join(d, "config.toml")
            comp = os.path.join(d, "companies.toml")
            open(comp, "w").write('greenhouse=["acme"]\nlever=["beta"]\nashby=["gamma"]\n')
            src = open(os.path.join(os.path.dirname(__file__), "..", "config.toml")).read()
            src = src.replace('extra_companies_file = "companies.toml"', f'extra_companies_file = "{comp}"')
            src = src.replace('resume_file = "profile/resume.md"', f'resume_file = "{d}/r.md"')
            open(cfg_path, "w").write(src)
            open(f"{d}/r.md", "w").write("Python Node Express MySQL backend PyTorch")
            db = os.path.join(d, "jobs.db")
            cwd = os.getcwd(); os.chdir(d)
            try:
                with mock.patch.object(sources, "http_json", side_effect=fake_http), \
                     mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "DISCORD_WEBHOOK_URL": "", "SLACK_WEBHOOK_URL": ""}):
                    rows = pipeline.run(cfg_path, db)
                    from jobradar.store import Store
                    st = {r["key"]: r["stage"] for r in Store(db).db.execute("SELECT key, stage FROM jobs")}
                    keys = [r["key"] for r in rows]
                    # second run: nothing new
                    rows2 = pipeline.run(cfg_path, db)
            finally:
                os.chdir(cwd)
        self.assertEqual(st["greenhouse:acme:112"], "filtered:title")
        self.assertEqual(st["greenhouse:acme:113"], "filtered:location")
        self.assertEqual(st["greenhouse:acme:114"], "filtered:experience")
        self.assertEqual(st["ashby:gamma:c2"], "filtered:location")
        self.assertIn("greenhouse:acme:111", keys)          # deduped with the Simplify copy
        self.assertNotIn("simplify:s1", st)
        self.assertIn("simplify:s2", st)                     # Workday job only visible via Simplify
        self.assertNotIn("lever:beta:bbbbbbbb-1111-2222-3333-444444444444", st)  # intern dropped at source
        self.assertEqual(rows2, [])


if __name__ == "__main__":
    unittest.main()
