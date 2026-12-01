import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runner import LocalStore, ModelRequestTimeout, Tools
from weekly_workflow import (
    ALERT_HEADINGS,
    _check_resume_snapshot,
    _filter_cells,
    _idempotent_artifact_write,
    _verify_change_evidence,
    _validate_cell_result,
    WeeklyStatusReport,
    run_weekly_cells,
)


KIT = Path(__file__).resolve().parent
SCHEMA_DIR = KIT.parent / "schema"
RUN_DATE = "2026-11-13"


def _cell_result(cell, baseline_version="v001", plan_version="v001"):
    return {
        "cell": cell,
        "baseline_version_read": baseline_version,
        "monitoring_plan_version_read": plan_version,
        "sources_checked": [],
        "updated_records": None,
        "changes": [],
        "alerts": [],
        "gaps": [],
        "tool_evidence": {
            "attempted_urls": [],
            "successful_urls": [],
            "failed_urls": [],
            "search_lead_urls": [],
        },
    }


def _stores(root):
    memory = LocalStore(root / "memory")
    outputs = LocalStore(root / "outputs")
    runs = LocalStore(root / "runs")
    for name in ("record", "monitoring-source", "alert-event"):
        memory.write(f"schema/{name}.schema.json", (SCHEMA_DIR / f"{name}.schema.json").read_text())
    memory.write("README.md", "test memory")
    memory.write("monitoring-plan/v001.json", json.dumps({
        "version": 1,
        "written_at": RUN_DATE,
        "supersedes": None,
        "change_summary": "Test plan",
        "sources": [{
            "market": "UK",
            "product_category": "cross_category",
            "topic": "Test regulatory guidance",
            "source_name": "Official guidance",
            "source_url": "https://www.gov.uk/guidance/packaging",
            "source_type": "regulator_guidance",
            "source_status": "verified",
            "check_frequency": "weekly",
            "what_to_watch": "Amendments to official guidance.",
            "last_verified_date": "2026-11-06",
            "confidence": "high",
        }],
    }))
    for market, category in (("SE", "cosmetics_personal_care"), ("UK", "cross_category")):
        memory.write(f"baseline/{market}/{category}/v001.json", json.dumps({
            "version": 1,
            "written_at": RUN_DATE,
            "supersedes": None,
            "change_summary": "Test baseline",
            "records": [],
        }))
    return memory, outputs, runs


def _material_cell_result(cell):
    source_url = "https://www.gov.uk/guidance/packaging"
    record = {
        "record_id": "uk-cross-category-test-rule",
        "market": "UK",
        "tier": 1,
        "product_category": "cross_category",
        "product_subcategory": None,
        "requirement": "A verified test requirement for consumer packaging labels.",
        "regulation": "Test Packaging Guidance",
        "authority": "Test Department",
        "authority_type": "other",
        "physical_label_impact": "Check the physical packaging.",
        "digital_label_impact": "Digital information does not replace any mandatory physical label.",
        "digital_presentation": "not_addressed",
        "digital_insufficient": True,
        "physical_change_required_note": None,
        "fields_symbols_languages": None,
        "exceptions": None,
        "status": "amended",
        "deadline_class": "unknown",
        "effective_or_deadline_date": None,
        "enforcement_date": None,
        "date_not_confirmed": True,
        "null_reasons": {"effective_or_deadline_date": "No date was stated in the test source."},
        "source_url": source_url,
        "source_type": "regulator_guidance",
        "source_status": "verified",
        "publication_date": None,
        "last_verified_date": RUN_DATE,
        "confidence": "high",
    }
    event = {
        "event_type": "regulatory_change",
        "detected_at": RUN_DATE,
        "severity": "high",
        "markets": ["UK"],
        "product_categories": ["cross_category"],
        "regulation": "Test Packaging Guidance",
        "change_type": "amendment",
        "physical_label_impact": "Review physical packaging against the revised rule.",
        "digital_label_impact": "Do not treat digital information as a substitute.",
        "deadline": None,
        "date_not_confirmed": True,
        "source_url": source_url,
        "confidence": "high",
        "twinlabel_action": "Review the affected UK product content.",
    }
    body = "\n".join(f"## {heading}\nVerified test details." for heading in ALERT_HEADINGS)
    return {
        **_cell_result(cell),
        "sources_checked": [{
            "source_name": "Official guidance",
            "source_url": source_url,
            "result": "change",
            "confidence": "high",
            "note": "The official page confirms an amendment.",
        }],
        "updated_records": [record],
        "changes": [{
            "record_id": record["record_id"],
            "change_type": "amendment",
            "material": True,
            "before": {"requirement": "Prior wording"},
            "after": {"requirement": record["requirement"]},
            "source_url": source_url,
            "confidence": "high",
        }],
        "alerts": [{
            "record_id": record["record_id"],
            "event": event,
            "email": {
                "to": ["[configured TwinLabel internal recipients]"],
                "subject": "[HIGH] [UK] — Verified packaging guidance amendment",
                "body_markdown": body,
            },
        }],
        "tool_evidence": {
            "attempted_urls": [source_url],
            "successful_urls": [source_url],
            "failed_urls": [],
            "search_lead_urls": [],
            "attempts": [{"url": source_url, "path": "evidence/test.json",
                          "status": "success", "tool": "fetch_url"}],
        },
    }


