#!/usr/bin/env python3
"""Email the latest weekly run report through Resend.

Only the run report is sent, as plain text. Alert drafts in outbox/ are never sent.
Sent on succeeded, partial and failed runs. A send failure is written to the run
status report and never changes the exit code. Dry run is the default; pass --send
to call the Resend API. A marker under email-sent/ stops a re-run from sending twice.
The Resend key is read from Key Vault at send time and held in memory only.
"""
import argparse
import json
import os
import re
import sys
import urllib.request
import uuid

RESEND_URL = "https://api.resend.com/emails"
DEFAULT_SENDER = "regwatchrun@mail.twinlabel.se"
DEFAULT_RECIPIENTS = "markus@twinlabel.se"
DEFAULT_KEY_VAULT_URL = "https://kv-tlreg-1d5d78.vault.azure.net/"
RESEND_SECRET_NAME = "resend-api-key"
SENDABLE_STATUSES = {"succeeded", "partial", "failed"}
STATUS_RE = re.compile(r"^- Execution status: \*\*(\w+)\*\*", re.MULTILINE)
CELLS_RE = re.compile(r"^- Cell completion: \*\*(\d+)/(\d+)", re.MULTILINE)


class BlobRuns:
    """Reads and writes run status, run reports and sent markers in the runs container."""

    def __init__(self, container):
        self.c = container

    def list(self, prefix):
        return sorted(b.name for b in self.c.list_blobs(name_starts_with=prefix))

    def read(self, name):
        return self.c.download_blob(name).readall().decode("utf-8")

    def exists(self, name):
        return self.c.get_blob_client(name).exists()

    def write(self, name, text):
        self.c.upload_blob(name, text.encode("utf-8"), overwrite=True)


def latest_status(store, run_date):
    names = [n for n in store.list(f"run-status/{run_date}/") if n.endswith(".md")]
    return names[-1] if names else None


def parse_status(text):
    status = STATUS_RE.search(text)
    cells = CELLS_RE.search(text)
    completion = (int(cells.group(1)), int(cells.group(2))) if cells else None
    return (status.group(1) if status else "unknown"), completion


def build_subject(run_date, status, completion):
    cells = f"cells {completion[0]}/{completion[1]}" if completion else "cells N/A"
    return f"Regulatory Watch {run_date}: {status} ({cells})"


def build_payload(subject, body, sender, recipients):
    return {"from": sender, "to": recipients, "subject": subject, "text": body}


def env_settings():
    sender = os.environ.get("REGWATCH_SENDER", DEFAULT_SENDER)
    recipients = [r.strip() for r in os.environ.get("REGWATCH_RECIPIENTS", DEFAULT_RECIPIENTS).split(",") if r.strip()]
    return sender, recipients


def read_api_key():
    from azure.identity import DefaultAzureCredential
    from azure.keyvault.secrets import SecretClient

    client = SecretClient(os.environ.get("KEY_VAULT_URL", DEFAULT_KEY_VAULT_URL), DefaultAzureCredential())
    value = client.get_secret(RESEND_SECRET_NAME).value
    if not value:
        raise RuntimeError(f"Key Vault secret {RESEND_SECRET_NAME} is empty")
    return value


def post_resend(api_key, payload, idempotency_key):
    req = urllib.request.Request(
        RESEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
            # Resend sits behind Cloudflare, which rejects the default Python-urllib agent (error 1010).
            "User-Agent": "twinlabel-regwatch/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def record_failure(store, status_name, status_text, error):
    detail = str(error).replace("\n", " ")[:500]
    line = f"Email: not sent — {type(error).__name__}: {detail}"
    store.write(status_name, status_text.rstrip("\n") + f"\n\n{line}\n")
    print(line, file=sys.stderr)


def send_run(store, run_date, sender, recipients, send, get_key, post=post_resend):
    """Send the run report for the latest run status of run_date. Returns a result label."""
    status_name = latest_status(store, run_date)
    if status_name is None:
        print(f"no run status for {run_date}; nothing to send")
        return "no_run_status"
    status_text = store.read(status_name)
    status, completion = parse_status(status_text)
    if status not in SENDABLE_STATUSES:
        print(f"run status is {status!r}; not sending")
        return f"skipped_{status}"
    subject = build_subject(run_date, status, completion)
    if not send:
        print(f"DRY RUN {status_name}: to={recipients} subject={subject!r}")
        return "dry_run"
    marker = f"email-sent/{run_date}/{os.path.basename(status_name)}.json"
    if store.exists(marker):
        return "already_sent"
    report_name = f"runs/{run_date}-watch.md"
    body = store.read(report_name) if store.exists(report_name) else status_text
    try:
        payload = build_payload(subject, body, sender, recipients)
        response = post(get_key(), payload, f"{run_date}:{os.path.basename(status_name)}")
    except Exception as exc:  # a failed send must not fail the run
        record_failure(store, status_name, status_text, exc)
        return "failed"
    store.write(marker, json.dumps({"resend_id": response.get("id"), "subject": subject}))
    print(f"SENT {subject!r} resend_id={response.get('id')}")
    return "sent"


def send_test_message(get_key=read_api_key, post=post_resend):
    """Send one test message to the configured recipients. Does not run the Watch. Returns an exit code."""
    sender, recipients = env_settings()
    payload = build_payload("Regulatory Watch email test", "Test message. No Watch run was executed.", sender, recipients)
    try:
        response = post(get_key(), payload, str(uuid.uuid4()))
    except Exception as exc:
        print(f"TEST FAILED {type(exc).__name__}: {str(exc)[:500]}", file=sys.stderr)
        return 1
    print(f"TEST SENT to={recipients} resend_id={response.get('id')}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-date", required=True)
    ap.add_argument("--send", action="store_true", help="call Resend; without this, dry run only")
    args = ap.parse_args(argv[1:])
    sender, recipients = env_settings()
    try:
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient

        svc = BlobServiceClient(os.environ["AZURE_STORAGE_ACCOUNT_URL"], credential=DefaultAzureCredential())
        container = svc.get_container_client(os.environ.get("RUNS_CONTAINER", "runs"))
        send_run(BlobRuns(container), args.run_date, sender, recipients, args.send, read_api_key)
    except Exception as exc:  # report and exit 0: the run's own result is decided by runner.py
        print(f"email step error: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
