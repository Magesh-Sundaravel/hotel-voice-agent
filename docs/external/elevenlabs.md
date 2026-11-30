# ElevenLabs Agents (checked 2026-11-02)
Docs index: https://elevenlabs.io/docs/llms.txt (paths now /docs/eleven-agents/..., old /agents-platform/ still resolves)

## 1. Custom LLM
Src: https://elevenlabs.io/docs/eleven-agents/customization/llm/custom-llm.md
- Dashboard: agent LLM = Custom LLM, enter Server URL + Model ID.
- Server must mimic OpenAI POST /v1/chat/completions (or /v1/responses). Examples serve /v1/chat/completions.
- Streaming required: text/event-stream, `data: {json}\n\n`, end with `data: [DONE]\n\n`.
- Body: messages, model, temperature, max_tokens, stream, user_id, tools (if system tools on), elevenlabs_extra_body (strip before forwarding upstream).
- Needs function calling support for system tools. Not usable with Realtime models.
- UNVERIFIED: whether ElevenLabs appends /chat/completions to the URL (docs silent; test; Groq base is .../openai/v1).
- UNVERIFIED: how the API key reaches the endpoint. Docs only show creating a workspace secret (dropdown "Create new secret"); no Authorization header or custom headers documented on this page. Check dashboard UI for a header/key field.
- Groq is not mentioned. Groq as a built-in provider vs custom: UNVERIFIED here.

