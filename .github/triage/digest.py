"""Daily summary of Kern reports. Manual previews never advance the cutoff."""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import alert

REPO = "asmallrefuge/kern"
LABELS = {item["name"] for item in json.loads(Path(__file__).with_name("labels.json").read_text())}


def get(path):
    env = {key: value for key, value in os.environ.items() if not key.startswith("SMTP_")}
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"], env=env))


def cutoff(now):
    runs = get("actions/workflows/digest.yml/runs?event=schedule&status=success&per_page=1")
    if runs["workflow_runs"]:
        return runs["workflow_runs"][0]["created_at"]
    return (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def reports(since):
    page = 1
    while True:
        items = get(f"issues?state=all&since={since}&sort=updated&direction=desc&per_page=100&page={page}")
        yield from items
        if len(items) < 100:
            return
        page += 1


def summary(items, since):
    groups = {"Urgent": [], "New": [], "Updated": [], "Closed": []}
    seen = set()
    for item in items:
        if "pull_request" in item or item["number"] in seen:
            continue
        seen.add(item["number"])
        labels = {label["name"] for label in item["labels"]} & LABELS
        group = "New" if item["created_at"] >= since else "Updated"
        # The instant alert covers a new urgent report, not replies or reopening.
        if labels & {"priority/P0", "priority/P1"}:
            group = "Urgent"
        if item["state"] == "closed":
            group = "Closed"
        # Keep user-supplied titles on one plain-text line, outside the headers.
        title = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", item["title"])
        title = " ".join(title.split()) or "Untitled issue"
        details = [label.split("/")[-1].replace("-", " ") for label in sorted(labels)]
        number = int(item["number"])
        groups[group].append(f"#{number}  {title}\n"
                             f"{' · '.join(details) or 'Unclassified'}\n"
                             f"https://github.com/{REPO}/issues/{number}")
    return groups


def main():
    preview = os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    since = cutoff(datetime.now(timezone.utc))
    groups = summary(reports(since), since)
    count = sum(map(len, groups.values()))
    if not count and not preview:
        print("No issue activity. Skipping email.")
        return

    mail = EmailMessage()
    mail["From"] = os.environ["SMTP_USER"]
    mail["To"] = os.environ["ALERT_TO"]
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = make_msgid()
    totals = ", ".join(f"{len(rows)} {name.lower()}" for name, rows in groups.items())
    mail["Subject"] = ("[Preview] " if preview else "") + f"Kern daily digest — {totals}"
    sections = [f"Activity since {since.replace('T', ' ').replace('Z', ' UTC')}"]
    for name, rows in groups.items():
        if rows:
            sections.append(f"{name} ({len(rows)})\n" + "\n\n".join(rows))
    if not count:
        sections.append("No changes. On quiet days the scheduled email is skipped.")
    sections.append(f"https://github.com/{REPO}/issues")
    mail.set_content("\n\n".join(sections))
    alert.send(os.environ, mail)


if __name__ == "__main__":
    main()