class WeeklyWorkflowTests(unittest.TestCase):
    def test_filters_cells_by_market_and_category(self):
        cells = [
            {"cell": "SE/cross_category"},
            {"cell": "SE/electronics"},
            {"cell": "EU/cross_category"},
        ]

        selected = _filter_cells(cells, ["se", "EU"], ["CROSS_CATEGORY"])

        self.assertEqual(
            [cell["cell"] for cell in selected],
            ["SE/cross_category", "EU/cross_category"],
        )

    def test_normalizes_source_name_from_configured_url(self):
        source_url = "https://www.gov.uk/guidance/packaging"
        result = _cell_result("UK/cross_category")
        result["sources_checked"] = [{
            "source_name": "A model-generated alternative name",
            "source_url": source_url,
            "result": "no_change",
            "confidence": "high",
            "note": "The official page was checked.",
        }]
        result["tool_evidence"]["attempted_urls"] = [source_url]
        result["tool_evidence"]["successful_urls"] = [source_url]
        result["tool_evidence"]["attempts"] = [{
            "url": source_url, "path": "evidence/test.json", "status": "success", "tool": "fetch_url"
        }]

        validated = _validate_cell_result(
            result, {"cell": "UK/cross_category"}, [{
                "source_name": "Official guidance",
                "source_url": source_url,
            }],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["source_name"], "Official guidance")

    def test_normalizes_failed_fetch_to_source_unavailable_gap(self):
        source_url = "https://www.gov.uk/guidance/packaging"
        result = _cell_result("UK/cross_category")
        result["sources_checked"] = [{
            "source_name": "Official guidance",
            "source_url": source_url,
            "result": "no_change",
            "confidence": "high",
            "note": "The page was checked.",
        }]
        result["tool_evidence"]["attempted_urls"] = [source_url + "?view=all"]
        result["tool_evidence"]["failed_urls"] = [source_url + "?view=all"]

        validated = _validate_cell_result(
            result, {"cell": "UK/cross_category"}, [{
                "source_name": "Official guidance",
                "source_url": source_url,
            }],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["result"], "source_unavailable")
        self.assertEqual(validated["sources_checked"][0]["confidence"], "low")
        self.assertTrue(any(source_url in gap for gap in validated["gaps"]))

    def test_rejects_change_and_alert_when_cited_fetch_failed(self):
        result = _material_cell_result("UK/cross_category")
        source_url = result["changes"][0]["source_url"]
        result["tool_evidence"]["successful_urls"] = []
        result["tool_evidence"]["failed_urls"] = [source_url]
        with self.assertRaisesRegex(ValueError, "unavailable or non-change source"):
            _validate_cell_result(
                result, {"cell": "UK/cross_category"},
                [{"source_name": "Official guidance", "source_url": source_url}],
                False, RUN_DATE, "v001", "v001", [],
            )

    def test_change_requires_persisted_evidence_for_exact_url(self):
        source_url = "https://www.gov.uk/guidance/packaging"
        for attempts in (
            [],
            [{"url": source_url + "?document=other", "path": "evidence/test.json",
              "status": "success", "tool": "fetch_url"}],
            [{"url": source_url, "path": "evidence/test.json",
              "status": "success", "tool": "web_search"}],
        ):
            with self.subTest(attempts=attempts):
                result = _material_cell_result("UK/cross_category")
                result["tool_evidence"]["attempts"] = attempts
                with self.assertRaisesRegex(ValueError, "no persisted successful source evidence"):
                    _validate_cell_result(
                        result, {"cell": "UK/cross_category"},
                        [{"source_name": "Official guidance", "source_url": source_url}],
                        False, RUN_DATE, "v001", "v001", [],
                    )

    def test_published_artifacts_are_idempotent_but_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalStore(Path(temp_dir))
            _idempotent_artifact_write(store, "report.md", "first")
            _idempotent_artifact_write(store, "report.md", "first")
            with self.assertRaisesRegex(FileExistsError, "refusing to overwrite"):
                _idempotent_artifact_write(store, "report.md", "different")
            self.assertEqual(store.read("report.md"), "first")

    def test_change_evidence_detects_tampering(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = LocalStore(root)
            tools = Tools(store, store, root, evidence_store=store, evidence_prefix="run/evidence")
            source_url = "https://www.gov.uk/guidance/packaging"
            tools._save_source_attempt("fetch_url", source_url, "success", body=b"source")
            result = _material_cell_result("UK/cross_category")
            result["tool_evidence"]["attempts"] = tools.evidence_records
            _verify_change_evidence(store, "run/evidence", result)
            path = tools.evidence_paths[0]
            record = json.loads(store.read(path))
            record["body_sha256"] = "0" * 64
            store.write(path, json.dumps(record))
            with self.assertRaisesRegex(ValueError, "integrity check failed"):
                _verify_change_evidence(store, "run/evidence", result)

    def test_normalizes_source_unavailable_without_fetch_evidence(self):
        source_url = "https://www.gov.uk/guidance/packaging"
        result = _cell_result("UK/cross_category")
        result["sources_checked"] = [{
            "source_name": "Official guidance",
            "source_url": source_url,
            "result": "source_unavailable",
            "confidence": "medium",
            "note": "The page could not be verified.",
        }]

        validated = _validate_cell_result(
            result, {"cell": "UK/cross_category"}, [{
                "source_name": "Official guidance",
                "source_url": source_url,
            }],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["result"], "source_unavailable")
        self.assertEqual(validated["sources_checked"][0]["confidence"], "low")
        self.assertTrue(any(source_url in gap for gap in validated["gaps"]))

    def test_fetched_source_cannot_be_marked_unavailable_by_cell_agent(self):
        source_url = "https://www.bundesgesundheitsministerium.de/example.pdf"
        result = _cell_result("DE/healthcare_adjacent")
        result["sources_checked"] = [{
            "source_name": "BMG PDF",
            "source_url": source_url,
            "result": "source_unavailable",
            "confidence": "medium",
            "note": "No verifiable source content was recorded.",
        }]
        result["tool_evidence"]["attempted_urls"] = [source_url]
        result["tool_evidence"]["successful_urls"] = [source_url]

        validated = _validate_cell_result(
            result, {"cell": "DE/healthcare_adjacent"}, [{
                "source_name": "BMG PDF",
                "source_url": source_url,
            }],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["result"], "no_change")
        self.assertEqual(validated["sources_checked"][0]["confidence"], "low")
        self.assertTrue(any("fetched but not classified" in gap for gap in validated["gaps"]))

    def test_allows_cellar_query_gap_when_endpoint_fetch_succeeded(self):
        result = _cell_result("EU/alcoholic_beverages_spirits")
        result["sources_checked"] = [{
            "source_name": "EU Publications Office CELLAR SPARQL",
            "source_url": "https://publications.europa.eu/webapi/rdf/sparql",
            "result": "source_unavailable",
            "confidence": "low",
            "note": "The linked-works query could not be completed.",
        }]
        result["gaps"] = ["The CELLAR SPARQL linked-works check could not be completed."]
        result["tool_evidence"]["attempted_urls"] = [
            "https://publications.europa.eu/webapi/rdf/sparql?query=SELECT%20%2A",
        ]
        result["tool_evidence"]["successful_urls"] = [
            "https://publications.europa.eu/webapi/rdf/sparql?query=SELECT%20%2A",
        ]

        validated = _validate_cell_result(
            result, {"cell": "EU/alcoholic_beverages_spirits"}, [{
                "source_name": "EU Publications Office CELLAR SPARQL",
                "source_url": "https://publications.europa.eu/webapi/rdf/sparql",
            }],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["result"], "source_unavailable")

    def test_cellar_unavailability_adds_an_explicit_gap(self):
        result = _cell_result("EU/alcoholic_beverages_spirits")
        result["sources_checked"] = [{
            "source_name": "EU Publications Office CELLAR SPARQL",
            "source_url": "https://publications.europa.eu/webapi/rdf/sparql",
            "result": "source_unavailable",
            "confidence": "low",
            "note": "The linked-works query could not be completed.",
        }]
        result["tool_evidence"]["attempted_urls"] = [
            "https://publications.europa.eu/webapi/rdf/sparql?query=SELECT%20%2A",
        ]
        result["tool_evidence"]["successful_urls"] = [
            "https://publications.europa.eu/webapi/rdf/sparql?query=SELECT%20%2A",
        ]

        validated = _validate_cell_result(
            result, {"cell": "EU/alcoholic_beverages_spirits"}, [],
            True, RUN_DATE, "v001", "v001",
        )

        self.assertTrue(any("CELLAR" in gap for gap in validated["gaps"]))

    def test_normalizes_unverified_cellar_result_to_gap(self):
        result = _cell_result("EU/alcoholic_beverages_spirits")
        result["sources_checked"] = [{
            "source_name": "EU Publications Office CELLAR SPARQL",
            "source_url": "https://publications.europa.eu/webapi/rdf/sparql",
            "result": "no_change",
            "confidence": "high",
            "note": "No linked works were identified.",
        }]
        result["tool_evidence"]["attempted_urls"] = [
            "https://publications.europa.eu/webapi/rdf/sparql",
        ]

        validated = _validate_cell_result(
            result, {"cell": "EU/alcoholic_beverages_spirits"}, [],
            True, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(validated["sources_checked"][0]["result"], "source_unavailable")
        self.assertEqual(validated["sources_checked"][0]["confidence"], "low")
        self.assertTrue(any("CELLAR SPARQL" in gap for gap in validated["gaps"]))

    def test_normalizes_structured_gaps_for_report_aggregation(self):
        result = _cell_result("SE/cosmetics_personal_care")
        result["gaps"] = [{"source": "official page", "reason": "date needs checking"}]

        validated = _validate_cell_result(
            result, {"cell": "SE/cosmetics_personal_care"}, [],
            False, RUN_DATE, "v001", "v001",
        )

        self.assertEqual(
            validated["gaps"],
            ['{"reason": "date needs checking", "source": "official page"}'],
        )

    def test_discards_unchanged_records_without_a_changelog(self):
        baseline_records = [{"record_id": "se-test-rule", "requirement": "Existing rule"}]
        result = _cell_result("SE/cosmetics_personal_care")
        result["updated_records"] = baseline_records.copy()

        validated = _validate_cell_result(
            result,
            {"cell": "SE/cosmetics_personal_care"},
            [],
            False,
            RUN_DATE,
            "v001",
            "v001",
            baseline_records,
        )

        self.assertIsNone(validated["updated_records"])

    def test_cell_result_rejects_unpaired_or_unverified_alert(self):
        cell = {"cell": "SE/cosmetics_personal_care"}
        source_url = "https://www.gov.uk/guidance/packaging"
        result = _cell_result(cell["cell"])
        result["sources_checked"] = [{
            "source_name": "Official guidance",
            "source_url": source_url,
            "result": "change",
            "confidence": "high",
            "note": "The official page confirms an amendment.",
        }]
        result["tool_evidence"]["attempted_urls"] = [source_url]
        result["tool_evidence"]["successful_urls"] = [source_url]
        result["tool_evidence"]["attempts"] = [{
            "url": source_url, "path": "evidence/test.json", "status": "success", "tool": "fetch_url"
        }]
        result["updated_records"] = [{"record_id": "se-cosmetics-label"}]
        result["changes"] = [{
            "record_id": "se-cosmetics-label",
            "change_type": "amendment",
            "material": True,
            "before": {"requirement": "old"},
            "after": {"requirement": "new"},
            "source_url": source_url,
            "confidence": "high",
        }]
        event = {
            "event_type": "regulatory_change",
            "detected_at": RUN_DATE,
            "severity": "high",
            "markets": ["SE"],
            "product_categories": ["cosmetics_personal_care"],
            "regulation": "Test regulation",
            "change_type": "new_requirement",
            "physical_label_impact": "Physical label review required.",
            "digital_label_impact": "Digital impact requires review.",
            "deadline": None,
            "date_not_confirmed": False,
            "source_url": source_url,
            "confidence": "high",
            "twinlabel_action": "Review affected content.",
        }
        body = "\n".join(f"## {heading}\nTest" for heading in ALERT_HEADINGS)
        result["alerts"] = [{
            "record_id": "se-cosmetics-label",
            "event": event,
            "email": {
                "to": ["[configured TwinLabel internal recipients]"],
                "subject": "An invalid model-authored subject",
                "body_markdown": body,
            },
        }]
        _validate_cell_result(
            result, cell,
            [{"source_name": "Official guidance", "source_url": source_url}],
            False, RUN_DATE, "v001", "v001",
        )
        self.assertEqual(result["alerts"][0]["event"]["change_type"], "amendment")
        self.assertEqual(
            result["alerts"][0]["email"]["subject"],
            "[HIGH] [SE] — amendment: Test regulation",
        )

        result["alerts"] = []
        with self.assertRaisesRegex(ValueError, "exactly one alert"):
            _validate_cell_result(
                result, cell,
                [{"source_name": "Official guidance", "source_url": source_url}],
                False, RUN_DATE, "v001", "v001",
            )

    def test_resumes_staged_cells_without_repeating_completed_work(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            memory, outputs, runs = _stores(root)
            schemas = json.loads((KIT / "tools.json").read_text())
            completed = []
            call_counts = {}
            tool_choices = {}
            response_formats = {}
            compact_history_values = {}
            retry_has_empty_assistant = []
            failing_once = {"value": True}

            def fake_run_agent(
                client,
                deployment,
                messages,
                tools,
                function_schemas,
                max_steps,
                compact_history=True,
                tool_choice="auto",
                response_format=None,
            ):
                cell = next(
                    line.removeprefix("Cell: ")
                    for message in reversed(messages)
                    for line in message["content"].splitlines()
                    if line.startswith("Cell: ")
                )
                call_counts[cell] = call_counts.get(cell, 0) + 1
                compact_history_values.setdefault(cell, []).append(compact_history)
                tool_choices.setdefault(cell, []).append(tool_choice)
                response_formats.setdefault(cell, []).append(response_format)
                if cell == "SE/cosmetics_personal_care" and call_counts[cell] == 1:
                    return ""
                if cell == "SE/cosmetics_personal_care" and call_counts[cell] in (2, 3):
                    retry_has_empty_assistant.append(any(
                        message.get("role") == "assistant"
                        and not message.get("content")
                        and not message.get("tool_calls")
                        for message in messages
                    ))
                    if call_counts[cell] == 2:
                        return ""
                if cell == "UK/cross_category" and failing_once["value"]:
                    failing_once["value"] = False
                    raise RuntimeError("simulated worker interruption")
                completed.append(cell)
                if cell == "UK/cross_category":
                    tools.attempted_source_urls.add("https://www.gov.uk/guidance/packaging")
                    tools.successful_source_urls.add("https://www.gov.uk/guidance/packaging")
                    tools._save_source_attempt("fetch_url", "https://www.gov.uk/guidance/packaging",
                                               "success", body=b"Verified test source")
                result = _material_cell_result(cell) if cell == "UK/cross_category" else _cell_result(cell)
                return json.dumps(result)

            args = {
                "client": object(),
                "deployment": "test",
                "run_date": RUN_DATE,
                "max_steps": 1,
                "memory": memory,
                "outputs": outputs,
                "run_reports": runs,
                "all_schemas": schemas,
                "workdir": root / "work",
            }
            with patch("weekly_workflow.run_agent", side_effect=fake_run_agent):
                with self.assertRaisesRegex(RuntimeError, "simulated worker interruption"):
                    run_weekly_cells(**args)
                first_state = json.loads(runs.read(f"_weekly/{RUN_DATE}/state.json"))
                self.assertEqual(first_state["cells"]["SE/cosmetics_personal_care"]["status"], "staged")
                self.assertEqual(first_state["cells"]["UK/cross_category"]["status"], "failed")
                status_files = runs.list(f"run-status/{RUN_DATE}/")
                failed_report = runs.read(status_files[-1])
                self.assertIn("Execution status: **failed**", failed_report)
                self.assertIn("Cell completion: **1/2 (50.0%)**", failed_report)
                self.assertIn("Source coverage: **N/A (0/0)**", failed_report)
                self.assertIn("simulated worker interruption", failed_report)

                result = run_weekly_cells(**args)
                self.assertEqual(completed, ["SE/cosmetics_personal_care", "UK/cross_category"])
                self.assertEqual(call_counts["SE/cosmetics_personal_care"], 3)
                self.assertEqual(
                    compact_history_values["SE/cosmetics_personal_care"],
                    [True, True, True],
                )
                self.assertEqual(
                    tool_choices["SE/cosmetics_personal_care"],
                    ["auto", "none", "none"],
                )
                self.assertEqual(
                    response_formats["SE/cosmetics_personal_care"],
                    [None, {"type": "json_object"}, {"type": "json_object"}],
                )
                self.assertEqual(retry_has_empty_assistant, [False, False])
                self.assertIn("Verified 1 material change", result["report"])
                self.assertIn("Cell completion: 2/2 (100.0%)", result["report"])
                self.assertIn("Source coverage: 1/1 (100.0%)", result["report"])
                self.assertIn("Azure Service Health:", result["report"])
                self.assertTrue(outputs.exists(f"weekly/{RUN_DATE}/changes.json"))
                sources = json.loads(outputs.read(f"weekly/{RUN_DATE}/sources.json"))
                self.assertEqual(sources[0]["checks"][0]["evidence"][0]["status"], "success")
                self.assertTrue(outputs.exists(f"weekly/{RUN_DATE}/outbox/001-event.json"))
                self.assertTrue(memory.exists(
                    "baseline/UK/cross_category/v002.json"
                ))
                self.assertTrue(memory.exists(
                    f"changelog/{RUN_DATE}-001-UK-cross_category.json"
                ))
                event_validation = Tools(memory, outputs, root / "work").validate_json(
                    "outputs", f"weekly/{RUN_DATE}/outbox/001-event.json"
                )
                self.assertTrue(event_validation["valid"], event_validation["errors"])
                self.assertTrue(runs.exists(f"runs/{RUN_DATE}-watch.md"))
                status_files = runs.list(f"run-status/{RUN_DATE}/")
                self.assertEqual(len(status_files), 2)
                success_report = runs.read(status_files[-1])
                self.assertIn("Execution status: **succeeded**", success_report)
                self.assertIn("Cell completion: **2/2 (100.0%)**", success_report)
                self.assertIn("Source coverage: **1/1 (100.0%)**", success_report)

                resumed = run_weekly_cells(**args)
                self.assertEqual(resumed["report"], result["report"])
                self.assertEqual(completed, ["SE/cosmetics_personal_care", "UK/cross_category"])
                self.assertEqual(len(runs.list(f"run-status/{RUN_DATE}/")), 3)

    def test_timeout_continues_and_partial_report_can_be_resumed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            memory, outputs, runs = _stores(root)
            calls = []

            def fake_run_agent(client, deployment, messages, tools, *args, **kwargs):
                cell = next(
                    line.removeprefix("Cell: ")
                    for message in messages
                    for line in message["content"].splitlines()
                    if line.startswith("Cell: ")
                )
                calls.append(cell)
                if cell == "SE/cosmetics_personal_care" and calls.count(cell) == 1:
                    raise ModelRequestTimeout("HTTP 408")
                if cell == "UK/cross_category":
                    url = "https://www.gov.uk/guidance/packaging"
                    tools.attempted_source_urls.add(url)
                    tools.successful_source_urls.add(url)
                    tools._save_source_attempt("fetch_url", url, "success", body=b"Verified test source")
                    return json.dumps(_material_cell_result(cell))
                return json.dumps(_cell_result(cell))

            args = {
                "client": object(), "deployment": "test", "run_date": RUN_DATE,
                "max_steps": 1, "memory": memory, "outputs": outputs, "run_reports": runs,
                "all_schemas": json.loads((KIT / "tools.json").read_text()), "workdir": root / "work",
            }
            with patch("weekly_workflow.run_agent", side_effect=fake_run_agent):
                partial = run_weekly_cells(**args)
                self.assertEqual(calls, ["SE/cosmetics_personal_care", "UK/cross_category"])
                self.assertTrue(partial["partial"])
                self.assertIn("**Partial run:**", partial["report"])
                self.assertIn("Cell completion: 1/2 (50.0%)", partial["report"])
                self.assertIn("Cell SE/cosmetics_personal_care timed out", partial["report"])
                self.assertIn("baseline changes and alerts have not been published", partial["report"])
                self.assertTrue(runs.exists(partial["output_prefix"]))
                self.assertFalse(outputs.list(f"weekly/{RUN_DATE}/"))
                self.assertFalse(memory.exists("baseline/UK/cross_category/v002.json"))
                first_status = runs.read(runs.list(f"run-status/{RUN_DATE}/")[0])
                self.assertIn("Execution status: **partial**", first_status)
                self.assertIn("SE/cosmetics_personal_care: timed_out", first_status)
                self.assertIn(partial["output_prefix"], first_status)

                final = run_weekly_cells(**args)
                self.assertEqual(calls, [
                    "SE/cosmetics_personal_care", "UK/cross_category", "SE/cosmetics_personal_care",
                ])
                self.assertIn("Cell completion: 2/2 (100.0%)", final["report"])
                self.assertTrue(outputs.exists(f"weekly/{RUN_DATE}/watch-report.md"))
                self.assertTrue(outputs.exists(f"weekly/{RUN_DATE}/outbox/001-event.json"))
                self.assertTrue(memory.exists("baseline/UK/cross_category/v002.json"))

    def test_all_timed_out_cells_produce_partial_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            memory, outputs, runs = _stores(root)
            with patch("weekly_workflow.run_agent", side_effect=ModelRequestTimeout("timeout")) as agent:
                result = run_weekly_cells(
                    client=object(), deployment="test", run_date=RUN_DATE, max_steps=1,
                    memory=memory, outputs=outputs, run_reports=runs, all_schemas=[],
                    workdir=root / "work",
                )
            self.assertEqual(agent.call_count, 2)
            self.assertIn("Cell completion: 0/2 (0.0%)", result["report"])
            self.assertIn("Source coverage: N/A (0/0)", result["report"])
            self.assertIn("Cell SE/cosmetics_personal_care timed out", result["report"])
            self.assertIn("Cell UK/cross_category timed out", result["report"])
            self.assertFalse(outputs.list(f"weekly/{RUN_DATE}/"))

    def test_reports_client_initialization_failure_with_unknown_scope(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            memory, outputs, runs = _stores(root)
            order = []

            def failing_client():
                order.append("client")
                raise RuntimeError("model configuration unavailable")

            def health_check():
                order.append("health")
                return {"status": "unknown", "reason": "health service unavailable"}

            with patch("weekly_workflow.check_service_health", side_effect=health_check):
                with self.assertRaisesRegex(RuntimeError, "model configuration unavailable"):
                    run_weekly_cells(
                        client=None, deployment="test", run_date=RUN_DATE, max_steps=1,
                        memory=memory, outputs=outputs, run_reports=runs, all_schemas=[],
                        workdir=root / "work", client_factory=failing_client,
                    )
            self.assertEqual(order, ["health", "client"])
            status_files = runs.list(f"run-status/{RUN_DATE}/")
            self.assertEqual(len(status_files), 1)
            report = runs.read(status_files[0])
            self.assertIn("Execution status: **failed**", report)
            self.assertIn("scope not yet available", report)
            self.assertIn("model configuration unavailable", report)
            self.assertIn("Azure Service Health: **unknown**", report)
            self.assertIn("health service unavailable", report)

    def test_partial_status_reports_source_coverage_without_counting_pending_cells(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalStore(Path(temp_dir))
            store.write("cell.json", json.dumps({
                "sources_checked": [{"result": "no_change"}, {"result": "source_unavailable"}],
                "gaps": ["Source could not be verified"],
            }))
            state = {
                "phase": "processing_cells",
                "snapshot": {"cells": {"EU/cross_category": {}, "SE/cross_category": {}}},
                "cells": {"EU/cross_category": {"status": "staged", "result_path": "cell.json"}},
            }
            status = WeeklyStatusReport(store, RUN_DATE)
            status.update(state, status="failed", error=RuntimeError("test failure"))
            report = store.read(status.path)
            self.assertIn("Cell completion: **1/2 (50.0%)**", report)
            self.assertIn("Source coverage: **1/2 (50.0%)**", report)
            self.assertIn("Unavailable source-cell checks: 1", report)
            self.assertIn("Gap entries: 1", report)
            self.assertIn("SE/cross_category: pending", report)
            self.assertIn("unprocessed cells are not in its denominator", report)

    def test_resume_rejects_a_baseline_cell_changed_outside_this_run(self):
        state = {
            "phase": "processing_cells",
            "snapshot": {
                "cells": {
                    "SE/cosmetics_personal_care": {
                        "version": "v001",
                        "path": "baseline/SE/cosmetics_personal_care/v001.json",
                    },
                },
            },
            "cells": {},
        }
        current = {
            "SE/cosmetics_personal_care": {
                "latest_version": "v002",
                "path": "baseline/SE/cosmetics_personal_care/v002.json",
            },
        }
        with self.assertRaisesRegex(RuntimeError, "changed outside this run"):
            _check_resume_snapshot(state, current)


if __name__ == "__main__":
    unittest.main()
