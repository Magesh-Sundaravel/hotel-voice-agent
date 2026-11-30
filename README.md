# Hotel Voice Agent

An AI receptionist for a hotel in Rome that speaks Italian and English. It checks real availability, quotes prices, makes, changes and cancels bookings, and emails a confirmation with a calendar invite. Portfolio project.

> **Status:** works end to end **locally**. The voice agent runs in the ElevenLabs browser widget and calls a FastAPI backend on my laptop (exposed through ngrok), backed by Supabase and Gmail. It is not connected to a phone number and not deployed to a server.

## Demo videos

Recorded in the ElevenLabs agent widget against the local backend.

| Video | What it shows |
|---|---|
| [English booking](VIDEO_LINK_EN) | Availability, price, booking, booking reference, confirmation email |
| [Italian change of booking](VIDEO_LINK_IT) | Language switch, booking lookup by reference, changing the dates |

The original recordings are kept locally in `videos/` (not committed).

## How it works

```
You (browser) -> ElevenLabs agent (speech to text, Claude Haiku, text to speech)
                         |
                         +-> tool webhooks -> FastAPI on my laptop (ngrok) -> Supabase, Gmail
```

ElevenLabs handles speech and turn-taking. The LLM is Claude Haiku (`claude-haiku-5-5`), built into ElevenLabs, with the system prompt exported from this repo. The same prompt and model run in the text CLI and the evals through the Anthropic API, so the evals test the model you hear. When the model needs data, ElevenLabs calls the FastAPI tool webhooks. Full flow: [docs/architecture.md](docs/architecture.md).

## Stack

| Concern | Choice |
|---|---|
| Voice | ElevenLabs Agents |
| LLM | Claude Haiku 5.5: built into ElevenLabs on live conversations, Anthropic API for the CLI and evals |
| Backend | FastAPI, Python 3.12, uv |
| Data | Supabase (hosted free tier) |
| Email | Gmail API (confirmations with an `.ics` invite) |
| Observability and evals | Langfuse Cloud, with phones and emails masked |
| Run model | Local: uvicorn or Docker Compose, exposed through ngrok |

Why these choices: [docs/decisions/](docs/decisions/), latest in [007](docs/decisions/007-claude-haiku-local-only.md).

## What it does

- Tools: `check_availability`, `get_rates`, `get_guest_info`, `create_booking`, `get_booking`, `modify_booking`, `cancel_booking`, `send_confirmation_email` (Gmail, with an `.ics` invite), `take_message` (a message for reception, the handoff to a person) and `send_followup_email` (after a tool keeps failing). Contracts in [docs/tools.md](docs/tools.md).
- `POST /tools/{name}`: tool webhooks for ElevenLabs, authenticated with a shared secret, running the same code as the CLI and evals (`src/voice/webhooks.py`).
- Agent loop with native tool calling and no graph framework (`src/agent/`).
- Postgres repository on Supabase, plus an in-memory one for the CLI, tests and evals (`src/db/`).
- Langfuse tracing of model calls, tool calls and eval runs, with PII masking (`src/observability.py`).
- A bilingual golden eval dataset (Italian and English) with a runner and scorer (`evals/`).
- Exporters for the ElevenLabs prompt and tool configs, so the dashboard never drifts from the code (`src/voice/`).

## Run it locally

Requires Python 3.12, [uv](https://docs.astral.sh/uv/) and, for the voice agent, ngrok and an ElevenLabs account.

```bash
uv sync --all-extras
cp .env.example .env     # fill in ANTHROPIC_API_KEY at minimum
```

Chat with the agent in the terminal, no voice involved:

```bash
uv run python -m src.agent.cli
# call as returning guest Giulia Rossi (seed booking 482913):
uv run python -m src.agent.cli --caller-phone +12025550101
```

Run the backend for the voice agent (needs `DATABASE_URL` and `WEBHOOK_SECRET`, plus the `GOOGLE_*` and `GMAIL_SENDER` variables for emails; apply the schema once with `uv run python -m src.db.migrate --seed`):

```bash
uv run uvicorn src.main:app      # or: docker compose up api
ngrok http --url=<your-static-domain> 8000
```

Then set up the ElevenLabs agent and Gmail: [docs/setup-elevenlabs.md](docs/setup-elevenlabs.md).

Tests and evals:

```bash
uv run pytest -q
uv run python -m evals.run
```

Evals call Claude and send traces to Langfuse, so set `ANTHROPIC_API_KEY` and the `LANGFUSE_*` variables first. Format and scoring: [docs/evals.md](docs/evals.md).

## Project layout

```
src/agent/   system prompt, Claude client, agent loop, tool registry, text CLI
src/tools/   one module per tool
src/voice/   ElevenLabs glue: tool webhooks, prompt and tool config export
src/db/      all data access: Postgres on Supabase, plus an in-memory repo
tests/       unit tests
evals/       golden dataset (source of truth) and runner
docs/        architecture, tool contracts, data model, decisions, vendor notes
```

## Design rules

- Everything the agent says is spoken: no markdown, lists, URLs or emojis. Replies are one or two sentences, in the caller's language.
- Guest data is PII. Only `guest_id` is logged, phones and emails are masked before reaching Langfuse, and all tests and evals use fake guests.
- Tracing must never break a call.
- A tool is done when it has a contract in `docs/tools.md`, a unit test and at least one eval case.

## Known limits

- The laptop, backend and ngrok must be running while the agent is used.
- A booking takes about 2 s, because each database query travels from the laptop to Supabase. Tools have a 4 s budget.
- No caller ID in the browser widget, so returning guests are found by booking reference, not by phone number.
