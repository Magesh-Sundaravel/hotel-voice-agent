# 001: ElevenLabs Agents in the browser widget, backend local

Status: accepted (2026-11-30)

## Decision
- ElevenLabs Agents runs the conversation: STT, TTS, turn-taking and the LLM (005-claude-haiku.md).
- No phone number. The agent is used and demoed in the ElevenLabs browser widget. 006-twilio.md is the way to add a number later.
- Local only. FastAPI runs on the developer's laptop in Docker Compose or uvicorn, exposed to ElevenLabs through ngrok. Supabase and Langfuse stay hosted. No cloud deployment is planned.
- Tool time budget is 4 s (`src/agent/loop.py`), not the ~1.5 s in `.claude/rules/voice.md`: a booking is about 10 queries at ~200 ms from the laptop to Supabase in eu-west-1. ElevenLabs waits 5 s.

## Alternatives considered
Vapi and Retell for voice; a Twilio or Telnyx phone number.

## Why
- ElevenLabs Agents covers STT, TTS and turn-taking in one product, with strong Italian voices. Vapi and Retell are comparable, but here voice quality is the product.
- The project is a portfolio demo: a recorded widget conversation shows the whole flow without a paid number or regulatory paperwork for an Italian one.
- Local + ngrok keeps the demo simple and free of cloud cost. The free ngrok static domain keeps tool URLs stable across restarts.

## Consequences
- Lock-in on the voice layer (ElevenLabs).
- The agent only works while the laptop is on and ngrok is up.
- No caller ID in the widget, so every caller counts as withheld; returning-guest lookup by phone is untested live.
- Callers hear about 2 s of silence while a booking is written. Moving the backend next to the database would bring it back under 1.5 s.
- Secrets stay in `.env`; there is no production environment.
