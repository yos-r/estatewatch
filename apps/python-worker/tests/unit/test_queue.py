import base64
import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from estatewatch.config import SHARED
from estatewatch.lifecycle import Policy, db_category
from estatewatch.queue import MAX_BYTES, InvalidJob, Jobs, envelope, reconnect_delay, work_delivery


FIXTURES = SHARED / "fixtures/queue"
BODY = (FIXTURES / "job.json").read_bytes()
OVERRIDES = json.loads((FIXTURES / "invalid-overrides.json").read_text())


def test_shared_contract_and_registry():
    jobs = Jobs()
    job, source = jobs.decode(BODY)
    assert job == json.loads(BODY)
    assert source.code == "immoland"
    for code, language in (("vinci", "php"), ("century21", "php"), ("tecnocasa", "php"), ("remax", "python")):
        message = {**job, "source_code": code, "worker_language": language}
        decoded, source = jobs.decode(json.dumps(message).encode())
        assert decoded == message and source.code == code


@pytest.mark.parametrize("changes", OVERRIDES.values(), ids=OVERRIDES.keys())
def test_rejects_invalid_shared_corpus(changes):
    with pytest.raises(InvalidJob):
        Jobs().decode(json.dumps({**json.loads(BODY), **changes}).encode())


@pytest.mark.parametrize("body", [b"{", b" " * (MAX_BYTES + 1)])
def test_rejects_malformed_or_oversized_messages(body):
    with pytest.raises(InvalidJob):
        Jobs().decode(body)


def test_retry_and_replay_command_versions():
    base = json.loads(BODY)
    retry = {**base, "schema_version": "1.1", "attempt": 2}
    assert Jobs().decode(json.dumps(retry).encode())[0]["attempt"] == 2
    for message in ({**retry, "attempt": 5}, {**retry, "trigger": "replay"},
                    {**retry, "trigger": "schedule", "scheduled_at": "2026-02-30T00:00:00Z"}):
        with pytest.raises(InvalidJob):
            Jobs().decode(json.dumps(message).encode())


@pytest.mark.parametrize(("outcome", "category", "attempt", "after", "expected"), [
    ("failed", "transient_server", 1, 0, (5000, 5000)),
    ("failed", "rate_limit", 1, 8, (15000, 15000)),
    ("failed", "rate_limit", 2, 31.001, (31001, None)),
    ("failed", "transient_server", 4, 0, (None, None)),
    ("failed", "parsing_failure", 1, 0, (None, None)),
    ("partial", "rate_limit", 1, 50, (None, None)),
    ("blocked", "access_denied", 1, 0, (None, None)),
    ("interrupted", "interrupted", 3, 0, (30000, 30000)),
])
def test_retry_policy(monkeypatch, outcome, category, attempt, after, expected):
    monkeypatch.delenv("ESTATEWATCH_RETRY_MS", raising=False)
    assert Policy().delay({"status": outcome, "failure_category": category, "retry_after_seconds": after},
                          attempt) == expected


def test_reconnect_and_database_classification():
    assert [reconnect_delay(attempt, 0.1) for attempt in (1, 2, 7, 20)] == [0.35, 0.6, 8.1, 8.1]
    assert db_category(2013) == "database_unavailable"
    assert db_category(1062) == "database_failure"


def test_malformed_is_quarantined_before_settlement(monkeypatch):
    monkeypatch.setenv("ESTATEWATCH_FIXTURES", "1")
    publication = Mock(side_effect=RuntimeError("confirm lost"))
    monkeypatch.setattr("estatewatch.queue.confirmed", publication)
    payload = envelope({"name": "estatewatch.scrape.python"}, "test",
                       SimpleNamespace(routing_key="scrape.python", redelivered=True),
                       SimpleNamespace(timestamp=None, headers=None), b"{")
    assert base64.b64decode(payload["body"]) == b"{"
    with pytest.raises(RuntimeError, match="confirm lost"):
        work_delivery(payload, logging.getLogger(__name__), Mock())
    publication.side_effect = None
    result = work_delivery(payload, logging.getLogger(__name__), Mock())
    assert result["action"] == "quarantined"
    assert publication.call_args.args[2] == "dead"
    assert "original_message" not in publication.call_args.args[3]


def test_death_metadata_retains_amqp_integer_types_and_safe_reasons():
    class AmqpLong(int):
        pass

    meta = SimpleNamespace(timestamp=None, headers={"x-death": [
        {"count": AmqpLong(2), "reason": "expired", "queue": "private.example"},
        {"count": 1, "reason": "arbitrary user input"},
        {"count": True, "reason": "expired"},
    ]})
    result = envelope({"name": "fixture"}, "test",
                      SimpleNamespace(routing_key="scrape.python", redelivered=False), meta, BODY)
    assert result["context"]["x_death"] == [{"count": 2, "reason": "expired"}]
