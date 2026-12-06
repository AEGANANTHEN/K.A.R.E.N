# KAREN: AI and Voice Subsystems (Technical Audit)

Scope: `src/karen/ai/` (9 modules, 1,130 lines) and `src/karen/voice/` (10 modules, 1,978 lines), plus how they are configured and wired in `config.py`, `app.py`, `chat.py`, `ui/main_window.py`, `ui/workers.py`, `session.py`, `governance/permissions.py`, `doctor.py`.

Method: every `.py` file in both packages was read in full. Callers were found by grep. Claims in `docs/ARCHITECTURE.md` and `README.md` were checked against the code. Nothing was executed: the app was not run, no audio was recorded, Ollama was not called, and no tests were run.

Labels used below:
- **Implemented**: the code exists and is reachable from the GUI or CLI.
- **Tested (fakes)**: automated unit tests exist that use injected fakes (`tests/test_*.py`).
- **Manual only**: covered only by `tests/manual_*.py` scripts that need hardware or services.
- Hardware behaviour (microphone, speakers, real Ollama, the Anthropic API) **could not be verified** in this audit.

---

## 1. Architecture at a glance

```
                     +-------------------- KarenApp (app.py) ---------------------+
 GUI (MainWindow) -->| provider = create_provider(config, env)   (ai/cloud.py:196) |
 CLI (ChatApp)    -->| session  = AssistantSession(ai=provider)                   |
                     |   +-- AIOrchestrator(config, provider, memory)             |
                     |         +-- PromptManager / ContextBuilder                 |
                     | documents = DocumentAssistant(provider)  (also uses LLM!)  |
                     | vision    = VisionAnalyzer(ollama_url, KAREN_VISION_MODEL) |
                     | voice()   = VoicePipeline(session, stt=create_stt_engine,  |
                     |                            tts=WindowsTTS)   (lazy)        |
                     +------------------------------------------------------------+

 provider is either:
   OllamaProvider                      (ai_mode=local, or auto with no cloud consent+key)
   HybridRouter(OllamaProvider, AnthropicProvider|None, mode)   (otherwise)
```

Every user text first goes through `route_command()` (regex router in `commands.py`, outside this scope). It reaches the LLM only when no local command matches. The LLM has **no tool or function calling**: it only produces text. Desktop actions come from a deterministic parser of the *user's* words, never from model output (`orchestrator.py:15-16`).

---

## 2. Ollama integration (`ai/ollama.py`, 214 lines)

Ollama is reached with the standard library only (`urllib.request`). There is no `requests` or `httpx`, and no connection pooling, so every call opens a new HTTP connection.

### Endpoints

| Use | Method and path | Code | Timeout |
|---|---|---|---|
| Availability | `GET /api/tags` | `is_available()` `ollama.py:109-114` | `min(5, timeout_seconds)`; swallows all exceptions and returns False |
| List models | `GET /api/tags` | `list_models()` `:116-121` | `min(10, timeout_seconds)` |
| Model check | (uses `list_models`) | `check_model()` `:123-132` | accepts `name` or `name:latest` |
| Chat (blocking) | `POST /api/chat`, `stream:false` | `generate()` `:197-211` | `timeout_seconds` (default 60) |
| Chat (streaming) | `POST /api/chat`, `stream:true` (NDJSON) | `generate_stream()` `:156-195` | `timeout_seconds`, applied per socket operation by urllib |
| Vision capability | `POST /api/show` | `vision.py:65` | 10 s |
| Vision chat | `POST /api/chat`, `stream:true`, `images:[b64]` | `vision.py:84-101` | 180 s |

### Request payload (`_payload`, `ollama.py:134-147`)

```json
{"model": "<KAREN_OLLAMA_MODEL>",
 "messages": [{"role": "system|user|assistant", "content": "..."}],
 "stream": true|false,
 "options": {"num_ctx": <KAREN_OLLAMA_NUM_CTX, default 8192>},
 "keep_alive": "<KAREN_OLLAMA_KEEP_ALIVE, default 30m>"}
```

- No other sampling options are sent: no temperature, top_p, num_predict or stop sequences. Ollama or Modelfile defaults apply.
- The payload is validated before sending. It must be a non-empty list of `ChatMessage`, and the last role must be `user`; otherwise `AIInputError` is raised (`:135-140`).
- Constructor validation (`:33-46`): `provider` must be `"ollama"`, the URL scheme must be http or https with a host, and the model name must not be empty. A non-local host only logs a **warning** (`:45-46`); it is not blocked.

### Error mapping (`_call`, `ollama.py:60-106`)

| Condition | Exception |
|---|---|
| Provider closed | `AIConnectionError` |
| HTTP 404 (any path) | `AIModelNotFoundError` ("ollama pull ...") |
| Other HTTP status | `AIResponseError` (first 200 characters of the body) |
| `socket.timeout` / `TimeoutError`, or `URLError` whose reason is a timeout | `AITimeoutError` |
| Other `URLError` | `AIConnectionError` ("Is it installed and running?") |
| Other `OSError` | `AIConnectionError` |
| Invalid JSON | `AIResponseError` |
| `error` field in the body or stream chunk | `AIModelNotFoundError` if it contains "not found", else `AIResponseError` (`:149-154`) |
| Empty text | `AIEmptyResponseError` |

Because the reader runs inside the `urlopen` context, errors in the middle of a stream are mapped the same way (`:67-70`).

### Streaming parser (`ollama.py:161-185`)

The parser iterates over response lines and skips blank ones. Each line is parsed with `json.loads`; invalid JSON raises `AIResponseError`. An `error` field in a chunk raises. The parser appends `message.content` and calls `on_token(chunk)`, and stops at `done:true`. If the stream ends without `done`, it raises `AIResponseError("stream ended before the reply was complete")`. The full text is stripped and returned as an `AIResponse` with `duration_seconds`.

`close()` only sets a flag (`:213-214`). There are no resources to release.

---

## 3. Claude / Anthropic integration (`ai/cloud.py`, 213 lines)

### `AnthropicProvider` (`cloud.py:44-107`)

- **Endpoint:** `POST https://api.anthropic.com/v1/messages` (`ANTHROPIC_URL`, `:33`).
- **Headers:** `x-api-key`, `anthropic-version: 2023-06-01`, `content-type: application/json` (`:61-62`).
- **Default model:** `DEFAULT_CLOUD_MODEL = "claude-haiku-5-5"` (`:34`). This string is duplicated in `app.py:115`.
- **max_tokens:** 1024, hard-coded in the constructor default. It is not configurable from `.env`.
- **Timeout:** `create_provider` passes `float(config.local_model.timeout_seconds)`, i.e. the *local* timeout (default 60 s) (`cloud.py:210`).
- **Payload:**
  - All `system` messages are joined with `\n\n` into the top-level `system` field.
  - The other messages become `messages`, and leading non-user messages are dropped (`:93-99`).
  - Each message content and the system text pass through `redact_secrets`.
  - There is no merging of consecutive same-role messages, no `temperature`, and no `stop_sequences`.
