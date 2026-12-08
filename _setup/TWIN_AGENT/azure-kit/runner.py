#!/usr/bin/env python3
"""Reference runner for the TwinLabel regulatory watch agent on Azure OpenAI / Microsoft Foundry.

STATUS: the tool implementations were tested locally with a file-system store. The Azure OpenAI
calls, the Blob store and the search provider were NOT tested against live services. Read it, run
one cell first, and fix what your environment needs.

Usage:
    python runner.py weekly   --run-date 2026-11-16
    python runner.py baseline --run-date 2026-11-16
    python runner.py topup    --run-date 2026-11-16

Environment (see README.md):
    AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_VERSION
    AZURE_OPENAI_API_KEY            (or leave unset to use Microsoft Entra ID via azure-identity)
    REASONING_EFFORT                optional: low | medium | high (reasoning models only)
    MAX_COMPLETION_TOKENS           optional positive per-response token limit
    STORE_BACKEND                   local (default) | blob
    STORE_ROOT                      local backend: directory holding memory/ and outputs/
    AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL (+ managed identity)
    MEMORY_CONTAINER, OUTPUT_CONTAINER, RUNS_CONTAINER   blob backend container names
"""
import argparse
import base64
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

KIT = Path(__file__).resolve().parent
MAX_TOOL_CHARS = 20000
MAX_MEMORY_BYTES = 100_000  # the original platform limit; relax if you like
MAX_FETCH_CHARS = 8000
MAX_SOURCE_BYTES = 15_000_000
LEGIFRANCE_ID = re.compile(r"^https?://(?:www\.)?legifrance\.gouv\.fr/.*?\b(LEGI(?:ARTI|TEXT)\d{12})\b")
PISTE_TOKEN_URL = "https://oauth.piste.gouv.fr/api/oauth/token"
PISTE_API_URL = "https://api.piste.gouv.fr/dila/legifrance/lf-engine-app"
LEGIFRANCE_MAX_ARTICLES = 60  # in-force articles returned per text; the agent can page with offset
EMAIL_HEADINGS = ["Headline", "Affected markets and product types", "What changed", "Physical-label impact",
                  "Digital-label impact", "Key dates", "Required action", "TwinLabel recommendation",
                  "Sources", "Confidence and gaps"]
MEMORY_PATH = re.compile(
    r"^(README\.md"
    r"|schema/[\w.-]+\.json"
    r"|baseline/[A-Z]{2,3}/[a-z_]+/v\d{3}\.json"
    r"|monitoring-plan/v\d{3}\.json"
    r"|changelog/\d{4}-\d{2}-\d{2}-\d{3}-[A-Z]{2,3}-[a-z_]+\.json"
    r"|runs/\d{4}-\d{2}-\d{2}-[\w-]+\.md)$")


# ----------------------------------------------------------------------------- stores
def clean(path: str) -> str:
    p = (path or "").strip().replace("\\", "/").lstrip("/")
    if not p or ".." in p.split("/"):
        raise ValueError("invalid path")
    return p


class LocalStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def list(self, prefix=""):
        names = (str(p.relative_to(self.root)).replace(os.sep, "/") for p in self.root.rglob("*") if p.is_file())
        return sorted(n for n in names if n.startswith(prefix))

    def exists(self, p):
        return (self.root / p).is_file()

    def read(self, p):
        return (self.root / p).read_text(encoding="utf-8")

    def write(self, p, content, overwrite=True):
        f = self.root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        if overwrite:
            f.write_text(content, encoding="utf-8")
        else:
            with f.open("x", encoding="utf-8") as stream:
                stream.write(content)


class EvidencePersistenceError(RuntimeError):
    pass


class BlobStore:
    """Azure Blob Storage. Memory is append-only; run reports use a separate mutable container."""

    def __init__(self, container, append_only=False):
        from azure.storage.blob import BlobServiceClient
        conn = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
        if conn:
            svc = BlobServiceClient.from_connection_string(conn)
        else:
            from azure.identity import DefaultAzureCredential
            svc = BlobServiceClient(os.environ["AZURE_STORAGE_ACCOUNT_URL"], credential=DefaultAzureCredential())
        self.c = svc.get_container_client(container)
        self.append_only = append_only

    def list(self, prefix=""):
        return sorted(b.name for b in self.c.list_blobs(name_starts_with=prefix))

    def exists(self, p):
        return self.c.get_blob_client(p).exists()

    def read(self, p):
        return self.c.download_blob(p).readall().decode("utf-8")

    def write(self, p, content, overwrite=True):
        if self.append_only and overwrite:
            raise PermissionError("this blob container is append-only")
        self.c.upload_blob(p, content.encode("utf-8"), overwrite=overwrite)


