"""Send only a fixed priority, issue number and trusted link via cPanel SMTP."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid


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


def send(env):
    missing = [key for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_TO")
               if not env.get(key)]
    if missing:
        raise SystemExit("Missing Actions secrets: " + ", ".join(missing))
    mail = message(env)
    try:
        with smtplib.SMTP_SSL(env["SMTP_HOST"], 465, timeout=30,
                              context=ssl.create_default_context()) as smtp:
            smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
            smtp.send_message(mail, from_addr=env["SMTP_USER"], to_addrs=[env["ALERT_TO"]])
    except OSError as error:
        # SMTP replies can contain private mailbox details. Keep public logs generic.
        raise SystemExit(f"Email delivery failed ({type(error).__name__}). Check cPanel SMTP settings.") from None


if __name__ == "__main__":
    send(os.environ)