- **Response:** the provider concatenates `content[*].text` where `type == "text"`. Empty text raises `AIEmptyResponseError`.
- **Error mapping (`:66-79`):**
  - 401/403 → `AIConnectionError("key rejected")`
  - 404 → `AIModelNotFoundError`
  - 429/529 → `AIResponseError("busy or rate-limited")`
  - other HTTP → `AIResponseError`
  - `TimeoutError` or "timed out" → `AITimeoutError`
  - other `OSError` → `AIConnectionError`
  - `ValueError` → `AIResponseError("invalid JSON")`
- **No retries and no backoff.**
- `is_available()` always returns True (`:81-82`), `list_models()` returns `[model]`, and `check_model()` is a no-op. The cloud is never probed.
- **Streaming: none.** `AnthropicProvider` does not override `generate_stream`, so it inherits `AIProvider.generate_stream` (`provider.py:59-67`). That method calls `generate()` and emits the whole reply as **one chunk**. In cloud mode, GUI and CLI "streaming" and sentence-by-sentence speech therefore start only after the full reply has arrived.

### How the key is read and gated (`create_provider`, `cloud.py:196-213`)

1. `merged = {**_parse_env_file(Path(".env")), **os.environ}`, or the `env` dict passed in. `KarenApp` passes its own merged env (`app.py:47-49`). `.env` is resolved against the **current working directory**; the GUI `chdir`s to the app home first (`ui/__main__.py:50-52`).
2. `enabled = KAREN_CLOUD_ENABLED in ("1","true","yes","on")`, and `key = ANTHROPIC_API_KEY.strip()`.
3. An `AnthropicProvider` is built only if **both** are set. The model comes from `KAREN_CLOUD_MODEL`, falling back to the default.
4. `ai_mode == "local"`, or `ai_mode == "auto"` with no cloud provider, returns a **plain `OllamaProvider`**. Otherwise it returns `HybridRouter(local, cloud_or_None, mode)`. With `ai_mode=cloud` and no consent or key, the result is a router with `cloud=None`, and every call raises `AIConnectionError` (`:142-143`).
5. The cloud settings (`KAREN_CLOUD_ENABLED`, `KAREN_CLOUD_MODEL`, `ANTHROPIC_API_KEY`) are **not part of `KarenConfig`**. They are read ad hoc from the env dict here and in `app.py:111-116`.

The key is held in `AnthropicProvider._key` and sent only as a header. No code path in scope logs it. `doctor.py:178-180` reports only *which* key names are set.

### Redaction (`redact_secrets`, `cloud.py:37-41`)

`redact_secrets` reuses three regexes from `governance/audit.py:28-36`:
- key/value pairs: `api_key|apikey|password|passwd|pwd|secret|token|authorization|credential` followed by `=` or `:` and a value
- `Bearer <token>`
- known prefixes: `sk-…`, `AIza…`, `gh[pousr]_…`, `github_pat_…`, `xox[baprs]-…`

Limitations:
- Free-form secrets without a separator are **not** redacted, for example "my password is hunter2".
- Personal data such as names, addresses, file contents and document text is **not** redacted.
- The system prompt, including `KAREN_USER_PROFILE`, is sent to the cloud.

### `HybridRouter` (`cloud.py:113-193`)

| Mode | `generate` / `generate_stream` | `check_model` | `is_available` |
|---|---|---|---|
| `local` | local only; errors propagate | local check | local |
| `cloud` | cloud only; `AIConnectionError` if the cloud is None; **no fallback to local** | raises if the cloud is None | `cloud is not None` |
| `auto` | local first; **falls back to the cloud only on** `AIConnectionError`, `AIModelNotFoundError` or `AITimeoutError` (`_FALLBACK_ERRORS`, `:110`) | local check; errors swallowed when a cloud exists | local, or the cloud exists |

- **Auditing:** each cloud call records `audit.record_event("ai","cloud_request","allowed", target=provider/model, reason="… N messages sent after secret redaction")` (`:144-147`). No content is recorded. The audit logger is injected **after construction** through a private attribute: `app.py:51-52` sets `self.provider._audit = self.session.audit`.
- `last_provider` tracks which backend answered (`:129,148,155`). Nothing in the UI reads it.
- The `model` property returns the local model unless the mode is `cloud` (`:131-135`), so it is not accurate after an auto fallback. `AIResult` uses `reply.model`, which is correct on success.
- **Bug risk, streaming fallback duplicates output.** In `auto` mode `_route` calls `local.generate_stream(messages, on_token)`. If Ollama times out *mid-stream* (`AITimeoutError` is a fallback error), tokens have already been delivered to the UI and the speaker. The router then calls the cloud with the same `on_token`, which emits the full cloud reply again. The bubble and spoken text get partial local output followed by the cloud answer. Persistence stores only the cloud text. This path is not tested: `test_final_features.py:431-455` covers only `generate`.
- Nothing per message or per topic decides between local and cloud, and there is no cost or latency routing.

### Where cloud traffic can originate

- AI chat turns: session → orchestrator → provider.
- **Document summarise and Q&A**: `DocumentAssistant(self.provider)` (`app.py:60`, `documents/__init__.py:180-197`). Document excerpts can therefore go to Anthropic in `cloud` mode, or on fallback in `auto` mode, after redaction. The UI labels these jobs "(local model)" (`main_window.py:1159`).
- Vision **never** uses the cloud: `VisionAnalyzer` talks to the Ollama URL directly.

---

## 4. Provider abstraction (`ai/provider.py`, 70 lines)

- `ChatMessage(role, content)`: a frozen dataclass. The role must be `system`, `user` or `assistant`, and the content must be a non-empty string (`:21-25`).
- `AIResponse(text, model, provider, duration_seconds)`.
- `AIProvider(ABC)` has the abstract methods `is_available`, `list_models`, `check_model` and `generate`. It also provides `generate_stream` (default: one chunk) and a no-op `close`.
- `TokenCallback = Callable[[str], None]`.
- Implementations: `OllamaProvider`, `AnthropicProvider`, and `HybridRouter`, which is itself an `AIProvider`.
- Missing from the interface: tool calls, structured or JSON output, cancellation (`generate_stream` cannot be aborted, and the GUI stop button stops only speech), token usage reporting, embeddings, and an async API.

---

## 5. Orchestration, prompts and context

### `AIOrchestrator.run_turn` (`ai/orchestrator.py:117-214`)

```
AssistantSession._process_with_ai (session.py:418-495)
  |- policy.evaluate(memory.save_message), (memory.read), (ai.generate)  -> audited
  |- deny -> SessionError (new empty conversation discarded)
  '- orchestrator.run_turn(convo_id, text, include_history=read_allowed, on_token)
        1 prompts.prepare_user_message  -> NFC, control chars stripped, non-empty, <= max_user_message_chars
        2 memory.get_conversation_history(limit=max_history_messages)
        3 build_messages: [system] + ContextBuilder window + [user]
        4 provider.generate(...)  or  generate_stream(..., safe_token)
              safe_token: strip_control_chars(chunk); callback exceptions are logged and swallowed
        5 process_response: clean_text, strip one leading "KAREN:"/"assistant:" label,
              cut at max_response_chars with "[Response truncated]"
        6 memory.save_exchange(convo, user, reply)   <- atomic; nothing is saved on failure
        -> AIResult(success, error_kind, ids, context stats, duration)
```

