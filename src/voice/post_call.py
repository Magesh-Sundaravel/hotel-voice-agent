"""ElevenLabs post-call webhook: POST /webhooks/post-call sets call_log.ended_at.

ElevenLabs calls it once a call has ended. The body carries the whole transcript, so
it is never logged or stored: only `data.conversation_id` and `data.metadata` are
read. The request is signed (ElevenLabs-Signature: t=<unix>,v0=<hex>, HMAC-SHA256
over "<t>.<raw body>"). See docs/tools.md and docs/external/elevenlabs-post-call.md.
"""

import hashlib
import hmac
import logging
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.db.calls import CallLogError
from src.voice.webhooks import Services, get_services

SIGNATURE_TOLERANCE_S = 30 * 60
TRANSCRIPTION = "post_call_transcription"

logger = logging.getLogger(__name__)


class PostCallResponse(BaseModel):
    """The webhook's answer; ElevenLabs only looks at the HTTP status."""

    status: str = "ok"


class _Metadata(BaseModel):
    """The two call times we read from `data.metadata`."""

    model_config = ConfigDict(extra="ignore")

    # Bounded so that a silly value is "not understood" (200), never a crash.
    start_time_unix_secs: float = Field(ge=0, lt=4e9)
    call_duration_secs: float = Field(ge=0, lt=1e7)


class _Data(BaseModel):
    """The part of `data` we read."""

    model_config = ConfigDict(extra="ignore")

    conversation_id: str
    metadata: _Metadata


class _Event(BaseModel):
    """Any post-call event; only its type is read."""

    model_config = ConfigDict(extra="ignore")

    type: str


class _TranscriptionEvent(_Event):
    """A call-end event with the fields this webhook needs."""

    data: _Data


def _signature_ok(header: str, body: bytes, secret: str) -> bool:
    """Check ElevenLabs-Signature against the raw body.

    Args:
        header: The header value, `t=<unix>,v0=<hex>`.
        body: The raw request body.
        secret: The webhook's signing secret; empty refuses everything.

    Returns:
        True only for a correct signature made less than 30 minutes ago.
    """
    if not secret:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    stamp, given = parts.get("t", ""), parts.get("v0", "")
    # isdigit() alone accepts characters like "²", which int() cannot read.
    if not (stamp.isascii() and stamp.isdigit()):
        return False
    if time.time() - int(stamp) > SIGNATURE_TOLERANCE_S:
        return False
    digest = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256)
    return hmac.compare_digest(digest.hexdigest().encode(), given.encode())


router = APIRouter()


@router.post("/webhooks/post-call")
async def post_call_webhook(
    request: Request,
    services: Annotated[Services, Depends(get_services)],
    elevenlabs_signature: Annotated[str, Header()] = "",
) -> PostCallResponse:
    """Set `ended_at` on the call's log entry when ElevenLabs says the call ended.

    Args:
        request: The raw request; the signature covers its exact bytes.
        services: Repositories and settings.
        elevenlabs_signature: The `ElevenLabs-Signature` header.

    Returns:
        `{"status": "ok"}` with HTTP 200 for everything except a failed signature
        check (401): an event of another type, a call without an entry, a body we
        cannot read and a failed write are all ignored, so ElevenLabs does not
        count them as failures and disable the webhook.
    """
    body = await request.body()
    secret = services.settings.elevenlabs_post_call_secret
    if not _signature_ok(elevenlabs_signature, body, secret):
        logger.warning("refused %s: bad signature", request.url.path)
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        if _Event.model_validate_json(body).type != TRANSCRIPTION:
            return PostCallResponse()
        event = _TranscriptionEvent.model_validate_json(body)
    except ValidationError:
        # Never log the error: it would quote the body.
        logger.warning("post-call webhook body not understood")
        return PostCallResponse()
    meta = event.data.metadata
    ended_at = datetime.fromtimestamp(
        meta.start_time_unix_secs + meta.call_duration_secs, UTC
    )
    try:
        await services.calls.set_ended_at(event.data.conversation_id, ended_at)
    except CallLogError as exc:
        logger.warning(
            "call log ended_at write failed for call %s: %s",
            event.data.conversation_id,
            exc,
        )
    return PostCallResponse()
