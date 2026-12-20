from datetime import datetime, timezone
from unittest.mock import Mock

import dns.resolver
import pytest

import banshee

BEFORE_DEADLINE = datetime(2026, 12, 23, 8, 59, tzinfo=timezone.utc)
AFTER_DEADLINE = datetime(2026, 12, 23, 9, 1, tzinfo=timezone.utc)


def all_correct():
    return {record.label: "as expected" for record in banshee.RECORDS}


# Looking a record up


def test_a_record_that_does_not_exist_has_no_values():
    resolver = Mock()
    resolver.resolve.side_effect = dns.resolver.NXDOMAIN
    assert banshee.look_up_values(resolver, "mail.tidalflyer.com.", "CNAME") == []


def test_a_failed_lookup_is_an_error_and_not_a_missing_record():
    resolver = Mock()
    resolver.resolve.side_effect = dns.resolver.NoNameservers
    with pytest.raises(dns.resolver.NoNameservers):
        banshee.look_up_values(resolver, "mail.tidalflyer.com.", "CNAME")


def test_long_text_is_joined_back_together():
    resolver = Mock()
    resolver.resolve.return_value = [Mock(strings=[b"first half, ", b"second half"])]
    assert banshee.look_up_values(resolver, "example.com.", "TXT") == ["first half, second half"]


# Describing a record


def test_status_of_a_record():
    assert banshee.describe_status([], ["a", "b"]) == "missing"
    assert banshee.describe_status(["a", "b"], ["b", "a"]) == "as expected"
    assert banshee.describe_status(["a", "c"], ["a", "b"]) == "found: a, c"


def test_failed_lookups_keep_the_previous_status(monkeypatch):
    monkeypatch.setattr(banshee, "look_up_values", Mock(side_effect=dns.resolver.NoNameservers))
    statuses, failed_labels = banshee.collect_statuses(Mock(), {"MX @": "as expected"})
    assert statuses == {"MX @": "as expected"}
    assert len(failed_labels) == 9


# The deadline


def test_deadline_is_overdue_only_after_it_passes():
    statuses = all_correct() | {"CNAME mail": "missing"}
    assert banshee.describe_deadline(statuses, BEFORE_DEADLINE) == banshee.NOT_OVERDUE
    assert banshee.describe_deadline(statuses, AFTER_DEADLINE) == banshee.OVERDUE


def test_deadline_is_not_overdue_once_every_record_is_correct():
    assert banshee.describe_deadline(all_correct(), AFTER_DEADLINE) == banshee.NOT_OVERDUE


# Finishing


def test_watch_finishes_when_every_record_is_correct():
    assert banshee.is_finished(all_correct(), failed_labels=[])


def test_watch_stays_open_if_a_record_is_wrong_or_a_lookup_failed():
    assert not banshee.is_finished(all_correct() | {"MX @": "missing"}, failed_labels=[])
    assert not banshee.is_finished(all_correct(), failed_labels=["MX @"])


def test_a_finished_watch_does_no_lookups(monkeypatch, tmp_path):
    monkeypatch.setenv("NTFY_TOPIC", "test-topic")
    monkeypatch.setattr(banshee, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(banshee, "make_namecheap_resolver", Mock())
    banshee.save_state(finished=True, statuses=all_correct())
    banshee.main()
    banshee.make_namecheap_resolver.assert_not_called()


def test_a_failed_run_still_says_which_watch_is_open(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("NTFY_TOPIC", "test-topic")
    monkeypatch.setattr(banshee, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(banshee, "make_namecheap_resolver", Mock(side_effect=dns.resolver.NoNameservers))
    with pytest.raises(dns.resolver.NoNameservers):
        banshee.main()
    assert capsys.readouterr().out == "1 open watch: TidalFlyer DNS\n"


# Reporting


def test_message_says_what_changed_and_what_to_verify():
    message = banshee.write_message(
        previous_statuses={"CNAME www": "as expected"},
        statuses={"CNAME www": "missing"},
        changed_labels=["CNAME www"],
        finished=False,
    )
    assert message == (
        "CNAME www: missing (was as expected)\n"
        "\n"
        "To verify:\n"
        "- Open https://tidalflyer.com and https://www.tidalflyer.com."
    )


def test_nothing_is_sent_when_nothing_changed(monkeypatch):
    monkeypatch.setattr(banshee, "send_message", Mock())
    statuses = {"CNAME mail": "missing"}
    banshee.report_news("test-topic", statuses, statuses, finished=False)
    banshee.send_message.assert_not_called()


def test_the_last_message_is_sent_even_if_nothing_changed(monkeypatch, tmp_path):
    monkeypatch.setattr(banshee, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(banshee, "send_message", Mock())
    banshee.report_news("test-topic", all_correct(), all_correct(), finished=True)
    banshee.send_message.assert_called_once()
    assert banshee.load_state()["finished"] is True


def test_nothing_is_saved_when_sending_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(banshee, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(banshee, "send_message", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        banshee.report_news("test-topic", {}, {"CNAME mail": "missing"}, finished=False)
    assert not banshee.STATE_PATH.exists()
