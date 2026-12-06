# SharedCal — Multi-User Shared Google Calendar with Real-Time Conflict Detection & MCP Integration

A full-stack, multi-user **Shared Google Calendar System** featuring timezone-aware cross-user conflict detection, smart alternative slot computation, live cloud sync via MongoDB Atlas & Google Calendar API v3, a clean visual Next.js frontend deployed on Vercel (**strictly without any embedded AI chatbot**), and a dual-transport **MCP Server + AI Skill (`SKILL.md`)** for voice/text scheduling inside **Claude Desktop**, **claude.ai**, or **Google Gemini (`gemini.google.com`)**.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Users["Multi-User Clients (User A & User B)"]
        WEB["Custom Web Frontend\nNext.js on Vercel\n(Visual Calendar ONLY — No AI Chat)"]
        CLAUDE["Claude Desktop / claude.ai /\nGoogle Gemini (gemini.google.com)\nVoice & Text + SKILL.md"]
        GCAL_UI["Google Calendar Web/App\n(External Edits)"]
    end

    subgraph MCP["AI Integration Layer"]
        STDIO["Local stdio MCP Server\nmcp_server/server.py"]
        HTTP_MCP["Remote Streamable HTTP\nPOST /mcp (HTTPS)"]
    end

    subgraph Backend["FastAPI Backend (Deployed on Vercel)"]
        API["REST API\nGET/POST/PATCH/DELETE /events\nPOST /events/check-conflicts"]
        ENGINE["Conflict Detection &\nAlternative Slot Engine\n(Timezone-Aware, 09:00–18:00)"]
    end

    subgraph Cloud["Cloud Services (100% Free Tier)"]
        GCAL["Google Calendar API v3\n(Shared Google Calendar)"]
        MONGO["MongoDB Atlas (M0 Free)\nevents, conflict_logs, user_tokens"]
    end

    WEB -- "Google OAuth Bearer Token\n5s Auto-Poll + Manual Refresh" --> API
    CLAUDE -- "stdio (Claude Desktop)" --> STDIO
    STDIO -- "HTTPS + User-Scoped Bearer Key" --> API
    CLAUDE -- "HTTPS + Bearer Key\n(claude.ai / Gemini)" --> HTTP_MCP
    HTTP_MCP --> ENGINE
    API --> ENGINE
    ENGINE --> GCAL
    ENGINE --> MONGO
    GCAL_UI <--> GCAL
```

---

## Repository Structure

```text
Shared_Calender/
├── backend/                             # FastAPI Backend + Remote /mcp Streamable HTTP (Vercel Project 1)
│   ├── api/index.py                     # Vercel Python Serverless entrypoint
│   ├── app/
│   │   ├── main.py                      # FastAPI REST endpoints + CORS + /mcp router
│   │   ├── conflict_engine.py           # Timezone-aware overlap detection & alternative slot finder
│   │   ├── google_calendar.py           # Google Calendar API v3 sync & CRUD client
│   │   ├── database.py                  # MongoDB Atlas repository (events, conflict_logs, user_tokens)
│   │   ├── auth.py                      # Dual auth: Google OAuth Bearer & User-Scoped MCP API Keys
│   │   ├── service.py                   # Core business logic shared by REST & MCP
│   │   ├── mcp_http.py                  # Stateless Streamable HTTP MCP (/mcp) for claude.ai & Gemini
│   │   ├── models.py                    # Pydantic schemas
│   │   └── config.py                    # Environment-driven settings
│   ├── tests/                           # Pytest suite (conflict engine, REST CRUD, /mcp lifecycle)
│   ├── requirements.txt
│   ├── vercel.json
│   └── .env.example
├── frontend/                            # Custom Visual Calendar Web App (Vercel Project 2 — NO AI CHATBOT)
│   ├── src/
│   │   ├── app/                         # Next.js App Router + NextAuth Google OAuth handler
│   │   ├── components/                  # CalendarGrid, MiniCalendar, EventModal, ConflictBanner, Header
│   │   ├── lib/                         # API client, NextAuth config, timezone/date helpers, color themes
│   │   └── types/                       # Shared TypeScript interfaces
│   ├── package.json
│   └── .env.example
├── mcp_server/                          # Local stdio MCP Server for Claude Desktop
│   ├── server.py                        # FastMCP stdio server calling the deployed HTTPS backend
│   ├── claude_desktop_config.example.json
│   ├── requirements.txt
│   └── .env.example
└── .agents/
    └── skills/
        └── shared-calendar-scheduler/
            └── SKILL.md                 # AI Skill workflow guide (Add, Edit, Remove & Conflict Resolution)
