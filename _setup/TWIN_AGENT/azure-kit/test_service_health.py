import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from service_health import _relevant_events, check_service_health, health_lines


SUBSCRIPTION = "a6623ab5-2dda-40ee-93b1-cbd2ab1a56b6"
ENV = {"AZURE_SERVICE_HEALTH_SUBSCRIPTION_ID": SUBSCRIPTION, "AZURE_SERVICE_HEALTH_REGION": "swedencentral"}


def event(name, service, region, status="Active", event_type="ServiceIssue", region_status="Active"):
    return {
        "name": name,
        "properties": {
            "status": status, "eventType": event_type, "title": f"Notice {name}",
            "impact": [{"impactedService": service,
                        "impactedRegions": [{"impactedRegion": region, "status": region_status}]}],
        },
    }


class ServiceHealthTests(unittest.TestCase):
    def test_selects_active_openai_events_for_region_and_global_only(self):
        events = [
            event("incident", "Azure OpenAI Service", "Sweden Central"),
            event("advisory", "Azure AI services", "Global", event_type="HealthAdvisory"),
            event("other-region", "Azure OpenAI Service", "East US"),
            event("resolved-region", "Azure OpenAI Service", "Sweden Central", region_status="Resolved"),
            event("resolved", "Azure OpenAI Service", "Sweden Central", status="Resolved"),
            event("other-service", "Virtual Machines", "Sweden Central"),
        ]
        result = _relevant_events(events, "swedencentral")
        self.assertEqual([item["id"] for item in result], ["incident", "advisory"])

    def test_unscoped_active_advisory_is_not_treated_as_healthy(self):
        candidate = event("unknown", "Azure OpenAI Service", "Sweden Central", event_type="HealthAdvisory")
        candidate["properties"]["impact"] = []
        self.assertEqual(_relevant_events([candidate], "Sweden Central")[0]["region"], "scope unspecified")

    def test_paginates_and_records_advisory(self):
        pages = [
            {"value": [], "nextLink": "https://management.azure.com/next"},
            {"value": [event("notice", "Azure OpenAI Service", "Sweden Central", event_type="HealthAdvisory")]},
        ]
        opener = SimpleNamespace(open=lambda request, timeout: io.BytesIO(json.dumps(pages.pop(0)).encode()))
        credential = SimpleNamespace(get_token=lambda scope: SimpleNamespace(token="test-token"))
        with patch.dict("os.environ", ENV, clear=True), \
                patch("azure.identity.DefaultAzureCredential", return_value=credential), \
                patch("service_health.urllib.request.build_opener", return_value=opener):
            result = check_service_health()
        self.assertEqual(result["status"], "events_found")
        self.assertEqual(result["events"][0]["id"], "notice")
        self.assertIn("HealthAdvisory", "\n".join(health_lines(result)))

    def test_unavailable_or_unsafe_health_feed_is_unknown(self):
        credential = SimpleNamespace(get_token=lambda scope: SimpleNamespace(token="test-token"))
        pages = [{"value": [], "nextLink": "https://other.example/collect"}]
        opener = SimpleNamespace(open=lambda request, timeout: io.BytesIO(json.dumps(pages.pop(0)).encode()))
        with patch.dict("os.environ", ENV, clear=True), \
                patch("azure.identity.DefaultAzureCredential", return_value=credential), \
                patch("service_health.urllib.request.build_opener", return_value=opener):
            result = check_service_health()
        self.assertEqual(result["status"], "unknown")
        self.assertIn("unsafe continuation", result["reason"])
        self.assertIn("unknown", health_lines(result)[0])

    def test_api_failure_is_explicitly_unknown(self):
        credential = SimpleNamespace(get_token=lambda scope: SimpleNamespace(token="test-token"))
        with patch.dict("os.environ", ENV, clear=True), \
                patch("azure.identity.DefaultAzureCredential", return_value=credential), \
                patch("service_health.urllib.request.build_opener") as build:
            build.return_value.open.side_effect = OSError("network unavailable")
            result = check_service_health()
        self.assertEqual(result["status"], "unknown")
        self.assertIn("network unavailable", result["reason"])

    def test_unconfigured_health_check_is_explicitly_unknown(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(check_service_health()["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
