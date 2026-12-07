import json
import unittest

from send_outbox import send_run

RUN = "2026-12-07"
SENDER = "regwatchrun@mail.twinlabel.se"
TO = ["markus@twinlabel.se"]


class FakeOutbox:
    def __init__(self, files):
        self.files = dict(files)

    def list_emails(self, prefix):
        return sorted(n for n in self.files if n.startswith(prefix) and n.endswith("-email.json"))

    def read(self, name):
        return self.files[name]

    def exists(self, name):
        return name in self.files

    def write(self, name, text):
        self.files[name] = text


def _email(subject="[HIGH] [UK] test"):
    return json.dumps({"to": ["placeholder"], "subject": subject, "body_markdown": "## Headline\nx"})


class SendOutboxTests(unittest.TestCase):
    def setUp(self):
        self.outbox = FakeOutbox({f"weekly/{RUN}/outbox/001-email.json": _email()})

    def test_dry_run_sends_nothing_and_writes_no_marker(self):
        calls = []
        results = send_run(self.outbox, RUN, SENDER, TO, False, "k", post=lambda *a: calls.append(a))
        self.assertEqual(results, [(f"weekly/{RUN}/outbox/001-email.json", "dry_run")])
        self.assertEqual(calls, [])
        self.assertFalse(any("/sent/" in n for n in self.outbox.files))

    def test_send_posts_configured_recipients_and_records_marker(self):
        calls = []

        def post(key, payload, idem):
            calls.append((key, payload, idem))
            return {"id": "re_1"}

        send_run(self.outbox, RUN, SENDER, TO, True, "k", post=post)
        self.assertEqual(len(calls), 1)
        key, payload, idem = calls[0]
        self.assertEqual(payload["to"], TO)
        self.assertEqual(payload["from"], SENDER)
        self.assertEqual(payload["subject"], "[HIGH] [UK] test")
        self.assertEqual(idem, f"{RUN}:001-email.json")
        self.assertIn(f"weekly/{RUN}/sent/001-email.json.json", self.outbox.files)

    def test_rerun_does_not_resend_marked_email(self):
        def post(*a):
            return {"id": "re_1"}

        send_run(self.outbox, RUN, SENDER, TO, True, "k", post=post)
        calls = []
        results = send_run(self.outbox, RUN, SENDER, TO, True, "k", post=lambda *a: calls.append(a))
        self.assertEqual(calls, [])
        self.assertEqual(results[0][1], "already_sent")


class PostResendTests(unittest.TestCase):
    def test_request_sends_non_default_user_agent(self):
        from unittest import mock
        import send_outbox

        captured = {}

        class Resp:
            def read(self):
                return b'{"id": "re_2"}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            return Resp()

        with mock.patch.object(send_outbox.urllib.request, "urlopen", fake_urlopen):
            send_outbox.post_resend("k", {"to": TO}, "idem")
        self.assertNotIn("Python-urllib", captured["req"].get_header("User-agent"))


if __name__ == "__main__":
    unittest.main()
