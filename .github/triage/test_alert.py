"""Exercise alert retries without network access or real credentials."""
import smtplib
import ssl
import unittest
from unittest.mock import Mock, call, patch

import alert


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(SMTP_HOST="smtp.example.org", SMTP_USER="sender@example.org",
                        SMTP_PASSWORD="placeholder", ALERT_TO="recipient@example.org",
                        GITHUB_EVENT_NAME="issues", PRIORITY="priority/P1", ISSUE_NUMBER="1")
        self.connect = self.start_patch("alert.smtplib.SMTP_SSL")
        self.sleep = self.start_patch("alert.time.sleep")
        self.log = self.start_patch("builtins.print")

    def start_patch(self, name):
        replacement = patch(name)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def test_timeout_then_success(self):
        smtp = Mock()
        self.connect.side_effect = [TimeoutError("private"), smtp]
        alert.send(self.env)
        self.sleep.assert_called_once_with(5)
        self.assertNotIn("private", str(self.log.call_args))
        smtp.send_message.assert_called_once()
        self.assertIn("P1", smtp.send_message.call_args.args[0]["Subject"])
        smtp.close.assert_called_once()

    def test_repeated_failure_stops_after_three_attempts(self):
        self.connect.side_effect = TimeoutError("private")
        with self.assertRaisesRegex(SystemExit, "attempt 3") as result:
            alert.send(self.env)
        self.assertNotIn("private", str(result.exception))
        self.assertEqual(self.connect.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [call(5), call(15)])

    def test_explicit_temporary_rejections_reuse_message(self):
        self.env["GITHUB_EVENT_NAME"] = "workflow_dispatch"
        send = self.connect.return_value.send_message
        send.side_effect = [smtplib.SMTPRecipientsRefused({"recipient": (450, b"busy")}),
                            smtplib.SMTPDataError(451, b"busy"), {}]
        alert.send(self.env)
        self.assertEqual(self.connect.call_count, 3)
        self.assertEqual(len({c.args[0]["Message-ID"] for c in send.call_args_list}), 1)
        self.assertIn("test", send.call_args.args[0]["Subject"])

    def test_no_retry_for_permanent_or_uncertain_failures(self):
        for error in (TimeoutError(), smtplib.SMTPServerDisconnected(),
                      smtplib.SMTPDataError(550, b"private")):
            self.connect.return_value.send_message.side_effect = error
            with self.assertRaises(SystemExit):
                alert.send(self.env)
        self.connect.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"private")
        with self.assertRaises(SystemExit):
            alert.send(self.env)
        self.connect.side_effect = ssl.SSLCertVerificationError()
        with self.assertRaises(SystemExit):
            alert.send(self.env)
        self.sleep.assert_not_called()
        self.assertEqual(self.connect.call_count, 5)


if __name__ == "__main__":
    unittest.main()
