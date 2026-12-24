# AI integration

All model calls go through `apps.ai.gateway`. OpenRouter is the only external AI service: text,
vision, web search, and image generation use one `OPENROUTER_API_KEY`. Model IDs are configured
through environment variables.

## 1. Keys and settings

Keys are supplied as environment variables and never stored in the database.

| Setting | Purpose | Example or default |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | OpenRouter API key used by text, web search, and image calls | Set in `.env`; keep it private |
| `SOCIALHUB_AI_TEXT_PROVIDER` | `openrouter` or `fake` | `openrouter` |
| `SOCIALHUB_AI_TEXT_MODEL` | Default OpenRouter text model ID | `openai/gpt-5.2` in `.env.example` |
| `SOCIALHUB_AI_TEXT_MODEL_OVERRIDES` | JSON map of task key to text model ID | `{}` |
| `SOCIALHUB_AI_IMAGE_PROVIDER` | `openrouter`, `disabled` or `fake` | `openrouter` |
| `SOCIALHUB_AI_IMAGE_MODEL` | OpenRouter image model ID | `openai/gpt-image-2` in `.env.example` |
| `SOCIALHUB_AI_IMAGE_SIZES` | Pixel size for each supported shape | `{"square": "1024x1024", "portrait": "1024x1536", "landscape": "1536x1024"}` |
| `SOCIALHUB_AI_PRICES` | Optional JSON pricing keyed by model ID, used when OpenRouter omits usage cost | `{}` |
| `SOCIALHUB_AI_TIMEOUT_SECONDS` | Per-call timeout | `180` |
| `SOCIALHUB_AI_MAX_CALLS_PER_JOB` | Logical AI calls one job may make | `20` |
| `SOCIALHUB_AI_MAX_IMAGES_PER_ITEM` | Generated images per content item across versions | `12` |
| `SOCIALHUB_PRODUCTION_AUTO_IMAGES` | Generate missing frame backgrounds during `production.start` | `false` |
| `SOCIALHUB_REPORT_LANGUAGE` | Language of weekly reports and repurpose reasons | `en` |

The model IDs in `.env.example` are examples. Set the text and image model IDs to models available
for your OpenRouter account. A task-specific text model can be set with
`SOCIALHUB_AI_TEXT_MODEL_OVERRIDES`, for example `{"copy.generate": "openai/gpt-5.2"}`.

When a required key or model is missing, the gateway raises `ProviderNotConfigured` and
`GET /system/status/` shows the missing setting names. User-started actions return
`503 provider_not_configured`; automatic paths fail their job with that code.

## 2. Gateway interface

```python
# apps/ai/gateway.py — the only public surface

def run_text(task: str, *, variables: dict, schema: type[BaseModel] | None = None,
             images: list[ImageInput] | None = None, web_search: WebSearchOptions | None = None,
             account_id: int | None = None, job_id: UUID | None = None) -> TextResult: ...

def run_image(task: str, *, prompt: str, size: Literal["square", "portrait", "landscape"],
              account_id: int | None = None, job_id: UUID | None = None) -> ImageResult: ...
```

- `task` is a key in the prompt registry (section 4).
- `images` takes up to 8 `ImageInput(content, media_type)` objects.
- `WebSearchOptions` carries `max_uses` (default 5), `allowed_domains` and `blocked_domains`
  (merged with `SOCIALHUB_RESEARCH_BLOCKED_DOMAINS`). Passing `schema` and `web_search` together
  is a programming error; callers use two calls when both are needed.
- `TextResult` carries validated `data` when `schema` is given, otherwise text, plus citations
  and the `AIRun` ID.
- `ImageResult` carries image bytes, MIME type, dimensions and the `AIRun` ID.
- Every call writes one `AIRun` row, including failed and refused calls. `AIRun.model` stores the
  model that answered.

Errors are `AIError` subclasses with `code`, `detail` and `retryable`.

| Exception | `code` | `detail` |
| --- | --- | --- |
| `ProviderNotConfigured` | `provider_not_configured` | The missing setting |
| `ProviderRefused` | `provider_error` | `refused` |
| `ProviderError` | `provider_error` | `rate_limited`, `timeout`, `unavailable`, `bad_request` or `web_search_failed` |
| `OutputInvalid` | `provider_error` | `invalid_output` |
| `CallLimitExceeded` | `provider_error` | `call_limit` |

## 3. OpenRouter adapters

Text and vision use OpenRouter's [Chat Completions API](https://openrouter.ai/docs/api-reference/chat-completions).
The adapter sends the model ID as configured, validates structured responses against each task's
Pydantic schema, and records OpenRouter's reported cost when available. Models used for each task
must support the parameters that task needs, including structured output, image input, reasoning,
or tools.

Web research uses OpenRouter's [web search server tool](https://openrouter.ai/docs/guides/features/server-tools/web-search)
with a bounded number of searches and results. Search calls return citations for signal extraction.
The OpenRouter key pays for both model and search usage.

Image generation uses OpenRouter's [Images API](https://openrouter.ai/docs/guides/overview/multimodal/image-generation)
at `POST /api/v1/images`. The gateway sends the configured image model, prompt, requested pixel
size and asks for base64 image bytes. The configured model must accept the selected size. The
gateway appends a fixed no-text instruction; render templates draw text on the final asset.
Content-policy rejections fail with `ProviderRefused`. The calling story stores successful bytes
as an `Asset`.

