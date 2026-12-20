"""Banshee stays silent until there's news, then wails.

Its one watch, for now, is the DNS records of tidalflyer.com. Each run looks the
records up, compares them with the values they should have, and sends a phone
notification only if something is different from the last run. The watch finishes
when every record is correct.

Run it with: uv run --env-file .env banshee.py
"""

import json
import os
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import dns.exception
import dns.resolver

WATCH_NAME = "TidalFlyer DNS"

NTFY_URL = "https://ntfy.sh/"
STATE_PATH = Path(__file__).parent / "state.json"
NETWORK_TIMEOUT_SECONDS = 10

# Asking these directly avoids cached answers, which could hide a recent change.
NAMECHEAP_NAME_SERVERS = ["dns1.registrar-servers.com.", "dns2.registrar-servers.com."]

AS_EXPECTED = "as expected"
MISSING = "missing"

DEADLINE = datetime(2026, 12, 23, 9, 0, tzinfo=ZoneInfo("Europe/London"))
DEADLINE_LABEL = "Deadline for every record to be correct"
NOT_OVERDUE = "not overdue"
OVERDUE = "overdue, ask for the wrong records to be fixed at Namecheap"

TEST_EMAIL = "Send an email to a @tidalflyer.com address, and one from it."
TEST_SITE = "Open https://tidalflyer.com and https://www.tidalflyer.com."


@dataclass
class Record:
    """One DNS record to watch.

    label: the name used for the record in messages and in the state file.
    hostname: the full name to look up, ending in a dot.
    record_type: the kind of DNS record, such as "MX" or "CNAME".
    expected_values: every value the record should have, in any order.
    what_to_verify: what a person should test after the record changes.
    """

    label: str
    hostname: str
    record_type: str
    expected_values: list[str]
    what_to_verify: str


RECORDS = [
    Record(
        label="CNAME mail",
        hostname="mail.tidalflyer.com.",
        record_type="CNAME",
        expected_values=["privateemail.com."],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="TXT @ (SPF)",
        hostname="tidalflyer.com.",
        record_type="TXT",
        expected_values=["v=spf1 include:spf.privateemail.com ~all"],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="MX @",
        hostname="tidalflyer.com.",
        record_type="MX",
        expected_values=["10 mx1.privateemail.com.", "10 mx2.privateemail.com."],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="TXT default._domainkey (DKIM)",
        hostname="default._domainkey.tidalflyer.com.",
        record_type="TXT",
        expected_values=[
            "v=DKIM1;k=rsa;p="
            "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsmzBP8oB+FeLemBsehYg"
            "dgKxkLmw7RFFPsz6p7Vl/FRnybhnrJaGjDzJueHPdxC+fSANJEPniWNhggy5VRFe"
            "FR8s0g2s+piE8KMqfUQ90zqY+N/2a+ujC+15fZdJTfWmJjwi69mY1lOLTG23vJKk"
            "RY9sHTmJvKssXueRY2qcl2x+Pfy4afCK+EnKOTnMuttsmgbdx/oEuGC//p6o/NLE"
            "gTt1+qOxwnMPkOfPbUSji1UtMs+ktscYp+Kk141dx2sQZCEEFFGskVL0Tm94Qihr"
            "uMkOZJAmJ/CAmnzTgcap5tmLY35IXkdVVVEnuExf8FvgIgxJ1PTXidPaZIiZ26X3"
            "BQIDAQAB"
        ],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="CNAME autodiscover",
        hostname="autodiscover.tidalflyer.com.",
        record_type="CNAME",
        expected_values=["privateemail.com."],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="CNAME autoconfig",
        hostname="autoconfig.tidalflyer.com.",
        record_type="CNAME",
        expected_values=["privateemail.com."],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="SRV _autodiscover._tcp",
        hostname="_autodiscover._tcp.tidalflyer.com.",
        record_type="SRV",
        expected_values=["0 0 443 autodiscover.privateemail.com."],
        what_to_verify=TEST_EMAIL,
    ),
    Record(
        label="CNAME www",
        hostname="www.tidalflyer.com.",
        record_type="CNAME",
        expected_values=["tidalflyer-website.netlify.app."],
        what_to_verify=TEST_SITE,
    ),
    Record(
        label="A @ (the site's address)",
        hostname="tidalflyer.com.",
        record_type="A",
        expected_values=["75.2.60.5", "99.83.231.61"],
        what_to_verify=TEST_SITE,
    ),
]


