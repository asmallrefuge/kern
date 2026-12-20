"""Send only a fixed priority, issue number and trusted link via cPanel SMTP."""
import os
import smtplib
import socket
import ssl
import time
from contextlib import closing
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

RETRY_DELAYS = (5, 15)


def message(env):
    mail = EmailMessage()
    mail["From"] = env["SMTP_USER"]
    mail["To"] = env["ALERT_TO"]
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = make_msgid()
    if env["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        mail["Subject"] = "[Kern] Urgent alert delivery test"
        mail.set_content("This is a test of Kern's P0 and P1 email alerts. No action is needed.")
    else:
        priority = {"priority/P0": "P0", "priority/P1": "P1"}[env["PRIORITY"]]
        number = int(env["ISSUE_NUMBER"])
        mail["Subject"] = f"[Kern {priority}] Review issue #{number}"
        mail.set_content(
            f"Kern issue #{number} was marked {priority}. Please review the report.\n\n"
            f"https://github.com/asmallrefuge/kern/issues/{number}\n"
        )
    return mail


def retryable(error, submitting):
    # A 4xx reply explicitly rejects this attempt, even after DATA.
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return bool(error.recipients) and all(
            400 <= code < 500 for code, _ in error.recipients.values()
        )
    if isinstance(error, smtplib.SMTPResponseException):
        return 400 <= error.smtp_code < 500
    # A lost reply during submission could mean the message was delivered.
    if submitting:
        return False
    if isinstance(error, socket.gaierror):
        return error.errno == socket.EAI_AGAIN
    return isinstance(error, (TimeoutError, ConnectionError, smtplib.SMTPServerDisconnected))


def send(env, mail=None):
    missing = [key for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_TO")
               if not env.get(key)]
    if missing:
        raise SystemExit("Missing Actions secrets: " + ", ".join(missing))
    if mail is None:
        mail = message(env)
    context = ssl.create_default_context()
    for attempt in range(len(RETRY_DELAYS) + 1):
        submitting = False
        try:
            # Close locally so a QUIT error cannot mask the delivery response.
            with closing(smtplib.SMTP_SSL(env["SMTP_HOST"], 465, timeout=30, context=context)) as smtp:
                smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
                submitting = True
                smtp.send_message(mail, from_addr=env["SMTP_USER"], to_addrs=[env["ALERT_TO"]])
            return
        except OSError as error:
            # Never print SMTP replies, which may contain private mailbox details.
            stage = "submission" if submitting else "connection or login"
            reason = f"SMTP {stage} failed ({type(error).__name__})"
            if attempt == len(RETRY_DELAYS) or not retryable(error, submitting):
                raise SystemExit(f"{reason} on attempt {attempt + 1}.") from None
            delay = RETRY_DELAYS[attempt]
            print(f"{reason} on attempt {attempt + 1}. Retrying in {delay}s.", flush=True)
            time.sleep(delay)


if __name__ == "__main__":
    send(os.environ)