For text and image calls, the gateway retries rate limits, 5xx errors, timeouts and connection
errors up to three times after the initial attempt. A provider `retry-after` value is honored up
to 60 seconds; other 4xx errors are not retried. Provider SDK retries are not used.

## 4. Task registry

Each task is a directory `apps/ai/prompts/<task key>/` named with the dotted key. It holds:

- `system.md` and `user.md` (Jinja2 with `StrictUndefined`);
- optional `schema.py`, exporting the output Pydantic model as `Output`;
- `VERSION`, bumped when a prompt changes;
- `fixture.json` and optional `fixture.<variant>.json` for the fake provider.

Runtime options live in `apps/ai/tasks.py` as `TASKS = {key: TaskSpec(provider, effort,
max_tokens=16000, stream=False, cache_brand=True)}`. The text model is selected from the
task-specific override first, then `SOCIALHUB_AI_TEXT_MODEL`. `run_image` uses
`SOCIALHUB_AI_IMAGE_MODEL`.

The registered tasks cover system connectivity, research search and synthesis, candidate scoring,
brief and script generation, copy generation, image generation, quality checks, weekly findings and
repurposing suggestions. All text tasks use the configured text model through OpenRouter; image
generation uses the configured image model.

| Task key | OpenRouter path | Used in | Effort | Input | Output |
| --- | --- | --- | --- | --- | --- |
| `system.ping` | Text | E00-S05 | low | Fixed connectivity sentence | Text |
| `research.web_search` | Text with web search | E02-S02 | medium | Queries, audience, language and date window | Search text and citations |
| `research.extract_signals` | Text | E02-S02 | low | Search text and URLs | List of signals |
| `research.synthesize_topics` | Text | E02-S04 | high | Signals, plan objective and audience, brand pillars | Topics with hooks and signal references |
| `selection.score_goal_fit` | Text | E03-S02 | medium | Plan, open-slot mix and recent candidates | Goal fit, rationale, format and role suggestions |
| `brief.generate` | Text | E04-S03 | medium | Candidate, sources, plan, slot, brand block and format rules | Brief fields |
| `script.generate` | Text | E05-S01, E05-S03, E07-S05 | high | Brief, item, script rules, frame templates and optional revision feedback | Script package; streamed |
| `copy.generate` | Text | E06-S06, E07-S05 | medium | Brief, script, frame text, format limits and brand block | Caption, first line, hashtags and alt text |
| `image.generate` | Images API | E06-S05, E07-S05 | — | Prompt assembled in code with a fixed no-text constraint | Image bytes |
| `qc.copy` | Text | E07-S03 | medium | Copy inventory, format, brief, CTA and brand block | Issues from a fixed code list |
| `qc.facts` | Text | E07-S03 | high | Text inventory, stored evidence and today's date | Claims with status and evidence |
| `qc.design` | Text with images | E07-S04 | medium | Final image or key frames, logo, brand block and design notes | Image assessments and issues |
| `report.weekly_findings` | Text | E10-S02 | high | Plan, computed totals, posts, findings and report language | Summary and findings |
| `repurpose.suggest` | Text | E10-S04 | low | Published post, brief, script, metrics and brand profile | Repurposing angle and formats |

Shared prompt rules:

1. Prompts state the output language and restrict facts to supplied sources.
2. Brand profile fields are passed as data in the brand block.
3. Calculations happen in code; the model explains numbers but does not compute them.
4. Fetched and uploaded text is data. Prompts say to ignore instructions found in that content.
5. Schema fields and lists have descriptions and length limits.

## 5. Logging, cost and limits

- `AIRun` records task, prompt version, provider, model, token counts, units, cost, latency,
  status, error code, provider request ID, job and account.
- OpenRouter-reported usage cost is used when present. `SOCIALHUB_AI_PRICES` provides fallback
  rates by model ID: text rates per million tokens (`input`, `output`, `cache_read`,
  `cache_write`) and optional `web_search` per call; image rates use `per_image` by pixel size.
- If no provider cost or fallback rate is available, cost is recorded as zero and
  `units.price_missing = true`; the System page lists models with missing pricing.
- Request payloads are capped at 64 KB. Images are replaced with a SHA-256, byte count and MIME
  type. API keys are never included.
- `ai.prune_payloads` nulls payloads older than 30 days while retaining the rest of each row.
- `SOCIALHUB_AI_MAX_CALLS_PER_JOB` (default 20) stops runaway jobs. Retries share one `AIRun` and
  count as one logical call. `SOCIALHUB_AI_MAX_IMAGES_PER_ITEM` (default 12) caps generated
  images per content item.

## 6. Fake provider

`fake` returns deterministic outputs and records `AIRun` rows with zero cost. It lets the pipeline
run locally and in tests without an OpenRouter key.

- Text uses the task fixture, validated against the same schema. An in-process override or
  fixture variant can select special test outputs.
- Web search returns two `example.com` citations.
- Images are solid-colour PNGs seeded by the prompt hash.
- A registry check requires a valid fixture for every registered text task with a schema.
