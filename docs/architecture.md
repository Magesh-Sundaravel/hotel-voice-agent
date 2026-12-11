# Architecture

## Call flow
1. The guest talks to the ElevenLabs agent in the browser (the agent's test widget). There is no phone number (docs/decisions/001-elevenlabs-local-widget.md)
2. ElevenLabs does STT -> LLM -> TTS. The LLM is Claude Haiku, built into ElevenLabs (see LLM path)
3. When the LLM calls a tool, ElevenLabs hits our FastAPI backend through ngrok
4. Backend reads/writes Supabase and Gmail and returns a result
5. Agent speaks the result
6. Tool calls are traced in Langfuse. The conversation itself (transcript, LLM turns) stays in ElevenLabs

## Run model
Local only, for a portfolio demo: FastAPI runs on the developer's laptop (uvicorn, or Docker Compose with `docker-compose.yml`); Supabase and Langfuse are hosted.
ngrok (free static domain) exposes FastAPI to ElevenLabs. The laptop must be on while the agent is used.
Supabase is the hosted free tier. Nothing is deployed to a cloud server.

## Components
| Component | Owns | Code |
|---|---|---|
| ElevenLabs agent | voice, turn-taking, LLM, system prompt and tool definitions (both exported from the repo) | agent config, pushed with the ElevenLabs API (docs/setup-elevenlabs.md), from `src/voice/export_prompt.py` and `src/voice/export_tools.py` |
| FastAPI backend (local, via ngrok) | tool webhooks, system prompt source | src/tools/, src/voice/, src/agent/ |
| Supabase (hosted) | guests, rooms, room types, rates, reservations, call log (see data-model.md) | src/db/ |
| Gmail | send confirmations (with .ics invite) and follow-ups; read on demand | src/email/, src/tools/send_confirmation_email.py |
| Langfuse Cloud | traces, eval runs, scores | evals/ |

Room availability lives only in Supabase. There is no calendar integration; guests get a calendar invite as an `.ics` attachment on the confirmation email.

## LLM path
Claude Haiku (`claude-haiku-5-5`) everywhere (docs/decisions/005-claude-haiku.md):
- Live: the ElevenLabs built-in LLM, set on the agent. The prompt comes from `uv run python -m src.voice.export_prompt`, which prints `src/agent/prompts/receptionist.md` with `{{today}}` replaced by `{{system__time_date}}`; ElevenLabs fills it in the agent's timezone (Europe/Rome). Push it to the agent with the ElevenLabs API after every prompt change (docs/setup-elevenlabs.md, "After a change").
- Evals: the same prompt and model through the Anthropic API (`src/agent/llm.py`, thinking off for short spoken turns), so the evals test the model callers hear.
- Langfuse sees only the tool traces of a live call; the conversation itself stays in ElevenLabs.

## Tool webhooks
One route, `POST /tools/{name}` (`src/voice/webhooks.py`), runs any registry tool through the same code as the evals (`run_tool`: argument validation, the 4 s budget, never raising).
The JSON body is the tool's arguments plus `call_id` (bound to `system__conversation_id`) and `caller_phone` (bound to `system__caller_id`), so the model never generates them. A caller ID that is not E.164 (empty, or a word for a withheld number) counts as withheld.
Tool failures are `{ok: false, reason}` with HTTP 200 so the agent can say them. Only a bad secret (401) or an unknown tool (404) is an HTTP error.
`src/voice/export_tools.py` prints the ElevenLabs tool configs from the registry, which are pushed with the ElevenLabs API (docs/setup-elevenlabs.md), so the agent's tools match the code.

## Authentication
One shared secret, `WEBHOOK_SECRET`, sent by ElevenLabs as a Secret-type `X-Webhook-Secret` header on tool webhooks. FastAPI compares it in constant time (`hmac.compare_digest`); an unset secret refuses every request. The secret is in `.env` locally.
Upgrade path: signed requests (HMAC over body + timestamp). ElevenLabs only signs post-call webhooks, not tool calls.

## Post-call webhook
ElevenLabs calls `POST /webhooks/post-call` (`src/voice/post_call.py`) once a call has ended, and the backend sets `call_log.ended_at`. It is signed (`ElevenLabs-Signature`, HMAC-SHA256 over `<t>.<raw body>` with `ELEVENLABS_POST_CALL_SECRET`, not `WEBHOOK_SECRET`; a timestamp older than 30 minutes is refused). The contract is in docs/tools.md; the vendor details in docs/external/elevenlabs-post-call.md.
The body carries the full transcript, so this is the one place where the conversation reaches the backend. It is read only for `conversation_id` and the call times, and never logged, traced or stored. Only `post_call_transcription` is enabled in ElevenLabs. Retries are off by default there; repeats are harmless (idempotent by `conversation_id`).

## Tool latency and retries
ElevenLabs' minimum webhook timeout is 5 s; the backend enforces its own 4 s budget (`src/agent/loop.py`). It is above the ~1.5 s in .claude/rules/voice.md because a booking is about 10 queries at ~200 ms from the laptop to Supabase. Retries are undocumented, so assume none and keep every tool idempotent (see data-model.md).

## Returning callers
The caller ID (E.164) arrives as the `system__caller_id` dynamic variable and is bound to a tool parameter so the LLM never generates it. It is matched against `guests.phone`. In the browser widget there is no caller ID, so every caller counts as withheld; the lookup only matters once a phone number is connected.
- Match: greet by first name, confirm identity before using any stored detail.
- No match or withheld number: ask the name. A guest row is created only when a booking is made. A bare call stores nothing.

## Tool failure
Tools return `{ok: false, reason}`. The agent never promises a callback. After one retry it offers an email so the guest can write down what they need, and calls `send_followup_email` if they agree.
- Email on file: the follow-up email goes to it.
- No email on file: ask the caller to spell it and read it back once. If they decline or it fails, apologise and ask them to call again.
- `call_log` records `needs_followup` and `followup_reason`. No PII in the log.

## Handoff to a person
The agent cannot transfer a call. When the caller asks for a person, or wants something no tool does, it takes a message with `take_message`: name, a short summary and a way to reach them (the caller ID, or a phone or email they give). The message is emailed to the hotel's own inbox (`GMAIL_SENDER`), with the caller's email as Reply-To. The agent says the message was passed to reception, without saying when or how they will reply.

## Call log
Every tool webhook also writes the call's `call_log` row, keyed by `call_id` (see data-model.md). It records the outcome (booked, modified, cancelled), the reservation, the language once a tool is given one, and whether staff need to follow up. Like tracing, it never breaks a call.

## Gmail
- Send (built): `send_confirmation_email` after create_booking, modify_booking and cancel_booking, to the email on file, in the language of the call. The tool answers at once and the email goes out in the background; the agent says it will arrive in a few minutes. `reservations.confirmation_sent_at` stops a second send; modify and cancel clear it. A cancelled booking gets a cancellation with a `METHOD:CANCEL` update (same UID).
- The `.ics` is an iTIP `METHOD:REQUEST` (hotel as ORGANIZER, guest as ATTENDEE with `RSVP=FALSE`) with a stable UID per booking and a growing SEQUENCE, so a modified booking updates the same calendar event. Gmail may still show RSVP buttons (to check on the first real email). See docs/external/gmail.md.
- Send (built): `send_followup_email` to the caller after a tool keeps failing, and `take_message` to the hotel's own inbox. Both send in the background, at most once per call (in memory, so only within one running server).
- Read (planned): only on demand, via `check_guest_email`. When a caller says they replied to our email, the tool searches the hotel inbox for recent messages from that guest's address and the agent summarises them in a sentence or two.
- No polling, no auto-replies, no email content in logs or traces.

## Google auth
OAuth client (ID + secret) + a refresh token obtained once via manual consent, for the account in `GMAIL_SENDER`. Scope: `gmail.send` only for now. Reading later needs `gmail.readonly` (a Restricted scope) and a new consent.
Backend uses the refresh token to get access tokens; no human in the loop at runtime.
The OAuth app must be published "In production" (unverified is fine for one account): in "Testing", refresh tokens with Gmail scopes expire after 7 days. Changing the account's password also revokes the token.

## Open questions
To settle on the first real calls (see docs/setup-elevenlabs.md):
- What ElevenLabs adds to the system prompt on its own (it can't be seen in Langfuse any more; check the conversation details in ElevenLabs).
- Whether Gmail and Google Calendar remove the event when the cancellation's `METHOD:CANCEL` update arrives (docs/external/gmail.md marks it UNVERIFIED); check on the first real cancellation.
- Language tag: the call's language is the `language` argument a tool was last given, remembered per call_id (`src/voice/call_language.py`); before any such tool call, traces get `AGENT_LANGUAGE`.
(Eval format and scoring are tracked in docs/evals.md.)
