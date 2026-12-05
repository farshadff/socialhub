# E02-S03 — Collect public Instagram signals

> **Implemented, gated by Meta configuration and access.** Instagram hashtag and professional-account sources use the Meta Graph API through Unified Login. Development testing is limited to app-role users until required access is approved for production.

| | |
| --- | --- |
| Epic | E02 Trend research |
| Priority | Shipped behind configuration |
| Estimate | Implemented |
| Depends on | E02-S02; configured Meta app and connected professional account; Instagram Public Content Access for hashtag search |
| Needed by | E02-S04 uses these signals as additional evidence |

## User story

As an operator, I want research runs to search Instagram hashtags and read recent posts from sector accounts, so that topic ideas reflect what is working on Instagram itself, with real engagement numbers.

## Context

The `graph_api` adapter uses Meta's Login for Business configuration and Graph API endpoints. Hashtag search requires `instagram_basic` and Instagram Public Content Access. With the app in Development mode, unreviewed access is for app-role users; using the feature with other users requires the relevant App Review approvals and Advanced Access.

Collection is exposed in the research source form and uses the existing run worker. Without the server flag, Meta app configuration, an eligible connected account, or the required approved permission, the source remains visible and reports why it is unavailable.

## Scope

**Implemented:**

- Research sources for `instagram_hashtag` and `instagram_account`, collected through Meta's Graph API.
- Hashtag sources use `ig_hashtag_search` followed by `top_media` and, when needed, `recent_media`; account sources use Business Discovery.
- Meta enforces a limit of 30 unique hashtags per account per rolling seven days. Social Hub persists the query ledger across Redis and container restarts.

**Out (later):**

- Downloading media, thumbnails or comments.
- One shared account that researches for every brand account.
- Audio trends, Explore, mentions and tags.

## Behaviour and rules

### Connection and availability

1. Meta research requires `SOCIALHUB_IG_RESEARCH_ENABLED`, configured Graph API credentials, a connected professional account and its `research` capability.
2. Meta research requires `instagram_basic`; hashtag search also requires Instagram Public Content Access approval in Meta App Review.
3. Meta calls go through `account_session(account, wait_seconds=30)`, so they do not interleave with other calls for that connected account.

### Sources when re-enabled

4. Normalization and validation, added back to E02-S01 rule 4:

   | Kind | Normalization | Validation |
   | --- | --- | --- |
   | `instagram_hashtag` | Trim; remove leading `#`; lowercase | 1–30 letters (any script), digits or `_` |
   | `instagram_account` | Trim; remove leading `@`; accept a pasted Instagram profile URL; lowercase | 1–30 characters; letters, digits, `.` or `_`; cannot start or end with `.` |

5. Active limits per account: 5 hashtags and 5 accounts. Run order: `web_search`, `rss`, `instagram_hashtag`, `instagram_account`, each by `id`.

### Hashtag sources

6. `GET /ig_hashtag_search?user_id={ig_user_id}&q={tag}` returns the hashtag ID. The collector reads `top_media`, and fills from `recent_media` when fewer than 3 recent top posts are available.
7. 30 unique hashtags per account are allowed per rolling 7 days. The collector records queries in `InstagramHashtagQuery`, including across Redis or container restarts; a 31st distinct hashtag is skipped with `error:hashtag_limit_reached`.
8. Hashtag results do not include the poster's username through this adapter.

### Account sources

9. Business Discovery reads up to 6 media from the public professional account; a personal, private or unknown username raises `NotFound`.

### From result to `TrendSignal`

10. Each kept post becomes a `SignalDraft`; E02-S02 normalizes, deduplicates and saves it:

    | Signal field | Value |
    | --- | --- |
    | `kind` | The source's kind |
    | `url` | `permalink` (normalized by E02-S02 rule 16 to `https://instagram.com/p/{code}`) |
    | `title` | First caption line, cut to 300 characters; without a caption, a source-based label |
    | `excerpt` | The caption, cut to 1,000 characters |
    | `author` | Provider's username when available |
    | `published_at` | Provider timestamp in UTC, when available |
    | `metrics` | Available likes, comments, and views values; omitted when the provider has no value |
    | `raw` | Provider name plus media type and rank/edge metadata |

