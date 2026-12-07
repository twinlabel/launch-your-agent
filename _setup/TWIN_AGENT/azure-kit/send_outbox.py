#!/usr/bin/env python3
"""Send a weekly run's outbox email drafts through Resend.

Dry run is the default. Pass --send to call the Resend API. Each sent draft gets a
marker under weekly/<date>/sent/ so a re-run does not send it again.
"""
import argparse
import json
import os
import sys
import urllib.request

RESEND_URL = "https://api.resend.com/emails"
DEFAULT_SENDER = "regwatchrun@mail.twinlabel.se"
DEFAULT_RECIPIENTS = "markus@twinlabel.se"


class BlobOutbox:
    """Reads and writes the run's outputs and sent markers in the outputs container."""

    def __init__(self, container):
        self.c = container

    def list_emails(self, prefix):
        return sorted(
            b.name for b in self.c.list_blobs(name_starts_with=prefix)
            if b.name.endswith("-email.json")
        )

    def read(self, name):
        return self.c.download_blob(name).readall().decode("utf-8")

    def exists(self, name):
        return self.c.get_blob_client(name).exists()

    def write(self, name, text):
        self.c.upload_blob(name, text.encode("utf-8"), overwrite=False)


def build_payload(email, sender, recipients):
    return {
        "from": sender,
        "to": recipients,
        "subject": email["subject"],
        "text": email["body_markdown"],
    }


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


def send_run(outbox, run_date, sender, recipients, send, api_key, post=post_resend):
    prefix = f"weekly/{run_date}/outbox/"
    results = []
    for name in outbox.list_emails(prefix):
        marker = f"weekly/{run_date}/sent/{os.path.basename(name)}.json"
        if outbox.exists(marker):
            results.append((name, "already_sent"))
            continue
        email = json.loads(outbox.read(name))
        payload = build_payload(email, sender, recipients)
        if not send:
            print(f"DRY RUN {name}: to={recipients} subject={payload['subject']!r}")
            results.append((name, "dry_run"))
            continue
        response = post(api_key, payload, f"{run_date}:{os.path.basename(name)}")
        outbox.write(marker, json.dumps({"resend_id": response.get("id"), "subject": payload["subject"]}))
        print(f"SENT {name} resend_id={response.get('id')}")
        results.append((name, "sent"))
    return results


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-date", required=True)
    ap.add_argument("--send", action="store_true", help="call Resend; without this, dry run only")
    args = ap.parse_args(argv[1:])
    sender = os.environ.get("REGWATCH_SENDER", DEFAULT_SENDER)
    recipients = [r.strip() for r in os.environ.get("REGWATCH_RECIPIENTS", DEFAULT_RECIPIENTS).split(",") if r.strip()]
    api_key = os.environ.get("RESEND_API_KEY", "")
    if args.send and not api_key:
        print("RESEND_API_KEY is not set", file=sys.stderr)
        return 2

    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import BlobServiceClient

    svc = BlobServiceClient(os.environ["AZURE_STORAGE_ACCOUNT_URL"], credential=DefaultAzureCredential())
    container = svc.get_container_client(os.environ.get("OUTPUT_CONTAINER", "outputs"))
    send_run(BlobOutbox(container), args.run_date, sender, recipients, args.send, api_key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