- Expected failures never raise. Exceptions map to `AIErrorKind` through `_error_kind_for` (`:44-55`), and each kind has a canonical user-facing message (`models.py:23-32`).
- The `AI_UNAVAILABLE` message says "The local AI service (Ollama) is not reachable" even when the failing provider is the cloud (`models.py:25`).
- Unexpected exceptions become `PROVIDER_ERROR` and are logged with a traceback (`:182-184`).
- The session turns a failure into `SessionError` and records `system.ai_generate=denied` in the audit log (`session.py:459-466`).
- Replies are always generated fully before persistence. A streamed reply is shown and spoken before it is validated or saved.

### `PromptManager` (`ai/prompts.py`, 152 lines)

The system prompt (`system_prompt()`, `:114-129`) is built from these parts, joined with single spaces:
1. Identity: "You are $assistant_name, a personal AI assistant running locally on the user's Windows laptop…" (`:38-42`). This text is still sent unchanged when the cloud is used.
2. An optional user profile line (`KAREN_USER_PROFILE`). The default is a short student description (`config.py:31`).
3. The personality style, one of 4 (`:31-36`).
4. `RESPONSE_INSTRUCTIONS` (`:44-52`). It states: "You cannot yet open apps, read files, run commands or browse the web". The app *does* do these things through the command router, so the model may deny capabilities the product has.
5. `SAFETY_INSTRUCTIONS` (`:54-58`), a prompt-injection reminder.
6. Optional `KAREN_SYSTEM_PROMPT_EXTRA`.

Other details:
- Configuration values are cleaned to a single line (`_single_line`).
- User text is never interpolated into the system prompt.
- `build_system_prompt` is a Day 5 compatibility wrapper.
- `PromptTemplates` allows template injection, but no caller uses it outside tests.

### `ContextBuilder` (`ai/context.py`, 99 lines)

The builder:
1. keeps only `user` and `assistant` rows, sorted by id;
2. collapses consecutive duplicate role+text pairs;
3. takes the last `max_history_messages`;
4. fills a **character** budget newest-first: `max_context_chars - (len(system)+len(user_text))`, where the default budget is 12,000 characters;
5. never cuts a message (an oversized one ends the selection);
6. drops leading assistant turns.

There is no token counting, summarisation, long-term memory retrieval or embedding search. The character budget is not linked to `num_ctx` (8192 tokens).

---

## 6. Vision (`ai/vision.py`, 107 lines)

- `VisionAnalyzer(base_url, model)` is built in `app.py:61`. The model comes from `KAREN_VISION_MODEL`, read straight from the env and not part of `KarenConfig`.
- `status()` (`:60-76`):
  - an empty model gives a hint to install moondream;
  - `POST /api/show` is sent; *any* HTTPError is reported as "not installed", and OSError/ValueError as "Ollama is not reachable";
  - the model is available only if `"vision" in capabilities`.
- `analyze(path, question, on_token)` (`:78-107`):
  - calls `status()` again, which is one extra HTTP call per analysis;
  - `load_image` checks the extension against PNG/JPG/JPEG/BMP/WEBP/GIF, a 15 MB size cap and magic bytes (`:36-47`);
  - the image is base64-encoded;
  - the hard-coded `VISION_PROMPT` contains "You are KAREN" (it ignores `assistant_name`) plus the user question, collapsed to one line;
  - the request is `stream:true` with `keep_alive:"10m"` hard-coded, and does not use `num_ctx`;
  - the NDJSON response is parsed, and errors surface as plain `RuntimeError` or `VisionUnavailableError`. It does **not** use the `AIError` hierarchy.
- **No governance.** No `PermissionPolicy.evaluate` call and no audit event cover vision requests.
- Results are not persisted to conversation memory.
- GUI: Docs page, `refresh_vision_status` and `analyze_screenshot` (`main_window.py:1109-1178`), run as background jobs. The user picks a file in a file dialog. There is **no screen capture** in code.
- README:31 states that vision is "blocked until a vision model is installed". It is tested with fakes only (`test_final_features.py:470-500`).

---

## 7. AI and voice configuration reference

All values are loaded in `load_config()` (`config.py:317-433`). Precedence: process env, then `.env`, then the default. Variables marked *(not in KarenConfig)* are read elsewhere.

### AI

| Field | Env var | Default | Validation |
|---|---|---|---|
| `ai_mode` | `KAREN_AI_MODE` | `auto` | one of auto/local/cloud (`config.py:309`) |
| `local_model.provider` | `KAREN_LOCAL_PROVIDER` | `ollama` | **not validated in config**; `OllamaProvider.__init__` raises ValueError otherwise, which would abort `KarenApp` construction |
| `local_model.base_url` | `KAREN_OLLAMA_BASE_URL` | `http://localhost:11434` | checked in `OllamaProvider` (scheme and host) |
| `local_model.model` | `KAREN_OLLAMA_MODEL` | `llama3.2:3b` | non-empty (in the provider) |
| `local_model.timeout_seconds` | `KAREN_LOCAL_AI_TIMEOUT_SECONDS` | 60 | > 0 |
| `local_model.num_ctx` | `KAREN_OLLAMA_NUM_CTX` | 8192 | 512..131072 |
| `local_model.keep_alive` | `KAREN_OLLAMA_KEEP_ALIVE` | `30m` | not validated (empty becomes 30m) |
| `conversation.max_history_messages` | `KAREN_MAX_HISTORY_MESSAGES` | 20 | 1..500 |
| `conversation.max_context_chars` | `KAREN_MAX_CONTEXT_CHARS` | 12000 | > 0 |
| `conversation.max_user_message_chars` | `KAREN_MAX_USER_MESSAGE_CHARS` | 4000 | > 0 |
| `conversation.max_response_chars` | `KAREN_MAX_RESPONSE_CHARS` | 8000 | > 0 |
| `conversation.user_profile` | `KAREN_USER_PROFILE` | student description | ≤ 500 characters |
| `conversation.system_prompt_extra` | `KAREN_SYSTEM_PROMPT_EXTRA` | "" | ≤ 2000 characters |
| `assistant_name` / `personality` | `KAREN_ASSISTANT_NAME` / `KAREN_PERSONALITY` | KAREN / balanced | non-empty / one of 4 |
| *(not in KarenConfig)* | `KAREN_CLOUD_ENABLED` | false | truthy set (`cloud.py:205`) |
| *(not in KarenConfig)* | `ANTHROPIC_API_KEY` | "" | non-empty |
| *(not in KarenConfig)* | `KAREN_CLOUD_MODEL` | `claude-haiku-5-5` | none |
| *(not in KarenConfig)* | `KAREN_VISION_MODEL` | "" | none (`app.py:61`) |
| *(unused)* | `OPENAI_API_KEY`, `GEMINI_API_KEY` | none | listed in `.env.example` and reported by `doctor.py:178`; **no provider uses them** |

### Voice

