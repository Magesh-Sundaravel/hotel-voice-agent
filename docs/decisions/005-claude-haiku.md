# 005: Claude Haiku 5.5 everywhere, same model and prompt on calls and in evals

Status: accepted (2026-11-30)

## Decision
- One model, Claude Haiku 5.5 (`claude-haiku-5-5`):
  - Live conversations: the ElevenLabs built-in LLM, picked on the agent.
  - Evals: the Anthropic API (`src/agent/llm.py`, model from `ANTHROPIC_MODEL`).
- One prompt, `src/agent/prompts/receptionist.md`. The evals load it directly; `uv run python -m src.voice.export_prompt` prints it for the agent with `{{today}}` replaced by ElevenLabs' `{{system__time_date}}` (agent timezone Europe/Rome).

## Why
- Fastest and cheapest current Claude model ($0.10 / $0.50 per million input / output tokens). Speed matters for the voice latency budget; cost matters for a demo that runs evals often.
- The task is simple: short spoken turns and a handful of tools (availability, booking, guest lookup, email). It does not need a larger model.
- The evals test the model and prompt callers hear, so a passing run means something about live calls.

## Alternatives considered
- Claude Sonnet 5.5 ($2 / $10): better at following long rule lists, but 20x the price and slower per turn. The next step if Haiku can't hold the rules.

## Consequences
- The evals need `ANTHROPIC_API_KEY` and cost a little per run. Live LLM usage is billed by ElevenLabs against its credits.
- Not byte-identical: on live calls ElevenLabs adds its own system text, and `{{today}}` is filled by ElevenLabs instead of our code. A passing eval run is strong evidence, not proof.
- Thinking is off in `ClaudeClient`: spoken turns are one or two sentences and thinking adds latency. Revisit if eval failures point at reasoning.
- No LLM traces in Langfuse for live calls; Langfuse gets only the tool traces. Transcripts live in ElevenLabs (Agent > Conversations).
- Tool traces and `call_log.language` always get `AGENT_LANGUAGE` (`en`), even on Italian calls. Known gap; fix by adding a model-filled `language` parameter to every tool (changes docs/tools.md).
- The agent keeps its own copy of the prompt: push it again after every prompt change (docs/setup-elevenlabs.md, "After a change").

## Eval results (2026-11-30)
- Original prompt: 42% pass rate (en 40%, it 44%), 1 run per case.
- After tuning `receptionist.md` for Haiku (two sentences counting the question, no closing question, no titles like "Mr.", no years, worked two-sentence examples, firmer tool-order rules): 71% (en 75%, it 67%), 2 runs per case. Single runs ranged 66-76%.
- Most remaining failures are flaky three-sentence replies. Known gap: `en-past-date` fails every run; Haiku tells the caller a date is past instead of calling check_availability, and writes the date in digits.
- Next levers if needed: Haiku's adaptive thinking in `ClaudeClient`, or Sonnet 5.5; both trade latency or cost for rule-following.
