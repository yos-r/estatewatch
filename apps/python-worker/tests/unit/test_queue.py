import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from estatewatch.config import SHARED
from estatewatch.queue import MAX_BYTES, InvalidJob, Jobs, delivery_handler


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


@pytest.mark.parametrize("case", ["success", "recorded_failure", "malformed", "wrong_route", "write_failure", "db_run_failure"])
def test_manual_settlement_after_execution(case, monkeypatch):
    jobs = Jobs()
    channel = Mock()
    calls = []
    channel.basic_ack.side_effect = lambda *args, **kwargs: calls.append("ack")
    channel.basic_reject.side_effect = lambda *args, **kwargs: calls.append("reject")
    channel.basic_nack.side_effect = lambda *args, **kwargs: calls.append("nack")
    monkeypatch.setattr(jobs, "record", lambda job: calls.append("record"))

    def execute(source, pages, listings, context):
        assert (source.code, pages, listings) == ("immoland", 2, 20)
        assert context["redelivered"] is True
        assert context["job_id"] == json.loads(BODY)["job_id"]
        calls.append("execute")
        if case == "write_failure":
            raise RuntimeError
        if case == "db_run_failure":
            return {"status": "partial", "failure_category": "database_failure"}
        return {"status": "blocked" if case == "recorded_failure" else "success", "failure_category": None}

    handler = delivery_handler(jobs, {"name": "php-independent", "routing_key": "scrape.python"},
                               "fixture-consumer", execute, logging.getLogger(__name__))
    route = "scrape.php" if case == "wrong_route" else "scrape.python"
    handler(channel, SimpleNamespace(delivery_tag=5, routing_key=route, redelivered=True),
            SimpleNamespace(timestamp=None), b"{" if case == "malformed" else BODY)
    if case in {"malformed", "wrong_route"}:
        assert calls == ["reject"]
        channel.basic_reject.assert_called_once_with(5, requeue=False)
    elif case in {"write_failure", "db_run_failure"}:
        assert calls == ["record", "execute", "nack"]
        channel.basic_nack.assert_called_once_with(5, requeue=False)
    else:
        assert calls == ["record", "execute", "ack"]
        channel.basic_ack.assert_called_once_with(5)
