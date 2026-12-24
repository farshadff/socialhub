# Data model

This is the reference for every table in the MVP. Story specifications refer to these names and must not redefine them. If a story needs a new field, add it here in the same change.

The original model plan is described in [ROADMAP.md](ROADMAP.md). Current code also includes Meta Unified Login connections and Instagram research sources/signals; automated publishing and Instagram metrics remain unimplemented. Historical Phase 1/Phase 2 labels below describe the original plan and are not a complete implementation-status report.

Conventions:

- Primary keys are `BigAutoField` integers, except `JobRun`, which uses a UUID so job links are not guessable.
- Every table has `created_at` and `updated_at` (UTC). They are not repeated below.
- Timestamps are stored in UTC. Each account has an IANA timezone used for display and for slot times.
- Enum values are lowercase strings stored as text with `choices`. The only exceptions are values copied from Instagram's API (`AccountConnection.account_type`, `Publication.container_status`), which keep Instagram's uppercase spelling. Both are Phase 2, so every enum written in Phase 1 is lowercase.
- "JSON" means a PostgreSQL `jsonb` column whose shape is validated by a serializer or Pydantic model before saving.
- FK = foreign key. "null" means the column is nullable.

## 1. Shared enums

| Enum | Values |
| --- | --- |
| `Format` | `reel`, `story`, `feed_post` |
| `MediaKind` | `image`, `video` |
| `ProductionMode` | `design` (rendered image), `motion` (rendered frames animated into video), `video` (uploaded footage assembled) |
| `Role` | `attract` (reach new people), `educate` (teach something worth saving), `build_trust` (proof, behind the scenes), `convert` (drive an action), `engage` (start interaction) |
| `Metric` | `reach`, `views`, `likes`, `comments`, `saves`, `shares`, `replies`, `follower_growth` |
| `Checkpoint` | `1h`, `6h`, `23h`, `24h`, `72h`, `7d`, `adhoc` |
| `QCOutcome` | `pass`, `revise`, `escalate` |
| `QCCheck` | `design`, `copy`, `facts`, `rights`, `format` |

Allowed combinations (enforced by the format registry, E04-S01):

| Format | Media kind | Production modes |
| --- | --- | --- |
| `feed_post` | `image` | `design` |
| `story` | `image` | `design` |
| `story` | `video` | `motion`, `video` |
| `reel` | `video` | `motion`, `video` |

Default primary metric per role, used when a brief does not set one: `attract` → `reach`, `educate` → `saves`, `build_trust` → `shares`, `convert` → `shares`, `engage` → `comments` (`replies` for stories).

## 2. accounts

### User

Django's built-in `auth.User`. Role is derived: `admin` when `is_superuser` is true, otherwise `operator`. No profile table in the MVP.

### InstagramAccount

| Field | Type | Notes |
| --- | --- | --- |
| `handle` | text, unique | Lowercase, no `@`; matches `^[a-z0-9._]{1,30}$`; unique including archived accounts. Only an admin can change it. In Phase 1 there is no connection, so it can be changed at any time. (Phase 2: only while the connection is `disconnected`) |
| `display_name` | text | 1–80 characters |
| `timezone` | text | IANA name; default from `SOCIALHUB_DEFAULT_ACCOUNT_TIME_ZONE` |
| `content_language` | text | `fa` (default) or `en` |
| `week_start_day` | int 0–6 | 0 = Monday; default 5 (Saturday) |
| `status` | enum | `active`, `archived`. Archived accounts are skipped by all scheduled work. (Phase 2: archiving forces `publishing_enabled` to false) |
| `publishing_enabled` | bool | (Phase 2) Default false. Exists in Phase 1 but is not shown in the panel and not read by any Phase 1 code. In Phase 2 it is the stop switch for sending to Instagram |
| `autopilot` | JSON | `{"selection": false, "brief": false, "script": false}` |
| `posting_rules` | JSON | `{"min_gap_minutes": 120, "max_feed_per_day": 2, "max_stories_per_day": 5, "max_revisions": 2}` (`max_feed_per_day` counts reels and feed posts together). Ranges: `min_gap_minutes` 15–1440, `max_feed_per_day` 1–10, `max_stories_per_day` 1–20, `max_revisions` 0–5. `PATCH` merges keys; unknown keys are rejected |
| `notes` | text | |

### BrandProfile

One per account, created with the account.

| Field | Type | Notes |
| --- | --- | --- |
| `account` | 1:1 FK | |
| `logo_light` / `logo_dark` | file, null | PNG or SVG; light is for light backgrounds |
| `colors` | JSON | `{"primary", "secondary", "accent", "background", "text"}` as `#RRGGBB` |
| `fonts` | JSON | `{"heading", "body"}`; each is a key from the bundled font list |
| `tone_of_voice` | text | Plain description used in prompts |
| `audience_summary` | text | Default audience; a weekly plan can override it |
| `content_pillars` | JSON list of text | Recurring themes |
| `default_hashtags` | JSON list of text | Without `#` |
| `banned_terms` | JSON list of text | Words the copy check must reject |
| `cta_examples` | JSON list of text | |
| `handle_display` | text | Shown on rendered assets, for example `@brand` |
| `ai_disclosure` | enum | `generated_only` (default), `always`, `never` |

Defaults: `colors` `{"primary": "#111111", "secondary": "#666666", "accent": "#1677FF", "background": "#FFFFFF", "text": "#111111"}` (stored uppercase); `fonts` `{"heading": "vazirmatn", "body": "vazirmatn"}`; `handle_display` `@{handle}`; lists and texts empty. Font keys come from the bundled registry in `apps/core/fonts/`: `vazirmatn`, `noto-sans-arabic`, `noto-naskh-arabic`, `inter`, `noto-sans`. Logos are stored files on the profile, not `Asset` rows.

### AccountConnection

> **Phase 2.** Not created in Phase 1: an account has no connection to Instagram. The table is added with E00-S04.

One per account.