| Field | Env var | Default | Validation |
|---|---|---|---|
| `audio.input_device` | `KAREN_AUDIO_INPUT_DEVICE` | system default | int index or name substring |
| `audio.sample_rate` | `KAREN_AUDIO_SAMPLE_RATE` | 16000 | 8000..192000 (but Whisper normalisation needs 16 kHz, see §9) |
| `audio.channels` | `KAREN_AUDIO_CHANNELS` | 1 | 1 or 2 |
| `audio.default_duration_seconds` | `KAREN_AUDIO_DEFAULT_DURATION_SECONDS` | 5.0 | 0 < x ≤ max |
| `audio.max_duration_seconds` | `KAREN_AUDIO_MAX_DURATION_SECONDS` | 30.0 | 0 < x ≤ 300 |
| `audio.output_dir` | `KAREN_AUDIO_OUTPUT_DIR` | `data/recordings` | non-empty |
| `speech.tts_voice` | `KAREN_TTS_VOICE` | "" (auto) | ≤ 200 characters |
| `speech.tts_rate` | `KAREN_TTS_RATE` | 0 | -10..10 |
| `speech.tts_volume` | `KAREN_TTS_VOLUME` | 100 | 0..100 |
| `speech.tts_max_chars` | `KAREN_TTS_MAX_CHARS` | 1500 | 1..20000 |
| `speech.stt_culture` | `KAREN_STT_CULTURE` | `en-US` | alphanumeric or "-", ≤ 20 |
| `speech.timeout_seconds` | `KAREN_SPEECH_TIMEOUT_SECONDS` | 120 | 1..3600 |
| `speech.keep_recordings` | `KAREN_KEEP_RECORDINGS` | false | bool |
| `speech.speak_replies` | `KAREN_SPEAK_REPLIES` | false | bool |
| `speech.stt_engine` | `KAREN_STT_ENGINE` | `auto` | auto/whisper/windows |
| `speech.whisper_model_dir` | `KAREN_WHISPER_MODEL_DIR` | `models/whisper/small.en` | non-empty |
| `speech.whisper_hotwords` | `KAREN_WHISPER_HOTWORDS` | `"KAREN"` (via `_default_hotwords`, `config.py:275-277`) | none |
| `speech.whisper_compute_type` | `KAREN_WHISPER_COMPUTE_TYPE` | `int8` | int8/int8_float32/float32 |
| `speech.whisper_beam_size` | `KAREN_WHISPER_BEAM_SIZE` | 5 | 1..10 |
| `speech.vad_silence_seconds` | `KAREN_VAD_SILENCE_SECONDS` | 0.9 | 0.2..5.0 |
| `speech.vad_no_speech_timeout` | `KAREN_VAD_NO_SPEECH_TIMEOUT` | 6 | 1..60 |
| `speech.voice_confirm` | `KAREN_VOICE_CONFIRM` | `auto` | auto/always/never |
| `speech.auto_send_confidence` | `KAREN_VOICE_AUTO_SEND_CONFIDENCE` | 0.75 | 0..1 |
| `preferred_voice` | `KAREN_PREFERRED_VOICE` | female | female/male/neutral |
| `wake_word` | `KAREN_WAKE_WORD` | `Hey KAREN` | non-empty; **ignored by the detector** (regex is hard-coded, §11) |
| `activation_mode` | `KAREN_ACTIVATION_MODE` | both | manual/wake_word/both; **not read by any voice code** (only printed in `__main__.py:23`) |
| *(not in KarenConfig)* | `KAREN_WAKE_ON_START` | "" | truthy; read by `main_window.py:1432,1479` |

`config.py:7-9` still says that female TTS and wake-word detection are "not operational". That docstring is stale.

The GUI Settings page (`main_window.py:1382-1524`) writes only these keys to `.env`: `KAREN_OLLAMA_MODEL`, `KAREN_PERSONALITY`, `KAREN_AI_MODE`, `KAREN_TTS_VOICE`, `KAREN_TTS_RATE`, `KAREN_VAD_SILENCE_SECONDS`, `KAREN_VOICE_CONFIRM` and `KAREN_SPEAK_REPLIES`. A restart is required, because the config is frozen at startup.

---

## 8. Speech-to-text

### Engine selection (`create_stt_engine`, `whisper_stt.py:179-193`)

- `windows` → `WindowsSTT`.
- Otherwise a `WhisperSTT` is built. It is returned if `stt_engine == "whisper"` (even when the model is missing, so failures surface at transcription time as `SpeechUnavailableError`) or if `whisper.is_available()`.
- If neither applies, the result is `WindowsSTT`.
- The `**kwargs` (a runner injection) are passed only to `WindowsSTT`.

### `WhisperSTT` (faster-whisper, `whisper_stt.py:48-176`)

**Model path resolution (`_resolve_dir`, `:61-77`).** The candidates are, in order: the configured dir, then siblings named in `MODEL_PREFERENCE = ("small.en","base.en")` excluding the configured name. When the app is frozen, a relative path is also tried next to `sys.executable`. A candidate is accepted only if it contains `model.bin` and `config.json` (`whisper_model_present`, `:33-36`). If none is found, the configured path is returned and loading fails later.

**Loading (`_load`, `:123-147`).**
- Loading is lazy and runs once under a `threading.Lock`.
- It calls `WhisperModel(dir, device="cpu", compute_type=whisper_compute_type, local_files_only=True)`. **The device is hard-coded to CPU**; there is no GPU path.
- A missing package raises `SpeechUnavailableError`; a load failure raises `SpeechError`.
- `preload()` (`:87-94`) is called by the GUI **on the main thread**, 800 ms after the window opens (`main_window.py:259-286`). It blocks the UI while the model loads. The docstring gives the reason: a first import on a worker thread crashed the PyInstaller build. The CLI does not preload, so the first `/voice` call pays the load cost.

**Audio preparation (`_audio`, `:96-116`).**
- The WAV is re-read from disk. If numpy is available and the file is 16-bit at 16 kHz, the samples are converted to float32, multi-channel audio is averaged to mono, and **peak normalisation** is applied: gain = `min(MAX_GAIN=8.0, TARGET_PEAK=0.7/peak)`, used only when `0 < peak < 0.7`.
- Otherwise the file path is passed through and faster-whisper resamples it.

**Transcribe call (`:157-166`).**
- `language = stt_culture.split("-")[0]`
- `beam_size = whisper_beam_size` (default 5)
- `vad_filter=True`, `vad_parameters={"min_silence_duration_ms":500,"speech_pad_ms":300}`
- `condition_on_previous_text=False`
- `hotwords = whisper_hotwords or None` (default `"KAREN"`; the comment at `:26-28` explains why the hint list is kept short)
- `temperature=[0.0,0.2,0.4]` (fallback schedule)

**Post-processing (`:167-176`).**
- Segments with `no_speech_prob ≥ 0.8` or empty text are dropped, and whitespace is normalised. An empty result raises `NoSpeechDetectedError`.
- **Confidence** = the mean over kept segments of `exp(min(0, avg_logprob))`, rounded to 3 places. This is a heuristic. It is not calibrated against the Windows engine's confidence, but the same 0.75 threshold is applied to both.
- Model load is locked, but `model.transcribe` runs **without a lock**. Concurrent use is prevented only by the UI's busy and voice-job flags.

### `WindowsSTT` (`stt.py:72-117`)

