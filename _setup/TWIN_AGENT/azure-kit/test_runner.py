import io
import base64
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from runner import EvidencePersistenceError, LocalStore, ModelRequestTimeout, Tools, rate_limit_retry_delay, run_agent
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

    def test_shell_source_activity_requires_fail_on_http(self):
        response = CompletedProcess(args=[], returncode=0, stdout="document body", stderr="")
        with patch("runner.subprocess.run", return_value=response):
            self.tools.call("run_shell", {"command": "curl --fail https://www.gov.uk/guidance/labels"})
            self.assertIn("https://www.gov.uk/guidance/labels", self.tools.successful_source_urls)

            self.tools.clear_source_activity()
            self.tools.call("run_shell", {"command": "curl https://www.gov.uk/guidance/labels"})
            self.assertNotIn("https://www.gov.uk/guidance/labels", self.tools.successful_source_urls)

    def test_fetch_url_caps_chunks_and_reuses_successful_fetches(self):
        class FakeResponse(io.BytesIO):
            status = 200
            headers = {"Content-Type": "text/plain; charset=utf-8"}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        url = "https://www.gov.uk/guidance/labels"
        with patch(
            "runner.urllib.request.urlopen",
            return_value=FakeResponse(b"A" * 10000),
        ) as urlopen:
            first = json.loads(self.tools.call(
                "fetch_url", {"url": url, "max_chars": 20000}
            ))
            second = json.loads(self.tools.call(
                "fetch_url", {"url": url, "max_chars": 20000}
            ))

        self.assertEqual(len(first["content"]), 8000)
        self.assertEqual(first["next_offset"], 8000)
        self.assertTrue(second["cached"])
        self.assertEqual(urlopen.call_count, 1)
        self.assertIn(url, self.tools.successful_source_urls)

    def test_persists_raw_fetch_and_failed_attempts(self):
        from urllib.error import URLError

        class FakeResponse(io.BytesIO):
            status = 200
            headers = {"Content-Type": "text/html; charset=utf-8"}

        runs = LocalStore(Path(self.temp_dir.name) / "runs")
        tools = Tools(self.memory, self.outputs, self.tools.workdir,
                      evidence_store=runs, evidence_prefix="evidence/test")
        url = "https://example.org/rule"
        body = b"<html>Official evidence</html>"
        with patch("runner.urllib.request.urlopen", return_value=FakeResponse(body)):
            tools.call("fetch_url", {"url": url})
        with patch("runner.urllib.request.urlopen", side_effect=URLError("offline")):
            tools.call("fetch_url", {"url": url + "/failed"})

        success, failed = [json.loads(runs.read(path)) for path in tools.evidence_paths]
        self.assertEqual(base64.b64decode(success["body_base64"]), body)
        self.assertEqual(success["body_sha256"], hashlib.sha256(body).hexdigest())
        self.assertEqual(success["status"], "success")
        self.assertEqual(failed["status"], "failed")
        self.assertIn("offline", failed["error"])

    def test_evidence_storage_failure_aborts_tool_call(self):
        class FailedStore:
            def write(self, *args, **kwargs):
                raise OSError("storage unavailable")

        tools = Tools(self.memory, self.outputs, self.tools.workdir,
                      evidence_store=FailedStore(), evidence_prefix="evidence/test")
        with patch("runner.urllib.request.urlopen", side_effect=TimeoutError("offline")):
            with self.assertRaises(EvidencePersistenceError):
                tools.call("fetch_url", {"url": "https://example.org/rule"})

    def test_empty_and_oversized_fetches_are_recorded_as_failed(self):
        class FakeResponse(io.BytesIO):
            status = 200
            headers = {"Content-Type": "text/plain"}

        runs = LocalStore(Path(self.temp_dir.name) / "runs")
        tools = Tools(self.memory, self.outputs, self.tools.workdir,
                      evidence_store=runs, evidence_prefix="evidence/test")
        with patch("runner.urllib.request.urlopen", return_value=FakeResponse(b"")):
            empty = json.loads(tools.call("fetch_url", {"url": "https://example.org/empty"}))
        with patch("runner.MAX_SOURCE_BYTES", 3), patch(
            "runner.urllib.request.urlopen", return_value=FakeResponse(b"abcd")
        ):
            oversized = json.loads(tools.call("fetch_url", {"url": "https://example.org/large"}))
        records = [json.loads(runs.read(path)) for path in tools.evidence_paths]
        self.assertIn("empty body", empty["note"])
        self.assertIn("exceeds", oversized["error"])
        self.assertEqual([record["status"] for record in records], ["failed", "failed"])
        self.assertTrue(records[1]["truncated"])

    def test_empty_shell_output_is_not_successful_fetch_evidence(self):
        response = CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with patch("runner.subprocess.run", return_value=response):
            self.tools.call("run_shell", {"command": "curl --fail https://example.org/rule"})
        self.assertNotIn("https://example.org/rule", self.tools.successful_source_urls)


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

    def test_curator_runs_friday_eight_in_stockholm_only(self):
        friday_due = datetime(2026, 1, 9, 7, tzinfo=timezone.utc)
        friday_summer_due = datetime(2026, 7, 10, 6, tzinfo=timezone.utc)
        monday_due = datetime(2026, 1, 5, 7, tzinfo=timezone.utc)

        self.assertTrue(is_scheduled_time(friday_due, weekday=4))
        self.assertTrue(is_scheduled_time(friday_summer_due, weekday=4))
        self.assertFalse(is_scheduled_time(monday_due, weekday=4))


