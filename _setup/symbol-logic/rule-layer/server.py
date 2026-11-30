"""Read-only Regulations MCP server over the regulatory watch baseline and the rule layer.

Baseline cells come from the watch's `memory` container (baseline/MARKET/category/vNNN.json).
Rule-layer files come from the `rule-layer` container (MARKET/category/vNNN.json).
The server never writes and makes no model calls. See ../regulations-mcp.md.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from mcp.server.fastmcp import FastMCP

from rule_layer import (
    AssessmentUnavailable,
    Baseline,
    UnsupportedRequest,
    baseline_categories,
    get_label_requirements,
    load_reviewers,
    rule_file_category,
    schema_errors,
)

BASELINE_BLOB = re.compile(r"^baseline/([^/]+)/([^/]+)/(v\d{3})\.json$")
RULE_BLOB = re.compile(r"^([^/]+)/([^/]+)/(v\d{3})\.json$")
REVIEWERS_BLOB = "reviewers.json"
LISTING_TTL_SECONDS = 300


class SourceError(Exception):
    """Storage is unreachable or a blob is missing."""


class MissingBlob(SourceError):
    """The blob does not exist. Distinguished from transient read failures."""


class Store(Protocol):
    def names(self, prefix: str) -> list[str]: ...
    def read_json(self, name: str) -> dict[str, Any]: ...


class LocalStore:
    """Directory-backed store with the same blob names as a container. Used by tests and local runs."""

    def __init__(self, root: Path):
        self.root = root

    def names(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*.json"))

    def read_json(self, name: str) -> dict[str, Any]:
        path = self.root / name
        if not path.is_file():
            raise MissingBlob(f"missing blob: {name}")
        return json.loads(path.read_text(encoding="utf-8"))


class BlobStore:
    def __init__(self, container_client: Any):
        self._container = container_client

    def names(self, prefix: str) -> list[str]:
        try:
            return sorted(b.name for b in self._container.list_blobs(name_starts_with=prefix))
        except Exception as exc:
            raise SourceError(f"blob listing failed: {exc}") from exc

    def read_json(self, name: str) -> dict[str, Any]:
        try:
            data = self._container.get_blob_client(name).download_blob().readall()
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                raise MissingBlob(f"missing blob: {name}") from exc
            raise SourceError(f"blob read failed for {name}: {exc}") from exc
        return json.loads(data)


def blob_store(account_url: str, container: str) -> BlobStore:
    # Imported lazily so tests and local runs do not need Azure packages.
    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import ContainerClient

    client = ContainerClient(account_url, container, credential=DefaultAzureCredential())
    return BlobStore(client)


def parse_pin(pin: str) -> dict[str, str]:
    """Parse a composite baseline version "EU/cat@v001+EU/other@v005" into {"EU/cat": "v001", ...}."""
    cells: dict[str, str] = {}
    for part in pin.split("+"):
        key, sep, version = part.partition("@")
        if not sep or not key or not version:
            raise AssessmentUnavailable(f"malformed baseline_version: {pin}")
        cells[key] = version
    return cells


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Registry:
    """Resolves versions and loads documents. Raises AssessmentUnavailable, SourceError or UnsupportedRequest."""

    def __init__(self, baseline_store: Store, rule_store: Store, clock: Callable[[], float] = time.monotonic):
        self._baseline = baseline_store
        self._rules = rule_store
        self._clock = clock
        self._documents: dict[tuple[str, str], dict[str, Any]] = {}
        self._listings: dict[tuple[str, str], tuple[float, list[str]]] = {}

    def _names(self, tag: str, store: Store, prefix: str) -> list[str]:
        key = (tag, prefix)
        cached = self._listings.get(key)
        if cached and self._clock() - cached[0] < LISTING_TTL_SECONDS:
            return cached[1]
        names = store.names(prefix)
        self._listings[key] = (self._clock(), names)
        return names

    def _document(self, tag: str, store: Store, name: str) -> dict[str, Any]:
        # Blob versions are immutable, so documents are cached by name for the process lifetime.
        key = (tag, name)
        if key not in self._documents:
            self._documents[key] = store.read_json(name)
        return self._documents[key]

    def _latest_baseline_cells(self, scope: set[str] | None) -> dict[str, str]:
        latest: dict[str, str] = {}
        for name in self._names("baseline", self._baseline, "baseline/"):
            match = BASELINE_BLOB.match(name)
            if not match:
                continue
            market, category, version = match.groups()
            key = f"{market}/{category}"
            if scope is not None and key not in scope:
                continue
            if key not in latest or version > latest[key]:
                latest[key] = version
        return latest

    def _baseline_for(self, cells: dict[str, str]) -> Baseline:
        loaded = {}
        for key, version in cells.items():
            market, category = key.split("/", 1)
            doc = self._document("baseline", self._baseline, f"baseline/{market}/{category}/{version}.json")
            loaded[key] = (version, doc)
        return Baseline.from_cells(loaded)

    def _resolve_baseline(self, market: str, category: str, pinned: str | None) -> Baseline:
        if pinned:
            # Load every pinned cell so a missing blob fails closed, even outside the request scope.
            return self._baseline_for(parse_pin(pinned))
        scope = {f"{market}/{c}" for c in baseline_categories(category)}
        return self._baseline_for(self._latest_baseline_cells(scope))

    def _resolve_rule_layer(self, market: str, category: str, pinned: str | None,
                            baseline: Baseline) -> tuple[str, list[dict[str, Any]]]:
        folder = f"{market}/{rule_file_category(category)}"
        if pinned:
            name = f"{folder}/{pinned}.json"
            if not RULE_BLOB.match(name):
                raise AssessmentUnavailable(f"malformed rule_layer_version: {pinned}")
            doc = self._document("rules", self._rules, name)
        else:
            names = [n for n in self._names("rules", self._rules, f"{folder}/") if RULE_BLOB.match(n)]
            if not names:
                return "none", []
            doc = self._document("rules", self._rules, max(names))
        version = doc["rule_layer_version"]
        rules = doc["rules"]
        # Only structural errors fail the load. Review and evaluator problems are decided per rule
        # at request time, so an unregistered evaluator becomes needs_review, not a failed assessment.
        problems = [f"{r.get('rule_id')}: {p}" for r in rules for p in schema_errors(r, baseline)]
        if problems:
            raise AssessmentUnavailable(f"rule layer {version} failed validation: {problems}")
        return version, rules

    def _reviewers(self) -> dict[str, dict[str, Any]]:
        # Not cached: reviewer changes take effect without a new rule-layer version.
        try:
            return load_reviewers(self._rules.read_json(REVIEWERS_BLOB))
        except MissingBlob:
            return {}

    def baseline_status(self) -> dict[str, Any]:
        latest = self._latest_baseline_cells(None)
        cells = []
        for key, version in sorted(latest.items()):
            market, category = key.split("/", 1)
            doc = self._document("baseline", self._baseline, f"baseline/{market}/{category}/{version}.json")
            cells.append({
                "cell": key,
                "version": version,
                "records": len(doc["records"]),
                "written_at": doc.get("written_at"),
                "change_summary": doc.get("change_summary"),
            })
        rule_versions: dict[str, str] = {}
        for name in self._names("rules", self._rules, ""):
            match = RULE_BLOB.match(name)
            if match:
                market, category, version = match.groups()
                key = f"{market}/{category}"
                if version > rule_versions.get(key, ""):
                    rule_versions[key] = version
        return {
            "baseline_version": self._baseline_for(latest).version,
            "rule_layer_versions": dict(sorted(rule_versions.items())),
            "cells": cells,
            "retrieved_at": _utc_now(),
        }

    def search_requirements(self, query: str = "", market: str | None = None,
                            product_category: str | None = None, status: str | None = None,
                            limit: int = 50) -> dict[str, Any]:
        baseline = self._baseline_for(self._latest_baseline_cells(None))
        needle = query.strip().lower()
        hits = []
        for record in baseline.records.values():
            if market and record["market"] != market:
                continue
            if product_category and record["product_category"] != product_category:
                continue
            if status and record.get("status") != status:
                continue
            if needle and needle not in json.dumps(record, ensure_ascii=False).lower():
                continue
            hits.append({
                "record_id": record["record_id"],
                "market": record["market"],
                "product_category": record["product_category"],
                "status": record.get("status"),
                "effective_or_deadline_date": record.get("effective_or_deadline_date"),
                "regulation": record.get("regulation"),
                "requirement": record.get("requirement"),
            })
        limit = max(1, min(limit, 200))
        return {"baseline_version": baseline.version, "count": len(hits), "records": hits[:limit]}

    def get_record(self, record_id: str) -> dict[str, Any]:
        baseline = self._baseline_for(self._latest_baseline_cells(None))
        record = baseline.records.get(record_id)
        if record is None:
            return {"status": "not_found", "record_id": record_id}
        # History covers every stored version of this record's cell, so a changed record can be traced.
        cell_prefix = f"baseline/{record['market']}/{record['product_category']}/"
        history = []
        for name in sorted(self._names("baseline", self._baseline, cell_prefix)):
            match = BASELINE_BLOB.match(name)
            if not match:
                continue
            doc = self._document("baseline", self._baseline, name)
            for entry in doc["records"]:
                if entry.get("record_id") == record_id:
                    history.append({
                        "version": match.group(3),
                        "written_at": doc.get("written_at"),
                        "change_summary": doc.get("change_summary"),
                        "record": entry,
                    })
        return {"baseline_version": baseline.version, "record": record, "history": history}

    def get_label_requirements(self, request: dict[str, Any]) -> dict[str, Any]:
        market = request["market"]
        category = request["product_category"]
        pin = dict(request.get("pin") or {})
        baseline = self._resolve_baseline(market, category, pin.get("baseline_version"))
        # Compare against the canonical composite so pins with a different cell order still match.
        if pin.get("baseline_version"):
            pin["baseline_version"] = baseline.version
        rl_version, rules = self._resolve_rule_layer(market, category, pin.get("rule_layer_version"), baseline)
        pin_set = {k: v for k, v in pin.items() if v}
        return get_label_requirements({**request, "pin": pin_set}, baseline, rl_version, rules, _utc_now(),
                                      reviewers=self._reviewers())

    def get_rule(self, rule_id: str) -> dict[str, Any]:
        latest: dict[tuple[str, str], str] = {}
        for name in self._names("rules", self._rules, ""):
            match = RULE_BLOB.match(name)
            if match:
                market, category, version = match.groups()
                if version > latest.get((market, category), ""):
                    latest[(market, category)] = version
        for (market, category), version in sorted(latest.items()):
            doc = self._document("rules", self._rules, f"{market}/{category}/{version}.json")
            for rule in doc["rules"]:
                if rule["rule_id"] == rule_id:
                    baseline = self._baseline_for(self._latest_baseline_cells(None))
                    return {
                        "rule": rule,
                        "parent_record": baseline.records.get(rule["parent_record_id"]),
                        "rule_layer_version": doc["rule_layer_version"],
                        "baseline_version": baseline.version,
                    }
        return {"status": "not_found", "rule_id": rule_id}


def _run(call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Map registry errors to the response statuses in regulations-mcp.md."""
    try:
        return call()
    except (AssessmentUnavailable, SourceError) as exc:
        return {"status": "assessment_unavailable", "reason": str(exc), "retrieved_at": _utc_now()}
    except UnsupportedRequest as exc:
        return {"status": "unsupported_request", "reason": str(exc)}
    except KeyError as exc:
        return {"status": "invalid_request", "reason": f"missing field: {exc.args[0]}"}