| Field | Type | Notes |
| --- | --- | --- |
| `account` | 1:1 FK | |
| `provider` | enum | `graph_api`, `manual`, `fake`. Changed only while `disconnected` |
| `status` | enum | `disconnected`, `connected`, `expiring`, `needs_attention` |
| `ig_user_id` | text, null | Instagram professional account ID (`user_id` from `/me`); used in every Graph API path |
| `username` | text | Instagram username read at connect time; must equal the account's `handle` |
| `account_type` | enum, null | `BUSINESS`, `MEDIA_CREATOR` |
| `access_token_encrypted` | text, null | Fernet-encrypted long-lived token; never serialized; the API exposes only `has_token` |
| `token_expires_at` | datetime, null | A long-lived token lasts 60 days from its exchange or last refresh |
| `token_refreshed_at` | datetime, null | When the token was obtained or last refreshed; read by `instagram.refresh_tokens` |
| `scopes` | JSON list of text | Permissions granted on Instagram |
| `capabilities` | JSON | `{"publish_feed", "publish_reel", "publish_story", "insights"}` booleans, filled by `verify` |
| `last_verified_at` | datetime, null | |
| `last_error_code` / `last_error_at` | text / datetime, null | A connection code from [INSTAGRAM-INTEGRATION.md](INSTAGRAM-INTEGRATION.md) section 7 |

Statuses and what each allows are in [INSTAGRAM-INTEGRATION.md](INSTAGRAM-INTEGRATION.md) section 4, capabilities in section 10. A `manual` connection has no token and every capability false. Disconnecting deletes the token, sets every capability false and turns the account's `publishing_enabled` off.

## 3. core and ai

### JobRun

| Field | Type | Notes |
| --- | --- | --- |
| `id` | UUID | |
| `kind` | text | Dotted name; the list of kinds is below |
| `status` | enum | `queued`, `running`, `succeeded`, `failed`, `cancelled` |
| `account` | FK, null | |
| `target_type` / `target_id` | text / text | `target_type` is one of `content_item`, `publication`, `plan`, `account`, `feed_source`, `research_run`, `repurpose_task`, `system` (id such as `ai`); (Phase 2) `account_connection` (id = account id) |
| `progress` | int 0–100 | |
| `message` | text | Short human-readable step |
| `result` | JSON, null | Small result summary; IDs of what was created |
| `error_code` / `error_detail` | text / text, null | Machine code and safe description |
| `request_id` | text, null | From the request that created the job |
| `celery_task_id` | text, null | |
| `queue` | text | `default` or `render`; (Phase 2) `publish` |
| `deadline_at` | datetime, null | `started_at` plus the kind's timeout; the stale-job sweeper fails jobs past it |
| `created_by` | FK User, null | Null for scheduled jobs |
| `started_at` / `finished_at` | datetime, null | |

At most one active job per target and kind: partial unique index on (`target_type`, `target_id`, `kind`) where `status` is `queued` or `running`. Index on (`account`, `status`, `finished_at`) for the overview; (`target_type`, `target_id`, `status`), (`account`, `-created_at`) and (`status`, `deadline_at`) for conflict checks, job lists and the sweeper (E00-S06). Every `active_job` foreign key elsewhere uses `on_delete=SET_NULL`. APIs return an active job as `JobSummary` = `{id, kind, status, progress, message}`.

Job kinds by owning story:

| Area | Kinds |
| --- | --- |
| Foundation (E00) | `system.ai_test`; (Phase 2) `instagram.verify`, `instagram.refresh_token` |
| Research and selection (E02, E03) | `research.run`, `feeds.sync`, `selection.rank` |
| Briefs and scripts (E04, E05) | `brief.generate`, `brief.generate_batch`, `script.generate` |
| Production (E06) | `production.start`, `production.render`, `production.generate_image`, `copy.generate` |
| Checks (E07) | `qc.run`, `qc.revise` |
| Publishing (E08) | None in Phase 1. (Phase 2) `publish.send`, `publish.verify` |
| Analytics (E09, E10) | `evaluation.run`, `report.weekly`, `repurpose.suggest`; (Phase 2) `analytics.refresh` |

Stories that introduce a new kind add it here.

### AIRun

| Field | Type | Notes |
| --- | --- | --- |
| `job` | FK JobRun, null | |
| `account` | FK, null | |
| `provider` | enum | `openrouter`, `disabled`, `fake`; `anthropic` and `openai` remain for historical runs |
| `model` | text | Exact model ID that answered (after any server-side fallback) |
| `task` | text | Prompt key, for example `brief.generate` |
| `prompt_version` | text | |
| `input_tokens` / `output_tokens` | int | Zero for image generation; see `units` |
| `units` | JSON | Keys used: `cache_read_tokens`, `cache_write_tokens`, `web_searches`, `images`, `attempts`, `fallback_used`, `price_missing` |
| `cost_usd` | decimal(10,6) | Computed from the price table in settings; 0 with `units.price_missing` when the model has no price |
| `latency_ms` | int | |
| `status` | enum | `ok`, `error`, `refused` |
| `error_code` | text, null | |
| `provider_request_id` | text, null | |
| `payload` | JSON, null | `{"request": {"system", "user", "options"}, "response", "truncated"}`, at most 64 KB; images are replaced by `{"sha256", "bytes", "media_type"}`. Set to null after 30 days by `ai.prune_payloads` |

Indexes: (`created_at`), (`task`, `created_at`), (`account`, `created_at`), (`job`).

### IdempotencyKey

Stores the first successful response of an idempotent request (E03-S03). Unique on (`user`, `method`, `path`, `key`). Rows older than 24 hours are deleted daily by `core.prune_idempotency_keys`.

| Field | Type | Notes |
| --- | --- | --- |
| `user` | FK User | |
| `key` | text | 8–64 characters, from the `Idempotency-Key` header |
| `method` / `path` | text | |
| `request_hash` | text | SHA-256 of the canonical JSON body |
| `response_status` | int | |
| `response_body` | JSON | |