- Each call **spawns a new PowerShell process** through `run_powershell`.
- `installed_cultures` runs `SpeechRecognitionEngine.InstalledRecognizers()`, and `is_available` compares the result with `stt_culture`.
- `transcribe`:
  - validates the WAV;
  - sets the timeout to `speech.timeout_seconds + 2 × audio duration`;
  - the PowerShell script loads `DictationGrammar` and `SetInputToWaveFile`, then calls `Recognize()` in a loop of at most 500 phrases, collecting text and confidence;
  - joins the text; empty text raises `NoSpeechDetectedError`;
  - confidence = the mean phrase confidence.

### PowerShell runner (`voice/_powershell.py`, 140 lines)

- `run_powershell(script_body, payload, timeout)` (`:69-97`):
  - fails on non-Windows (`os.name != "nt"`) with `SpeechUnavailableError`;
  - the script is a constant `PS_PROLOGUE + body + PS_EPILOGUE`, encoded as UTF-16LE base64 and passed via `-EncodedCommand`, with `-NoProfile -NonInteractive` and `CREATE_NO_WINDOW`;
  - the payload goes to **stdin** as base64 UTF-8 JSON; the prologue decodes it into `$req` and runs `Add-Type System.Speech`;
  - the result comes back on stdout as base64 JSON;
  - `TimeoutExpired` → `SpeechTimeoutError`, `OSError` → `SpeechUnavailableError`, a non-zero exit → `SpeechError`.
- `decode_result` (`:100-111`) maps `{error: ...}` to `SpeechUnavailableError` if the message contains "not installed" or "no recognizer", else `SpeechError`.
- `start_powershell(script)` (`:114-135`) runs a long-lived `Popen` with line-buffered ASCII stdin/stdout and stderr sent to DEVNULL. `encode_line` produces base64 JSON.
- Security property: no user or model text is ever placed inside the script text.

---

## 9. Recording and endpoint detection (VAD)

### Microphone (`voice/microphone.py`, 196 lines)

- `sounddevice` is imported lazily, and the backend can be injected (`_get_backend`, `:33-43`).
- `list_input_devices` reads `query_devices`, `query_hostapis` and `default.device[0]`.
- `select_input_device` picks, in order: the default; then by integer id or digit string; then an exact name match (case-insensitive); then a **substring** match.
- `validate_input_device` checks channels against `max_input_channels` and calls `sd.check_input_settings(samplerate, channels, dtype="int16")`.
- `format_device_table` is used for console output.

### `AudioRecorder` (`voice/recorder.py`, 407 lines)

- `start_recording(...)` (`:167-275`):
  - **refuses without `explicit_user_consent=True`**;
  - refuses if a recording is already running;
  - checks `0 < duration ≤ max_duration_seconds`;
  - validates the device and creates the output directory;
  - opens `sd.RawInputStream(samplerate, channels, dtype="int16", device=id, callback)` and starts a daemon `threading.Timer(duration)` that sets the stop event and calls `stream.stop()`.
- **Audio callback (`:228-246`, PortAudio thread):**
  - appends `bytes(indata)` to `_chunks` under a lock;
  - feeds the chunk to `endpoint.feed()` *outside* the lock;
  - on True, or if the detector raises, sets `_stop_event` only. The comment says this avoids stopping PortAudio from inside its own callback.
- `stop_recording()` (`:287-357`):
  - cancels the timer, stops and closes the stream, and joins the chunks;
  - fails if no frames were captured;
  - writes a WAV with the `wave` module and validates it again (`validate_wav_file`: >44 bytes, 16-bit, expected rate and channels, frames ≥ 1);
  - returns a `RecordingResult`.
- `record()` is a fixed duration: `start`, then `stop_event.wait(duration+1)`, then `stop`. The CLI uses it for `/voice N`.
- `record_until_silence()` (`:380-407`) creates an `EndpointDetector(sample_rate, vad_settings)`, starts with `endpoint=detector`, waits up to `cap+1` s, stops, and returns `(RecordingResult, detector)`.
- **Every utterance goes through disk.** It is written to `data/recordings/recording_<UTC>.wav`, re-read by the STT engine, then deleted by the pipeline unless `keep_recordings` is set. A new PortAudio stream is opened per utterance, and device validation (`query_devices`) runs each time.
- File names have one-second resolution (`%Y%m%dT%H%M%SZ`, `:161`). Two recordings in the same second would reuse the name; this is unlikely given the sequential flow.

### `EndpointDetector` (`voice/vad.py`, 122 lines)

This is a pure-Python, energy-only detector.

```
VADSettings defaults (vad.py:25-37):
  frame_ms 30 | calibration_seconds 0.3 | threshold_factor 3.0
  min_threshold 250 | max_threshold 2500 | max_noise_floor 500 (RMS, int16 scale)
  min_speech_seconds 0.15 | silence_seconds 0.9 | no_speech_timeout 6.0
validation: silence 0.2..5, no_speech 1..60, 0<min<=max threshold, frame_ms in {10,20,30}
```

Algorithm (`feed`/`_process`/`_classify`, `:80-122`):
1. Bytes are buffered into frames of `sample_rate*frame_ms/1000*2` bytes (960 B at 16 kHz). Each frame gets `frame_rms`, which builds an `array('h')` and computes `sqrt(mean(s²))` in a Python loop.
2. **Calibration:** RMS values from the first 0.3 s (10 frames) are collected. Then `noise = min(20th percentile, 500)` and `threshold = clamp(noise*3, 250, 2500)`. The calibration frames are then **re-classified** so that speech starting immediately still counts.
3. **Classification:** a frame is loud if `rms ≥ threshold`. Loud frames add to `voiced_run` and reset `silence_run`. Speech starts once `voiced_run ≥ 0.15 s`, after which `speech_seconds` accumulates. Quiet frames reset `voiced_run`; after speech has started they add to `silence_run`, and `silence_run ≥ silence_seconds` sets `end_reason="silence"`.
4. If speech has not started by `elapsed ≥ no_speech_timeout`, then `end_reason="no_speech"`. The elapsed time includes calibration.
5. The threshold is fixed after calibration. It does not adapt, and there is no spectral, ML or WebRTC VAD. Steady loud noise (fans, TV, music) counts as speech, which is especially relevant to the wake loop.

The pipeline overrides only `silence_seconds` and `no_speech_timeout` from config (`pipeline.py:159-160`). The wake loop uses `silence 0.6 s`, `no_speech 3.0 s` and a 6 s cap (`pipeline.py:266-272`).

---

## 10. Text-to-speech

### `WindowsTTS` (`voice/tts.py`, 187 lines)

- **Voice selection (`select_voice`, `:129-148`, cached in `self._voice`):**
  - `list_voices` uses PowerShell and `GetInstalledVoices()` with the enabled ones only;
  - if `KAREN_TTS_VOICE` is set, an exact case-insensitive match is required, otherwise `SpeechError` lists the available voices;
  - otherwise the voices are filtered by `preferred_voice` gender (female → "Female", male → "Male"; neutral means no filter), falling back to all voices; voices whose culture starts with `en` are preferred, and the first one is taken.
  - The "Microsoft Zira" name is a docstring example only; no voice name is hard-coded.
