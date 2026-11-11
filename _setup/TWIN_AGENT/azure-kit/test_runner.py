import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from runner import LocalStore, Tools, rate_limit_retry_delay
from schedule_entrypoint import is_scheduled_time


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.memory = LocalStore(root / "memory")
        self.outputs = LocalStore(root / "outputs")
        self.tools = Tools(self.memory, self.outputs, root / "work")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_memory_files_are_append_only(self):
        path = "baseline/SE/cosmetics_personal_care/v001.json"
        content = json.dumps({
            "version": 1,
            "written_at": "2026-11-10",
            "supersedes": None,
            "change_summary": "Initial test record",
            "records": [],
        })
        self.tools.memory_write(path, content)

        with self.assertRaises(FileExistsError):
            self.tools.memory_write(path, content)

    def test_run_reports_can_be_revised_and_listed(self):
        path = "runs/2026-11-10-weekly.md"
        self.tools.memory_write(path, "first draft")
        self.tools.memory_write(path, "revised draft")

        self.assertEqual(self.tools.memory_read(path)["content"], "revised draft")
        self.assertEqual(self.tools.memory_list("runs/")["paths"], [path])

    def test_store_rejects_overwrite_when_requested(self):
        self.memory.write("baseline/v001.json", "first", overwrite=False)
        with self.assertRaises(FileExistsError):
            self.memory.write("baseline/v001.json", "second", overwrite=False)

    def test_web_search_uses_official_apis_and_planned_sources(self):
        self.memory.write("monitoring-plan/v001.json", json.dumps({
            "sources": [{
                "market": "UK",
                "product_category": "packaging",
                "topic": "packaging producer responsibility",
                "source_name": "UK packaging guidance",
                "source_url": "https://www.gov.uk/guidance/packaging",
                "source_type": "regulator_guidance",
                "last_verified_date": "2026-10-01",
                "what_to_watch": "New packaging guidance",
            }]
        }))
        responses = [
            {"results": [
                {
                    "title": "Packaging rule",
                    "html_url": "https://www.federalregister.gov/documents/2026/11/10/2026-12345/packaging-rule",
                    "publication_date": "2026-11-10",
                    "abstract": "Official rule",
                    "agencies": [{"name": "Food and Drug Administration"}],
                },
                {
                    "title": "Packaging and labeling standards",
                    "html_url": "https://www.federalregister.gov/documents/2026/11/10/2026-12347/packaging-labeling",
                    "publication_date": "2026-11-10",
                    "abstract": "Official standards",
                    "agencies": [],
                },
                {
                    "title": "Medicare payment policy",
                    "html_url": "https://www.federalregister.gov/documents/2026/11/10/2026-12346/medicare-payment",
                    "publication_date": "2026-11-10",
                    "abstract": "Unrelated health insurance policy",
                    "agencies": [],
                },
            ]},
            {"results": [
                {
                    "title": "Current packaging guidance",
                    "link": "/guidance/packaging",
                    "description": "Official guidance",
                    "public_timestamp": "2026-11-09T12:00:00Z",
                    "organisations": [{"title": "Department for Environment"}],
                },
                {
                    "title": "Old packaging guidance",
                    "link": "/guidance/old-packaging",
                    "description": "Old guidance",
                    "public_timestamp": "2026-10-01T12:00:00Z",
                    "organisations": [],
                },
            ]},
        ]

        def fake_urlopen(request, timeout):
            self.assertEqual(timeout, 30)
            return io.BytesIO(json.dumps(responses.pop(0)).encode("utf-8"))

        with patch("runner.urllib.request.urlopen", side_effect=fake_urlopen):
            result = self.tools.web_search("UK packaging", since="2026-11-03")

        self.assertEqual(len(result["results"]), 3)
        self.assertEqual(
            result["results"][0]["url"],
            "https://www.federalregister.gov/documents/2026/11/10/2026-12345/packaging-rule",
        )
        self.assertEqual(result["results"][1]["source"], "GOV.UK Search API")
        self.assertEqual(result["results"][2]["source"], "Federal Register API")
        self.assertEqual(result["planned_sources"][0]["source_name"], "UK packaging guidance")
        self.assertEqual(result["unavailable_apis"], [])

    def test_web_search_reports_api_failures(self):
        from urllib.error import URLError

        with patch("runner.urllib.request.urlopen", side_effect=URLError("offline")):
            result = self.tools.web_search("packaging", since="2026-11-03")

        self.assertEqual(
            [failure["source"] for failure in result["unavailable_apis"]],
            ["Federal Register API", "GOV.UK Search API"],
        )


class ScheduleTests(unittest.TestCase):
    def test_only_monday_eight_in_stockholm_runs(self):
        winter_due = datetime(2026, 1, 5, 7, tzinfo=timezone.utc)
        summer_due = datetime(2026, 7, 6, 6, tzinfo=timezone.utc)
        winter_skip = datetime(2026, 1, 5, 6, tzinfo=timezone.utc)
        summer_skip = datetime(2026, 7, 6, 7, tzinfo=timezone.utc)

        self.assertTrue(is_scheduled_time(winter_due))
        self.assertTrue(is_scheduled_time(summer_due))
        self.assertFalse(is_scheduled_time(winter_skip))
        self.assertFalse(is_scheduled_time(summer_skip))
        self.assertEqual(winter_due.astimezone(ZoneInfo("Europe/Stockholm")).hour, 8)


class RetryTests(unittest.TestCase):
    def test_rate_limit_delay_uses_exponential_minimum(self):
        self.assertEqual(rate_limit_retry_delay({"retry-after-ms": "0"}, 0), 60)
        self.assertEqual(rate_limit_retry_delay({"retry-after-ms": "0"}, 1), 120)
        self.assertEqual(rate_limit_retry_delay({}, 2), 240)
        self.assertEqual(rate_limit_retry_delay({}, 4), 300)

    def test_rate_limit_delay_honors_longer_server_hint(self):
        self.assertEqual(rate_limit_retry_delay({"retry-after": "90"}, 0), 90)


if __name__ == "__main__":
    unittest.main()
