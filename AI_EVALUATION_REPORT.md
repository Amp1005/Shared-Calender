# AI Code Evaluation & Testing Report

**Project:** SharedCal — Multi-User Shared Google Calendar System with Real-Time Conflict Detection & MCP Integration  
**Stack:** Python FastAPI + MongoDB Atlas (M0) + Google Calendar API v3 · Next.js 14 (App Router) on Vercel · Dual-Transport MCP Server (Local stdio + Remote Streamable HTTP `/mcp`) + `SKILL.md`

---

## 1. AI Coding Assistants Used & Prompting Strategy

### Assistants Used
- **Google Antigravity (IDE / Agent)** — Primary AI pair-programmer used across architecture planning, FastAPI backend generation, conflict engine unit testing, Next.js HCI redesign, MCP server integration, and debugging.
- **Claude Desktop** — Host AI platform running our local stdio MCP server (`shared-calendar-user-a` and `shared-calendar-user-b`) paired with `.agents/skills/shared-calendar-scheduler/SKILL.md` for live voice-driven calendar operations.

### Prompting Strategy
1. **Requirements-First Architecture Alignment**: Started by feeding the full technical specification and clarifying stack constraints (MongoDB Atlas M0, Vercel dual deployment, free-tier GCP OAuth 2.0 Test Users, strictly zero frontend AI chatbot) before generating code.
2. **Modular Separation of Concerns**: Prompted the backend in cleanly decoupled layers — pure-Python `conflict_engine.py` (deterministic, zero I/O), `database.py` (MongoDB repository), `google_calendar.py` (Google API gateway behind a `Protocol`), `service.py` (shared orchestration), and `mcp_http.py` / `mcp_server/server.py` (thin protocol adapters).
3. **Iterative HCI & Live-Feedback Refinement**: Tested the live application with two real Gmail accounts (`User A` and `User B`), shared actual screenshots of layout/usability issues, and prompted targeted HCI improvements (Google Calendar–style anchored unblurred popovers, visible meeting agendas, completed-meeting status analysis, per-user edit/cancel ownership enforcement).
4. **Performance & Security Audit Pass**: Requested a dedicated codebase audit before deployment, resulting in 9 targeted optimizations (MongoDB `bulk_write`, Fernet token encryption at rest, 50% polling reduction, pooled HTTP client for MCP, serverless bundle trimming).

---

## 2. Edge Cases & Bugs Encountered (and How They Were Fixed)

| # | Area | Bug / Edge Case Encountered | Root Cause | Fix Applied |
|---|---|---|---|---|
| 1 | **Next.js / Tailwind CSS** | User color dots and event accent bars were invisible in the browser despite being defined in `src/lib/colors.ts`. | `tailwind.config.ts` only scanned `./src/components/**` and `./src/app/**`, omitting `./src/lib/**` so Tailwind purged the dynamic color palette classes. | Added `./src/lib/**/*.{js,ts,jsx,tsx,mdx}` to `tailwind.config.ts` and reserved green/red strictly for Completed/Overlap states. |
| 2 | **Next.js Dev Build on Windows** | `ChunkLoadError: Loading chunk app/layout failed (timeout)` and `next/font/google` build failures offline. | Running `next dev` over a stale production `.next` folder while stray `node.exe` processes locked `@next/swc` files on ports 3000/3001; plus Google Font fetch failing offline. | Replaced `next/font/google` with system font stack, added `dev:clean` script, upgraded `next` to patched `14.2.35`, and increased dev `chunkLoadTimeout` in `next.config.mjs`. |
| 3 | **MongoDB Atlas TLS & Dynamic IPs** | `ServerSelectionTimeoutError: [SSL: TLSV1_ALERT_INTERNAL_ERROR]` after network reconnect. | Dynamic ISP IP changed and was rejected at Atlas's TLS proxy; Windows/serverless CA bundles can also vary. | Whitelisted `0.0.0.0/0` in Atlas Network Access (required for Vercel too), added explicit `tlsCAFile=certifi.where()` in `MongoClient`, and added a clean `PyMongoError` → HTTP `503` handler. |
| 4 | **MongoDB Sync Performance & Midnight Pruning** | Polling `GET /events` every 5s ran `N` sequential `update_one` calls and compared `+05:30` local ISO strings against UTC window bounds. | Per-event loop caused N+1 network RTTs to Atlas, and lexicographic comparison across different UTC offsets drifts near midnight. | Switched to single-round-trip `bulk_write(ops, ordered=False)` with normalized `start_utc`/`end_utc` fields (plus a `TypeError` fallback for `mongomock` compatibility with `pymongo >= 4.20`). |
| 5 | **Conflict Engine — Elapsed Slots Today** | When requesting a conflicting afternoon slot today, morning slots already in the past could still be suggested if afternoon was packed. | Sort key only penalized past slots instead of filtering them out when booking for a current/future time. | Filtered out `s_utc < now_utc` when `req_start_utc` is current/future, falling back cleanly to the next working day's `09:00–18:00` slots. |
| 6 | **OAuth Auth Outage vs Expired Session** | Transient Google `userinfo` timeouts returned `401`, which could wrongly force users to re-authenticate. | Any non-200 response from Google's `userinfo` endpoint raised `401`. | Separated `httpx.TimeoutException`/`RequestError` and `5xx` into HTTP `503 Service Unavailable`, keeping `401` strictly for invalid/expired tokens. |
| 7 | **OAuth Refresh Token Storage** | Multi-user MCP requires Google Calendar API access without sharing passwords, storing refresh tokens in MongoDB. | Storing raw OAuth refresh tokens in plaintext increases blast radius if DB credentials leak. | Implemented transparent Fernet symmetric encryption (`enc:` prefix derived via SHA-256 of `BACKEND_INTERNAL_SECRET`) in `database.py`. |
| 8 | **Claude Desktop Windows MSIX Config Path** | Claude Desktop did not load MCP servers written to `%APPDATA%\Claude\claude_desktop_config.json`. | Newer Windows Store (MSIX) builds of Claude Desktop read user data from `%LOCALAPPDATA%\Claude-Data\claude_pzs8sxrjxfjjc\claude_desktop_config.json`. | Traced `main.log` to discover the live path and updated `mcp_server/configure_claude_desktop.py` to write to all Windows Claude Desktop config locations automatically. |
| 9 | **Same Display Name Across Two Gmail Accounts** | Both test Gmail accounts belonged to the same person (`Ashish Patil`), making ownership & conflict messages ambiguous in demos. | Google profile `name` was identical across both accounts. | Added env-driven `settings.resolve_display_name(email, fallback)` reading `MCP_API_KEYS_JSON` so `User A` and `User B` labels apply consistently across REST API, conflict alerts, MCP responses, and frontend UI without hardcoding personal emails in Git. |

