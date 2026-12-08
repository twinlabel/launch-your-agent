import json
import unittest

from send_outbox import build_subject, parse_status, send_run, send_test_message

RUN = "2026-12-07"
SENDER = "regwatchrun@mail.twinlabel.se"
TO = ["markus@twinlabel.se"]
STATUS_NAME = f"run-status/{RUN}/20261207T080000000000Z-abcd1234.md"
REPORT_NAME = f"runs/{RUN}-watch.md"


def key():
    return "k"


def no_key():
    raise AssertionError("the Key Vault secret must not be read")


def _status(status="succeeded", cells="**12/12 (100.0%)**"):
    return "\n".join([
        f"# Weekly run status — {RUN}",
        "",
        f"- Execution status: **{status}**",
        f"- Cell completion: {cells} (validated cells / selected cells).",
        "",
    ])


class FakeRuns:
    def __init__(self, files):
        self.files = dict(files)

    def list(self, prefix):
        return sorted(n for n in self.files if n.startswith(prefix))

    def read(self, name):
        return self.files[name]

    def exists(self, name):
        return name in self.files

    def write(self, name, text):
        self.files[name] = text


def _post_ok(*args):
    return {"id": "re_1"}


class SendRunTests(unittest.TestCase):
    def store(self, status="succeeded", cells="**12/12 (100.0%)**", report=True):
        files = {STATUS_NAME: _status(status, cells)}
        if report:
            files[REPORT_NAME] = "# Weekly watch\n\nBody text."
        return FakeRuns(files)

    def test_parses_status_and_cell_completion(self):
        self.assertEqual(parse_status(_status("partial", "**9/12 (75.0%)**")), ("partial", (9, 12)))
        self.assertEqual(parse_status(_status("failed", "N/A (0/0)")), ("failed", None))

    def test_subject_comes_from_run_status_not_alert_severity(self):
        self.assertEqual(
            build_subject(RUN, "partial", (9, 12)),
            "Regulatory Watch 2026-12-07: partial (cells 9/12)",
        )

    def test_sends_report_as_plain_text_on_succeeded_partial_and_failed(self):
        for status in ("succeeded", "partial", "failed"):
            with self.subTest(status=status):
                calls = []

                def post(key, payload, idem):
                    calls.append(payload)
                    return {"id": "re_1"}

                result = send_run(self.store(status), RUN, SENDER, TO, True, key, post=post)
                self.assertEqual(result, "sent")
                self.assertEqual(calls[0]["subject"], f"Regulatory Watch {RUN}: {status} (cells 12/12)")
                self.assertEqual(calls[0]["text"], "# Weekly watch\n\nBody text.")
                self.assertEqual(calls[0]["to"], TO)
                self.assertEqual(calls[0]["from"], SENDER)
                self.assertNotIn("html", calls[0])

    def test_running_or_missing_status_is_not_sent(self):
        calls = []
        self.assertEqual(send_run(self.store("running"), RUN, SENDER, TO, True, no_key, post=lambda *a: calls.append(a)), "skipped_running")
        self.assertEqual(send_run(FakeRuns({}), RUN, SENDER, TO, True, no_key, post=lambda *a: calls.append(a)), "no_run_status")
        self.assertEqual(calls, [])

    def test_dry_run_sends_nothing_and_writes_no_marker(self):
        store = self.store()
        calls = []
        self.assertEqual(send_run(store, RUN, SENDER, TO, False, no_key, post=lambda *a: calls.append(a)), "dry_run")
        self.assertEqual(calls, [])
        self.assertFalse(any(n.startswith("email-sent/") for n in store.files))

    def test_rerun_does_not_resend_the_same_status(self):
        store = self.store()
        self.assertEqual(send_run(store, RUN, SENDER, TO, True, key, post=_post_ok), "sent")
        calls = []
        self.assertEqual(send_run(store, RUN, SENDER, TO, True, no_key, post=lambda *a: calls.append(a)), "already_sent")
        self.assertEqual(calls, [])

    def test_report_falls_back_to_status_when_no_report_was_written(self):
        calls = []

        def post(key, payload, idem):
            calls.append(payload)
            return {"id": "re_2"}

        send_run(self.store("failed", "N/A (0/0)", report=False), RUN, SENDER, TO, True, key, post=post)
        self.assertIn("- Execution status: **failed**", calls[0]["text"])
        self.assertEqual(calls[0]["subject"], f"Regulatory Watch {RUN}: failed (cells N/A)")

    def test_send_failure_is_logged_to_run_status_and_not_raised(self):
        store = self.store()

        def post(*args):
            raise OSError("resend unreachable")

        self.assertEqual(send_run(store, RUN, SENDER, TO, True, key, post=post), "failed")
        status_text = store.files[STATUS_NAME]
        self.assertIn("- Execution status: **succeeded**", status_text)
        self.assertIn("Email: not sent — OSError: resend unreachable", status_text)
        self.assertFalse(any(n.startswith("email-sent/") for n in store.files))

    def test_missing_api_key_is_logged_to_run_status(self):
        store = self.store()
    def test_key_read_failure_is_logged_to_run_status_and_not_raised(self):
        store = self.store()

        def empty_key():
            raise RuntimeError("Key Vault secret resend-api-key is empty")

        self.assertEqual(send_run(store, RUN, SENDER, TO, True, empty_key, post=_post_ok), "failed")
        self.assertIn("Email: not sent — RuntimeError: Key Vault secret resend-api-key is empty", store.files[STATUS_NAME])


class SendTestMessageTests(unittest.TestCase):
    def test_sends_one_test_message_and_returns_zero(self):
        sent = []

        def post(api_key, payload, idem):
            sent.append((api_key, payload))
            return {"id": "re_t"}

        self.assertEqual(send_test_message(get_key=key, post=post), 0)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1]["subject"], "Regulatory Watch email test")
        self.assertEqual(sent[0][1]["to"], TO)

    def test_failure_returns_one(self):
        def post(*args):
            raise OSError("resend unreachable")

        self.assertEqual(send_test_message(get_key=key, post=post), 1)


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