def build_server(registry: Registry, **settings: Any) -> FastMCP:
    server = FastMCP("twinlabel-regulations", **settings)

    @server.tool()
    def baseline_status() -> dict[str, Any]:
        """Baseline and rule-layer versions, record counts and change summaries."""
        return _run(registry.baseline_status)

    @server.tool()
    def search_requirements(query: str = "", market: str | None = None,
                            product_category: str | None = None, status: str | None = None,
                            limit: int = 50) -> dict[str, Any]:
        """Search baseline records by free text and filters."""
        return _run(lambda: registry.search_requirements(query, market, product_category, status, limit))

    @server.tool()
    def get_record(record_id: str) -> dict[str, Any]:
        """Full baseline parent record by record_id."""
        return _run(lambda: registry.get_record(record_id))

    @server.tool()
    def get_label_requirements(request: dict[str, Any]) -> dict[str, Any]:
        """Approved rules applicable to a label request, with forthcoming records and coverage."""
        return _run(lambda: registry.get_label_requirements(request))

    @server.tool()
    def get_rule(rule_id: str) -> dict[str, Any]:
        """One rule with its review metadata and parent record."""
        return _run(lambda: registry.get_rule(rule_id))

    return server


def main() -> None:
    account_url = os.environ["REG_STORAGE_ACCOUNT_URL"]
    registry = Registry(
        blob_store(account_url, os.environ.get("REG_BASELINE_CONTAINER", "memory")),
        blob_store(account_url, os.environ.get("REG_RULE_CONTAINER", "rule-layer")),
    )
    server = build_server(
        registry,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8080")),
    )
    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
