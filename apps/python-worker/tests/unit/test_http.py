from socket import gaierror
from unittest.mock import Mock

import pytest
import requests
from urllib3.exceptions import ReadTimeoutError

from estatewatch.config import RetryPolicy
from estatewatch.http import FetchError, HttpClient


def _response(code: int, body: bytes = b"<p>ok</p>") -> requests.Response:
    response = requests.Response()
    response.status_code = code
    response._content = body
    response._content_consumed = True
    response.headers["Content-Type"] = "text/html"
    return response


@pytest.fixture
def client():
    session = requests.Session()
    session.get = Mock()
    transport = HttpClient(session, "estatewatch-test", timeout=(3, 8), delay=1,
                           retry=RetryPolicy(max_attempts=2, max_wait_seconds=3), wait=lambda delay: None)
    with session:
        yield transport, session


def test_timeout_is_retried_with_separate_deadlines(client):
    transport, session = client
    session.get.side_effect = [requests.ReadTimeout("sensitive test value"), _response(200)]
    assert transport.html("https://example.test", headers={"Accept-Language": "fr"}) == b"<p>ok</p>"
    session.get.assert_called_with("https://example.test", timeout=(3, 8), allow_redirects=False,
                                   headers={"Accept-Language": "fr"})
    assert session.headers["User-Agent"] == "estatewatch-test"
    assert transport.metrics()["requests"] == 2
    assert transport.metrics()["retries"] == 1
    assert transport.metrics()["statuses"] == {200: 1}


@pytest.mark.parametrize(("status", "category"), [(401, "authentication_failure"), (403, "access_denied"),
                                                  (451, "access_denied"), (302, "redirect")])
def test_denied_or_redirect_not_retried(client, status, category):
    transport, session = client
    session.get.return_value = _response(status)
    with pytest.raises(FetchError) as failure:
        transport.html("https://example.test")
    assert failure.value.category == category
    assert failure.value.status == status
    assert session.get.call_count == 1


def test_timeout_is_structured_and_bounded(client):
    transport, session = client
    session.get.side_effect = requests.ConnectTimeout("secret")
    with pytest.raises(FetchError, match="^connect_timeout$"):
        transport.html("https://example.test")
    assert session.get.call_count == 2


def test_body_read_timeout_is_classified_as_timeout(client):
    transport, session = client
    session.get.side_effect = requests.ConnectionError(ReadTimeoutError(None, None, "socket timeout"))
    with pytest.raises(FetchError, match="^read_timeout$"):
        transport.html("https://example.test")


def test_retry_after_beyond_wait_budget_stops(client):
    transport, session = client
    response = _response(503)
    response.headers["Retry-After"] = "180"
    session.get.return_value = response
    with pytest.raises(FetchError, match="^transient_server$"):
        transport.html("https://example.test")
    assert session.get.call_count == 1


def test_explicit_http_encoding(client):
    transport, session = client
    response = _response(200, b'<p>\xe9</p>')
    response.headers["Content-Type"] = "text/html; charset=iso-8859-1"
    response.encoding = "iso-8859-1"
    session.get.return_value = response
    assert transport.html("https://example.test") == "<p>é</p>"


def test_dns_failure_is_not_retried(client):
    transport, session = client
    session.get.side_effect = requests.ConnectionError(gaierror("sensitive library diagnostic"))
    with pytest.raises(FetchError, match="^dns_failure$"):
        transport.html("https://fixture.test")
    assert session.get.call_count == 1
