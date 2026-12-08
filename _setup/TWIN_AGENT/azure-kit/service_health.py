"""Advisory Azure Service Health check for the weekly watch."""
import datetime
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _normalize(value):
    if not isinstance(value, str):
        raise ValueError("Service Health returned an invalid service or region name")
    return "".join(character for character in value.casefold() if character.isalnum())


def _openai_service(name):
    name = _normalize(name)
    return any(term in name for term in ("openai", "cognitiveservices", "azureaiservices", "aifoundry"))


def _relevant_events(events, region):
    relevant = []
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Service Health returned an invalid event")
        properties = event["properties"]
        if not isinstance(properties, dict) or not isinstance(properties.get("status"), str):
            raise ValueError("Service Health returned an event without a valid status")
        if properties["status"].casefold() != "active":
            continue
        if properties.get("eventType") not in {"ServiceIssue", "PlannedMaintenance", "HealthAdvisory"}:
            continue
        impacts = properties.get("impact") or []
        if not isinstance(impacts, list) or not all(isinstance(item, dict) for item in impacts):
            raise ValueError("Service Health returned invalid impact details")
        matching = [impact for impact in impacts if _openai_service(impact.get("impactedService", ""))]
        scope_uncertain = not impacts
        for impact in matching:
            regions = impact.get("impactedRegions") or []
            if not isinstance(regions, list) or not all(isinstance(item, dict) for item in regions):
                raise ValueError("Service Health returned invalid region details")
            if not regions:
                scope_uncertain = True
            for item in regions:
                if not item.get("impactedRegion"):
                    scope_uncertain = True
                    continue
                if _normalize(item.get("impactedRegion", "")) in {_normalize(region), "global"}:
                    region_status = item.get("status")
                    if not isinstance(region_status, str):
                        scope_uncertain = True
                    elif region_status.casefold() == "active":
                        relevant.append({
                            "id": event.get("name", "unknown"),
                            "type": properties["eventType"],
                            "title": properties.get("title") or "Untitled event",
                            "region": item.get("impactedRegion", "unknown"),
                        })
                        break
        if scope_uncertain:
            relevant.append({
                "id": event.get("name", "unknown"),
                "type": properties["eventType"],
                "title": properties.get("title") or "Untitled event",
                "region": "scope unspecified",
            })
    return relevant


def check_service_health():
    """Return reported active incidents/advisories, or explicitly unknown."""
    subscription = os.environ.get("AZURE_SERVICE_HEALTH_SUBSCRIPTION_ID")
    region = os.environ.get("AZURE_SERVICE_HEALTH_REGION")
    if not subscription or not region:
        return {"status": "unknown", "reason": "Service Health subscription or region is not configured."}

    from azure.core.exceptions import AzureError
    from azure.identity import DefaultAzureCredential

    try:
        subscription = str(uuid.UUID(subscription))
        since = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=365)).isoformat()
        query = urllib.parse.urlencode({"api-version": "2025-05-01", "queryStartTime": since})
        url = f"https://management.azure.com/subscriptions/{subscription}/providers/Microsoft.ResourceHealth/events?{query}"
        token = DefaultAzureCredential().get_token("https://management.azure.com/.default").token
        opener = urllib.request.build_opener(_NoRedirect())
        events = []
        for _ in range(100):
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme != "https" or parsed.netloc.lower() != "management.azure.com":
                raise ValueError("Service Health returned an unsafe continuation URL")
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            with opener.open(request, timeout=30) as response:
                page = json.load(response)
            if not isinstance(page, dict) or not isinstance(page.get("value"), list):
                raise ValueError("Service Health returned an invalid event list")
            events.extend(page["value"])
            url = page.get("nextLink")
            if not url:
                break
        else:
            raise ValueError("Service Health pagination exceeded 100 pages")
        relevant = _relevant_events(events, region)
        return {"status": "events_found" if relevant else "no_events", "region": region,
                "since": since, "events": relevant}
    except (AzureError, OSError, ValueError, KeyError, TypeError) as exc:
        return {"status": "unknown", "reason": f"{type(exc).__name__}: {exc}"}


def health_lines(health):
    status = health["status"]
    if status == "unknown":
        return [f"- Azure Service Health: **unknown** — {health['reason']}"]
    lines = [
        f"- Azure Service Health: **{status.replace('_', ' ')}** for Azure OpenAI / {health['region']} "
        f"(events updated since {health['since']}; advisory only).",
    ]
    for event in health["events"]:
        title = " ".join(event["title"].split())
        lines.append(f"  - {event['type']} {event['id']} ({event['region']}): {title}")
    lines.append("- No reported event does not guarantee service availability.")
    return lines