```

---

## Key Features Implemented

- **Google Calendar Sync & MongoDB Atlas Persistence**:
  - `GET /events`, `POST /events`, `PATCH /events/{id}`, `DELETE /events/{id}`, `POST /events/check-conflicts`, `GET /conflicts`.
  - Bidirectional reconciliation with the Shared Google Calendar: changes made directly in `calendar.google.com` or via Claude/Gemini appear automatically on the web frontend.
  - Event ownership metadata (`app_creator_email`, `app_creator_name`, `app_source`) is stored in both Google Calendar `extendedProperties.shared` and MongoDB Atlas `events`, while every rejected booking is logged to `conflict_logs`.
- **Timezone-Aware Conflict Detection & Smart Alternative Slots**:
  - Normalizes all intervals to UTC via Python's `zoneinfo` (`tzdata`), accurately detecting overlaps across time zones (e.g., `UTC` vs `Asia/Kolkata` IST).
  - Exact back-to-back boundaries (`14:00–15:00` and `15:00–16:00`) are strictly **non-conflicting**.
  - On overlap, returns HTTP `409 Conflict` identifying **who** holds the conflicting booking, its title and time range, and at least **2 alternative available slots** on the same day within working hours (`09:00–18:00` local time, configurable via `WORKING_HOURS_START` / `WORKING_HOURS_END`).
- **Custom Next.js Visual Calendar (Zero Frontend AI Chatbot)**:
  - Google Sign-In via NextAuth with automatic OAuth refresh-token sync so both User A and User B authenticate without sharing passwords.
  - Interactive **Day** and **Week** grid views with color-coded user badges, source tags (`Web`, `AI / MCP`, `Google Cal`), member filtering, timezone switcher, 5-second live polling, focus revalidation, and a manual **Refresh** button.
  - Manual Create / Edit / Delete modal with real-time conflict warnings and **one-click alternative slot buttons**.
- **Dual-Transport AI MCP Server + `SKILL.md`**:
  - **Local stdio MCP (`mcp_server/server.py`)** for Claude Desktop.
  - **Remote HTTPS Streamable HTTP MCP (`POST /mcp`)** hosted directly on the FastAPI backend for **claude.ai Custom Connectors** and **Google Gemini (`gemini.google.com`)**.
  - Voice-command friendly tools: `get_current_time`, `list_events`, `check_availability`, `create_event`, `update_event` (supports title `search_query` + preserves original duration), and `delete_event` (supports title `search_query`).

---

## Step-by-Step Setup Guide (100% Free Tier — No Billing Card Needed)

### 1. Google Cloud Console & Shared Google Calendar (2 Gmail Accounts)

1. **Create a Shared Google Calendar (User A)**:
   - Sign into [calendar.google.com](https://calendar.google.com) as **User A**.
   - Click **+** next to *Other calendars* → **Create new calendar** (e.g., `Team Shared Calendar`).
   - Open **Settings and sharing** for the new calendar:
     - Under **Share with specific people or groups**, add **User B's Gmail** with **Make changes to events** permission.
     - Under **Integrate calendar**, copy the **Calendar ID** (e.g., `c_xxxxxxxx@group.calendar.google.com`).
   - Sign into `calendar.google.com` as **User B** and accept/add the shared calendar.

2. **Configure GCP OAuth 2.0 (No Billing Required)**:
   - Open [console.cloud.google.com](https://console.cloud.google.com) and create a new project (e.g., `shared-calendar-system`).
   - Go to **APIs & Services → Library** → search **Google Calendar API** → click **Enable**.
   - Go to **APIs & Services → OAuth consent screen**:
     - Choose **External**, fill in App Name (`SharedCal`) and Support Email.
     - Add scopes: `openid`, `email`, `profile`, `https://www.googleapis.com/auth/calendar.events`, `https://www.googleapis.com/auth/calendar.readonly`.
     - Under **Test users**, add **both User A's Gmail and User B's Gmail**!
   - Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
     - Application type: **Web application**.
     - Authorized JavaScript origins:
       - `http://localhost:3000`
       - `https://<your-frontend>.vercel.app`
     - Authorized redirect URIs:
       - `http://localhost:3000/api/auth/callback/google`
       - `https://<your-frontend>.vercel.app/api/auth/callback/google`
     - Copy the **Client ID** and **Client Secret**.