def make_namecheap_resolver():
    """Build the object that sends DNS questions straight to Namecheap.

    Returns a dnspython Resolver. Raises a DNSException if the addresses of
    Namecheap's name servers can't be found, for example with no internet.
    """
    # This computer's normal DNS is only used here, to find Namecheap's servers.
    # The resolver below then asks those servers about the records.
    server_addresses = []
    for server_name in NAMECHEAP_NAME_SERVERS:
        answer = dns.resolver.resolve(server_name, "A", lifetime=NETWORK_TIMEOUT_SECONDS)
        for address in answer:
            server_addresses.append(address.to_text())

    # configure=False ignores this computer's own DNS settings.
    resolver = dns.resolver.Resolver(configure=False)
    resolver.nameservers = server_addresses
    resolver.lifetime = NETWORK_TIMEOUT_SECONDS
    return resolver


def look_up_values(resolver, hostname, record_type):
    """Look up every value a DNS record has now.

    resolver: the dnspython Resolver to ask.
    hostname: the full name to look up, ending in a dot.
    record_type: the kind of DNS record, such as "MX" or "CNAME".

    Returns a sorted list of strings, which is empty if the record doesn't exist.
    Raises a DNSException if the lookup failed, so we don't know either way.
    """
    try:
        answer = resolver.resolve(hostname, record_type)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []

    values = []
    for entry in answer:
        if record_type == "TXT":
            # DNS splits text over 255 characters into pieces, so join them up.
            values.append(b"".join(entry.strings).decode())
        else:
            values.append(entry.to_text())
    return sorted(values)


def describe_status(found_values, expected_values):
    """Sum up one record in a short piece of text.

    found_values: the sorted values the record has now, empty if it's missing.
    expected_values: the values it should have, in any order.

    Returns "as expected", "missing", or "found: " and the actual values.
    """
    if not found_values:
        return MISSING
    if found_values == sorted(expected_values):
        return AS_EXPECTED
    return "found: " + ", ".join(found_values)


def collect_statuses(resolver, previous_statuses):
    """Look up every record in RECORDS.

    resolver: the dnspython Resolver to ask.
    previous_statuses: the statuses saved by the last run, as label -> status.

    Returns two things: the statuses now, as label -> status, and a list of the
    labels whose lookup failed. A failed record keeps its previous status, or is
    left out if it never had one.
    """
    statuses = {}
    failed_labels = []
    for record in RECORDS:
        try:
            found_values = look_up_values(resolver, record.hostname, record.record_type)
        except dns.exception.DNSException as error:
            print(f"Lookup failed for {record.label}: {error}", file=sys.stderr)
            failed_labels.append(record.label)
            if record.label in previous_statuses:
                statuses[record.label] = previous_statuses[record.label]
            continue
        statuses[record.label] = describe_status(found_values, record.expected_values)
    return statuses, failed_labels


def describe_deadline(statuses, now):
    """Say whether it's past the deadline with a record still wrong.

    statuses: the records' statuses now, as label -> status.
    now: the current time, with a timezone.

    Returns OVERDUE if the deadline has passed and any record is known to be
    wrong, and NOT_OVERDUE otherwise.
    """
    if now < DEADLINE:
        return NOT_OVERDUE
    for status in statuses.values():
        if status != AS_EXPECTED:
            return OVERDUE
    return NOT_OVERDUE


def is_finished(statuses, failed_labels):
    """Decide whether the watch is over.

    statuses: the statuses now, as label -> status.
    failed_labels: the labels of the records whose lookup failed.

    Returns True if every lookup worked and every record is as expected.
    """
    if failed_labels:
        return False
    return all(statuses[record.label] == AS_EXPECTED for record in RECORDS)


