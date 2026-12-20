"""Route public Kern reports using fixed form choices. No external services."""
import json
import os
import re
import subprocess
from pathlib import Path

AREAS = {
    "Library and search": "area/library",
    "Reading and annotations": "area/reader",
    "Audiobooks": "area/audiobooks",
    "Read aloud and voices": "area/tts",
    "PDF": "area/pdf",
    "Comics": "area/comics",
    "Device sync": "area/sync",
    "Backup and restore": "area/backup",
    "Book sources": "area/book-sources",
    "Connected services": "area/integrations",
    "Accessibility": "area/accessibility",
    "Settings and appearance": "area/settings",
    "Importing books": "area/import",
    "Performance and battery": "area/performance",
}
PRIORITIES = {
    "My saved data appears lost or damaged": "priority/P0",
    "Kern will not start": "priority/P1",
    "I cannot finish a task and have no workaround": "priority/P1",
    "I can work around the problem": "priority/P2",
    "A minor inconvenience or visual issue": "priority/P3",
}
BUG_FIELDS = {
    "What happened?": "what happened",
    "Steps to reproduce": "what you did just before the problem occurred",
    "What did you expect?": "what you expected to happen",
    "Kern version": "your Kern version, with the build number if available",
    "Device and Android version": "your device model and Android version",
}
WAITING = "status/needs-information"
REVIEW = "status/needs-triage"


def answers(body):
    parts = re.split(r"^### ([^\r\n]+)\r?$", body or "", flags=re.MULTILINE)
    fields = {}
    for title, value in zip(parts[1::2], parts[2::2]):
        fields.setdefault(title.strip(), value.strip())
    return fields


def classify(labels, body):
    fields = answers(body)
    add = set()
    area = AREAS.get(fields.get("Where in Kern?"))
    if area and not any(label.startswith("area/") for label in labels):
        add.add(area)

    required = {}
    if labels & {"bug", "accessibility"}:
        priority = PRIORITIES.get(fields.get("Impact"))
        if priority and not any(label.startswith("priority/") for label in labels):
            add.add(priority)
        required.update(BUG_FIELDS)
        if "accessibility" in labels:
            required["Screen or control"] = "which screen or control was difficult to use"
            required["Accessibility service or setting"] = "any accessibility service or setting involved"
    elif "enhancement" in labels:
        required["What would you like to do?"] = "what you would like to do"
        required["What would this make easier?"] = "what this would make easier"
    elif "question" in labels:
        required["What would you like help with?"] = "what you would like help with"

    # Leave free-form reports for a person. Missing headings alone aren't
    # evidence that the details are absent from an unstructured description.
    if not fields.keys() & required.keys():
        return add, []
    empty = {"", "_no response_", "n/a", "na", "?", "-", "unknown", "unsure", "idk"}
    missing = [hint for key, hint in required.items()
               if fields.get(key, "").casefold() in empty]
    return add, missing


def github(method, endpoint, payload=None):
    command = ["gh", "api", "--method", method, endpoint]
    if payload is not None:
        command.extend(["--input", "-"])
    response = subprocess.run(command, check=True, stdout=subprocess.PIPE,
                              input=json.dumps(payload).encode() if payload is not None else None)
    return json.loads(response.stdout or b"null")


def triage(event, api=github):
    original = event["issue"]
    if "pull_request" in original:
        return
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/{int(original['number'])}"
    issue = api("GET", path)
    if issue["state"] != "open" or "duplicate" in {x["name"] for x in issue["labels"]}:
        return
    labels = {x["name"] for x in issue["labels"]}
    statuses = {label for label in labels if label.startswith("status/")}
    if event["action"] in {"created", "edited"}:
        if event["sender"]["id"] == issue["user"]["id"] and statuses == {WAITING}:
            api("POST", path + "/labels", {"labels": [REVIEW]})
            api("DELETE", path + "/labels/status%2Fneeds-information")
        return
    if statuses:
        return

    add, missing = classify(labels, issue["body"])
    if event["action"] == "reopened":
        missing = []
    if missing:
        message = ("Thanks for the report. Could you add the following details if available?\n\n"
                   + "\n".join("- " + hint for hint in missing)
                   + "\n\nYou can reply here or edit your report. Please keep personal details, "
                     "book files and private links out of public replies.")
        api("POST", path + "/comments", {"body": message})
    add.add(WAITING if missing else REVIEW)
    api("POST", path + "/labels", {"labels": sorted(add)})
    return next((p for p in ("priority/P0", "priority/P1") if p in add), None)


if __name__ == "__main__":
    priority = triage(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes()))
    if priority:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"priority={priority}", file=output)