---

## 3. Automated Unit & Integration Test Results

All backend, conflict engine, security, ownership, and MCP tests are executed with `pytest` against `mongomock` and a deterministic `FakeGoogleCalendarGateway`:

```text
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

### Summary: **11 / 11 Tests Passing**

| Test Suite | Test Case | What It Verifies | Result |
|---|---|---|---|
| `test_conflict_engine.py` | `test_back_to_back_boundaries_are_non_conflicting` | `14:00–15:00` and `15:00–16:00` IST treated as strictly non-conflicting | **PASSED** |
| `test_conflict_engine.py` | `test_cross_timezone_overlap_and_alternative_slots` | `09:00–10:00 UTC` vs `14:00–15:00 IST` detects overlap, identifies owner, computes ≥2 same-day slots within `09:00–18:00` IST | **PASSED** |
| `test_conflict_engine.py` | `test_exclude_self_when_rescheduling` | Moving an event by 30 min does not conflict with its own previous slot | **PASSED** |
| `test_conflict_engine.py` | `test_transparent_all_day_event_does_not_block` | Transparent all-day events (holidays) do not block timed meetings | **PASSED** |
| `test_conflict_engine.py` | `test_fully_booked_day_falls_back_to_next_day` | Packed `09:00–18:00` day cleanly falls back to ≥2 next-day working-hours slots | **PASSED** |
| `test_conflict_engine.py` | `test_invalid_time_range_raises_value_error` | `end <= start` rejected with `ValueError` | **PASSED** |
| `test_conflict_engine.py` | `test_does_not_suggest_already_elapsed_slots_today` | Already-elapsed morning slots today are excluded from suggestions | **PASSED** |
| `test_api_and_mcp.py` | `test_multi_user_crud_conflict_and_resolution_flow` | Full User A & User B CRUD, `409 Conflict`, MongoDB `conflict_logs` + `conflict_count`, booking suggested alternative, `PATCH` conflict & back-to-back reschedule, `GET /events/{id}`, `DELETE` | **PASSED** |
| `test_api_and_mcp.py` | `test_oauth_token_encrypted_at_rest_in_mongodb` | Verifies stored `refresh_token`/`access_token` use `enc:` ciphertext in MongoDB and decrypt accurately on read | **PASSED** |
| `test_api_and_mcp.py` | `test_ownership_protection_and_flagged_overlapping_events` | Enforces `403 Forbidden` when User B edits/deletes User A's event (REST & MCP), tests `allow_conflict=True` overlap flagging (`has_conflict` + `conflict_event_ids`), tests shared overlap discussion thread & `403` author-only note deletion | **PASSED** |
| `test_api_and_mcp.py` | `test_mcp_streamable_http_endpoint_full_lifecycle` | Tests `/mcp` auth (`401`), `initialize`, `tools/list`, `create_event`, cross-user conflict response, voice-friendly `update_event` by `search_query` preserving duration, and `delete_event` by `search_query` | **PASSED** |

### Additional Live Verification Performed
- **Frontend TypeScript & Production Build**: `npm run typecheck` (`tsc --noEmit`) and `npm run build` (`next build`) verified with zero errors.
- **Live MCP Smoke Test**: Verified both `POST /mcp` (Streamable HTTP) and `mcp_server/server.py` (local stdio JSON-RPC handshake) against the live Google Calendar API & MongoDB Atlas for both User A and User B.