def make_stores():
    if os.environ.get("STORE_BACKEND", "local") == "blob":
        return (
            BlobStore(os.environ.get("MEMORY_CONTAINER", "memory"), append_only=True),
            BlobStore(os.environ.get("OUTPUT_CONTAINER", "outputs")),
            BlobStore(os.environ.get("RUNS_CONTAINER", "runs")),
        )
    root = Path(os.environ.get("STORE_ROOT", "./store"))
    return LocalStore(root / "memory"), LocalStore(root / "outputs"), LocalStore(root / "runs")


# ----------------------------------------------------------------------------- tools
def chunk(text, offset, max_chars):
    offset = max(int(offset or 0), 0)
    max_chars = min(int(max_chars or 30000), 60000)
    piece = text[offset:offset + max_chars]
    nxt = offset + len(piece)
    return {"content": piece, "offset": offset, "next_offset": nxt if nxt < len(text) else None, "total_chars": len(text)}


class Tools:
    READ_ONLY = {"memory_list", "memory_read", "baseline_index", "list_outputs", "read_output", "validate_json", "fetch_url"}

    def __init__(
        self,
        memory,
        outputs,
        workdir,
        read_only=False,
        run_reports=None,
        allowed_tools=None,
        allowed_memory_paths=None,
        evidence_store=None,
        evidence_prefix=None,
    ):
        self.memory, self.outputs, self.workdir, self.read_only = memory, outputs, Path(workdir), read_only
        self.run_reports = run_reports
        self.allowed_tools = set(allowed_tools) if allowed_tools is not None else None
        self.allowed_memory_paths = set(allowed_memory_paths) if allowed_memory_paths is not None else None
        self.evidence_store = evidence_store
        self.evidence_prefix = evidence_prefix
        self.evidence_session = uuid.uuid4().hex
        self.evidence_count = 0
        self.evidence_paths = []
        self.evidence_records = []
        self.fetch_cache = {}
        self.clear_source_activity()

    def _save_source_attempt(self, tool, url, status, body=None, **details):
        if self.evidence_store is None:
            return
        self.evidence_count += 1
        record = {
            "tool": tool,
            "url": url,
            "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status": status,
            **details,
        }
        if body is not None:
            record["body_sha256"] = hashlib.sha256(body).hexdigest()
            record["body_base64"] = base64.b64encode(body).decode("ascii")
            record["body_bytes"] = len(body)
        path = f"{self.evidence_prefix}/{self.evidence_session}-{self.evidence_count:04d}.json"
        try:
            self.evidence_store.write(path, json.dumps(record, ensure_ascii=False) + "\n", overwrite=False)
        except Exception as exc:
            raise EvidencePersistenceError(f"could not persist source evidence at {path}") from exc
        self.evidence_paths.append(path)
        self.evidence_records.append({"url": url, "path": path, "status": status, "tool": tool})

    def clear_source_activity(self):
        self.search_lead_urls = set()
        self.attempted_source_urls = set()
        self.successful_source_urls = set()
        self.failed_source_urls = set()

    def _record_source_activity(self, name, args, result):
        if name == "web_search" and isinstance(result, dict):
            self.search_lead_urls.update(
                item.get("url") for item in result.get("results", []) if item.get("url")
            )
            self.search_lead_urls.update(
                item.get("url") for item in result.get("planned_sources", []) if item.get("url")
            )
            api_urls = {
                "Federal Register API": "https://www.federalregister.gov/api/v1/documents.json",
                "GOV.UK Search API": "https://www.gov.uk/api/search.json",
            }
            self.search_lead_urls.update(api_urls.values())
            unavailable = {item.get("source") for item in result.get("unavailable_apis", [])}
            self.attempted_source_urls.update(api_urls.values())
            for source_name, url in api_urls.items():
                if source_name in unavailable:
                    self.failed_source_urls.add(url)
                else:
                    self.successful_source_urls.add(url)
        elif name == "fetch_url":
            url = args.get("url")
            if url:
                self.attempted_source_urls.add(url)
                if (
                    isinstance(result, dict)
                    and isinstance(result.get("status"), int)
                    and result["status"] < 400
                    and not result.get("error")
                    and (not result.get("note") or result.get("cached"))
                ):
                    self.successful_source_urls.add(url)
                else:
                    self.failed_source_urls.add(url)
        elif name == "run_shell":
            urls = re.findall(r"https?://[^\s\"'<>|]+", args.get("command", ""))
            urls = [url.rstrip("),.;]") for url in urls]
            self.attempted_source_urls.update(urls)
            fail_on_http = bool(re.search(r"(?:^|\s)--fail(?:-with-body)?(?:\s|$)", args.get("command", "")))
            if (isinstance(result, dict) and result.get("exit_code") == 0 and fail_on_http
                    and result.get("source_body_captured")):
                self.successful_source_urls.update(urls)
            else:
                self.failed_source_urls.update(urls)

    def _memory_store(self, path):
        if path.startswith("runs/") and self.run_reports is not None:
            return self.run_reports
        return self.memory

    def call(self, name, args):
        try:
            if self.read_only and name not in self.READ_ONLY:
                raise PermissionError(f"{name} is not available to the grader")
            if self.allowed_tools is not None and name not in self.allowed_tools:
                raise PermissionError(f"{name} is not available in this workflow")
            if name not in {"memory_list", "memory_read", "memory_write", "baseline_index", "write_output", "read_output",
                            "list_outputs", "validate_json", "run_shell", "web_search", "fetch_url"}:
                raise ValueError(f"unknown tool {name}")
            result = getattr(self, name)(**args)
        except EvidencePersistenceError:
            raise
        except Exception as e:  # tool errors go back to the model so it can correct itself
            result = {"error": f"{type(e).__name__}: {e}"}
        self._record_source_activity(name, args, result)
        text = json.dumps(result, ensure_ascii=False)
        if len(text) > 70000:
            text = json.dumps({"error": "result too large; use offset/max_chars or a narrower request"})
        return text

    # -- memory
    def memory_list(self, prefix=""):
        prefix = (prefix or "").replace("\\", "/").lstrip("/")
        paths = self.memory.list(prefix)
        if self.run_reports is not None:
            if not prefix or "runs/".startswith(prefix):
                paths.extend(self.run_reports.list("runs/"))
            elif prefix.startswith("runs/"):
                paths = self.run_reports.list(prefix)
        return {"paths": sorted(paths)}

    def memory_read(self, path, offset=0, max_chars=30000):
        p = clean(path)
        if self.allowed_memory_paths is not None and p not in self.allowed_memory_paths:
            raise PermissionError(f"{p} is not available in this cell")
        return chunk(self._memory_store(p).read(p), offset, max_chars)

    def memory_write(self, path, content):
        p = clean(path)
        if not MEMORY_PATH.match(p):
            raise ValueError("path does not match the memory layout (see the tool description)")
        if p == "README.md" or p.startswith("schema/"):
            raise PermissionError("README.md and schema/ are read-only")
        store = self._memory_store(p)
        if store.exists(p) and not p.startswith("runs/"):
            raise FileExistsError("file exists. The store is append-only: write the next version file instead")
        if len(content.encode("utf-8")) > MAX_MEMORY_BYTES:
            raise ValueError(f"file is larger than {MAX_MEMORY_BYTES} bytes; split it")
        if p.endswith(".json"):
            json.loads(content)
        m = re.match(r"^(baseline/[^/]+/[^/]+|monitoring-plan)/v(\d{3})\.json$", p)
        if m:
            existing = [int(re.search(r"/v(\d{3})\.json$", n).group(1)) for n in self.memory.list(m.group(1) + "/")
                        if re.search(r"/v\d{3}\.json$", n) and n.count("/") == p.count("/")]
            expected = (max(existing) + 1) if existing else 1
            if int(m.group(2)) != expected:
                raise ValueError(f"version must be v{expected:03d} (the next consecutive version)")
        store.write(p, content, overwrite=p.startswith("runs/"))
        return {"written": p, "bytes": len(content.encode("utf-8"))}

    def baseline_index(self):
        cells = {}
        for name in self.memory.list("baseline/"):
            m = re.match(r"baseline/([^/]+)/([^/]+)/v(\d{3})\.json$", name)
            if m:
                key, n = (m.group(1), m.group(2)), int(m.group(3))
                if key not in cells or n > cells[key][0]:
                    cells[key] = (n, name)
        out = []
        for (market, cat), (n, name) in sorted(cells.items()):
            recs = json.loads(self.memory.read(name)).get("records", [])
            out.append({"cell": f"{market}/{cat}", "latest_version": f"v{n:03d}", "path": name, "record_count": len(recs),
                        "record_ids": [r.get("record_id") for r in recs],
                        "oldest_last_verified_date": min((r.get("last_verified_date") or "" for r in recs), default="")})
        plans = [n for n in self.memory.list("monitoring-plan/") if n.endswith(".json")]
        return {"cell_count": len(out), "cells": out, "latest_monitoring_plan": plans[-1] if plans else None}

    # -- outputs
    def write_output(self, path, content):
        self.outputs.write(clean(path), content)
        return {"written": clean(path), "bytes": len(content.encode("utf-8"))}

    def read_output(self, path, offset=0, max_chars=30000):
        return chunk(self.outputs.read(clean(path)), offset, max_chars)

    def list_outputs(self, prefix=""):
        return {"paths": self.outputs.list((prefix or "").lstrip("/"))}

    # -- validation
    def validate_json(self, location, path):
        from jsonschema import Draft202012Validator
        store = self.memory if location == "memory" else self.outputs
        p = clean(path)
        doc = json.loads(store.read(p))
        errors = []

        def check(instance, schema_name, where):
            schema = json.loads(self.memory.read(f"schema/{schema_name}.schema.json"))
            for e in Draft202012Validator(schema).iter_errors(instance):
                errors.append(f"{where}: {'/'.join(str(x) for x in e.absolute_path)}: {e.message}")

        name = p.split("/")[-1]
        if p.startswith("baseline/"):
            for k in ("version", "written_at", "supersedes", "change_summary", "records"):
                if k not in doc:
                    errors.append(f"wrapper: missing key {k}")
            for i, r in enumerate(doc.get("records", [])):
                check(r, "record", f"records[{i}]")
        elif name in ("baseline.json", "radar.json", "top10.json", "topup-records.json"):
            for i, r in enumerate(doc.get("records", [])):
                check(r, "record", f"records[{i}]")
            if name == "top10.json" and len(doc.get("records", [])) != 10:
                errors.append("top10.json must contain exactly 10 records")
        elif p.startswith("monitoring-plan") or name == "monitoring-plan.json":
            for i, s in enumerate(doc.get("sources", [])):
                check(s, "monitoring-source", f"sources[{i}]")
        elif name.endswith("-event.json"):
            check(doc, "alert-event", "event")
        elif name.endswith("-email.json"):
            for k in ("to", "subject", "body_markdown"):
                if k not in doc:
                    errors.append(f"missing key {k}")
            if not re.match(r"^\[(CRITICAL|HIGH|MEDIUM|LOW)\] ", doc.get("subject", "")):
                errors.append("subject must start with [CRITICAL|HIGH|MEDIUM|LOW]")
            for h in EMAIL_HEADINGS:
                if f"## {h}" not in doc.get("body_markdown", ""):
                    errors.append(f"body is missing section '## {h}'")
        return {"valid": not errors, "errors": errors[:50]}

    # -- shell, search, fetch
    def run_shell(self, command, timeout_seconds=120):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.workdir), "LANG": "C.UTF-8"}
        urls = [url.rstrip("),.;]") for url in re.findall(r"https?://[^\s\"'<>|]+", command)]
        try:
            r = subprocess.run(["bash", "-c", command], cwd=self.workdir, env=env, capture_output=True, text=True,
                               timeout=min(int(timeout_seconds or 120), 300))
        except subprocess.TimeoutExpired:
            for url in urls:
                self._save_source_attempt("run_shell", url, "failed", error="timeout")
            return {"error": "timeout"}
        body = r.stdout.encode("utf-8")
        fail_on_http = bool(re.search(r"(?:^|\s)--fail(?:-with-body)?(?:\s|$)", command))
        captured = len(urls) == 1 and 0 < len(body) <= MAX_SOURCE_BYTES
        for url in urls:
            self._save_source_attempt(
                "run_shell", url,
                "success" if r.returncode == 0 and fail_on_http and captured else "unverified",
                body=body[:MAX_SOURCE_BYTES], truncated=len(body) > MAX_SOURCE_BYTES,
                exit_code=r.returncode, stderr=r.stderr[:MAX_TOOL_CHARS],
            )
        out = r.stdout + r.stderr
        return {
            "exit_code": r.returncode,
            "output": out[:MAX_TOOL_CHARS] + ("...[truncated]" if len(out) > MAX_TOOL_CHARS else ""),
            "source_body_captured": captured,
        }

    def web_search(self, query, max_results=8, since=None):
        query = (query or "").strip()
        if not query:
            raise ValueError("query must not be empty")

        since = since or (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
        try:
            since = datetime.date.fromisoformat(since).isoformat()
        except (TypeError, ValueError) as exc:
            raise ValueError("since must be an ISO 8601 date (YYYY-MM-DD)") from exc
        limit = min(max(int(max_results or 8), 1), 20)
        results_by_source = {
            "Federal Register API": [],
            "GOV.UK Search API": [],
        }
        unavailable_apis = []
        query_terms = self._search_terms(query)

        federal_params = {
            "per_page": limit,
            "order": "newest",
            "conditions[publication_date][gte]": since,
            "conditions[term]": query,
            "fields[]": ["document_number", "title", "publication_date", "html_url", "abstract", "agencies"],
        }
        sources = (
            ("Federal Register API", "https://www.federalregister.gov/api/v1/documents.json",
             urllib.parse.urlencode(federal_params, doseq=True)),
            ("GOV.UK Search API", "https://www.gov.uk/api/search.json",
             urllib.parse.urlencode({"q": query, "count": limit})),
        )
        for source_name, endpoint, params in sources:
            req = urllib.request.Request(
                f"{endpoint}?{params}",
                headers={"Accept": "application/json", "User-Agent": "TwinLabelRegulatoryWatch/1.0"},
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read(MAX_SOURCE_BYTES + 1)
                if len(raw) > MAX_SOURCE_BYTES:
                    self._save_source_attempt("web_search", req.full_url, "failed",
                                              body=raw[:MAX_SOURCE_BYTES], truncated=True)
                    unavailable_apis.append({"source": source_name, "error": "response exceeds capture limit"})
                    continue
            except (urllib.error.URLError, TimeoutError) as exc:
                self._save_source_attempt("web_search", req.full_url, "failed",
                                          error=f"{type(exc).__name__}: {exc}")
                unavailable_apis.append({"source": source_name, "error": f"{type(exc).__name__}: {exc}"})
                continue
            try:
                data = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._save_source_attempt("web_search", req.full_url, "failed", body=raw,
                                          error=f"{type(exc).__name__}: {exc}")
                unavailable_apis.append({"source": source_name, "error": f"{type(exc).__name__}: {exc}"})
                continue
            self._save_source_attempt("web_search", req.full_url, "success", body=raw)

            if source_name == "Federal Register API":
                for item in data.get("results", []):
                    result = {
                        "source": source_name,
                        "title": item.get("title"),
                        "url": item.get("html_url"),
                        "published_at": item.get("publication_date"),
                        "snippet": item.get("abstract") or "",
                        "agencies": [agency.get("name") for agency in item.get("agencies", [])],
                    }
                    if self._matches_search(result, query_terms):
                        results_by_source[source_name].append(result)
            else:
                for item in data.get("results", []):
                    published_at = item.get("public_timestamp")
                    if published_at and published_at[:10] < since:
                        continue
                    url = urllib.parse.urljoin("https://www.gov.uk", item.get("link", ""))
                    if urllib.parse.urlparse(url).hostname not in {"www.gov.uk", "gov.uk"}:
                        continue
                    result = {
                        "source": source_name,
                        "title": item.get("title"),
                        "url": url,
                        "published_at": published_at,
                        "snippet": item.get("description") or "",
                        "organisations": [org.get("title") for org in item.get("organisations", [])],
                    }
                    if self._matches_search(result, query_terms):
                        results_by_source[source_name].append(result)

        results = []
        while any(results_by_source.values()) and len(results) < limit:
            for source_name in results_by_source:
                if results_by_source[source_name] and len(results) < limit:
                    results.append(results_by_source[source_name].pop(0))
        planned_sources = self._planned_source_matches(query, limit)
        return {
            "since": since,
            "results": results,
            "planned_sources": planned_sources,
            "unavailable_apis": unavailable_apis,
            "coverage_note": (
                "This searches the official Federal Register and GOV.UK APIs and returns matching "
                "entries from the configured monitoring plan. It is not a general web search; "
                "check other jurisdictions through the official APIs, feeds, or pages listed in the plan."
            ),
        }

    @staticmethod
    def _search_terms(text):
        stop_words = {
            "about", "after", "before", "change", "changes", "for", "from", "new", "since",
            "the", "with", "and", "any", "law", "rule", "rules", "regulation", "regulations",
        }
        terms = set()
        for term in re.findall(r"[a-z0-9]+", text.lower()):
            if len(term) <= 2 or term in stop_words:
                continue
            if term.endswith("ing") and len(term) > 5:
                term = term[:-3]
            elif term.endswith("ed") and len(term) > 4:
                term = term[:-2]
            elif term.endswith("s") and len(term) > 4:
                term = term[:-1]
            terms.add(term)
        return terms

    @staticmethod
    def _matches_search(result, query_terms):
        if not query_terms:
            return True
        text = " ".join((result.get("title") or "", result.get("snippet") or "")).lower()
        text_terms = Tools._search_terms(text)
        return len(query_terms & text_terms) >= min(2, len(query_terms))

    def _planned_source_matches(self, query, limit):
        plan_paths = [p for p in self.memory.list("monitoring-plan/") if p.endswith(".json")]
        if not plan_paths:
            return []
        plan = json.loads(self.memory.read(sorted(plan_paths)[-1]))
        terms = self._search_terms(query)
        if not terms:
            return []

        matches = []
        for source in plan.get("sources", []):
            searchable = " ".join(str(source.get(field, "")) for field in (
                "market", "product_category", "topic", "source_name", "source_type", "what_to_watch"
            )).lower()
            score = sum(1 for term in terms if term in searchable)
            if score:
                matches.append((score, source))
        matches.sort(key=lambda item: (-item[0], item[1].get("source_name", "")))
        return [{
            "source_name": source.get("source_name"),
            "url": source.get("source_url"),
            "market": source.get("market"),
            "topic": source.get("topic"),
            "source_type": source.get("source_type"),
            "last_verified_date": source.get("last_verified_date"),
            "what_to_watch": source.get("what_to_watch"),
        } for _, source in matches[:limit]]

    def fetch_url(self, url, offset=0, max_chars=MAX_FETCH_CHARS):
        if not re.match(r"^https?://", url or ""):
            raise ValueError("url must start with http:// or https://")
        offset = max(0, int(offset or 0))
        max_chars = min(max(int(max_chars or MAX_FETCH_CHARS), 1), MAX_FETCH_CHARS)
        cache_key = (url, offset, max_chars)
        cached = self.fetch_cache.get(cache_key)
        if cached is not None:
            return {
                "url": url,
                "status": cached["status"],
                "content_type": cached["content_type"],
                "cached": True,
                "note": "Already fetched; use the earlier result in this conversation.",
            }
        # CELLAR returns RDF metadata by default; the XHTML accept header returns the full text.
        accept = "application/xhtml+xml, */*;q=0.1" if "publications.europa.eu/resource/celex" in url else "*/*"
        headers = {"User-Agent": "Mozilla/5.0 (compatible; TwinLabelRegWatch/1.0)", "Accept": accept}
        try:
            legifrance_text = self._legifrance_document(url)
            if legifrance_text is not None:
                # The Legifrance website is script-rendered; the PISTE API returns the text directly.
                status, ctype, data = 200, "text/plain; charset=utf-8", legifrance_text.encode("utf-8")
            else:
                for attempt in range(4):
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        status, ctype, data = resp.status, resp.headers.get("Content-Type", ""), resp.read(MAX_SOURCE_BYTES + 1)
                    # HTTP 202 with an empty body means the server is still preparing the document.
                    if status != 202 or data or attempt == 3:
                        break
                    time.sleep(20 * (attempt + 1))
        except urllib.error.HTTPError as e:
            self._save_source_attempt("fetch_url", url, "failed", http_status=e.code, error=f"HTTP {e.code}")
            return {"url": url, "status": e.code, "error": f"HTTP {e.code}"}
        except Exception as e:
            self._save_source_attempt("fetch_url", url, "failed", error=f"{type(e).__name__}: {e}")
            return {"url": url, "error": f"{type(e).__name__}: {e}"}
        if "rdf" in ctype.lower() and "publications.europa.eu/resource/celex" in url:
            error = "CELLAR returned RDF metadata, not document text"
            self._save_source_attempt("fetch_url", url, "failed", body=data, http_status=status,
                                      content_type=ctype, error=error)
            return {"url": url, "status": status, "error": error}
        if len(data) > MAX_SOURCE_BYTES:
            self._save_source_attempt("fetch_url", url, "failed", body=data[:MAX_SOURCE_BYTES],
                                      http_status=status, content_type=ctype, truncated=True)
            return {"url": url, "status": status, "error": "response exceeds evidence capture limit"}
        try:
            if "pdf" in ctype.lower() or data[:4] == b"%PDF":
                with tempfile.NamedTemporaryFile(suffix=".pdf", dir=self.workdir, delete=False) as f:
                    f.write(data)
                r = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, text=True, timeout=120)
                if r.returncode:
                    raise ValueError(f"PDF text extraction failed: {r.stderr[:MAX_TOOL_CHARS]}")
                text = r.stdout
            else:
                m = re.search(r"charset=([\w-]+)", ctype)
                text = data.decode(m.group(1) if m else "utf-8", errors="replace")
                if "html" in ctype.lower() or text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
                    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
                    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
                text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
        except (ValueError, LookupError, OSError, subprocess.TimeoutExpired) as exc:
            self._save_source_attempt("fetch_url", url, "failed", body=data, http_status=status,
                                      content_type=ctype, error=f"{type(exc).__name__}: {exc}")
            raise
        out = chunk(text, offset, max_chars)
        out.update({"url": url, "status": status, "content_type": ctype})
        if legifrance_text is not None:
            out["source_api"] = "PISTE Legifrance"
        if not text:
            out["note"] = "empty body: possible bot wall"
        elif status < 400:
            self.fetch_cache[cache_key] = {
                "status": status,
                "content_type": ctype,
            }
        self._save_source_attempt("fetch_url", url, "success" if text and status < 400 else "failed",
                                  body=data, http_status=status, content_type=ctype,
                                  offset=offset, max_chars=max_chars)
        return out

    _piste_token = None
    _piste_expiry = 0.0

    def _piste_access_token(self):
        if self._piste_token and time.time() < self._piste_expiry:
            return self._piste_token
        body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                       "client_id": os.environ["PISTE_CLIENT_ID"],
                                       "client_secret": os.environ["PISTE_CLIENT_SECRET"],
                                       "scope": "openid"}).encode()
        req = urllib.request.Request(PISTE_TOKEN_URL, data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.load(resp)
        self._piste_token = payload["access_token"]
        self._piste_expiry = time.time() + int(payload.get("expires_in", 3600)) - 60
        return self._piste_token

    def _piste_post(self, path, body):
        req = urllib.request.Request(PISTE_API_URL + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self._piste_access_token()}",
                                              "Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)

    def _legifrance_document(self, url):
        """Plain text of a Legifrance article or text via the PISTE API; None when not applicable."""
        match = LEGIFRANCE_ID.match(url)
        if not match or not os.environ.get("PISTE_CLIENT_ID") or not os.environ.get("PISTE_CLIENT_SECRET"):
            return None
        identifier = match.group(1)
        if identifier.startswith("LEGIARTI"):
            article = self._piste_post("/consult/getArticle", {"id": identifier})["article"]
            return f"{article.get('num') or ''} ({article.get('etat') or ''})\n{article.get('texte') or ''}".strip()
        part = self._piste_post("/consult/legiPart", {"textId": identifier, "date": int(time.time() * 1000)})
        refs = []

        def collect(node):
            refs.extend(node.get("articles", []))
            for section in node.get("sections", []):
                collect(section)

        collect(part)
        in_force = [a for a in refs if a.get("etat") == "VIGUEUR"]
        status = part.get("etat") or ("abrogé" if part.get("textAbroge") else "en vigueur")
        parts = [f"{part.get('title') or identifier} ({status})"]
        for ref in in_force[:LEGIFRANCE_MAX_ARTICLES]:
            article = self._piste_post("/consult/getArticle", {"id": ref["id"]})["article"]
            parts.append(f"{article.get('num') or ref.get('num') or ''}\n{article.get('texte') or ''}".strip())
        if len(in_force) > LEGIFRANCE_MAX_ARTICLES:
            parts.append(f"[{len(in_force) - LEGIFRANCE_MAX_ARTICLES} further in-force articles not included]")
        return "\n\n".join(parts)


# ----------------------------------------------------------------------------- model loop
def build_client():
    from openai import AzureOpenAI
    kwargs = dict(azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
                  api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2025-04-01-preview"),
                  max_retries=0)
    if os.environ.get("AZURE_OPENAI_API_KEY"):
        kwargs["api_key"] = os.environ["AZURE_OPENAI_API_KEY"]
    else:
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider
        kwargs["azure_ad_token_provider"] = get_bearer_token_provider(
            DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")
    return AzureOpenAI(**kwargs)


def compact(messages, keep_last=8, limit=1500):
    """Trim old tool results so a long run stays inside the context window. State lives in files."""
    for m in messages[:-keep_last]:
        if m.get("role") == "tool" and len(m["content"]) > limit:
            m["content"] = m["content"][:800] + "...[older tool output trimmed]"


def rate_limit_retry_delay(headers, attempt):
    retry_after_ms = headers.get("retry-after-ms")
    retry_after = headers.get("retry-after")
    try:
        server_delay = float(retry_after_ms) / 1000 if retry_after_ms else float(retry_after)
    except (TypeError, ValueError):
        server_delay = 0.0
    return max(server_delay, min(60.0 * 2 ** attempt, 300.0))


class ModelRequestTimeout(Exception):
    """A model request timed out after the SDK's retries."""


def run_agent(
    client,
    deployment,
    messages,
    tools,
    schemas,
    max_steps,
    compact_history=True,
    tool_choice="auto",
    response_format=None,
):
    from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError

    max_completion_tokens = os.environ.get("MAX_COMPLETION_TOKENS")
    if max_completion_tokens:
        try:
            max_completion_tokens = int(max_completion_tokens)
        except ValueError as exc:
            raise ValueError("MAX_COMPLETION_TOKENS must be a positive integer") from exc
        if max_completion_tokens <= 0:
            raise ValueError("MAX_COMPLETION_TOKENS must be a positive integer")
    for _ in range(max_steps):
        if compact_history:
            compact(messages)
        kwargs = dict(model=deployment, messages=messages, tools=schemas, tool_choice=tool_choice)
        if os.environ.get("REASONING_EFFORT"):
            kwargs["reasoning_effort"] = os.environ["REASONING_EFFORT"]
        if max_completion_tokens:
            kwargs["max_completion_tokens"] = max_completion_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format
        for attempt in range(6):
            try:
                resp = client.chat.completions.create(**kwargs)
                break
            except RateLimitError as e:
                if attempt == 5:
                    raise
                delay = rate_limit_retry_delay(e.response.headers, attempt)
                print(f"model rate limited; retrying in {delay:g}s", file=sys.stderr)
                time.sleep(delay)
            except (APIConnectionError, APIStatusError) as e:
                if isinstance(e, APIStatusError) and (
                    e.status_code == 408 or (e.status_code == 504 and attempt == 5)
                ):
                    raise ModelRequestTimeout(str(e)) from e
                if isinstance(e, APITimeoutError) and attempt == 5:
                    raise ModelRequestTimeout(str(e)) from e
                if (isinstance(e, APIStatusError) and e.status_code < 500) or attempt == 5:
                    raise
                delay = 2 ** attempt * 3
                print(f"model request failed ({type(e).__name__}); retrying in {delay}s", file=sys.stderr)
                time.sleep(delay)
        msg = resp.choices[0].message
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [{"id": t.id, "type": "function",
                                    "function": {"name": t.function.name, "arguments": t.function.arguments}}
                                   for t in msg.tool_calls]
        messages.append(entry)
        if not msg.tool_calls:
            if not msg.content:
                choice = resp.choices[0]
                usage = resp.usage
                print(
                    "model returned an empty final response "
                    f"(finish_reason={choice.finish_reason!r}, refusal={msg.refusal!r}, "
                    f"prompt_tokens={getattr(usage, 'prompt_tokens', None)}, "
                    f"completion_tokens={getattr(usage, 'completion_tokens', None)})",
                    file=sys.stderr,
                )
            return msg.content or ""
        for t in msg.tool_calls:
            try:
                args = json.loads(t.function.arguments or "{}")
                result = tools.call(t.function.name, args)
            except json.JSONDecodeError as e:
                result = json.dumps({"error": f"invalid JSON arguments: {e}"})
            print(f"  tool {t.function.name} -> {result[:100]}", file=sys.stderr)
            messages.append({"role": "tool", "tool_call_id": t.id, "content": result})
    raise RuntimeError("max_steps reached without a final answer")


def grade(client, deployment, kind, run_date, memory, outputs, run_reports, schemas, workdir, max_steps):
    tools = Tools(memory, outputs, workdir, read_only=True, run_reports=run_reports)
    ro = [s for s in schemas if s["function"]["name"] in Tools.READ_ONLY]
    rubric = (KIT / "prompts" / f"rubric_{kind}.md").read_text(encoding="utf-8")
    messages = [{"role": "system", "content": (KIT / "prompts" / "grader_system.md").read_text(encoding="utf-8")},
                {"role": "user", "content": f"Run kind: {kind}\nRun date: {run_date}\n\nRUBRIC:\n{rubric}\n\nInspect the deliverables with the tools and grade them."}]
    text = run_agent(client, deployment, messages, tools, ro, max_steps)
    try:
        return json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return {"satisfied": False, "failed_criteria": [{"id": "grader", "problem": "grader did not return JSON", "how_to_fix": ""}], "raw": text}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["baseline", "topup", "weekly", "curator", "email"])
    ap.add_argument("--test", action="store_true", help="with email: send one test message; does not run the Watch")
    default_run_date = os.environ.get("TWINLABEL_RUN_DATE") or datetime.datetime.now(
        datetime.timezone.utc
    ).strftime("%Y-%m-%d")
    ap.add_argument("--run-date", default=default_run_date)
    ap.add_argument("--max-rounds", type=int)
    ap.add_argument("--max-steps", type=int, default=400)
    args = ap.parse_args()
    if args.kind == "email":
        if not args.test:
            ap.error("email requires --test")
        from send_outbox import send_test_message
        raise SystemExit(send_test_message())
    rounds = args.max_rounds or {"baseline": 3, "topup": 2, "weekly": 2, "curator": 2}[args.kind]

    memory, outputs, run_reports = make_stores()
    schemas = json.loads((KIT / "tools.json").read_text(encoding="utf-8"))
    workdir = tempfile.mkdtemp(prefix="regwatch-")
    try:
        if args.kind == "weekly":
            from weekly_workflow import run_weekly_cells
            result = run_weekly_cells(
                client=None,
                deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT"),
                run_date=args.run_date,
                max_steps=args.max_steps,
                memory=memory,
                outputs=outputs,
                run_reports=run_reports,
                all_schemas=schemas,
                workdir=workdir,
                markets=[
                    value.strip()
                    for value in os.environ.get("TWINLABEL_MARKETS", "").split(",")
                    if value.strip()
                ] or None,
                categories=[
                    value.strip()
                    for value in os.environ.get("TWINLABEL_CATEGORIES", "").split(",")
                    if value.strip()
                ] or None,
                client_factory=build_client,
            )
            if result.get("partial"):
                print(f"weekly watch partially completed; report in runs/{result['output_prefix']}")
            else:
                print(f"weekly watch outputs written under {result['output_prefix']}")
        else:
            client, deployment = build_client(), os.environ["AZURE_OPENAI_DEPLOYMENT"]
            tools = Tools(memory, outputs, workdir, run_reports=run_reports)
            system_file = "system_curator.md" if args.kind == "curator" else "system_prompt.md"
            system = (KIT / "prompts" / system_file).read_text(encoding="utf-8")
            task = (KIT / "prompts" / f"task_{args.kind}.md").read_text(encoding="utf-8").replace("{RUN_DATE}", args.run_date)
            messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
            for rnd in range(1, rounds + 1):
                print(f"== round {rnd}: generator", file=sys.stderr)
                run_agent(client, deployment, messages, tools, schemas, args.max_steps)
                print(f"== round {rnd}: grader", file=sys.stderr)
                verdict = grade(client, deployment, args.kind, args.run_date, memory, outputs, run_reports, schemas, workdir, 120)
                outputs.write(f"grader/round-{rnd}.json", json.dumps(verdict, indent=2, ensure_ascii=False))
                if verdict.get("satisfied"):
                    print("satisfied")
                    break
                messages.append({"role": "user", "content": "An independent grader found problems. Fix every one. Never modify existing memory files: "
                                 "write the next version files instead. Then validate again.\n" +
                                 json.dumps(verdict.get("failed_criteria", []), ensure_ascii=False)})
            else:
                print("stopped after the last round without a satisfied verdict; the last round's files are still publishable by design")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
