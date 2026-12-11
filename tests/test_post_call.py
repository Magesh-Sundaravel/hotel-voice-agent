"""Tests for the ElevenLabs post-call webhook: POST /webhooks/post-call."""

import hashlib
import hmac
import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio

from src.config import Settings
from src.db.calls import CallEvent, CallLogError, InMemoryCallLogRepository
from src.db.seed import seed_repository
from src.email.sender import FakeEmailSender
from src.main import app
from src.voice.webhooks import Services, get_services

SECRET = "post-call-s3cret"
URL = "/webhooks/post-call"
START = 1_796_000_000
DURATION = 95
ENDED = datetime.fromtimestamp(START + DURATION, UTC)
# Never to be logged: stands for the transcript, a name and an email in the payload.
PII = "Giulia Rossi giulia@example.com"


def _payload(**data: object) -> dict[str, object]:
    return {
        "type": "post_call_transcription",
        "event_timestamp": START + DURATION,
        "data": {
            "conversation_id": "conv-1",
            "agent_id": "agent-1",
            "user_id": "user-1",
            "transcript": [{"role": "user", "message": PII}],
            "metadata": {
                "start_time_unix_secs": START,
                "call_duration_secs": DURATION,
                "cost": 12,
            },
            "analysis": {"transcript_summary": PII},
            **data,
        },
    }


def _signed(
    body: bytes, secret: str = SECRET, at: float | None = None
) -> dict[str, str]:
    t = int(time.time() if at is None else at)
    digest = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256)
    return {
        "ElevenLabs-Signature": f"t={t},v0={digest.hexdigest()}",
        "Content-Type": "application/json",
    }


class _BrokenCallLog(InMemoryCallLogRepository):
    async def set_ended_at(self, call_id: str, ended_at: datetime) -> None:
        raise CallLogError("ConnectionDoesNotExistError")


def _services(calls: InMemoryCallLogRepository, secret: str = SECRET) -> Services:
    repo = seed_repository()
    return Services(
        hotel=repo,
        bookings=repo,
        calls=calls,
        sender=FakeEmailSender(),
        settings=Settings(elevenlabs_post_call_secret=secret),
        http=httpx.AsyncClient(),
    )


@pytest.fixture
def calls() -> InMemoryCallLogRepository:
    """A call log where call conv-1 already ran a tool."""
    return InMemoryCallLogRepository()


