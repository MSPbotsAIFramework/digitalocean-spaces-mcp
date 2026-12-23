"""Changes through the S3 client are sent once; the outcome is reported as it is known."""
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from digitalocean_spaces_mcp.client import build_s3_client, call_with_retry
from digitalocean_spaces_mcp.errors import SpacesError
from digitalocean_spaces_mcp.middleware import SpacesCredentials


def _err(status, code="X"):
    return ClientError({"Error": {"Code": code, "Message": "why"}, "ResponseMetadata": {"HTTPStatusCode": status, "HTTPHeaders": {}}}, "Op")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def fast(*a, **k):
        return None

    monkeypatch.setattr("digitalocean_spaces_mcp.client.asyncio.sleep", fast)


def _once(exc):
    calls = []

    def f():
        calls.append(1)
        raise exc

    return f, calls


@pytest.mark.parametrize("exc", [_err(500), _err(503, "SlowDown-ish"), _err(301, "PermanentRedirect"), _err(307),
                                 ReadTimeoutError(endpoint_url="https://x"), OSError("reset")])
async def test_unknown_outcome_is_not_retried_or_retryable(exc):
    f, calls = _once(exc)
    with pytest.raises(SpacesError) as e:
        await call_with_retry(f, write=True)
    assert len(calls) == 1 and e.value.retryable is False
    assert "may already have been carried out" in e.value.message


async def test_429_is_not_run_and_retryable():
    for exc in (_err(429), _err(503, "SlowDown")):
        f, calls = _once(exc)
        with pytest.raises(SpacesError) as e:
            await call_with_retry(f, write=True)
        assert len(calls) == 1 and e.value.retryable is True and "Not carried out" in e.value.message


async def test_4xx_gives_the_vendor_reason():
    f, calls = _once(_err(409, "BucketAlreadyExists"))
    with pytest.raises(SpacesError) as e:
        await call_with_retry(f, write=True)
    assert e.value.code == "invalid_argument" and e.value.message == "why" and e.value.retryable is False and len(calls) == 1


def test_write_client_does_not_follow_a_region_redirect():
    from unittest.mock import patch

    from botocore.awsrequest import AWSResponse

    body = b"<Error><Code>PermanentRedirect</Code><Message>m</Message><Endpoint>ams3.digitaloceanspaces.com</Endpoint></Error>"

    class Raw:
        def stream(self, *a, **k):
            yield body

        def read(self, *a, **k):
            return body

    sent = []

    def send(self, request):
        sent.append(request.url)
        r = AWSResponse(request.url, 301, {"x-amz-bucket-region": "ams3"}, Raw())
        r._content = body
        return r

    c = build_s3_client(SpacesCredentials(access_key="a", secret_key="b", region="nyc3"), "nyc3", write=True)
    with patch("botocore.httpsession.URLLib3Session.send", send):
        with pytest.raises(ClientError):
            c.create_bucket(Bucket="bk")
    assert len(sent) == 1