## 4. planning (step 01)

### WeeklyPlan

Unique on (`account`, `week_start`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `week_start` / `week_end` | date | `week_end` = `week_start` + 6 days; `week_start` must fall on the account's `week_start_day` |
| `status` | enum | `draft`, `active`, `closed` |
| `title` | text | 1–120 characters; defaults to "Week of {D MMM}" of `week_start` |
| `objective` | text | What the week is for; 0–1,000 characters, required to activate |
| `audience_summary` | text | Who the week speaks to; pre-filled from the brand profile; 0–2,000 characters, required to activate |
| `audience_segments` | JSON list | `[{"name", "description"}]`; 0–5 items, names unique |
| `success_metrics` | JSON list of `Metric` | The metrics that decide success this week; 1–4 distinct; default `["reach", "saves", "shares"]` |
| `notes` | text | |
| `carried_findings` | JSON list | Accepted findings copied from the previous weekly report (E10-S03). Each item is a finding (section 10) without `accepted` and `evidence_publications`, plus `report_id` and `state` (`pending`, `applied`, `ignored`) |
| `source_report` | FK WeeklyReport, null, `on_delete=SET_NULL` | |
| `activated_at` / `closed_at` | datetime, null | |
| `created_by` | FK User | |

A plan can be created for the current week up to eight weeks ahead. `week_start` cannot change after creation.

### PlanGoal

Unique on (`plan`, `metric`, `scope`, `format`). At most 20 goals per plan. `follower_growth` is allowed only with scope `week_total` and a null format; `replies` only with format `story` or null.

| Field | Type | Notes |
| --- | --- | --- |
| `plan` | FK | |
| `metric` | `Metric` | |
| `scope` | enum | `week_total` (sum over the week) or `per_post` |
| `format` | `Format`, null | Null means all formats |
| `target_value` | int 1–100,000,000 | |

### SlotTemplate

The account's usual week. Used to generate a plan's slots. Unique on (`account`, `weekday`, `local_time`, `format`); at most 40 rows per account; `local_time` in 5-minute steps.

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `weekday` | int 0–6 | 0 = Monday |
| `local_time` | time | In the account timezone |
| `format` | `Format` | |
| `default_role` | `Role`, null | |
| `active` | bool | |

### PlanSlot

Unique on (`plan`, `scheduled_at`, `format`); index on (`plan`, `scheduled_at`); at most 60 slots per plan.

| Field | Type | Notes |
| --- | --- | --- |
| `plan` | FK | |
| `scheduled_at` | datetime | UTC; must fall inside the plan week in the account timezone |
| `format` | `Format` | |
| `role` | `Role`, null | Hint for selection and briefing |
| `status` | enum | `open`, `reserved` (has a content item), `scheduled` (has a publication), `published`, `skipped` |
| `note` | text | |

The link to content is `ContentItem.slot`. Open slots become `skipped` when the plan closes. A slot released by a cancelled or rejected item returns to `open` if its time is still in the future, otherwise it becomes `skipped`.

## 5. research (step 02)

### ResearchSource

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `kind` | enum | `web_search`, `rss`, `instagram_hashtag`, `instagram_account`. (`manual` exists only on `TrendSignal.kind`; it cannot be a source.) |
| `value` | text | Search query, feed URL, hashtag, or Instagram username |
| `label` | text | |
| `active` | bool | |
| `last_run_at` / `last_status` | datetime / text, null | `ok`, `empty`, or `error:<code>`; Instagram codes include `not_connected`, `permission_missing`, `rate_limited`, `not_found`, and `hashtag_limit_reached` |

### InstagramHashtagQuery

One row per Instagram hashtag recently queried for an account through Meta. The unique
account/hashtag row and `queried_at` timestamp preserve Meta's rolling limit of 30 distinct
hashtags per seven days, including across Redis or container restarts. Expired rows are pruned
during collection.

### ResearchRun

At most one `running` run per account (partial unique index on `account` where `status = 'running'`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `plan` | FK WeeklyPlan, null | The plan the run serves |
| `job` | FK JobRun | |
| `status` | enum | `running`, `completed`, `failed` |
| `params` | JSON | `{"lookback_days", "source_ids", "collect", "synthesize"}` as requested |
| `stats` | JSON | `{"signals": n, "duplicates": n, "topics": n, "dropped_topics": n, "synthesis": "done" \| "skipped_too_few_signals" \| "skipped", "by_source": {source_id: {"signals": n, "duplicates": n, "status": "ok"}}}` |
| `started_at` / `finished_at` | datetime | |

### TrendSignal

Unique on (`account`, `fingerprint`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `run` | FK ResearchRun, null | Null for manual signals added outside a run |
| `source` | FK ResearchSource, null | |
| `kind` | enum | `web_search`, `rss`, `instagram_hashtag`, `instagram_account`, `manual` |
| `url` | text | The original source link |
| `title` | text | |
| `excerpt` | text | At most 1,000 characters |
| `author` | text | Publisher or account |
| `published_at` | datetime, null | |
| `captured_at` | datetime | |
| `metrics` | JSON | Whatever was observed: `{"likes", "comments", "views"}` |
| `fingerprint` | text | SHA-256 of the normalized URL (or of kind + author + excerpt when there is no URL) |
| `raw` | JSON | Trimmed provider payload |

### TrendTopic

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `run` | FK ResearchRun, null | |
| `plan` | FK WeeklyPlan, null | |
| `title` | text | |
| `summary` | text | |
| `why_now` | text | |
| `hooks` | JSON list of text | Opening lines or angles |
| `suggested_formats` | JSON list of `Format` | |
| `keywords` | JSON list of text | |
| `evidence_score` | int 0–100 | Computed in code |
| `evidence_breakdown` | JSON | `{"signal_count", "source_diversity", "recency", "engagement"}` each 0–100 |
| `signals` | M2M TrendSignal | |
| `status` | enum | `new`, `shortlisted`, `dismissed`, `used` |
| `origin` | enum | `ai`, `manual` |

## 6. selection (step 03)

### FeedSource

At most 20 sources and one `manual` source per account. `name` is unique per account, case-insensitive.

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `kind` | enum | `rss`, `json_api`, `manual` |
| `name` | text | 1–80 characters |
| `url` | text | `http` or `https`, at most 500 characters; empty for `manual` |
| `config` | JSON | Every kind: `{"auto_eligible": true, "max_age_days": 14}` (1–365). `json_api` adds `{"items_path", "fields": {"external_id", "title", "summary", "url", "image_url", "published_at"}, "auth_header_env"}`; `fields.external_id` and `fields.title` are required; `auth_header_env` must name a setting starting with `SOCIALHUB_FEED_` |
| `active` | bool | |
| `last_synced_at` / `last_status` | datetime / text, null | `ok`, `empty`, or `error:<code>` with code `fetch_failed` (connection error other than a timeout), `timeout`, `http_<status>`, `blocked_url`, `too_large`, `parse_failed`, `mapping_failed`, `auth_header_missing` |

### FeedItem

Unique on (`source`, `external_id`). Index on (`account`, `status`, `published_at` desc).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `source` | FK FeedSource | |
| `external_id` | text | Manual items use `manual-<uuid>` |
| `title` / `summary` | text | At most 300 / 2,000 characters |
| `url` / `image_url` | text | |
| `published_at` | datetime, null | |
| `payload` | JSON | Original item, trimmed to 8 KB |
| `status` | enum | `new`, `eligible`, `ignored`, `used` |

### RepurposeTask

Created by E10-S04, automatically for outperforming posts or by hand. Partial unique on (`source_publication`) where `status` is `open` or `in_selection`; index on (`account`, `status`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `source_publication` | FK Publication | |
| `evaluation` | FK PerformanceEvaluation, null | Null for tasks created by hand |
| `reason` | text | Why it outperformed, with numbers |
| `suggested_angle` | text | |
| `suggested_formats` | JSON list of `Format` | |
| `status` | enum | `open`, `in_selection`, `used`, `dismissed` |
| `dismiss_reason` | text | Operator reason, or `expired` |
| `expires_at` | datetime | Creation or reopen time plus `SOCIALHUB_REPURPOSE_EXPIRY_DAYS` |
| `created_by` | FK User, null | Null when created automatically |

### Candidate

Partial unique on (`plan`, `topic`), (`plan`, `feed_item`) and (`plan`, `repurpose_task`) where the column is not null. A check constraint requires exactly one source FK, matching `kind`. Index on (`plan`, `status`, `rank`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `plan` | FK WeeklyPlan | |
| `kind` | enum | `trend`, `feed_item`, `repurpose` |
| `topic` / `feed_item` / `repurpose_task` | FK, null, `on_delete=PROTECT` | Exactly one is set, matching `kind`. Protected so re-running research never deletes a topic a candidate references |
| `title` / `summary` | text | Trimmed to 200 / 1,500 characters |
| `suggested_formats` | JSON list of `Format` | |
| `suggested_role` | `Role`, null | From `selection.score_goal_fit`; used by the proposal and as the item's fallback role |
| `sources` | JSON list | `[{"title", "url"}]`; the evidence carried into the brief and the facts check |
| `evidence_score` / `goal_fit_score` / `freshness_score` | int 0–100 | |
| `total_score` | decimal(5,2) | Weighted sum |
| `rationale` | text | Why it fits the week's goals; at most 600 characters |
| `duplicate_of` | FK ContentItem, null | Set when it repeats recent content |
| `rank` | int, null | 1 = best, within the plan |
| `status` | enum | `candidate`, `proposed` (matched to a slot in the proposal), `selected`, `rejected`. `rejected → candidate` restores it |
| `proposed_slot` | FK PlanSlot, null | |
| `ranked_at` | datetime, null | |

## 7. content (steps 03–06)

### ContentItem

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `plan` | FK WeeklyPlan | |
| `slot` | 1:1 FK PlanSlot, null, `on_delete=SET_NULL` | |
| `candidate` | FK Candidate, `on_delete=PROTECT` | |
| `title` | text | |
| `format` | `Format` | |
| `media_kind` | `MediaKind` | |
| `production_mode` | `ProductionMode` | |
| `role` | `Role`, null | Set in step 04 |
| `status` | enum | `selected`, `briefed`, `scripted`, `in_production`, `in_check`, `needs_revision`, `in_review`, `approved`, `scheduled`, `published`, `cancelled`; (Phase 2, reserved and never written in Phase 1) `publishing`, `failed` |
| `current_brief` | FK Brief, null | Always the latest brief version |
| `current_script` | FK ScriptVersion, null | Always the latest script version, whatever its status; the approved script is the one version with status `approved` |
| `current_version` | FK ContentVersion, null | |
| `revision_count` | int, default 0 | Every revision: automatic, reviewer-requested, or handed back for manual rework (E07-S05) |
| `auto_revision_count` | int, default 0 | Revisions started by a Revise outcome; compared with `posting_rules.max_revisions` |
| `active_job` | FK JobRun, null | Set while a job is working on the item |
| `hold_reason` | text | Why it is waiting, shown in the panel. Cleared by every status change unless a new reason is passed; `pipeline.set_hold_reason` changes it without a status change |
| `cancelled_reason` | text | |
| `created_by` | FK User, null | Null when created by autopilot |

Indexes on (`account`, `status`) and (`plan`, `status`).

### Brief

Unique on (`content_item`, `version`). Immutable after creation, except `status`.

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | FK | |
| `version` | int | Starts at 1 |
| `role` | `Role` | |
| `objective` | text | What this piece must achieve |
| `key_message` | text | The one thing the viewer should take away |
| `hook_direction` | text | How it should open |
| `audience_note` | text | |
| `cta` | text | |
| `must_include` / `must_avoid` | JSON list of text | |
| `references` | JSON list | `[{"title", "url"}]`, copied from the candidate's sources and editable |
| `format_notes` | text | Length, pacing, format-specific guidance |
| `success_metric` | `Metric` | |
| `feedback` | text | Regeneration feedback or the editor's change note that led to this version; default empty |
| `status` | enum | `draft`, `approved`, `superseded` |
| `origin` | enum | `ai`, `human` |
| `ai_run` | FK AIRun, null | |
| `created_by` | FK User, null | |

Index on (`content_item`, `-version`). `ContentItem.current_brief` always points to the latest version; only the latest version can be approved.

### ScriptVersion

Unique on (`content_item`, `version`). Immutable after creation, except `status`.

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | FK | |
| `version` | int | |
| `brief` | FK Brief | The brief it was written from |
| `payload` | JSON | The script package, schema below |
| `feedback` | text | Regeneration feedback (from an operator or the revise loop), an edit note, or "Restored from version n" |
| `status` | enum | `draft`, `approved`, `superseded` |
| `origin` | enum | `ai`, `human` |
| `ai_run` | FK AIRun, null | |
| `created_by` | FK User, null | |

At most one approved and one draft version per item. A new draft supersedes earlier drafts; approving a version supersedes the previously approved one.

Script package (`payload`):

```json
{
  "scenario": "Short narrative of what happens from first second to last.",
  "hook": "The opening line or image.",
  "duration_seconds": 30,
  "shots": [
    {
      "index": 1,
      "duration_seconds": 4,
      "type": "graphic",
      "description": "What is seen.",
      "on_screen_text": "Text shown on screen.",
      "voiceover": "",
      "asset_hint": "What footage or image is needed."
    }
  ],
  "frames": [
    {
      "index": 1,
      "shot_index": 1,
      "template": "title",
      "headline": "Main text",
      "body": "Supporting text",
      "visual_prompt": "Background or illustration description, no text in the image.",
      "duration_seconds": 4,
      "transition": "fade"
    }
  ],
  "design_notes": {
    "mood": "",
    "color_usage": "",
    "typography": "",
    "imagery_style": "",
    "layout": "",
    "do": [],
    "dont": []
  },
  "cta": "Closing call to action.",
  "music_hint": ""
}
```

`shots[].type` is `footage`, `graphic` or `text`. `frames[].template` is one of `title`, `statement`, `stat`, `list`, `quote`, `image_caption`, `cta`. `frames[].transition` is `cut`, `fade` or `slide`. Image formats have exactly one frame, `duration_seconds` 0, transition `cut` and an empty `music_hint`. `footage` shots are allowed only in `video` mode. Frame and shot counts, durations and text limits per combination live in the format registry (`script_rules`, `frame_templates`, added by E05-S01).

### Asset

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `content_item` | FK, null | Null for library assets |
| `kind` | enum | `image`, `video`, `audio`, `document` |
| `role` | enum | `source`, `background`, `clip`, `music`, `frame`, `cover`, `final` |
| `file` | file | |
| `thumbnail` | file, null | JPEG 480 px wide: the image itself or a video poster at 1 s; null for audio and documents; stored next to the file as `…-thumb.jpg` |
| `original_filename` | text | |
| `mime` | text | |
| `bytes` | bigint | |
| `width` / `height` | int, null | |
| `duration_ms` | int, null | |
| `checksum` | text | SHA-256 |
| `origin` | enum | `uploaded`, `licensed`, `ai_generated`, `rendered` |
| `rights_status` | enum | `cleared`, `unknown`, `restricted`, `expired` |
| `license_note` | text | Where the right to use it comes from |
| `source_url` | text | |
| `rights_expires_at` | date, null | |
| `meta` | JSON | Keys by origin, listed below |
| `created_by` | FK User, null | |

Indexes on (`account`, `content_item`, `kind`) and (`account`, `checksum`). An upload with the same `account`, `checksum`, `content_item` and `role` returns the existing row.

`meta` keys by origin:

| Origin | Keys |
| --- | --- |
| `uploaded`, `licensed` | `probe`: `{"video_codec", "audio_codec", "fps", "has_audio"}` |
| `rendered` frame | `template`, `template_version`, `layout`, `frame_index`, `input_hash`, `inputs`, `warnings`, `fit` |
| `rendered` final or normalised file | `input_hash`, `inputs` (every frame, clip, overlay and music asset ID used), `profile`, `ffmpeg` |
| `ai_generated` | `prompt`, `subject`, `model`, `size`, `frame_index`, `ai_run_id` |

Effective rights: a `cleared` asset whose `rights_expires_at` has passed (account timezone) reads as `expired`; the stored value is not rewritten. API filters and checks use the effective value. A `rendered` asset takes the worst status among its inputs (`expired` > `restricted` > `unknown` > `cleared`) and the earliest input expiry. `production.services.rights.version_input_assets(version)` returns every asset a version uses (final, cover, music, clips, frames, frame backgrounds, and their `meta.inputs` recursively); E06 and E07 use it for rights and disclosure.

### ContentVersion

The produced package that checks read and the operator posts from the posting pack (Phase 2: that the publisher sends). Unique on (`content_item`, `version`).

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | FK | |
| `version` | int | |
| `script` | FK ScriptVersion, null | Null for a manual upload without a script |
| `caption` | text | Empty for stories |
| `hashtags` | JSON list of text | Without `#` |
| `alt_text` | text | |
| `frames` | JSON list | Working copy of each frame (E06-S02): `{"index", "shot_index", "template", "headline", "body", "visual_prompt", "background_asset_id", "duration_seconds", "transition", "render_options", "asset_id", "state", "input_hash", "warnings", "overridden"}`. `render_options` is `{"text_backdrop": false, "logo_variant": "auto" \| "light" \| "dark"}` and is part of `input_hash`. `state` is `pending`, `rendered`, `stale` or `failed`. `overridden` lists the fields that differ from the approved script. Checks read frame text and timing from here |
| `clips` | JSON list | Video mode only: `[{"shot_index", "asset_id", "start_ms"}]` (E06-S04) |
| `music_asset` | FK Asset, null | Audio mixed in by assembly (E06-S03) |
| `cover_frame_index` | int, null | Frame used for the reel cover; null means the first frame |
| `final_asset` | FK Asset, null | The image or video to publish |
| `cover_asset` | FK Asset, null | Reel cover |
| `render_status` | enum | `pending`, `rendering`, `ready`, `failed` |
| `render_warnings` | JSON list | The single list of production warnings for the panel and the design check. Each item is `{"code", "message"}` plus one locator: `frame_index`, `shot_index`, `asset_id` or `field`. Codes: `text_overflow`, `logo_not_configured`, `brand_incomplete`, `background_required`, `background_missing`, `background_low_resolution`, `rights_not_cleared`, `clip_padded`, `clip_cropped_heavily`, `clip_low_resolution`, `banned_term`, `first_line_long`, `final_needs_normalising` (defined in E06-S02 to S07) |
| `production_steps` | JSON | Per production step: `{"status", "input_hash", "finished_at", "error_code"}`; status `pending`, `running`, `done`, `skipped`, `waiting`, `failed` (E06-S07) |
| `origin` | enum | `pipeline`, `manual_upload` |
| `change_note` | text | What changed since the previous version |
| `status` | enum | `draft`, `submitted`, `passed`, `rejected` |
| `submit_trigger` | enum, null | `submission` or `revision`; read by the check run (E07-S01) |
| `submitted_at` / `submitted_by` | datetime / FK User, null | |
| `created_by` | FK User, null | |

A version is editable only while `status` is `draft`. Frame text, template and background overrides live on the draft version and never change the approved script. Editing a submitted version creates the next version. A Revise outcome sets the version to `rejected`; an Escalate outcome leaves it `submitted` until a reviewer decides.

### ContentEvent

Append-only. Index on (`content_item`, `created_at` desc).

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | FK | |
| `type` | enum | `status_changed`, `job_started`, `job_failed`, `edited`, `qc_result`, `review_decision`, `note`; (Phase 2) `publish_attempt` |
| `from_status` / `to_status` | text, null | |
| `actor` | FK User, null | Null means the system |
| `message` | text | |
| `data` | JSON | `job_started` / `job_failed`: `{"job_id", "kind", "error_code"}`; script `edited`: `{"script_version", "origin", "valid", "source"}`; other types as their story defines |

## 8. quality (step 07)

### QCRun

Unique on (`content_item`, `attempt`).

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | FK | |
| `content_version` | FK | |
| `attempt` | int | 1 for the first check of an item, then 2, 3… |
| `trigger` | enum | `submission`, `revision`, `manual_recheck`; taken from `ContentVersion.submit_trigger` or the recheck action |
| `started_by` | FK User, null | The user who started a manual recheck |
| `status` | enum | `running`, `completed`, `failed` |
| `outcome` | `QCOutcome`, null | Set when completed |
| `summary` | text | One or two sentences for the operator |
| `job` | FK JobRun | |
| `completed_at` | datetime, null | |

### QCResult

Unique on (`run`, `check`).

| Field | Type | Notes |
| --- | --- | --- |
| `run` | FK QCRun | |
| `check` | `QCCheck` | |
| `outcome` | `QCOutcome` | |
| `score` | int 0–100 | |
| `findings` | JSON list | `[{"code", "severity", "message", "location", "suggestion", "auto_fixable"}]` |
| `details` | JSON, default `{}` | Check-specific evidence. format: `{"probe"}`; rights: `{"assets", "disclosure"}`; copy: `{"inventory_chars", "rule_findings", "ai_issues", "dropped_issues"}`; facts: `{"claims", "references", "references_with_text", "downgraded"}`; design: `{"frames_checked", "logo_reference", "render_warnings", "ai_issues", "downgraded_low_confidence", "deduplicated"}` |
| `checker` | enum | `rule`, `ai` |
| `ai_run` | FK AIRun, null | |

Finding fields: `code` is `<check>.<name>` from the catalogue in `quality/catalogue.py` (E07-S02 to S04). `severity` is `info`, `minor`, `major` or `blocker`. `location` is `{"field": "caption"}`, `{"frame_index": 2}`, `{"asset_id": 17}` or `{}`. `auto_fixable` says whether the revise loop may fix it without a person.

### ReviewTask

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `content_item` | FK | |
| `qc_run` | FK QCRun, null | |
| `publication` | FK Publication, null | Set by `publish_failed` tasks (Phase 2) |
| `reason` | enum | `qc_escalated`, `max_revisions`, `no_slot`, `manual`; (Phase 2) `publish_failed` |
| `detail` | text | |
| `status` | enum | `open`, `resolved` |
| `decision` | enum, null | `approve`, `request_changes`, `reject` |
| `decision_note` | text | |
| `instructions` | text | What to change, for `request_changes` |
| `rework` | enum, null | `copy`, `script`, `manual`: the rework chosen with Request changes (E07-S05) |
| `overridden_findings` | JSON list of text | Finding codes the reviewer approved despite; default `[]` |
| `resolved_by` | FK User, null | |
| `resolved_at` | datetime, null | |

Partial unique on (`content_item`) where `status = 'open'`: opening a second task for an item updates the open one. Index on (`account`, `status`, `created_at`).

## 9. publishing (step 08)

### Publication

One row per item, created by `publishing.services.scheduling.schedule_item` (E08-S01) with `delivery = manual` and `status = scheduled`. In Phase 1 a `cancelled` row always belongs to a cancelled item, which is never approved again. (Phase 2: a `cancelled` row left by `withdraw` after a `publish_failed` review is reused when the item is approved again: version, time, slot, delivery and fingerprint are replaced, the container fields are cleared and `attempt_count` is reset to 0.) Indexes on (`status`, `scheduled_at`), (`account`, `status`, `scheduled_at`), (`account`, `published_at`), and (`account`, `next_metrics_at`) where not null. Partial unique index on `remote_shortcode` where not null, so the same Instagram link cannot be recorded for two publications (E08-S05).

In Phase 1 the operator posts every publication by hand from its posting pack and records it with "Mark as published" (E08-S05). The posting pack is computed, not stored: `posting_pack` on `GET /publications/{id}/`.

| Field | Type | Notes |
| --- | --- | --- |
| `content_item` | 1:1 FK | |
| `account` | FK | |
| `slot` | FK PlanSlot, null | |
| `content_version` | FK | The exact version that passed |
| `format` | `Format` | |
| `scheduled_at` | datetime | When the operator should post it. Once it has passed, the publication shows "Post by hand — due"; after `SOCIALHUB_MANUAL_POST_OVERDUE_MINUTES` more, "Post by hand — overdue" (E08-S05). Nothing changes automatically |
| `status` | enum | Phase 1: `scheduled`, `published`, `cancelled`. (Phase 2, reserved and never written in Phase 1: `publishing`, `verifying`, `failed`. `verifying` covers both a parked attempt waiting for Instagram to finish processing the container and a check after an ambiguous send, E08-S03, E08-S04) |
| `delivery` | enum | `manual` (posted by hand), the default and the only value in Phase 1. (Phase 2: `provider`, sent by the worker; re-checked at send time, and a capability that turned false switches it to `manual`) |
| `blocked_reason` | enum, null | (Phase 2) `publishing_paused`, `connection_problem`, `daily_limit` |
| `attempt_count` | int | (Phase 2) Sends that used the retry budget; `PublishAttempt.number` counts every row. 0 in Phase 1 |
| `next_attempt_at` | datetime, null | (Phase 2) Set while waiting to retry |
| `caption_fingerprint` | text | First 32 hex characters of SHA-256 over the NFC-normalised, whitespace-collapsed, casefolded first 100 characters of the full caption. Empty for stories and for captions shorter than 10 characters. (Phase 2) Computed at scheduling time for verification; keeps its empty default in Phase 1 |
| `remote_container_id` | text, null | (Phase 2) Container ID from `POST /{ig_user_id}/media`. The idempotency key of a send: stored in its own transaction before waiting or publishing |
| `container_status` | enum, null | (Phase 2) `IN_PROGRESS`, `FINISHED`, `ERROR`, `EXPIRED`, `PUBLISHED`; the last status read |
| `container_created_at` | datetime, null | (Phase 2) A container expires 24 hours after creation, so containers are created at send time |
| `remote_media_id` | text, null | Instagram media ID of the live post. Null in Phase 1: nothing looks the post up. (Phase 2: set by the worker or verification) |
| `remote_shortcode` | text, null | Phase 1: taken from the pasted link when marked published: the shortcode of a `/p/`, `/reel/` or `/reels/` link, or the story ID of a `/stories/{user}/{id}` link (E08-S05) |
| `permalink` | text, null | Phase 1: the link pasted in "Mark as published", without its query string (E08-S05) |
| `published_at` | datetime, null | Phase 1: given when marked published, default now; not in the future and not more than 7 days before `scheduled_at` (E08-S05) |
| `published_via` | enum, null | How it actually went out: `manual` in Phase 1; (Phase 2) `provider` |
| `next_metrics_checkpoint` | `Checkpoint`, null | Set when the publication becomes `published` to its first evaluation checkpoint (`24h` for reel and feed post, `23h` for story) and moved on by E09-S04 |
| `next_metrics_at` | datetime, null | `published_at` plus that checkpoint's age (E09-S04) |
| `lease_owner` / `lease_expires_at` | text / datetime, null | (Phase 2) Worker claim |

### PublishAttempt

> **Phase 2.** Not created in Phase 1: nothing is sent, so there are no attempts. The table is added with E08-S03.

| Field | Type | Notes |
| --- | --- | --- |
| `publication` | FK | |
| `number` | int | |
| `provider` | text | |
| `started_at` | datetime | |
| `finished_at` | datetime, null | Null while running |
| `outcome` | enum, null | `success`, `verified_live`, `retryable_error`, `fatal_error`, `ambiguous`; null while running |
| `error_code` / `error_message` | text, null | Codes include `token_invalid`, `permission_missing`, `rate_limited`, `quota_exceeded`, `not_supported`, `media_rejected`, `unsupported_media`, `asset_missing`, `caption_too_long`, `transient_error`, `timeout`, `container_timeout`, `read_back_failed`, `lease_expired`, `version_changed` (E08-S03 and E08-S04 define each) |
| `verification` | JSON, null | `{"pre_story_ids": [...], "checks": [{"at", "method", "container_status", "window_start", "listed", "candidates", "result", "remote_media_id", "remote_shortcode", "timestamp"}], "final_check_pending": bool}`; `method` is `container_status`, `media_list` or `active_stories`; `container_status` appears only for that method, `window_start`, `listed` and `candidates` only for the two list methods, and the remote fields only on a match |

## 10. analytics (steps 09–10)

### MetricSnapshot

Partial unique constraint on (`publication`, `checkpoint`) where `checkpoint <> 'adhoc'`.

In Phase 1 every captured row is typed in by a person (E09-S03) and has `source = manual`. The evaluation checkpoints are the ones the panel asks for: `24h` then `7d` for reels and feed posts, `23h` for stories (E09-S04). The other checkpoints (`1h`, `6h`, `72h`, `adhoc`) can be entered by hand but are never asked for.

| Field | Type | Notes |
| --- | --- | --- |
| `publication` | FK | |
| `checkpoint` | `Checkpoint` | |
| `status` | enum | `captured` (default) or `skipped`. Only `captured` rows are evaluated. In Phase 1 `skipped` rows are written by `analytics.advance_entry_checkpoints` when an evaluation checkpoint's entry window ends with no numbers (E09-S04); a person can still replace one later (E09-S03) |
| `skip_reason` | enum, null | Set only when skipped: `missed` (Phase 1); (Phase 2) `insights_unavailable`, `media_not_found`, `expired`, `gave_up` |
| `age_minutes` | int | Actual age when captured |
| `captured_at` | datetime | When the numbers were read |
| `reach`, `views`, `likes`, `comments`, `saves`, `shares`, `replies` | int, null | Null when not available |
| `unavailable` | JSON list of `Metric` | Phase 1: applicable metrics left out of a manual entry. (Phase 2: also metrics the provider could not return) |
| `extra` | JSON | Phase 1: `replaced` (the previous values when an entry is replaced, E09-S03). (Phase 2: other provider fields) |
| `source` | enum | `manual` (the only Phase 1 value); (Phase 2) `provider` |

### AccountSnapshot

Unique on (`account`, `date`).

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `date` | date | In the account timezone. A plan week's change compares the rows dated `week_start` and the next `week_start` (`week_end` + 1). In Phase 1 rows are typed in (E09-S03), and the panel asks for one on each plan-week start day that has no row (E09-S04). (Phase 2: taken daily at 00:10 local time, so a row dated D describes the end of D − 1) |
| `captured_at` | datetime | |
| `followers` | int | |
| `following` / `media_count` | int, null | Null when a manual entry gives only the follower count |
| `follower_change` | int, null | Against the previous snapshot |
| `source` | enum | `manual` (the only Phase 1 value); (Phase 2) `provider` |

### PerformanceEvaluation

Unique on (`publication`, `checkpoint`). Index on (`verdict`, `evaluated_at`). Only `MetricSnapshot` rows with `status = captured` are evaluated.

| Field | Type | Notes |
| --- | --- | --- |
| `publication` | FK | |
| `checkpoint` | `Checkpoint` | `24h` and `7d` for reels and feed posts; `23h` for stories |
| `primary_metric` | `Metric` | From the brief's `success_metric` |
| `value` | int, null | |
| `goal_target` | int, null | |
| `goal_source` | enum | `per_post_format`, `per_post_all`, `week_total_share`, `none` |
| `goal_result` | enum | `met`, `missed`, `no_goal`, `not_measured` (the metric was unavailable) |
| `baseline_value` | decimal, null | Median of similar posts at the same age |
| `baseline_sample_size` | int | |
| `baseline_samples` | JSON list | `[{"publication", "value"}]` for the primary metric, newest first, at most 50 |
| `baseline_ratio` | decimal(6,2), null | `value / baseline_value` |
| `verdict` | enum | `outperforming`, `on_par`, `underperforming`, `insufficient_data` |
| `metrics` | JSON | Per metric: `{"value", "baseline", "ratio", "goal", "sample_size"}` |
| `evaluated_at` | datetime | |

### WeeklyReport

| Field | Type | Notes |
| --- | --- | --- |
| `account` | FK | |
| `plan` | 1:1 FK WeeklyPlan | |
| `status` | enum | `draft`, `accepted` |
| `summary` | text | |
| `totals` | JSON | Computed in code; shape below |
| `findings` | JSON list | Schema below |
| `ai_run` | FK AIRun, null | |
| `generated_at` | datetime | |
| `accepted_by` / `accepted_at` | FK User / datetime, null | |
| `applied_plan` | FK WeeklyPlan, null, `on_delete=SET_NULL` | The plan the findings were applied to |

Totals:

```json
{
  "metrics": {"reach": {"actual": 61200, "goal": 60000, "attainment": 1.02, "is_success_metric": true, "posts_measured": 9}},
  "format_goals": [{"metric": "saves", "format": "feed_post", "actual": 140, "goal": 120, "attainment": 1.17}],
  "follower_change": {"start": 12040, "end": 12310, "change": 270, "goal": 250, "attainment": 1.08, "complete": true},
  "posts": {"planned": 9, "skipped": 0, "published": 9, "unfinished": 0, "provisional": 2, "by_format": {}, "by_verdict": {}, "goals_met": 6, "goals_missed": 3},
  "best": {}, "worst": {},
  "post_rows": [],
  "computed_at": "2026-12-07T02:05:00Z",
  "provisional_until": "2026-12-11T15:30:00Z"
}
```

`post_rows` holds at most 40 rows.

Finding:

```json
{
  "id": "f1",
  "type": "worked",
  "title": "Short statement of the finding",
  "detail": "What the numbers show.",
  "evidence_publications": [12, 15],
  "recommendation": "What to do next week.",
  "plan_field": "slots",
  "suggested_change": {"note": "Move the Tuesday reel from 12:00 to 19:00"},
  "accepted": null
}
```

`type` is `worked`, `didnt_work` or `insight`. `plan_field` is `objective`, `audience`, `goals`, `slots`, `notes` or `none`. `suggested_change` always has `note`; for `plan_field = goals` it may also carry all four of `metric`, `scope`, `format` and `target_value`, or none of them. `accepted` is `null` until the operator accepts (`true`) or dismisses (`false`) the finding.

## 11. Relationships at a glance

```text
InstagramAccount ─┬─ BrandProfile, AccountConnection (Phase 2)
                  ├─ SlotTemplate
                  ├─ WeeklyPlan ─┬─ PlanGoal
                  │              ├─ PlanSlot ◄──── ContentItem.slot
                  │              ├─ Candidate ◄─── TrendTopic | FeedItem | RepurposeTask
                  │              └─ WeeklyReport
                  ├─ ResearchSource ─ ResearchRun ─ TrendSignal ─ TrendTopic
                  ├─ FeedSource ─ FeedItem
                  └─ ContentItem ─┬─ Brief (versions)
                                  ├─ ScriptVersion (versions)
                                  ├─ Asset
                                  ├─ ContentVersion (versions) ─ QCRun ─ QCResult
                                  ├─ ReviewTask
                                  ├─ ContentEvent
                                  └─ Publication ─┬─ PublishAttempt (Phase 2)
                                                  ├─ MetricSnapshot
                                                  └─ PerformanceEvaluation ─ RepurposeTask
```
