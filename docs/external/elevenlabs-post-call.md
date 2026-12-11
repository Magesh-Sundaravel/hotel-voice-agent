# ElevenLabs post-call webhooks (checked 2026-12-11)
Src: https://elevenlabs.io/docs/eleven-agents/workflows/post-call-webhooks
Src: https://elevenlabs.io/docs/eleven-api/resources/webhooks (retries, auto-disable)
Src: https://github.com/elevenlabs/elevenlabs-go/pull/6 (vendor GitHub, signature scheme)

## 1. Configuration
- VERIFIED workspace-wide: enable in the ElevenAgents settings page (webhook created there, shared secret generated at creation).
- VERIFIED per-agent override: agent Settings > "Post-call webhooks" dropdown + event types; or API/SDK `agents.update` with `platform_settings.workspace_overrides.webhooks` (`post_call_webhook_id`, `events`). The webhook id must already exist.
- VERIFIED custom headers: only via SDK `webhooks.create` with `auth_type: "hmac"`, `name`, `webhook_url`, `request_headers`. Dashboard cannot set them. Write-only (list endpoint hides them). Sent alongside the HMAC signature.
- VERIFIED optional: allowlist ElevenLabs static egress IPs. Ngrok free domain is fine (public HTTPS).

## 2. Events
- VERIFIED types: `post_call_transcription` (fires when the call ends and is processed; full data), `post_call_audio` (base64 MP3, chunked, large), `call_initiation_failure` (outbound/SIP failures; not relevant to the widget).
- VERIFIED toggle: per-agent `events` values `transcript`, `audio`, `call_initiation_failure`, `answering_machine_detection`, `unredacted_transcript`, `unredacted_audio`. Audio also has a "Send audio data" toggle (workspace or agent). Turn audio off.
- Exact delay after hangup: UNVERIFIED.

## 3. Signature
- VERIFIED header `ElevenLabs-Signature` (case-insensitive). Secret = shared secret from webhook creation (docs).
- VERIFIED format `t=<unix_ts>,v0=<lowercase hex>`; HMAC-SHA256 over `<t>.<raw body>` with the secret (src: elevenlabs-go PR #6 description; the docs page itself does NOT state format/algorithm).
- VERIFIED tolerance 30 min (Go SDK `Tolerance = 30*time.Minute`; past timestamps rejected, future accepted). Docs give no figure; still, SDKs "validate the timestamp".
- VERIFIED: use the raw body, not re-serialized JSON. Python SDK `construct_event(rawBody=, sig_header=, secret=)`; compare in constant time (`hmac.compare_digest`). Python SDK parses `t` as `[0-9]+` (PR #947, fix status unknown).

## 4. Payload `post_call_transcription` (VERIFIED, docs)
Top level: `type`, `event_timestamp` (unix UTC secs), `data`.
`data`: `agent_id`, `agent_name`, `conversation_id`, `status` ("done"), `user_id`, `branch_id`, `version_id`, `environment`, `transcript[]`, `metadata`, `analysis`, `conversation_initiation_client_data`, `has_audio`, `has_user_audio`, `has_response_audio`.
- `metadata`: `start_time_unix_secs`, `call_duration_secs`, `cost`, `deletion_settings`, `feedback`, `authorization_method`, `charging`, `termination_reason`.
- No end-time field: end = start_time_unix_secs + call_duration_secs (derived). `termination_reason` is the end-cause field; its value set is UNVERIFIED.
- `transcript[]` turn: `role`, `message`, `tool_calls`, `tool_results`, `feedback`, `time_in_call_secs`, `conversation_turn_metrics`.
- `analysis`: `call_successful`, `transcript_summary`, `evaluation_criteria_results`, `data_collection_results`.
- `conversation_initiation_client_data.dynamic_variables`: any JSON values, new keys may appear; do not reject unknown keys/types (our model uses extra=ignore and reads none of it).
- `post_call_audio` `data`: only `agent_id`, `conversation_id`, `branch_id`, `version_id`, `environment`, `full_audio`.

## 5. Response, retries
- VERIFIED must return HTTP 200 to count as success.
- Timeout for normal events: UNVERIFIED (not given). Audio: 5 min. Answer fast and process in the background.
- VERIFIED retries off by default, enable per webhook (API/settings). When on: 5xx, 429, 408, connection errors, timeouts retried up to 5 times (30 s, 2 min, 8 min, 30 min, +up to 10% jitter); 4xx not retried. Payload identical, so dedupe by `conversation_id`.
- VERIFIED auto-disable: 10+ consecutive failures AND (last success >7 days ago or never). Admins emailed; re-enable manually in settings.

## 6. PII (VERIFIED by content of the payload)
- Full transcript text, summary, `dynamic_variables` (may hold `system__caller_id` if used; widget has none), `user_id`, tool calls/results (guest names, emails, dates). Treat as PII under .claude/rules/data.md: never log the body; log `conversation_id` only; mask phones/emails before Langfuse.
- `deletion_settings` shows delete_transcript_and_pii / delete_audio timestamps.

## Contradictions with docs/architecture.md
Resolved on 2026-12-11: docs/architecture.md now has a "Post-call webhook" section (own route, own HMAC secret, transcript read for ids and times only, never logged or stored).