11. A post already stored keeps its row; its `metrics` are replaced with the newer values (E02-S02 rule 18). An account source matching the run's own account is skipped.

### Errors

12. Provider errors are translated by the collector:

    | Error | Source status | Rest of the run |
    | --- | --- | --- |
    | `TokenInvalid`, `PermissionMissing` | `error:token_invalid`, `error:permission_missing`; Meta connection is reported | Next source rechecks connection availability |
    | `RateLimited`, `AccountBusy` | `error:rate_limited` | Next source is tried |
    | Other provider error | `error:provider_error` | Next source is tried |
    | `NotFound` | `error:not_found` | Next source is tried |
    | Meta hashtag limit (rule 8) | `error:hashtag_limit_reached` | Next source is tried |

13. Instagram failures never fail the run by themselves; the all-sources-failed rule of E02-S02 applies across all kinds.

## Data

Meta's hashtag guard uses `InstagramHashtagQuery`. Collection also uses `ResearchSource`, `ResearchRun`, `TrendSignal` and `AccountConnection` from [DATA-MODEL.md](../../DATA-MODEL.md).

## API

No new endpoints. `POST /research/sources/` accepts the hashtag and account kinds; `available` reflects Meta configuration, connection and research capability. Run results can include `error:provider_not_configured`, `error:not_connected`, `error:token_invalid`, `error:permission_missing`, `error:rate_limited`, `error:provider_error`, `error:not_found` and `error:hashtag_limit_reached`.

## Background work

Runs inside `research.tasks.run_research` (E02-S02); no new task or retry policy.

## AI

None.

## Panel

The Sources tab offers Instagram hashtag and account kinds; the Signals tab includes corresponding tags and filters.

## Acceptance criteria

1. Given a disconnected or unsupported account, when a run includes an Instagram source, then no Meta call is made and the source reports why it is unavailable.
2. Given a `graph_api` account with `research` true and a hashtag source, when the run visits it, then up to nine signals are stored with `kind = instagram_hashtag`, a canonical post URL, no author and like and comment counts.
3. Given an account source naming a professional account, when the run visits it, then at most six signals from the last `lookback_days` days are stored with `@username` as author.
4. Given 30 different hashtags searched for the account in the last 7 days, when a run reaches a 31st hashtag, then no search is made and the source shows `error:hashtag_limit_reached`; a hashtag already in the window may be searched again.
5. Given a post stored last week, when it appears again with more likes, then no new signal is created and the stored `metrics` show the new counts.
6. Given `TokenInvalid` on an Instagram source, when the run ends, then the connection is `needs_attention` and the source shows `error:token_invalid`.

## Subtasks

### Backend

| ID | Task | Detail | Est. |
| --- | --- | --- | --- |
| E02-S03-BE1 | Research calls on `graph_api` | Implemented: `hashtag_search`, `hashtag_media`, `business_discovery`, and hashtag ID cache. | Done |
| E02-S03-BE2 | Hashtag limit guard | Implemented with a database ledger and rolling seven-day pruning. | Done |
| E02-S03-BE3 | Instagram collector | Implemented: per-kind calls, top-media top-up, signal mapping and `account_session`. | Done |
| E02-S03-BE4 | Run and source integration | Implemented: source kinds, limits, availability, capability and OpenAPI wiring. | Done |

### Frontend

| ID | Task | Detail | Est. |
| --- | --- | --- | --- |
| E02-S03-FE1 | Enable Instagram kinds in the panel | Kind options, value placeholders, client validation, source availability and signal tags/filters. | Done |

### Validation

- Backend system check, migration-state check and frontend production build pass.
- Automated tests were not run for this change.
- A real Meta request still requires the app credentials, an authorized app-role account, HTTPS callback and enabled research gate. External users require the applicable App Review approvals.

## Later

- One shared account connected through Facebook Login that researches for every brand account, so brand accounts can stay on Instagram Login. The 30-hashtag limit would then be shared by every brand account's watchlist.
- Mentions and tagged posts as further source kinds behind the same collector.