## 2. Server (webhook) tools
Src: https://elevenlabs.io/docs/eleven-agents/customization/tools/webhook-tools.md
Src: https://elevenlabs.io/docs/api-reference/tools/create
- Config: url (may have {path} placeholders), method GET/POST/PUT/PATCH/DELETE, content_type JSON (default) or form-urlencoded.
- Headers: `request_headers` map; value = literal, secret, dynamic variable or env var. Shared secret: header type "Secret" (Create New Secret) in dashboard. Also Workspace Auth Connections (OAuth2, Basic).
- Timeout: `response_timeout_secs`, default 20, allowed 5-300 for webhooks.
- `execution_mode`: immediate (default), post_tool_speech, async.
- Param value sources (exactly one): description (LLM fills), dynamic_variable, is_system_provided, constant_value, is_omitted.
- List secrets: VERIFIED `GET https://api.elevenlabs.io/v1/convai/secrets` returns `secrets[]` with `secret_id`, `name`, `type`, `used_by` (src: https://elevenlabs.io/docs/api-reference/workspace/secrets/list.md). Auth header (`xi-api-key`) is not on that page, but it is the standard ElevenLabs API key header. Where secrets live in the dashboard: UNVERIFIED.
- Retries: UNVERIFIED, not documented. Assume none; make tools idempotent.
- Note: 5 s minimum timeout vs our ~1.5 s latency budget: the budget is ours to enforce server-side.

## 3. Caller ID / conversation id
Src: https://elevenlabs.io/docs/agents-platform/customization/personalization/dynamic-variables
- `system__caller_id` (caller phone), `system__called_number`, `system__call_id` (SIP Call-ID, SIP trunk only), `system__conversation_id`, `system__agent_id`.
- Prompts: `{{system__caller_id}}`. Tools: bind a param to the dynamic variable (dynamic_variable value type) so it is sent in the call, not LLM-generated. conversation_id is available the same way.
- Caller id/call id come from SIP `X-CALLER-ID` / `X-CALL-ID` headers if sent (sip-trunking page). On Twilio native calls `system__caller_id` is filled without headers and `system__call_id` is null (docs/external/twilio.md, section 3).
- Custom inbound `X-Foo-Bar` headers become `{{sip_foo_bar}}`.
- Caller id is unauthenticated data; do not use for auth (docs say same for system__user_id).

## 4. Phone number
Twilio native integration: see docs/external/twilio.md (decision 006). The earlier Telnyx SIP trunk notes are in git history.

## Contradictions with docs/architecture.md
Not checked: architecture.md was not read (task said edit/touch nothing else). Compare manually, especially LLM auth and tool retry assumptions.

## 5. Custom LLM proxy follow-up (checked 2026-11-09; supersedes the UNVERIFIED lines in section 1 where noted)
Historical: the `/llm` proxy and the Custom LLM path were removed by docs/decisions/007-claude-haiku-local-only.md; this section is kept for the record.
Src: https://elevenlabs.io/docs/api-reference/agents/create.md (CustomLLM schema)
Src: https://elevenlabs.io/docs/eleven-agents/customization/llm/custom-llm/groq-cloud.md
Src: https://elevenlabs.io/docs/eleven-agents/integrate/environment-variables.md
Src: https://elevenlabs.io/docs/eleven-agents/customization/personalization.md
Src: https://elevenlabs.io/docs/eleven-agents/customization/tools/system-tools/language-detection.md
Src: https://elevenlabs.io/docs/eleven-agents/customization/voice/customization/language.md
- Path: still UNVERIFIED. Docs disagree: Groq guide enters base `https://api.groq.com/openai/v1` (implies append); env-vars example sets url `.../v1/chat/completions` (full path). Schema: url = "URL of the Chat Completions compatible endpoint". Serve both `/llm/v1` and `/llm/v1/chat/completions`, log the path hit.
- Auth: VERIFIED fields `custom_llm.api_key` (workspace secret ref `{secret_id}` or env var), `custom_llm.request_headers` (literal | secret `{secret_id}` | dynamic var `{variable_name}` | env var), `auth_connection` ("only ... Authorization Bearer token are supported"). UNVERIFIED: api_key sent as `Authorization: Bearer` (implied, not stated). Safest: Secret-type request header, same as tools.
- IDs in body: VERIFIED none documented (no conversation_id/caller/call id fields). user_id: only seen in example server code; UNVERIFIED that it is populated for phone calls.
- IDs via headers: VERIFIED schema allows a dynamic-variable header on custom LLM. UNVERIFIED that `system__conversation_id` resolves there (docs only say system vars work for tool params/headers). Test.
- elevenlabs_extra_body: set via `custom_llm_extra_body` in conversation_initiation_client_data. Inbound-call initiation webhook runs for SIP trunk, receives caller_id, called_number, call_sid, agent_id, conversation_id (+ call_id, sip_headers on SIP), may return custom_llm_extra_body: VERIFIED. That it arrives as `elevenlabs_extra_body` and needs a Security override toggle: UNVERIFIED. No `{{var}}` templating into extra body documented.
- Time variables: VERIFIED 2026-11-15 (src: https://elevenlabs.io/docs/eleven-agents/customization/personalization/dynamic-variables.md). `system__time_date` = `%A, %d %B %Y`, changes once a day, uses the configured timezone (UTC if unset). `system__time` adds the time and changes every minute (hurts prompt caching). The docs recommend setting the timezone in the System Prompt editor. Unset variables stay as literal `{{name}}` in tests/previews. Also listed: `system__call_id` (SIP trunk only), `system__caller_id`, `system__called_number`; no language variable.
- Languages: primary `conversation_config.agent.language` + `conversation_config.language_presets` per extra language (first message etc. overridable). `language_detection` system tool (params `language`, `reason`) switches mid-call; target languages must be in agent settings. VERIFIED.
- Current language to LLM/tools: no `system__` language variable documented (UNVERIFIED/absent). Our proxy sees the language_detection call in `tools`/messages since our LLM emits it (inference). Alternative: Update state system tool sets a custom dynamic var, bindable to tool params (UNVERIFIED end to end).
- Webhook body: VERIFIED `request_body_schema` "object which will be sent as the json body"; properties = top-level keys, application/json default. Property `dynamic_variable` binds a var (e.g. system__conversation_id) instead of LLM fill; `is_system_provided` also exists. VERIFIED schema; system__ binding per dynamic-variables page.
- Contradicted architecture.md ("no custom headers are documented for custom LLMs" and the `/llm` open point): fixed there on 2026-11-09; the proxy now authenticates with a Secret-type request header.

## 6. Agent setup via API (checked 2026-11-30)
Src: https://elevenlabs.io/docs/api-reference/authentication.md (header `xi-api-key`)
Src: https://elevenlabs.io/docs/api-reference/workspace/secrets/create.md
Src: https://elevenlabs.io/docs/api-reference/tools/create.md
Src: https://elevenlabs.io/docs/api-reference/agents/create.md
Src: https://elevenlabs.io/docs/eleven-agents/customization/tools/system-tools/language-detection.md
Src: https://elevenlabs.io/docs/eleven-agents/customization/voice/customization/language.md
Src: https://elevenlabs.io/docs/overview/models.md
- Secret: VERIFIED `POST /v1/convai/secrets` body `{"type":"new","name":"...","value":"..."}` -> `{"type":"stored","secret_id","name"}`.
- Tool: VERIFIED `POST /v1/convai/tools` body `{"tool_config":{"type":"webhook","name","description","response_timeout_secs"(5-300, default 20),"api_schema":{"url","method"(default GET),"request_headers","content_type","request_body_schema"}}}` -> `id`. Header values: literal string | `{"secret_id":...}` | `{"variable_name":...}` | `{"env_var_label":...}`. Body: `{"type":"object","properties":{...},"required":[...]}`; a property is `{"type":"string","dynamic_variable":"system__conversation_id"}` (mutually exclusive with description/constant_value/is_omitted/is_system_provided).
- Agent: VERIFIED `POST /v1/convai/agents/create` -> `agent_id`. Paths: `name`; `conversation_config.agent.{first_message,language}`; `conversation_config.agent.prompt.{prompt,llm,tool_ids,timezone,built_in_tools}`. `prompt.tools` is deprecated, use `tool_ids`.
- Timezone: VERIFIED `conversation_config.agent.prompt.timezone` (IANA string, e.g. "Europe/Rome").
- LLM enum: VERIFIED Claude Haiku built-in is `claude-haiku-5-5` (hyphens, no dot). Other Claude values: claude-opus-5-5, claude-opus-5, claude-sonnet-5-5, claude-sonnet-5, claude-opus-4-8/4-7/4-6, claude-sonnet-4-6/4-5/4, claude-haiku-4-5, claude-3-7-sonnet, claude-3-5-sonnet(-v1), claude-3-haiku, plus dated @ variants.
- language_detection: VERIFIED `prompt.built_in_tools.language_detection = {"type":"system","name":"language_detection","description":"","params":{"system_tool_type":"language_detection"}}`. Optional param `only_at_conversation_start`.
- language_presets: VERIFIED keyed by language code (examples use "fr", "nl", ...): `{"it":{"overrides":{"agent":{"first_message":"..."}}}}`. Overrides may also hold tts/asr/turn/conversation. Optional `first_message_translation {source_hash,text}`; leaving it out is fine (UNVERIFIED that omitting it has no effect).
- TTS: VERIFIED `conversation_config.tts.model_id` enum: eleven_turbo_v2, eleven_turbo_v2_5, eleven_flash_v2, eleven_flash_v2_5, eleven_multilingual_v2, eleven_v3_conversational, eleven_v4, eleven_v4_turbo (API default). flash_v2/turbo_v2 are English only. The language guide disagrees with the API: it says default Flash v2, with extra languages using "v2.5 Multilingual" and English always on v2. UNVERIFIED: which model the API accepts for an English primary agent with an Italian preset (try eleven_v4_turbo, else eleven_flash_v2_5).
- Per-language voice: VERIFIED not required. The docs' presets override only first_message (tts null). Voice can be overridden per language (`overrides.tts.voice_id`, dashboard "Language-specific voice settings"); the exact JSON is UNVERIFIED.
- Contradiction: architecture.md "LLM path" says `claude-haiku-5.5`; the API value is `claude-haiku-5-5` (the dashboard label may read differently).

## 7. Updating an agent (checked 2026-11-30)
Src: https://elevenlabs.io/docs/api-reference/agents/update.md
- `PATCH /v1/convai/agents/{agent_id}` updates an agent. The page does not say whether nested objects are merged or replaced.
- VERIFIED: sending the whole `conversation_config.agent.prompt` object read from `GET /v1/convai/agents/{agent_id}` (with `prompt` changed and the deprecated `tools` key removed) returns 200 and keeps `llm`, `timezone`, `tool_ids`, `built_in_tools`, `first_message` and `language_presets`. UNVERIFIED: what a PATCH with only `prompt.prompt` does to the other prompt fields.
