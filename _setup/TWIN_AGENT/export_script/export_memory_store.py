#!/usr/bin/env python3
"""Export a Claude Managed Agents memory store: all memories plus platform version history.

Usage:
    export ANTHROPIC_API_KEY=sk-ant-...
    python3 export_memory_store.py                      # lists your stores and their IDs
    python3 export_memory_store.py memstore_XXXX        # exports that store to ./memory_export/

Output:
    memory_export/memories/<path>             current content, original folder layout
    memory_export/memories_index.json         id, path, updated_at for every memory
    memory_export/versions/<mem_id>/<n>_<memver_id>.json   platform audit history
    memory_export/versions_index.json         all version metadata

NOTE: written from the public API docs, not tested against your account.
Stdlib only. Endpoints are beta; header values may change.
export ANTHROPIC_API_KEY='REDACTED'


"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.anthropic.com"
HEADERS = {
    "anthropic-version": "2023-06-01",
    "anthropic-beta": "agent-memory-2026-07-22",
    "X-Api-Key": os.environ.get("ANTHROPIC_API_KEY", "REDACTED"),
}
OUT = "memory_export"


def get(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    for attempt in range(5):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            sys.exit(f"HTTP {e.code} for {url}\n{e.read().decode()[:500]}")


def paginate(path, params):
    page = None
    while True:
        res = get(path, {**params, "page": page})
        for item in res.get("data", []):
            yield item
        page = res.get("next_page")
        if not page:
            break


def write(rel, content):
    full = os.path.join(OUT, rel.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


def main():
    if not HEADERS["X-Api-Key"]:
        sys.exit("Set ANTHROPIC_API_KEY first.")
    if len(sys.argv) < 2:
        for s in paginate("/v1/memory_stores", {"limit": 100}):
            print(s.get("id"), "-", s.get("name"))
        return
    store = sys.argv[1]

    # 1. All memories, full content (view=full caps page size at 20)
    memories = []
    for m in paginate(f"/v1/memory_stores/{store}/memories",
                      {"view": "full", "limit": 20, "depth": 0}):
        memories.append({k: m.get(k) for k in ("id", "path", "updated_at", "content_sha256")})
        write("memories" + m["path"], m.get("content") or "")
    write("memories_index.json", json.dumps(memories, indent=2))
    print(f"memories: {len(memories)}")

    # 2. Platform version history (retained ~30 days, so export it now)
    versions = []
    for v in paginate(f"/v1/memory_stores/{store}/memory_versions",
                      {"view": "full", "limit": 20}):
        if v.get("content") is None:  # fall back to retrieving the full version
            v = get(f"/v1/memory_stores/{store}/memory_versions/{v['id']}")
        versions.append({k: v.get(k) for k in ("id", "memory_id", "operation", "created_at")})
        stamp = (v.get("created_at") or "").replace(":", "-")
        write(f"versions/{v.get('memory_id')}/{stamp}_{v['id']}.json", json.dumps(v, indent=2))
    write("versions_index.json", json.dumps(versions, indent=2))
    print(f"versions: {len(versions)}")
    print(f"done -> ./{OUT}/")


if __name__ == "__main__":
    main()
