# Setup: Gmail, backend, ElevenLabs

One-time steps only a human can do, in order. Each ends with a check. Vendor facts come from docs/external/; anything marked "check" is unverified and should be confirmed (and noted in docs/external/) the first time.

## 1. Gmail (confirmation emails)
1. In Google Cloud: create a project, enable the Gmail API, and create an OAuth client.
2. OAuth consent screen: External. Add the scope `https://www.googleapis.com/auth/gmail.send` only. Then **Publish app** ("In production"). Leave it unverified. In "Testing", the refresh token dies after 7 days (docs/external/gmail.md, section 1).
3. Get a refresh token once, signed in as the hotel Gmail account, with `access_type=offline`. One way to do it is the Google OAuth Playground, using your own client ID and secret. Click through the "unverified app" warning.
4. In `.env`: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `GMAIL_SENDER` (that account's address).
- Check (in the widget test, section 4): book a room giving your own email, and confirm the email arrives with `booking.ics`. Also check whether Gmail shows RSVP buttons, and record it in docs/external/gmail.md.

## 2. Database
- `uv run python -m src.db.migrate` (applies any migration in `db/migrations/` not yet recorded in `schema_migrations`).
- Check: `uv run pytest -q` passes, including the Postgres variants.

## 3. Backend online
1. `.env`: set `WEBHOOK_SECRET` to `uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. `docker compose up api`, then `ngrok http --url=<your-static-domain> 8000`.
- Check: `curl https://<your-static-domain>/health` returns `{"status":"ok"}`. Also `curl -X POST https://<domain>/tools/get_guest_info -H 'Content-Type: application/json' -d '{"call_id":"t"}'` returns 401 (no secret).

## 4. ElevenLabs agent
The prompt and the tools are pushed with the ElevenLabs API (docs/external/elevenlabs.md, sections 6 and 7), fed by the two exporters in `src/voice/`. Nothing in the repo calls the API; you run these commands. Run them from the repo root, in one shell:
```sh
set -a; source .env; set +a
API=https://api.elevenlabs.io/v1/convai
XI="xi-api-key: $ELEVENLABS_API_KEY"
AGENT_ID=<agent id>   # from the agent's dashboard URL, or: curl -s "$API/agents" -H "$XI" | jq '.agents[] | {name, agent_id}'
```
1. Create the agent in the dashboard (once), then set Agent > LLM to the built-in Claude Haiku 5.5 (API value `claude-haiku-5-5`), the same model the evals use (docs/decisions/005-claude-haiku.md).
2. Store `WEBHOOK_SECRET` as a workspace secret. The tool configs reference it by id:
   ```sh
   SECRET_ID=$(curl -s -X POST "$API/secrets" -H "$XI" -H 'Content-Type: application/json' \
     -d "$(jq -n --arg v "$WEBHOOK_SECRET" '{type:"new", name:"WEBHOOK_SECRET", value:$v}')" | jq -r .secret_id)
   ```
   If it already exists, find its id with `curl -s "$API/secrets" -H "$XI"` (field `secret_id`).
3. Create the 10 webhook tools from the registry and keep their ids:
   ```sh
   uv run python -m src.voice.export_tools --base-url https://<domain> --secret-id "$SECRET_ID" > /tmp/tools.json
   TOOL_IDS=$(jq -c '.[]' /tmp/tools.json | while read -r t; do
     curl -s -X POST "$API/tools" -H "$XI" -H 'Content-Type: application/json' -d "{\"tool_config\":$t}" | jq -r .id
   done | jq -Rsc 'split("\n") | map(select(length > 0))')
   ```
4. Set the prompt, the tools and the timezone on the agent. The PATCH sends the agent's whole `prompt` object back with those fields changed, which keeps the LLM, languages and built-in tools (docs/external/elevenlabs.md, section 7). `{{system__time_date}}` in the prompt uses the **Europe/Rome** timezone:
   ```sh
   uv run python -m src.voice.export_prompt > /tmp/prompt.txt
   curl -s "$API/agents/$AGENT_ID" -H "$XI" \
     | jq --rawfile p /tmp/prompt.txt --argjson ids "$TOOL_IDS" \
         '{conversation_config: {agent: {prompt: (.conversation_config.agent.prompt
           | .prompt = $p | .tool_ids = $ids | .timezone = "Europe/Rome" | del(.tools))}}}' \
     | curl -s -X PATCH "$API/agents/$AGENT_ID" -H "$XI" -H 'Content-Type: application/json' -d @- -o /dev/null -w '%{http_code}\n'
   ```
   It prints `200`.
5. Languages (dashboard): English as the default plus an Italian preset, each with its own first message. Turn on the `language_detection` system tool. The default language must match `AGENT_LANGUAGE` in `.env` (`en`), which tags traces and the call log (it does not switch with the caller).
- Check the agent: `curl -s "$API/agents/$AGENT_ID" -H "$XI" | jq '.conversation_config.agent.prompt | {llm, timezone, tools: (.tool_ids | length), prompt: .prompt[:80]}'` shows `claude-haiku-5-5`, `Europe/Rome`, 10 tools and the start of the receptionist prompt.
- Check: talk to the agent from the ElevenLabs test widget. Ask for availability, then book with an email. In the backend logs:
  - The agent knows today's date (ask "what day is it today?"). If it reads out `{{system__time_date}}`, the variable wasn't filled: check the timezone setting.
  - The tool webhooks return 200.
  - The confirmation email arrives.

### After a change
The agent keeps its own copy of the prompt and the tools, so push again whenever they change.
- Prompt (`src/agent/prompts/receptionist.md`): run step 4 without the tool ids, i.e. drop `--argjson ids "$TOOL_IDS"` and `| .tool_ids = $ids`.
- A tool's description or arguments, or a new ngrok domain: updating an existing tool through the API is not verified yet (docs/external/elevenlabs.md). Edit the tool in the dashboard, or run step 3 again, run step 4 with the new ids, and delete the old tools in the dashboard.

## 5. Post-call webhook (ended_at)
ElevenLabs calls the backend when a call ends, so the call log gets `ended_at` (docs/tools.md, "Post-call webhook"). Do this once, after step 3.
1. Dashboard > Agents > Settings: add a workspace webhook with the URL `https://<domain>/webhooks/post-call` (HMAC auth). ElevenLabs shows its signing secret once; put it in `.env` as `ELEVENLABS_POST_CALL_SECRET` and restart the backend.
2. In the agent's Settings > Post-call webhooks, pick that webhook and enable only the transcript event. Leave audio and unredacted transcripts off.
- Check: `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://<domain>/webhooks/post-call -d '{}'` prints `401`. After a call that used a tool, `ended_at` is set on its `call_log` row.
- Not verified yet (docs/external/elevenlabs-post-call.md): the signature format comes from a vendor GitHub PR, so confirm on the first real call that the webhook gets a 200 rather than a 401 in the backend log.

## 6. First calls in the widget: settle the open points (docs/architecture.md, Open questions)
- What ElevenLabs adds to the system prompt on its own (Agent > Conversations, conversation details).
Write each answer into docs/external/elevenlabs.md and remove it from the open questions.
