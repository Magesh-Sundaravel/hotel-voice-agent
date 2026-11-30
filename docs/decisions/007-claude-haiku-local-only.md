# 007: Claude Haiku everywhere, local only, no phone number

Status: accepted (2026-11-30). Supersedes the Groq and `/llm` proxy parts of 001 and 005, all of 006, and the AWS option in 001.

## Decision
- One model, Claude Haiku 5.5 (`claude-haiku-5-5`): the ElevenLabs built-in LLM on live conversations, and the Anthropic API in the CLI and evals (`src/agent/llm.py`). Groq and the `/llm` proxy are removed.
- No phone number. The agent is used and demoed in the ElevenLabs browser widget. The Twilio integration (006) is not set up.
- Local only. FastAPI runs on the developer's laptop behind ngrok; Supabase and Langfuse stay hosted. No AWS deployment is planned.
- Tool time budget raised from ~1.5 s to 4 s (`src/agent/loop.py`): a booking is about 10 queries at ~200 ms from the laptop to Supabase in eu-west-1. ElevenLabs waits 5 s.

## Why
- The evals now test the model callers hear. With Groq they tested a different model from the live one (005 called this out).
- The proxy was unused on live calls and Groq's free tier was too small to run it, so it was code with no user.
- The project is a portfolio demo: a recorded widget conversation shows the whole flow without a paid Twilio number or regulatory paperwork for an Italian one.

## Consequences
- The evals and the CLI need `ANTHROPIC_API_KEY` and cost a little per run.
- Thinking is off in `ClaudeClient`: spoken turns are one or two sentences and thinking adds latency. Revisit if eval failures point at reasoning.
- No caller ID in the widget, so every caller counts as withheld; returning-guest lookup by phone is untested live.
- Callers hear about 2 s of silence while a booking is written. Moving the backend next to the database would bring it back under 1.5 s.

## Eval results on Claude Haiku (2026-11-30)
- Original prompt (written for Groq): 42% pass rate (en 40%, it 44%), 1 run per case.
- After tuning `receptionist.md` for Haiku (two sentences counting the question, no closing question, no titles like "Mr.", no years, worked two-sentence examples, firmer tool-order rules): 71% (en 75%, it 67%), 2 runs per case. Single runs ranged 66-76%.
- Most remaining failures are flaky three-sentence replies. Known gap: `en-past-date` fails every run; Haiku tells the caller a date is past instead of calling check_availability, and writes the date in digits.
- No Groq baseline was recorded before the switch, so the change from Groq is not measured.
- Next levers if needed: Haiku's adaptive thinking in `ClaudeClient`, or a larger model for the evals; both trade latency or cost for rule-following.