- **One-shot `speak(text)` / `synthesize_to_wav`:**
  - `prepare_speech_text(text, tts_max_chars)` runs first;
  - then one **new PowerShell process per call** runs `_SPEAK_SCRIPT` (`SelectVoice`, `Rate`, `Volume`, then either `SetOutputToDefaultAudioDevice` or a 16 kHz/16-bit/mono WAV, then a blocking `Speak`);
  - the timeout is `timeout_seconds + len/12`.
  - `synthesize_to_wav` is used only by tests and manual scripts.
- **`prepare_speech_text` (`:32-45`)** replaces fenced code blocks with "(code omitted)" and URLs with "link", strips `*_#`>|~` and control characters, collapses whitespace, and cuts to `max_chars`, preferring a sentence boundary past the halfway point.
- `open_stream(max_chars)` (`:172-179`) builds a `PowerShellSpeechServer(voice, rate, volume, timeout)` wrapped in a `StreamingSpeaker`. `select_voice()` runs here, so the **first** call spawns a PowerShell `list_voices` synchronously in the caller. In the GUI text-chat path that caller is the main thread (`main_window.py:589`).

### Persistent speech server protocol (`voice/speaker.py:66-160`)

```
Python (StreamingSpeaker worker)            powershell -EncodedCommand <_SERVER_SCRIPT>
  start_powershell() ------------------------> Add-Type System.Speech; new SpeechSynthesizer
  stdin: b64({"voice","rate","volume"})\n ---> SelectVoice/Rate/Volume; SetOutputToDefaultAudioDevice
                         <------------------- stdout: "ready"
  stdin: b64({"text": sentence})\n ---------> $s.Speak(text)  (blocking)
                         <------------------- "ok" | "err"
  ... one line per sentence ...
  stdin: "quit"\n  (close)  -----------------> loop exits, Dispose
  proc.kill()      (abort / stop)            (immediate cut-off)
  fatal init error  <------------------------ "fatal"
