"""Print the system prompt for the ElevenLabs agent.

    uv run python -m src.voice.export_prompt

Live calls use an ElevenLabs built-in LLM (docs/decisions/005-claude-haiku.md),
so the prompt lives on the agent. Our `{{today}}` becomes ElevenLabs'
`{{system__time_date}}`, which it fills in the agent's timezone on every call.
Rerun and push it to the agent after every change to
src/agent/prompts/receptionist.md (docs/setup-elevenlabs.md, "After a change").
"""

from src.agent.prompt import load_prompt_template

_ELEVENLABS_DATE = "{{system__time_date}}"


def export_prompt() -> str:
    """Return the prompt with today's date left to ElevenLabs.

    Returns:
        The prompt text, with `{{today}}` replaced by `{{system__time_date}}`.
    """
    return load_prompt_template().replace("{{today}}", _ELEVENLABS_DATE)


if __name__ == "__main__":
    print(export_prompt())
