"""Offline checks for the daily digest."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import digest

SINCE = "2026-12-20T17:00:00Z"


def report(number, *labels, new=False, state="open"):
    return dict(number=number, labels=[{"name": label} for label in labels],
                title="Shelf label off centre", body="private body", state=state,
                created_at="2026-12-20T18:00:00Z" if new else "2026-12-16T17:00:00Z")


class DigestTests(unittest.TestCase):
    def test_groups_and_exclusions(self):
        items = [report(1, "priority/P1"), report(2, "priority/P0", new=True),
                 report(3, "enhancement", new=True), report(4, "priority/P2", "status/needs-triage"),
                 report(5, "priority/P0", state="closed"), dict(pull_request={}),
                 report(3, new=True)]
        groups = digest.summary(items, SINCE)
        self.assertEqual({name: len(rows) for name, rows in groups.items()},
                         {"Urgent": 2, "New": 1, "Updated": 1, "Closed": 1})
        self.assertEqual(next(iter(groups)), "Urgent")
        self.assertIn("P1", groups["Urgent"][0])
        self.assertIn("#3  Shelf label off centre\nenhancement", groups["New"][0])
        for rows in groups.values():
            self.assertIn("Shelf label off centre", rows[0])
        self.assertIn("needs triage", groups["Updated"][0])
        self.assertIn("issues/5", groups["Closed"][0])

    def test_title_stays_on_one_line(self):
        item = report(7, "bug")
        item["title"] = "  Café 📚\r\n\u202e#8\u2028misaligned\x00 "
        entry = digest.summary([item], SINCE)["Updated"][0]
        self.assertEqual(entry.splitlines(), [
            "#7  Café 📚 #8 misaligned", "bug", "https://github.com/asmallrefuge/kern/issues/7"])

    @patch("digest.get")
    def test_previous_success_and_first_run(self, get):
        now = datetime(2026, 12, 23, 17, tzinfo=timezone.utc)
        get.return_value = {"workflow_runs": [{"created_at": SINCE}]}
        self.assertEqual(digest.cutoff(now), SINCE)
        self.assertIn("event=schedule&status=success", get.call_args.args[0])
        get.return_value = {"workflow_runs": []}
        self.assertEqual(digest.cutoff(now), "2026-12-22T17:00:00Z")

    @patch("digest.get")
    def test_multiple_pages(self, get):
        get.side_effect = [[report(i) for i in range(100)], [report(100)]]
        self.assertEqual(len(list(digest.reports(SINCE))), 101)
        self.assertIn("page=2", get.call_args.args[0])

    @patch.dict(os.environ, GITHUB_EVENT_NAME="schedule", SMTP_USER="sender@example.org",
                ALERT_TO="digest@example.org")
    @patch("digest.cutoff", return_value=SINCE)
    @patch("digest.reports")
    @patch("digest.alert.send")
    def test_quiet_day_preview_and_delivery(self, send, reports, cutoff):
        reports.return_value = []
        digest.main()
        send.assert_not_called()
        with patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch"):
            digest.main()
        self.assertIn("[Preview]", send.call_args.args[1]["Subject"])
        reports.return_value = [report(1, "bug", "area/pdf", "private label")]
        digest.main()
        mail = send.call_args.args[1]
        self.assertEqual(mail["To"], "digest@example.org")
        self.assertIn("1 updated", mail["Subject"])
        self.assertNotIn("Shelf label", mail["Subject"])
        self.assertIn("#1  Shelf label off centre", mail.get_content())
        self.assertIn("pdf", mail.get_content())
        self.assertNotIn("private", mail.get_content())


if __name__ == "__main__":
    unittest.main()