@pytest_asyncio.fixture
async def client(calls: InMemoryCallLogRepository) -> AsyncIterator[httpx.AsyncClient]:
    """The app wired to an in-memory call log."""
    await calls.record(CallEvent(call_id="conv-1"))
    app.dependency_overrides[get_services] = lambda: _services(calls)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def _post(
    client: httpx.AsyncClient,
    payload: dict[str, object],
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    body = json.dumps(payload).encode()
    return await client.post(URL, content=body, headers=headers or _signed(body))


@pytest.mark.asyncio
async def test_a_signed_call_end_stamps_the_entry(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """ended_at is the start plus the duration, in UTC."""
    response = await _post(client, _payload())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at == ENDED


@pytest.mark.asyncio
async def test_a_call_without_an_entry_is_ignored(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """A call that used no tool gets no row, and no error."""
    response = await _post(client, _payload(conversation_id="conv-none"))

    assert response.status_code == 200
    assert await calls.get("conv-none") is None


@pytest.mark.asyncio
async def test_a_repeated_delivery_writes_the_same_value(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """A retry from ElevenLabs is harmless."""
    await _post(client, _payload())
    response = await _post(client, _payload())

    assert response.status_code == 200
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at == ENDED


@pytest.mark.asyncio
async def test_other_event_types_are_ignored(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """Audio and failure events arrive with a different body and change nothing."""
    payload = {"type": "post_call_audio", "data": {"conversation_id": "conv-1"}}

    response = await _post(client, payload)

    assert response.status_code == 200
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at is None


@pytest.mark.asyncio
async def test_a_missing_signature_is_refused(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """No header, no write."""
    body = json.dumps(_payload()).encode()

    response = await client.post(URL, content=body)

    assert response.status_code == 401
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at is None


@pytest.mark.asyncio
async def test_a_wrong_secret_is_refused(
    client: httpx.AsyncClient, calls: InMemoryCallLogRepository
) -> None:
    """A signature made with another secret does not pass."""
    body = json.dumps(_payload()).encode()

    response = await client.post(URL, content=body, headers=_signed(body, "other"))

    assert response.status_code == 401
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at is None


@pytest.mark.asyncio
async def test_a_tampered_body_is_refused(client: httpx.AsyncClient) -> None:
    """The signature covers the exact bytes that were signed."""
    body = json.dumps(_payload()).encode()
    headers = _signed(body)

    response = await client.post(URL, content=body + b" ", headers=headers)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_a_stale_timestamp_is_refused(client: httpx.AsyncClient) -> None:
    """A correct signature older than 30 minutes is a replay."""
    body = json.dumps(_payload()).encode()

    response = await client.post(
        URL, content=body, headers=_signed(body, at=time.time() - 31 * 60)
    )

    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header",
    ["", "garbage", "t=abc,v0=00", "t=1", "v0=00", "t=\u00b2,v0=00"],
    ids=repr,
)
async def test_a_malformed_signature_header_is_refused(
    client: httpx.AsyncClient, header: str
) -> None:
    """Whatever the header holds, a bad one is a 401, never an error."""
    body = json.dumps(_payload()).encode()

    response = await client.post(
        URL, content=body, headers={"ElevenLabs-Signature": header.encode("latin-1")}
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_an_unset_secret_refuses_everything(
    calls: InMemoryCallLogRepository,
) -> None:
    """With no secret configured, even a signature made with an empty key fails."""
    await calls.record(CallEvent(call_id="conv-1"))
    app.dependency_overrides[get_services] = lambda: _services(calls, secret="")
    transport = httpx.ASGITransport(app=app)
    body = json.dumps(_payload()).encode()
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            response = await c.post(URL, content=body, headers=_signed(body, ""))
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    entry = await calls.get("conv-1")
    assert entry is not None
    assert entry.ended_at is None


@pytest.mark.asyncio
async def test_a_database_failure_still_answers_200(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The write fails: warn with the conversation id only, and answer 200."""
    calls = _BrokenCallLog()
    app.dependency_overrides[get_services] = lambda: _services(calls)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            with caplog.at_level(logging.INFO):
                response = await _post(c, _payload())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert "conv-1" in caplog.text
    assert PII not in caplog.text


@pytest.mark.asyncio
async def test_the_payload_is_never_logged(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Transcript, names and emails in the body stay out of the logs."""
    with caplog.at_level(logging.DEBUG):
        await _post(client, _payload())
        body = json.dumps(_payload()).encode()
        await client.post(URL, content=body, headers={"ElevenLabs-Signature": "t=1"})

    assert "Rossi" not in caplog.text
    assert "giulia@example.com" not in caplog.text


@pytest.mark.asyncio
async def test_a_signed_but_malformed_body_is_ignored(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Not JSON, or missing the fields we read: 200 (so ElevenLabs keeps the
    webhook enabled), a warning, and none of the body in the log."""
    bad = [
        f"not json {PII}".encode(),
        json.dumps(_payload(metadata={"cost": 1})).encode(),
        json.dumps(
            _payload(metadata={"start_time_unix_secs": 1e30, "call_duration_secs": 1})
        ).encode(),
        json.dumps({"type": "post_call_transcription", "data": PII}).encode(),
    ]
    with caplog.at_level(logging.DEBUG):
        responses = [await client.post(URL, content=b, headers=_signed(b)) for b in bad]

    assert [r.status_code for r in responses] == [200, 200, 200, 200]
    assert "Rossi" not in caplog.text
    assert "giulia@example.com" not in caplog.text


@pytest.mark.asyncio
async def test_a_non_ascii_signature_is_refused(client: httpx.AsyncClient) -> None:
    """A fresh timestamp with a non-ASCII digest is a 401, not a crash."""
    body = json.dumps(_payload()).encode()
    header = f"t={int(time.time())},v0=\u00e9".encode("latin-1")

    response = await client.post(
        URL, content=body, headers={"ElevenLabs-Signature": header}
    )

    assert response.status_code == 401