def find_changed_labels(previous_statuses, statuses):
    """List what is different from the last run.

    previous_statuses, statuses: the statuses then and now, as label -> status.

    Returns the labels that are new or have a different status, in order.
    """
    changed_labels = []
    for label, status in statuses.items():
        if previous_statuses.get(label) != status:
            changed_labels.append(label)
    return changed_labels


def write_message(previous_statuses, statuses, changed_labels, finished):
    """Write the text of the notification.

    previous_statuses, statuses: the statuses then and now, as label -> status.
    changed_labels: the labels to report.
    finished: True if this is the watch's last message.

    Returns the message. Anyone who knows the topic name can read it, so it must
    never contain anything private. DNS records are already public.
    """
    lines = []
    for label in changed_labels:
        line = f"{label}: {statuses[label]}"
        if label in previous_statuses:
            line += f" (was {previous_statuses[label]})"
        lines.append(line)

    if finished:
        lines.append(f"All {len(RECORDS)} records are correct, this watch is finished.")

    things_to_verify = []
    for record in RECORDS:
        is_relevant = finished or record.label in changed_labels
        if is_relevant and record.what_to_verify not in things_to_verify:
            things_to_verify.append(record.what_to_verify)
    if things_to_verify:
        lines.append("")
        lines.append("To verify:")
        for thing in things_to_verify:
            lines.append(f"- {thing}")

    return "\n".join(lines)


def send_message(topic, message):
    """Send a notification to every phone subscribed to the topic.

    topic: the ntfy topic name, which works like a password.
    message: the text to send.

    Returns nothing. Raises an OSError if the message couldn't be sent.
    """
    # The topic goes in the body, not the URL, so it can't leak into error messages.
    body = {"topic": topic, "title": WATCH_NAME, "message": message}
    request = urllib.request.Request(
        NTFY_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    # urlopen raises an error by itself if the server refuses the message.
    with urllib.request.urlopen(request, timeout=NETWORK_TIMEOUT_SECONDS):
        pass


def load_state():
    """Read what the last run saved.

    Returns a dictionary with "finished" (True or False) and "statuses"
    (label -> status). With no saved file, the watch is open and has no statuses.
    """
    if not STATE_PATH.exists():
        return {"finished": False, "statuses": {}}
    return json.loads(STATE_PATH.read_text())


def save_state(finished, statuses):
    """Save the result of this run for the next one.

    finished: True if the watch is over.
    statuses: the statuses now, as label -> status.

    Returns nothing. Replaces the state file.
    """
    state = {"finished": finished, "statuses": statuses}
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")


def report_news(topic, previous_statuses, statuses, finished):
    """Send a message and save the result, but only if there's news.

    topic: the ntfy topic name.
    previous_statuses, statuses: the statuses then and now, as label -> status.
    finished: True if the watch is over.

    Returns nothing. Raises an OSError if the message couldn't be sent.
    """
    changed_labels = find_changed_labels(previous_statuses, statuses)
    if not changed_labels and not finished:
        print("No news")
        return

    message = write_message(previous_statuses, statuses, changed_labels, finished)
    send_message(topic, message)
    # Saving comes last: if sending fails, the next run sees the same news again.
    save_state(finished, statuses)
    print(f"Sent:\n{message}")


def main():
    """Do one run. Exits with an error code if any lookup or the message failed."""
    # Read this first, so a missing topic name shows up now and not on the day there's news.
    topic = os.environ["NTFY_TOPIC"]

    state = load_state()
    if state["finished"]:
        print("No open watches")
        return
    # flush keeps this as the first line of the heartbeat's note, above any errors.
    print(f"1 open watch: {WATCH_NAME}", flush=True)

    resolver = make_namecheap_resolver()
    statuses, failed_labels = collect_statuses(resolver, state["statuses"])
    now = datetime.now(tz=DEADLINE.tzinfo)
    statuses[DEADLINE_LABEL] = describe_deadline(statuses, now)
    finished = is_finished(statuses, failed_labels)
    report_news(topic, state["statuses"], statuses, finished)

    if failed_labels:
        sys.exit(1)


if __name__ == "__main__":
    main()