class ScheduledSendTests(unittest.TestCase):
    def run_main(self, return_codes):
        calls = []

        def fake_run(args, check):
            calls.append(args)
            return CompletedProcess(args=args, returncode=return_codes.pop(0))

        with patch("schedule_entrypoint.subprocess.run", side_effect=fake_run):
            from schedule_entrypoint import main
            code = main(["schedule_entrypoint.py", "weekly", "--manual"])
        return code, calls

    def test_weekly_run_sends_report_after_success(self):
        code, calls = self.run_main([0, 0, 0])
        send = [args for args in calls if args[1].endswith("send_outbox.py")]
        self.assertEqual(code, 0)
        self.assertEqual(len(send), 1)
        self.assertIn("--send", send[0])
        self.assertIn("--run-date", send[0])

    def test_failed_weekly_run_still_sends_report_and_keeps_its_code(self):
        code, calls = self.run_main([1, 0, 0])
        self.assertEqual(code, 1)
        self.assertTrue(any(args[1].endswith("send_outbox.py") for args in calls))

    def test_send_failure_does_not_change_the_run_result(self):
        code, _calls = self.run_main([0, 2, 0])
        self.assertEqual(code, 0)


class RetryTests(unittest.TestCase):
    def test_model_timeout_errors_are_distinguished_from_other_api_errors(self):
        import httpx
        from openai import APIStatusError, APITimeoutError

        request = httpx.Request("POST", "https://example.test")
        for code in (408, 400, 504, 503):
            response = httpx.Response(code, request=request)
            error = APIStatusError("model error", response=response, body=None)
            completions = SimpleNamespace(create=lambda **kwargs: None)
            client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
            with self.subTest(status=code), patch.object(completions, "create", side_effect=error), \
                    patch("runner.time.sleep"):
                expected = ModelRequestTimeout if code in (408, 504) else APIStatusError
                with self.assertRaises(expected):
                    run_agent(client, "test", [], None, [], 1)

        completions = SimpleNamespace(create=lambda **kwargs: None)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with patch.object(completions, "create", side_effect=APITimeoutError(request=request)) as create, \
                patch("runner.time.sleep"):
            with self.assertRaises(ModelRequestTimeout):
                run_agent(client, "test", [], None, [], 1)
            self.assertEqual(create.call_count, 6)

    def test_rate_limit_delay_uses_exponential_minimum(self):
        self.assertEqual(rate_limit_retry_delay({"retry-after-ms": "0"}, 0), 60)
        self.assertEqual(rate_limit_retry_delay({"retry-after-ms": "0"}, 1), 120)
        self.assertEqual(rate_limit_retry_delay({}, 2), 240)
        self.assertEqual(rate_limit_retry_delay({}, 4), 300)

    def test_rate_limit_delay_honors_longer_server_hint(self):
        self.assertEqual(rate_limit_retry_delay({"retry-after": "90"}, 0), 90)

    def test_optional_completion_budget_is_sent_and_invalid_values_fail(self):
        response = SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="done", tool_calls=None),
        )])
        completions = SimpleNamespace(create=lambda **kwargs: response)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with patch.object(completions, "create", wraps=completions.create) as create:
            with patch.dict("os.environ", {"MAX_COMPLETION_TOKENS": "12000"}, clear=True):
                self.assertEqual(run_agent(client, "test", [], None, [], 1), "done")
                self.assertEqual(create.call_args.kwargs["max_completion_tokens"], 12000)
        with patch.dict("os.environ", {"MAX_COMPLETION_TOKENS": "0"}, clear=True):
            with self.assertRaisesRegex(ValueError, "must be a positive integer"):
                run_agent(client, "test", [], None, [], 1)


class LegifranceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.tools = Tools(LocalStore(root / "memory"), LocalStore(root / "outputs"), root / "work")
        self.env = patch.dict("os.environ", {"PISTE_CLIENT_ID": "id", "PISTE_CLIENT_SECRET": "secret"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp_dir.cleanup()

    def test_article_url_is_fetched_through_piste_api(self):
        article = {"article": {"num": "L112-1", "etat": "VIGUEUR", "texte": "Le vendeur informe le consommateur."}}
        with patch.object(Tools, "_piste_post", return_value=article) as post, \
                patch("runner.urllib.request.urlopen") as urlopen:
            result = self.tools.fetch_url("https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000032227331")
        post.assert_called_once_with("/consult/getArticle", {"id": "LEGIARTI000032227331"})
        urlopen.assert_not_called()
        self.assertEqual(result["status"], 200)
        self.assertIn("Le vendeur informe le consommateur.", result["content"])

    def test_text_url_fetches_in_force_articles_only(self):
        part = {"title": "Décret test", "etat": "VIGUEUR",
                "sections": [{"articles": [{"id": "A1", "num": "1", "etat": "VIGUEUR"},
                                           {"id": "A2", "num": "2", "etat": "ABROGE"}]}]}

        def fake_post(path, body):
            if path == "/consult/legiPart":
                return part
            return {"article": {"num": "1", "texte": "Texte de l'article 1."}}

        with patch.object(Tools, "_piste_post", side_effect=fake_post) as post:
            text = self.tools._legifrance_document("https://www.legifrance.gouv.fr/loda/id/LEGITEXT000030492257")
        self.assertEqual(post.call_count, 2)
        self.assertIn("Décret test (VIGUEUR)", text)
        self.assertIn("Texte de l'article 1.", text)

    def test_without_credentials_falls_back_to_plain_fetch(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(self.tools._legifrance_document("https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000032227331"))


if __name__ == "__main__":
    unittest.main()
