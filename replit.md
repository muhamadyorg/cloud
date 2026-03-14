# CloudVault

## Overview

CloudVault is a complete personal cloud file storage system (Nextcloud-style) built entirely in Python with PostgreSQL. It features a premium dark-only UI, real-time WebSocket updates, browser-fingerprinted session management, PWA installability, and a full admin panel — all UI text is in Uzbek.

## Architecture

- **Backend**: Python + FastAPI + uvicorn (single `main.py` entry point)
- **Frontend**: Pure HTML/CSS/JS served via Jinja2 templates (no Node.js at all)
- **Database**: PostgreSQL via asyncpg
- **Real-time**: WebSockets (`/ws`) with ping/pong keepalive
- **PWA**: Service worker, Web App Manifest, installable
- **Upload dir**: `cloudvault/uploads/` (env `UPLOAD_DIR`)

## Key Files

```
cloudvault/
├── main.py              # Entry point — reads $PORT, supports --host/--port/--reload
├── app.py               # FastAPI routes, WebSocket, middleware, background tasks
├── auth.py              # bcrypt auth, session create/validate/expire/kick
├── database.py          # asyncpg pool, table creation, auto-migration
├── files.py             # File/folder CRUD, upload, share, disk info
├── upload_queue.py      # Sequential upload queue (smallest first)
├── websocket_manager.py # Multi-client WS broadcast/session send
├── templates/
│   ├── base.html        # Base layout with icons.js → app.js load order
│   ├── login.html       # Login page with fingerprint generation
│   ├── files.html       # Main file manager with sidebar, toolbar, modals
│   └── admin.html       # Admin panel: users + sessions
├── static/
│   ├── css/app.css      # Full dark theme, premium design system
│   ├── js/app.js        # All frontend JS: WS, uploads, modals, sidebar, timer
│   └── js/icons.js      # SVG icon library (loaded BEFORE app.js)
└── uploads/             # File storage directory
```

## Running the App

```bash
# Via pnpm (Replit workflow)
pnpm --filter @workspace/cloudvault run dev

# Directly
python cloudvault/main.py
python cloudvault/main.py --host 0.0.0.0 --port 8080
python cloudvault/main.py --reload
```

## Default Credentials

- **Admin**: `admin` / `admin123`

## Features

- **File management**: Upload, download, preview, rename, delete, create text files, create folders
- **File sorting**: Uploads are sorted smallest-first and queued sequentially
- **Clipboard paste**: Ctrl+V pastes files from clipboard directly into the current folder
- **Context menu**: Right-click files for quick actions
- **Direct share links**: `/share/{token}` for direct file access
- **Sidebar**: Collapsible sidebar with state saved to localStorage
- **View toggle**: Grid and list view
- **Search**: Real-time client-side file name filtering
- **Disk usage widget**: Live disk stats in sidebar

## Admin Panel

- User management: create, edit, delete users
- Three access modes per user:
  1. **Istalgan vaqt** (Anytime): no restrictions
  2. **Vaqt oralig'i** (Time range): `access_start` / `access_end` fields
  3. **Seans davomiyligi** (Session duration): auto-logout after N minutes via WebSocket `session_timer`
- Session management: view all active sessions with fingerprint, IP, user agent
- Kick sessions: admin can end any session instantly
- Real-time session list (auto-refreshes every 12s + WS updates)

## WebSocket Events

| Type | Direction | Description |
|------|-----------|-------------|
| `ping`/`pong` | client↔server | Keepalive |
| `kicked` | server→client | Session terminated by admin |
| `session_expired` | server→client | Duration-based session timeout |
| `session_timer` | server→client | Countdown timer (every 10s) |
| `upload_complete` | server→client | File upload finished |
| `upload_error` | server→client | Upload failed |
| `queue_update` | server→client | Upload queue status |
| `file_created/deleted/renamed/updated` | server→all | File change events |
| `session_update` | server→all | Session list changed |

## Docker Deployment

```bash
# Build and run with auto-setup script
bash cloud.sh

# Or manually
docker build -t cloudvault .
docker run -p 8080:8080 -e DATABASE_URL=... cloudvault
```

## Important Notes

- **bcrypt**: Uses direct `bcrypt` package (NOT passlib — incompatible with bcrypt 5.x)
- **Port**: App reads `$PORT` env var; artifact workflow uses port 20031
- **icons.js MUST load before app.js**: Enforced in `base.html`
- **Session key**: `user_id` (from asyncpg JOIN), not `id`
- **DB migrations**: `database.py` uses `ALTER TABLE IF NOT EXISTS` for backward compat