---

### 2. MongoDB Atlas Setup (Free M0 Tier)

1. Create a free cluster at [cloud.mongodb.com](https://cloud.mongodb.com) (**M0 Free**, no credit card required).
2. Create a database user with read/write permissions.
3. Under **Network Access**, add `0.0.0.0/0` (required for Vercel Serverless dynamic IPs).
4. Click **Connect → Drivers** and copy your `MONGODB_URI` connection string.

---

### 3. Local Development & Verification

#### Generate secrets (run once):
```powershell
python -c "import secrets; print('INTERNAL:', secrets.token_urlsafe(32)); print('NEXTAUTH:', secrets.token_urlsafe(32)); print('USER_A_KEY:', secrets.token_urlsafe(32)); print('USER_B_KEY:', secrets.token_urlsafe(32))"
```

#### Backend (FastAPI):
```powershell
cd backend
copy .env.example .env
# Fill in MONGODB_URI, GOOGLE_CALENDAR_ID, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
# BACKEND_INTERNAL_SECRET, and MCP_API_KEYS_JSON (using User A & User B emails + generated keys)

python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pytest -v
.\.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

#### Frontend (Next.js):
```powershell
cd frontend
copy .env.example .env.local
# Fill in NEXTAUTH_URL, NEXTAUTH_SECRET, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
# NEXT_PUBLIC_BACKEND_URL=http://localhost:8000, BACKEND_INTERNAL_SECRET

npm install
npm run dev
```

Open `http://localhost:3000`, sign in once as **User A** (and in an Incognito/second browser profile as **User B**). Signing in stores each user's Google OAuth refresh token in MongoDB Atlas so both the Web UI and MCP server can call the Google Calendar API securely on their behalf.

---

### 4. Deploy Both Backend & Frontend to Vercel (Free, Fast, HTTPS)

1. Push this repository to GitHub (double-check `.env` and `.env.local` are gitignored — never commit secrets!).
2. **Deploy Backend (Vercel Project 1)**:
   - Import the repo in [vercel.com](https://vercel.com), set **Root Directory** to `backend`.
   - Add all environment variables from `backend/.env.example` (set `CORS_ORIGINS` to your frontend Vercel URL, e.g. `https://sharedcal-web.vercel.app`).
   - Deploy and note your HTTPS URL (e.g., `https://sharedcal-api.vercel.app`).
   - Verify `GET https://sharedcal-api.vercel.app/health` returns `"status": "ok"` and `"database": "connected"`.
3. **Deploy Frontend (Vercel Project 2)**:
   - Import the same repo in Vercel, set **Root Directory** to `frontend`.
   - Add all environment variables from `frontend/.env.example`:
     - `NEXTAUTH_URL=https://sharedcal-web.vercel.app`
     - `NEXT_PUBLIC_BACKEND_URL=https://sharedcal-api.vercel.app`
     - `NEXTAUTH_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `BACKEND_INTERNAL_SECRET`
   - Update your GCP OAuth Client's Authorized Redirect URI with `https://sharedcal-web.vercel.app/api/auth/callback/google`.
   - Update `CORS_ORIGINS` on Backend Project 1 if needed and redeploy.

---

### 5. Connect the AI Skill / MCP Server

#### Option A1 — Claude Desktop App (Local stdio MCP)
1. Open Claude Desktop config:
   - **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
   - **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
2. Paste from `mcp_server/claude_desktop_config.example.json`, setting `BACKEND_API_URL` to your deployed Vercel backend URL and `MCP_API_KEY` to User A's (or User B's) key from `MCP_API_KEYS_JSON`:
   ```json
   {
     "mcpServers": {
       "shared-google-calendar": {
         "command": "D:\\Shared_Calender\\backend\\.venv\\Scripts\\python.exe",
         "args": ["D:\\Shared_Calender\\mcp_server\\server.py"],
         "env": {
           "BACKEND_API_URL": "https://sharedcal-api.vercel.app",
           "MCP_API_KEY": "<USER_A_OR_USER_B_KEY>",
           "DEFAULT_TIMEZONE": "Asia/Kolkata"
         }
       }
     }
   }
   ```
3. Restart Claude Desktop and load `.agents/skills/shared-calendar-scheduler/SKILL.md` into your Claude Project Instructions / Skill so Claude follows the exact voice-command & conflict-resolution protocol.

#### Option A2 / Option B — Remote HTTPS MCP (`claude.ai` Custom Connector or Google Gemini `gemini.google.com`)
Your deployed FastAPI backend exposes a **stateless Streamable HTTP MCP endpoint** at:
- Endpoint URL: `https://<your-backend>.vercel.app/mcp`
- Authentication header: `Authorization: Bearer <USER_A_OR_USER_B_API_KEY>` (also accepts `X-API-Key: <KEY>` or `?api_key=<KEY>` for platforms that configure token auth via URL/header).
- Pair with `.agents/skills/shared-calendar-scheduler/SKILL.md`.

---

## Voice-Command Demo Script

Ensure both User A and User B have signed into the Vercel frontend at least once, and keep the Vercel calendar open side-by-side so live auto-refresh is visible during recording:

1. **Add Event (User A — via Voice in Claude/Gemini)**:
   - Say: *"Schedule a 1-hour Architecture Review tomorrow at 2:30 PM IST."*
   - Confirm it appears automatically on the Vercel web calendar under User A's color badge (`AI / MCP` tag).
2. **Cross-User Conflict Detection & Resolution (User B — via Voice in Claude/Gemini)**:
   - Say: *"Schedule a 1-hour Design Sync tomorrow at 2 PM IST."*
   - Agent replies: *"That time slot overlaps with User A's booking (Architecture Review) from 2:30 PM to 3:30 PM IST. Available slots on the same day are: 1:30 PM – 2:30 PM IST, 3:30 PM – 4:30 PM IST..."*
   - Say in the next turn: *"Book the 3:30 PM slot."*
   - Confirm Design Sync appears live on the Vercel calendar back-to-back with Architecture Review!
3. **Edit Event (User A — via Voice)**:
   - Say: *"Move my Architecture Review to 4:30 PM tomorrow."*
   - Confirm the event moves live on the Vercel calendar.
4. **Remove Event (User B — via Voice)**:
   - Say: *"Cancel the Design Sync tomorrow at 3:30 PM."*
   - Confirm it disappears live from the Vercel calendar and `calendar.google.com`.
5. **Manual Web UI Conflict Test**:
   - Click a slot on the Vercel frontend overlapping User A's event → verify the amber **Scheduling Conflict Detected** banner shows User A's name, conflicting time range, and clickable one-click open slot suggestions → click an alternative slot and save!
