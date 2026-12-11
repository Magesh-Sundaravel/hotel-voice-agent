"""Application settings, loaded from environment / .env."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings for the hotel voice agent backend."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    elevenlabs_api_key: str = ""
    anthropic_api_key: str = ""
    # Same model as the ElevenLabs agent on live calls (docs/decisions/005-claude-haiku.md).
    anthropic_model: str = "claude-haiku-5-5"
    # The ElevenLabs agent's default language (docs/setup-elevenlabs.md,
    # step 4): a call's language until language_detection switches it.
    agent_language: Literal["it", "en"] = "en"
    # Shared secret ElevenLabs sends in X-Webhook-Secret on tool calls.
    webhook_secret: str = ""
    # Signing secret of the ElevenLabs post-call webhook (ElevenLabs-Signature).
    elevenlabs_post_call_secret: str = ""
    # Supabase session pooler connection string (Connect -> Session pooler).
    database_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_refresh_token: str = ""
    # The Gmail account the refresh token belongs to; confirmations come from it.
    gmail_sender: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"
    log_level: str = "INFO"