```

- A daemon `pump` thread reads stdout lines into a `queue.Queue`, and `_expect(ok, timeout)` blocks on that queue.
- Timeouts: init uses `timeout_seconds` (default 120); each sentence uses `timeout_seconds + len/12`. On a timeout the process is killed and `SpeechTimeoutError` is raised.
- The process starts lazily on the first `speak()`. There is **one process per reply**: `StreamingSpeaker._run` calls `backend.close()` at the end. PowerShell start-up and `Add-Type` are therefore paid on every reply.

### `SentenceSplitter` and `StreamingSpeaker` (`speaker.py:25-49`, `:166-242`)

- The split regex is `[.!?…]+["')\]]*(?=\s)|\n+`. A sentence ends at terminal punctuation (plus closing quotes or brackets) followed by whitespace, **or at any newline**. Abbreviations such as "e.g. " and "Mr. " also split.
- The worker thread takes sentences from the queue, applies `prepare(sentence, remaining_budget)` and calls `backend.speak`. The budget is decremented by spoken characters, with `tts_max_chars` spread across the whole reply. After the first `SpeechError` the remaining sentences are skipped (`error` is set). When stopped, the worker breaks out.
- `feed(chunk)` can be called from any thread. `say(text)` is feed plus flush. `finish(timeout)` flushes, enqueues `_STOP`, joins and returns `error is None`; if the join times out it calls `stop()`.
- `stop()` sets the stopped flag, flushes the splitter, enqueues `_STOP`, calls `backend.abort()` (killing the PowerShell process) and joins for 5 s.
- **Limitation:** because the splitter breaks on newlines *before* `prepare_speech_text` runs on each sentence, a multi-line fenced code block in a streamed reply never matches `_CODE_BLOCK_RE`. Code lines are spoken with the backticks stripped. One-shot `speak()` does not have this problem.
- `CallableSpeechBackend` wraps any `speak(text)` for the default `TTSEngine.open_stream`.

---

## 11. Wake word: how it actually works

There is **no dedicated wake-word engine**: no Porcupine, openWakeWord, keyword spotting or always-on streaming model. "Wake word" means continuous VAD-segmented recording plus full STT on every segment plus a regex.

```
wait_for_wake_word(stop, explicit_user_consent=True)       (pipeline.py:249-292)
  require consent (else VoiceError NO_CONSENT)
  policy.evaluate(voice.record_audio)  -- once per call, audited
  loop until stop.is_set():
     on_listening()
     recorder.record_until_silence(max 6.0 s, VAD silence 0.6 s, no_speech 3.0 s)
           -> new PortAudio stream, WAV on disk
     if detector.end_reason == "no_speech" or stop set: delete WAV, continue
     text = stt.transcribe(wav).text          (full Whisper/Windows STT; SpeechError -> continue)
     delete WAV (finally)
     rest = match_wake_word(text)
     if rest is not None:
          audit voice.wake_word (allowed, "Wake phrase detected locally")
          return rest            ('' if only the wake phrase was said)
  return None
```

**Matching (`_WAKE_RE`, `pipeline.py:36-37`):**
`^\W*(?:(?:hey|hi|hello|ok|okay)\W+)(?:karen|caren|karin|carin|kieran|corran)\b\W*(?P<rest>.*)$`, case-insensitive.
- A greeting word is **required**, and the phrase must start the utterance. "Karen, open notepad" does **not** trigger.
- `config.wake_word` (`KAREN_WAKE_WORD`) is **never used**. Changing it has no effect.
- `match_wake_word` returns the words after the phrase.

**Properties and costs:**
- Every segment above the VAD threshold triggers a full Whisper transcription, at roughly 2.3 s per sentence for small.en according to README:171-172 (not verified here). CPU use is continuous whenever there is ambient speech or noise.
- **Dead time:** while a segment is transcribed, or between `stop_recording` and the next `start_recording`, the microphone is closed. Speech in those windows is lost.
- Segments without the wake phrase are deleted and not logged. Only detections are audited (`pipeline.py:289-290`). Note that `voice.transcribe` permission is **not** checked in the wake loop (only `record_audio`, `:264`), whereas `listen()` checks both (`:148-149`).
- The 6 s cap per segment means a long utterance that starts with "Hey KAREN" is cut at 6 s, and the cut text becomes the command.
- **Wake-on-start:** if `KAREN_WAKE_ON_START` is truthy, `start_wake_if_configured` runs 3 s after launch (`ui/__main__.py:103`, `main_window.py:1477-1485`). It sets `_auto_wake=True`, so the consent dialog is skipped; consent was given when the setting was enabled (`main_window.py:1464-1475`, which writes `.env`). Combined with Windows autostart, the microphone can be listening right after sign-in, with a tray notification.
- Tests: `match_wake_word` table tests and a fake-recorder loop test (`tests/test_final_features.py:505-540`). README:24 says "automated tests only — not manually verified".

---

## 12. Voice pipeline sequences (GUI and CLI threading)

GUI background work runs through `JobRunner` (`ui/workers.py`): each job is a `QRunnable` on `QThreadPool.globalInstance()`. Signals (`done`, `failed`, `token`, `event(kind,payload)`) belong to an object created on the GUI thread, so emissions from workers are queued to GUI slots. Each job has a `threading.Event` called `stop`.

Thread legend: **[GUI]** Qt main thread · **[POOL]** QThreadPool worker · **[PA]** PortAudio callback thread · **[TMR]** recorder `threading.Timer` · **[SPK]** StreamingSpeaker worker thread · **[PUMP]** speech-server stdout reader · **[PS]** external powershell.exe process · **[MAIN-CLI]** the terminal's single thread.

### 12.1 Push-to-talk (GUI mic button, `main_window.py:659-685`)

```
[GUI] push_to_talk: guard busy/voice_job; app.voice() (lazy create); set_busy("Listening"); mic=red
[GUI] jobs.start(work)
  [POOL] pipeline.listen(explicit_user_consent=True, until_silence=True)   # "the click is the consent"
           policy voice.record_audio + voice.transcribe (audited)
           recorder.record_until_silence(cap = audio.max_duration_seconds=30)
               [PA] callback -> chunks + EndpointDetector.feed -> stop_event
               [TMR] cap timer -> stop_event + stream.stop()
           stop_recording -> WAV -> STT.transcribe (Whisper in-proc / WindowsSTT [PS])
           delete WAV; audit voice.transcribe_result (counts/confidence only)
[GUI] done(heard): mic off; if needs_confirmation(heard):           # auto: confidence < 0.75
                       put text into the input box for editing (user presses Send)
                   else send_text(heard.text) -> command router or _ai_turn (12.5)
```

CLI `/voice [N]` (`chat.py:186-224`) runs entirely on **[MAIN-CLI]**. Pressing Enter is the consent. `listen(until_silence = N is None)`, so `/voice N` uses the fixed-duration `record()`. If confirmation is needed, a typed `[Enter = send, n = discard]` prompt follows, then `send()`.

### 12.2 Hands-free (`/talk` CLI `chat.py:226-268`; GUI talk button `main_window.py:687-703, 725-870`)

```
[GUI] toggle_talk: modal ask() consent -> _run_voice_loop(wake=False) -> jobs.start(work)   (voice_job)
[POOL] loop while not stop:
    event mic=recording
    listen(until_silence=True)                     (12.1 internals)
       NO_SPEECH -> misses++ ; 2 misses -> leave ; other VoiceError -> leave
    if voice_confirm != never and confidence < 0.75:
        _speak_blocking("Sorry, I didn't catch that clearly...")   -> open_speaker [PS] ; finish(60)
        continue                                   (nothing sent)
    if is_stop_phrase(text) (chat.py:45-54): leave
    reply = app.handle_command(text, confirm=voice_confirm)   # command router, voice yes/no (12.4)
    if reply: emit note/refresh; _speak_blocking(first line of reply); continue
    speaker = pipeline.open_speaker()              # governed voice.speak; may spawn [PS] list_voices
    self.speaker = speaker                         # <- written from POOL thread
    ctx = session.process_message(text, conversation_id=self.conversation_id, on_token)
          on_token: sig.token -> [GUI] bubble.append ; speaker.feed -> [SPK] -> [PS] speak per sentence
    self.conversation_id = ctx.conversation_id     # <- written from POOL thread
    speaker.finish(timeout = speech.timeout_seconds*5 = 600 s)    # half-duplex: wait before re-listening
[GUI] finished(): reset buttons/mic; talk/wake toggles off
Stop: talk button off / tray "Stop listening" -> voice_job.stop.set()  (honoured between steps only)
```

The CLI `/talk` is the same loop on **[MAIN-CLI]**, with these differences:
- the confidence re-ask uses `announce()`;
- `send(text, speak=True, voice=True)` streams to stdout and to the speaker;
- **Ctrl+C** ends the mode, and during speech it calls `speaker.stop()` (`chat.py:321-330`).

The design is **half-duplex**: no barge-in, and no echo cancellation is needed because the microphone is closed while KAREN speaks.

### 12.3 Wake mode (GUI checkbox `main_window.py:705-723`; CLI `/wake` `chat.py:270-309`)

```
[GUI] toggle_wake: consent dialog (skipped when auto-started) -> _run_voice_loop(wake=True)
[POOL] loop while not stop:
    event mic=wake
    rest = pipeline.wait_for_wake_word(stop)      (§11; may loop for hours)
    rest None -> exit
    rest non-empty -> text = rest                 # NOTE: no confidence check on this path
    rest ''        -> _speak_blocking("Yes?") ; listen(until_silence) -> (confidence check as 12.2)
    -> same command/AI/speak handling as 12.2 ; misses never end wake mode
```

The CLI `/wake` behaves the same way. "Yes?" is spoken through `announce()`, and Ctrl+C stops the mode. As in the GUI, a command spoken in the same breath as the wake phrase is sent **without** a confidence check (`chat.py:291-304`, `main_window.py:743-744`).

The `stop` event is only checked between segments. Unticking the box during a 6 s segment plus STT is delayed by up to about 6 s plus the STT time. `closeEvent` calls `jobs.stop_all()` and then `wait(8000)` (`main_window.py:1602-1603`).

### 12.4 Spoken yes/no confirmation (`VoicePipeline.confirm_by_voice`, `pipeline.py:225-246`)

```
caller: handle_command(text, confirm=voice_confirm)  ->  DesktopActions needs confirmation
voice_confirm(req): question = "Do you want me to <describe>? Please say yes or no."
  for attempt in 0..1:
     speaker = open_speaker(); speaker.say(question or "Sorry, please say yes or no."); finish(60)
     on_listening()  (GUI: mic red, state Listening)
     heard = listen(until_silence=True, duration_seconds=8.0)   ; any VoiceError -> return False
     parse_yes_no(heard.text):
        _NO_RE anywhere (no|nope|nah|don't|do not|not|cancel|stop|wait|never|negative|hold on) -> False
        _YES_RE at start (yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm(ed)|please do|correct|
                          affirmative|of course|yes please) -> True
        else None -> retry
  return False   (silence, error or two unclear answers = NO)
```

This runs on **[POOL]** in the GUI and **[MAIN-CLI]** in the CLI. The confidence of the yes/no transcript is ignored. Tests: `tests/test_final_voice_actions.py:161-200` (fakes).

### 12.5 Typed message with "Speak replies" (`main_window.py:585-625`)

`open_speaker()` is called on **[GUI]**; the first call may block on a PowerShell `list_voices`. The rest of the turn runs in **[POOL]**: `process_message(on_token)` streams to the bubble and to **[SPK]**. Afterwards `speaker.finish(600 s)` runs on POOL. The stop button calls `speaker.stop()` from **[GUI]**, which kills the **[PS]** process. There is no way to cancel generation itself.

---

## 13. Governance used by AI and voice

| Category.action | Decision | Where evaluated or recorded |
|---|---|---|
| `ai.generate` | ALLOWED (`permissions.py:52`, reason text says "local AI model" even for the cloud) | `session.py:442` per turn |
| `memory.save_message`, `memory.read` | ALLOWED | `session.py:438-440` |
| `ai.cloud_request` | *recorded* as allowed (not evaluated) | `cloud.py:144-147` per cloud call |
| `system.ai_generate` | *recorded* as denied on a failed turn | `session.py:461-465` |
| `voice.record_audio` | ALLOWED (`permissions.py:66`) | `pipeline.py:148` (listen), `:264` (wake loop start) |
| `voice.transcribe` | ALLOWED | `pipeline.py:149` (listen only) |
| `voice.speak` | ALLOWED | `pipeline.py:205` (open_speaker), `:216` (speak) |
| `voice.record_audio` without consent | *recorded* `pending_confirmation` | `pipeline.py:143-146` |
| `voice.transcribe_result` | *recorded* (duration/chars/segments/confidence/engine) | `pipeline.py:192-197` |
| `voice.wake_word` | *recorded* on detection | `pipeline.py:289-290` |
| `config.wake_on_start`, `config.update_settings` | *recorded* | `main_window.py:1474, 1522` |
| vision analysis | **none** | n/a |
| document → LLM (possibly cloud) | `documents.extract` per the policy table; no cloud-specific gate | `documents/` (outside scope) |

All voice and AI permissions are static ALLOWED entries. Consent is enforced in code by the `explicit_user_consent` flag and by UI dialogs, not by the policy engine. Every `evaluate` call writes an audit row, so each voice turn writes about 3 rows and each AI turn about 4 to 5.

---

## 14. Test coverage (existence only; not run)

312 `def test_` functions were counted across `tests/test_*.py`; README:121 claims 305. The tests relevant to this scope are:

| File | Tests | Covers |
|---|---|---|
| `test_day5_ai.py` | 19 | OllamaProvider with fakes |
| `test_day6_orchestration.py` | 44 | orchestrator, prompts, context |
| `test_day7_assistant_loop.py` | 35 | streaming, CLI loop |
| `test_day4_audio.py` | 10 | microphone, recorder (fake backend) |
| `test_day8_voice.py` | 35 | PowerShell runner, TTS, STT, pipeline (fake runners) |
| `test_day8_whisper.py` | 12 | WhisperSTT with a fake model factory; 2 real-model tests (`:171,180`), probably skipped without a model |
| `test_day9_handsfree.py` | 35 | VAD, splitter, speaker, speech-server protocol, `/talk`; real-speaker and real-audio tests at `:576,585` |
| `test_final_features.py` | 34 | redaction, Anthropic request shape and errors, `create_provider` consent, router fallback (non-streaming only), vision, wake matcher and loop |
| `test_final_voice_actions.py` | 12 | `confirm_by_voice`, spoken command with spoken yes |

Manual scripts (need hardware or Ollama): `manual_day8_voice_test.py`, `manual_day9_handsfree_test.py`, `manual_microphone_test.py`, `manual_stt_benchmark.py`, `manual_ai_conversation_test.py`, `manual_day7_live_test.py`.

**Not tested:** router streaming fallback, Anthropic against the real API (README:30 says "not verified, no API key"), vision with a real model (README:31 "blocked"), and the GUI voice loop threading.

---

## 15. Gaps, technical debt, dead code and risks

### Correctness and safety

1. **Auto-mode streaming fallback duplicates output.** Partial local tokens are followed by the full cloud reply (`cloud.py:151-167`, `_FALLBACK_ERRORS` includes `AITimeoutError`). Untested.
2. **Wake-phrase commands skip the confidence check** (`main_window.py:743-744`, `chat.py:291-304`). A misheard command goes straight to `handle_command`. Risky actions still need a confirmation, given by voice.
3. **Worker thread writes GUI state** (`self.speaker`, `self.conversation_id`) without synchronisation (`main_window.py:800, 808-810, 820`).
4. **The system prompt contradicts product capabilities** ("You cannot yet open apps…", `prompts.py:49-50`) and claims to run "locally" even when using the cloud (`prompts.py:39-41`).
5. **Document content can go to the cloud** while the UI says "(local model)" (`app.py:60`, `main_window.py:1159`).
6. `AI_UNAVAILABLE` blames Ollama even for cloud failures (`models.py:25`).
7. **Streaming TTS speaks code blocks** (the splitter breaks on newlines before code-fence removal, `speaker.py:25` and `tts.py:26,36`).
8. The vision path has no permission or audit, and no `AIError` mapping (`vision.py`).
9. `KAREN_LOCAL_PROVIDER` is not validated in config. A wrong value raises ValueError while `KarenApp` is being built (`ollama.py:34-35`, `app.py:49`).

### Configuration debt

10. Cloud and vision settings live outside `KarenConfig`. `.env` is parsed by three different places: `config.load_config`, `cloud.create_provider` and `KarenApp.__init__`/`doctor`.
11. `wake_word` and `activation_mode` are dead configuration. `OPENAI_API_KEY` and `GEMINI_API_KEY` have no consumer. The default cloud model string is duplicated (`cloud.py:34`, `app.py:115`).
12. Hard-coded values that should be configurable:
    - Anthropic `max_tokens=1024`; the cloud timeout reuses the local timeout;
    - vision `keep_alive="10m"`, timeout 180 s, "You are KAREN";
    - wake VAD 0.6/3.0/6.0 s; confirm listen 8 s; Whisper VAD 500/300 ms, temperature schedule and `no_speech_prob` 0.8; CPU-only Whisper device.
13. `HybridRouter._audit` is injected through a private attribute after construction (`app.py:51-52`).

### Performance bottlenecks

14. Wake detection = **full STT per VAD segment** on CPU, with a closed microphone during transcription (missed speech) and an energy-only VAD that noise can trigger.
15. **Process spawning:** one PowerShell per one-shot TTS/STT call, and one persistent PowerShell per *reply* for streaming TTS. `Add-Type System.Speech` runs on each start. The first `select_voice` runs PowerShell synchronously on the GUI thread (`main_window.py:589`).
16. Disk round-trip of the WAV per utterance and per wake segment, and device re-validation plus a new PortAudio stream per utterance.
17. `frame_rms` runs a Python loop over samples in the PortAudio callback. It is cheap at 16 kHz mono, but it holds the GIL in the audio thread.
18. Whisper `preload()` blocks the GUI main thread at startup by design (`main_window.py:261-286`). The CLI has no preload.
19. No HTTP keep-alive or pooling (urllib, a new connection per request). No generation cancellation. The Anthropic provider does not stream, so cloud replies and speech start only after full completion.
20. Cloud and vision `status()` make extra HTTP round trips (`vision.py:79` calls `status()` on every `analyze`).

### Incomplete or legacy

21. `VoicePipeline.run_turn` and `VoicePipeline.speak` (Day 8 API) are not used by the GUI or CLI; only tests and manual scripts call them. `TTSEngine.synthesize_to_wav` is used only by tests. `PromptTemplates` customisation and `build_system_prompt` are unused in the app.
22. `chat.py:33` imports `OllamaProvider`, which is unused.
23. Stale docstrings: `ai/__init__.py:7` ("Cloud providers … arrive in Phase 3"), `voice/__init__.py:10` ("wake-word … not yet implemented"), `config.py:7-9`, `__main__.py:24` ("detector not yet implemented"), `whisper_stt.py:4` (default `base.en`, but the code default is `small.en`, `config.py:236`), and `stt.py:5-6` ("Whisper … added later").
24. Missing features: no barge-in or full-duplex mode, no AEC, no tool or function calling, no token-aware context, no conversation summarisation, no non-English Whisper default (`.en` models while `language` comes from `stt_culture`), no GPU, no neural TTS, and no retry or backoff for the cloud.
