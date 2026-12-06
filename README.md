# SharedCal — Multi-User Shared Google Calendar with Real-Time Conflict Detection & MCP Integration

[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](./backend)
[![Next.js](https://img.shields.io/badge/Frontend-Next.js%2014%20on%20Vercel-000000?logo=nextdotjs&logoColor=white)](./frontend)
[![MongoDB Atlas](https://img.shields.io/badge/Database-MongoDB%20Atlas%20M0-47A248?logo=mongodb&logoColor=white)](./backend/app/database.py)
[![MCP](https://img.shields.io/badge/AI%20Integration-MCP%20(stdio%20%2B%20HTTP)-6366F1)](./mcp_server)
[![Tests](https://img.shields.io/badge/Pytest-11%2F11%20Passing-16A34A)](./AI_EVALUATION_REPORT.md)

A production-ready, multi-user **Shared Google Calendar System** combining:
1. **FastAPI Backend & MongoDB Atlas Cloud DB** — Synchronizes CRUD operations with a Shared Google Calendar via Google Calendar API v3, enforces timezone-aware cross-user conflict detection, computes same-day alternative open slots, and encrypts OAuth tokens at rest.
2. **Custom Next.js Visual Calendar (Deployed on Vercel)** — An HCI-focused Day/Week calendar with Google Sign-In, live 5-second auto-sync, real-time conflict warnings with one-click open alternatives, visible meeting agendas, completed-meeting highlighting, and **strictly zero embedded AI chatbots**.
3. **Dual-Transport MCP Server + AI Skill (`SKILL.md`)** — Connects **Claude Desktop** (local stdio) and **claude.ai / Google Gemini** (remote HTTPS Streamable HTTP `/mcp`) so User A and User B can add, edit, cancel, and resolve conflicts via **voice commands** directly inside Claude or Gemini.

> **Important Compliance Note:** The custom Next.js frontend contains **no AI chatbot, chat widget, or LLM prompt box**. All natural-language and voice-command scheduling happens exclusively inside Claude Desktop / `claude.ai` / `gemini.google.com` via our MCP server and [`SKILL.md`](./.agents/skills/shared-calendar-scheduler/SKILL.md).

---

## Live Links & Reviewer Demo Access

| Resource | Link |
|---|---|
| **Live Web App (Vercel)** | `https://<your-frontend>.vercel.app` *(update after Vercel deploy)* |
| **Backend API & Swagger Docs** | `https://<your-backend>.vercel.app/docs` |
| **Remote Streamable HTTP MCP** | `https://<your-backend>.vercel.app/mcp` |
| **AI Evaluation & Testing Report** | [`AI_EVALUATION_REPORT.md`](./AI_EVALUATION_REPORT.md) |
| **AI Skill Workflow Guide** | [`.agents/skills/shared-calendar-scheduler/SKILL.md`](./.agents/skills/shared-calendar-scheduler/SKILL.md) |
| **Split-Screen Voice Demo Video** | `https://<your-video-link>` *(update after recording)* |

### Reviewer Demo Access (No Passwords Required)
Because the GCP OAuth consent screen runs in free **Testing** mode (authorized for User A & User B without sharing any Gmail credentials):
- Open the live Vercel frontend and click **"Preview Shared Calendar (Read-Only)"** on the sign-in screen.
- Reviewers immediately see the live synced Shared Google Calendar (`GET /public/events` with personal Gmail addresses masked), including Day/Week views, timezone switching, User A / User B color coding, completed/overlap status badges, and anchored event popovers with meeting agendas.
- Full multi-user write/edit/cancel and voice-command conflict resolution across both accounts are demonstrated in the split-screen walkthrough video.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Clients["Multi-User Surfaces (User A & User B)"]
        WEB["Custom Web Frontend\nNext.js 14 on Vercel\n(Visual Calendar Only — No AI Chat)"]
        AI["Claude Desktop / claude.ai /\nGoogle Gemini (gemini.google.com)\nVoice & Text + SKILL.md"]
        GCAL_UI["Google Calendar Web/App\n(External Edits)"]
    end

    subgraph MCP["AI Integration Layer"]
        STDIO["Local stdio MCP\nmcp_server/server.py"]
        HTTP_MCP["Remote Streamable HTTP\nPOST /mcp (HTTPS)"]
    end

    subgraph Backend["FastAPI Backend (Vercel Python Serverless)"]
        API["REST API + Auth\n(Google OAuth & Scoped MCP Keys)"]
        ENGINE["Conflict Engine\n(UTC-Normalized, Back-to-Back Safe,\n09:00–18:00 Open Slots)"]
    end

    subgraph Cloud["Cloud Persistence (100% Free Tier)"]
        GCAL["Google Calendar API v3\n(Shared Google Calendar)"]
        MONGO["MongoDB Atlas M0\nevents · conflict_logs\nuser_tokens (Fernet) · overlap_messages"]
    end

    WEB -- "Google OAuth Bearer\n5s Auto-Poll + Manual Refresh" --> API
    AI -- "stdio (Claude Desktop)" --> STDIO
    STDIO -- "HTTPS + User-Scoped Bearer Key" --> API
    AI -- "HTTPS + Bearer Key\n(claude.ai / Gemini)" --> HTTP_MCP
    HTTP_MCP --> ENGINE
    API --> ENGINE
    ENGINE --> GCAL
    ENGINE --> MONGO
    GCAL_UI <--> GCAL
```

---

## Key Capabilities

### Backend API & Conflict Engine
- **Timezone-Aware Overlap Detection**: Normalizes all intervals to UTC (`zoneinfo` + `tzdata`), catches cross-timezone overlaps (e.g., `UTC` vs `IST`), and treats exact back-to-back boundaries (`14:00–15:00` and `15:00–16:00`) as non-conflicting.
- **Smart Alternative Slot Generation**: On conflict, returns HTTP `409 Conflict` identifying **who** holds the conflicting slot, its time range, and **≥ 2 open slots** on the same day within working hours (`09:00–18:00` local time), automatically skipping already-elapsed slots today and falling back to upcoming business days only if the day is full.
- **Per-User Ownership Protection**: Only the creator of a meeting can edit or cancel it (`403 Forbidden` enforced in REST and MCP).
- **Optional Flagged Overlaps**: Supports explicit `allow_conflict: true` bookings when urgent, dynamically flagging overlapping events (`has_conflict`, `conflict_with`, `conflict_event_ids`) and auto-clearing flags once resolved.
- **Serverless Performance & Security**: Batched MongoDB `bulk_write` sync (1 DB round-trip per poll), Fernet symmetric encryption for stored OAuth refresh tokens, `conflict_count` bundled in `GET /events` (50% less polling traffic), explicit `certifi` TLS CA bundle, and `503` separation for transient upstream outages.

### Custom HCI Visual Calendar Frontend (No AI Chatbot)
- **Clear Visual Semantics**:
  - **User Colors** (Blue, Violet, Amber, Sky, Indigo, Fuchsia) clearly distinguish User A vs User B across cards, filters, and popovers.
  - **Green (`Done` / `Completed`)** automatically highlights meetings whose end time has passed; **Live** badge marks active meetings.
  - **Red (`Overlap`)** unmistakably highlights active/upcoming conflicting meetings.
- **Google Calendar–Style Anchored Popover**: Clicking any event opens an unblurred floating details card beside the meeting block displaying full agenda/notes, creator, status, and owner-only **Edit** / **Cancel meeting** actions (plus a human-to-human **Overlap Discussion** coordination thread strictly inside overlapping event popovers).
- **Effortless Manual Scheduling**: Click any grid slot or `+ New Event`, use one-click duration chips (`30m`, `45m`, `1h`, `1.5h`, `2h`), live human-readable time preview, real-time conflict banner with **one-click alternative slots**, keyboard shortcuts (`N`, `T`, `D`, `W`, `←`, `→`, `Esc`), and `localStorage` persistence for timezone and view mode.

### Dual-Transport MCP Server & AI Skill
- **Claude Desktop (Local stdio)**: [`mcp_server/server.py`](./mcp_server/server.py) (`FastMCP`) with persistent HTTP connection pooling and automated Windows/macOS config installer ([`configure_claude_desktop.py`](./mcp_server/configure_claude_desktop.py), including Windows MSIX `AppData\Local\Claude-Data` detection).
- **Remote Streamable HTTP (`/mcp`)**: Stateless JSON-RPC 2.0 MCP router mounted directly on FastAPI for Vercel Serverless (`claude.ai` Custom Connectors & `gemini.google.com`).
- **Voice-Friendly Tools**: `get_current_time`, `list_events`, `check_availability`, `create_event`, `update_event` (title `search_query` + original duration preservation), and `delete_event` (title `search_query`).

---

## API & MCP Reference

### REST Endpoints (`backend/app/main.py`)
| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /health` | Public | Health check + MongoDB Atlas & Calendar configuration status |
| `GET /public/events` | Public | Read-only reviewer preview with masked emails |
| `GET /events` | Bearer | Sync & list events for range/timezone + live `has_conflict` & `conflict_count` |
| `GET /events/{id}` | Bearer | Fetch single event details |
| `POST /events/check-conflicts` | Bearer | Real-time dry-run conflict check + ≥2 alternative open slots |
| `POST /events` | Bearer | Create event (returns `201` or `409 Conflict` with alternatives; supports `allow_conflict`) |
| `PATCH /events/{id}` | Bearer (Owner) | Update/reschedule own event (`403` for other users, `409` on conflict) |
| `DELETE /events/{id}` | Bearer (Owner) | Cancel own event on Google Calendar & MongoDB (`403` for other users) |
| `GET /conflicts` | Bearer | Audit log of detected conflicts from MongoDB Atlas |
| `GET/POST/DELETE /events/{id}/messages` | Bearer | Human-to-human coordination notes for overlapping meeting slots |
| `POST /mcp` | MCP Bearer Key | Stateless Streamable HTTP MCP endpoint (`initialize`, `tools/list`, `tools/call`) |

### MCP Tools (`mcp_server/server.py` & `backend/app/mcp_http.py`)
| Tool | Purpose |
|---|---|
| `get_current_time` | Grounds relative voice phrases (`today`, `tomorrow`, `next Monday`) in the target timezone |
| `list_events` | Lists shared calendar events with owners, times, agendas, and overlap flags |
| `check_availability` | Pre-checks a slot and returns conflict owners + alternative open slots |
| `create_event` | Schedules an event; returns structured conflict owner + alternatives on overlap |
| `update_event` | Reschedules/edits own event by `event_id` or `search_query` (preserving duration) |
| `delete_event` | Cancels own event by `event_id` or `search_query` |

---

## Repository Structure

```text
Shared_Calender/
├── backend/                             # FastAPI Backend + Remote /mcp (Vercel Project 1)
│   ├── api/index.py                     # Vercel Python Serverless entrypoint
│   ├── app/                             # main, service, conflict_engine, google_calendar, database, auth, mcp_http, models, config
│   ├── scripts/verify_mcp_remote.py     # Smoke-test script for deployed HTTPS /mcp
│   ├── tests/                           # 11 automated unit & integration tests (pytest + mongomock)
│   ├── requirements.txt                 # Lean production dependencies for Vercel
│   ├── requirements-dev.txt             # Local testing & MCP SDK dev dependencies
│   ├── vercel.json                      # Vercel serverless rewrite config
│   └── .env.example
├── frontend/                            # Next.js 14 Visual Calendar (Vercel Project 2 — NO AI CHATBOT)
│   ├── src/
│   │   ├── app/                         # App Router + NextAuth Google OAuth callback
│   │   ├── components/                  # CalendarApp, CalendarGrid, EventPreviewModal, EventModal, ConflictBanner, MiniCalendar, Header, SignInView, Toast
│   │   ├── lib/                         # Typed API client, NextAuth token sync, timezone helpers, semantic colors
│   │   └── types/                       # TypeScript models & NextAuth augmentation
│   └── .env.example
├── mcp_server/                          # Local stdio MCP Server for Claude Desktop
│   ├── server.py                        # FastMCP stdio server with pooled HTTP client
│   ├── configure_claude_desktop.py      # Auto-configures Claude Desktop (Windows MSIX, Roaming, macOS)
│   ├── claude_desktop_config.example.json
│   └── .env.example
├── .agents/skills/shared-calendar-scheduler/
│   └── SKILL.md                         # AI Skill workflow instructions for Claude & Gemini
├── AI_EVALUATION_REPORT.md              # Deliverable #4: AI prompting, debugging log & test results
└── README.md
```

---

## Setup & Deployment Guide (100% Free Tier — No Credit Card)

### 1. Shared Google Calendar & GCP OAuth 2.0
1. **Shared Calendar**: Sign into [calendar.google.com](https://calendar.google.com) as **User A**, create a new calendar (`Team Shared Calendar`), share it with **User B** (`Make changes to events`), accept it as User B, and copy the **Calendar ID**.
2. **GCP Project (No Billing Needed)**:
   - Create a project in [console.cloud.google.com](https://console.cloud.google.com) and enable **Google Calendar API**.
   - Configure **Google Auth Platform → Audience / OAuth Consent Screen** as **External (Testing)**, add scopes (`openid`, `email`, `profile`, `calendar.events`, `calendar.readonly`), and add **both User A and User B** under **Test users**.
   - Create an **OAuth 2.0 Web Client** with Authorized Origins (`http://localhost:3000`, `https://<your-frontend>.vercel.app`) and Redirect URIs (`http://localhost:3000/api/auth/callback/google`, `https://<your-frontend>.vercel.app/api/auth/callback/google`).

### 2. MongoDB Atlas (Free M0 Cluster)
1. Create an **M0 Free** cluster at [cloud.mongodb.com](https://cloud.mongodb.com) and a read/write database user.
2. Under **Security → Network Access**, add **`0.0.0.0/0`** (required for dynamic IPs and Vercel Serverless).
3. Copy your `MONGODB_URI` connection string.

### 3. Local Development & Automated Tests
Generate strong random secrets:
```powershell
python -c "import secrets; print('INTERNAL:', secrets.token_urlsafe(32)); print('NEXTAUTH:', secrets.token_urlsafe(32)); print('USER_A_KEY:', secrets.token_urlsafe(32)); print('USER_B_KEY:', secrets.token_urlsafe(32))"
```

**Backend (`localhost:8001`):**
```powershell
cd backend
copy .env.example .env   # Fill in your MongoDB, Google OAuth, Calendar ID & MCP_API_KEYS_JSON
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pytest -v
.\.venv\Scripts\uvicorn app.main:app --reload --port 8001
```

**Frontend (`localhost:3000`):**
```powershell
cd frontend
copy .env.example .env.local   # Set NEXT_PUBLIC_BACKEND_URL=http://localhost:8001 + OAuth & secrets
npm install
npm run typecheck
npm run dev:clean
```

Sign in once as **User A** and **User B** on `http://localhost:3000` so both users' Google OAuth refresh tokens are encrypted and stored in MongoDB Atlas.

### 4. Deploy Both Projects on Vercel
1. **Backend (Vercel Project 1)**: Import this repo → Root Directory: `backend` → add env vars from `backend/.env.example` → Deploy → verify `GET https://<backend>.vercel.app/health`.
2. **Frontend (Vercel Project 2)**: Import the same repo → Root Directory: `frontend` → add env vars from `frontend/.env.example` with `NEXTAUTH_URL=https://<frontend>.vercel.app` and `NEXT_PUBLIC_BACKEND_URL=https://<backend>.vercel.app` → Deploy.
3. Update `CORS_ORIGINS` on Backend Project 1 to include `https://<frontend>.vercel.app` (and redeploy), and add your Vercel callback URL to GCP OAuth Credentials.

### 5. Connect Claude Desktop or Remote MCP (`claude.ai` / Gemini)

**Option A — Claude Desktop (100% Free, Local stdio):**
```powershell
# Point to deployed Vercel backend (or http://localhost:8001 for local testing):
backend\.venv\Scripts\python.exe mcp_server\configure_claude_desktop.py --url https://<your-backend>.vercel.app --mode both

# Fully restart Claude Desktop so it reloads the config:
Get-Process -Name "claude" -ErrorAction SilentlyContinue | Stop-Process -Force
```
Reopen Claude Desktop, verify `shared-calendar-user-a` and `shared-calendar-user-b` are **`running`** under **Settings → Developer**, and load [`.agents/skills/shared-calendar-scheduler/SKILL.md`](./.agents/skills/shared-calendar-scheduler/SKILL.md) into your Claude Project Instructions.

**Option B — Remote HTTPS `/mcp` (`claude.ai` Custom Connector or Google Gemini):**
- Connector URL: `https://<your-backend>.vercel.app/mcp`
- Auth: `Authorization: Bearer <USER_API_KEY>` (also accepts `X-API-Key` header or `?api_key=<USER_API_KEY>`).
- Smoke test anytime with:
  ```powershell
  backend\.venv\Scripts\python.exe backend\scripts\verify_mcp_remote.py --url https://<your-backend>.vercel.app/mcp --key <USER_API_KEY>
  ```

---

## Split-Screen Voice Demo Flow

Arrange your screen as **Left Half: Claude Desktop / Gemini** · **Top-Right: `calendar.google.com`** · **Bottom-Right: Vercel SharedCal UI** (use `Win + H` on Windows or macOS Dictation):

1. **Add (User A — Voice)**: *"Using shared-calendar-user-a, schedule a 1-hour Architecture Review tomorrow at 2:30 PM IST."* → Appears live in Google Calendar and SharedCal.
2. **Cross-User Conflict & Resolution (User B — Voice)**: *"Using shared-calendar-user-b, schedule a 1-hour Design Sync tomorrow at 2 PM IST."* → Agent identifies User A's `2:30–3:30 PM` booking and suggests open slots → Reply *"Book the 3:30 PM slot."* → Appears live back-to-back.
3. **Edit (User A — Voice)**: *"Using shared-calendar-user-a, move Architecture Review to 4:30 PM tomorrow."* → Updates live across all surfaces.
4. **Remove (User B — Voice)**: *"Using shared-calendar-user-b, cancel Design Sync tomorrow."* → Removed live across all surfaces.
5. **Manual Web UI Conflict Check**: Click an overlapping slot on the Vercel frontend → show the conflict alert naming User A + one-click open alternative slots → apply a suggestion and book cleanly.
