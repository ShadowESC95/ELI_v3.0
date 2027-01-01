# ELI Server & Web App — summary and setup

ELI ships a built-in **self-hosted HTTP server** (`api/server.py`, FastAPI + Uvicorn) that
exposes a **mobile-first web chat UI** plus a small REST API. It lets you reach ELI from a
**phone, tablet, or any browser** on your network — while **all inference stays on the host
machine**. Nothing goes to the cloud; this is the same offline-first ELI, just reachable over
your own LAN.

The server is FastAPI on Uvicorn, with its API documented at `/docs`. In the desktop app,
**Settings → Web Server** starts and stops it (**📱 Start (phone / Wi‑Fi)** shows a QR code to open it on a
phone); the launchers below run it without the desktop app.

---

## 1. What you get
- A **web app** at `/`, installable on a phone's home screen, with ten tabs: **Overview** (a
  dashboard of cards you choose), **Chat** (streamed replies, sessions, voice in and out), **Commands**
  (every action with example phrases), **Home** (ELI's own MQTT device server: rooms, scenes,
  automations), **System** (measured telemetry), **Research** (shared, cited document corpora),
  **Audit** (the tamper-evident trail), **Admin** (users and policy), **Settings** and **Connect** (a
  QR code for a phone). An **MCP** page lists the external tools ELI is connected to.
- A **REST API**: `POST /v1/chat`, `POST /v1/execute`, `GET /v1/status/{user_id}`, `GET /health` and the
  rest in the table below.
- The **world protocol** for clients that give ELI a body, such as ELI VR: its room, avatar, awareness and objects (`GET /v1/world/state`, `WS /v1/world/ws`), with versions agreed on connecting; and in version 2 the scene the user is in, sentences from inside the world, and ELI building in its rooms (`/v1/world/scene`, `/say`, `/edit`, `/compose`, `/undo`). See [EMBODIMENT.md](EMBODIMENT.md).
- **ELI's own microphone, with no window open:** with **Settings ▸ Voice ▸ Microphone / wake word** on, the
  server listens on this computer's input (a Bluetooth headset once the system uses it) for the wake word,
  runs what it hears as your spoken turn and says the reply on this computer's output. When the desktop
  window runs ELI, its **🎤 Mic** button is that listener and the server leaves it alone.
- **A hands-free conversation in the page:** press **💬 Conversation** once, then just talk. The page notices when you
  stop, ELI answers aloud and the page listens again, until you say "stop the conversation" or press it again. The
  screen is kept on, and a headset that drops out hands over to the microphone there is. The mic button sends one
  message, and stops by itself too. The page is deaf while ELI speaks; the mic button cuts ELI off.
- **Auto API docs** at `/docs` (OpenAPI/Swagger).
- **Inference on the host** — the phone is just a thin client; your GPU/CPU does the work.

## 2. Safety model (read this before exposing it)
The server is **safe by default**:
- **Loopback-only by default** — binds `127.0.0.1`, reachable *only from the host machine*,
  and runs **tokenless** for zero friction.
- **`--lan` mode** — when you explicitly expose it to the network, it binds `0.0.0.0` **and
  mints an access token**. The token gates the action endpoints (`/v1/chat` *and*
  `/v1/execute` — the latter can run system actions), so being on the same Wi‑Fi is not enough
  to drive your machine.
- **Only its own site** — every request and WebSocket handshake is checked before anything runs.
  The `Host` must name this server: an IP address, `localhost`, this machine's own name, or a
  name listed in `ELI_API_ALLOWED_HOSTS` (for a reverse proxy, say). A browser's `Origin`, when
  sent, must be this server's own address or a listed name, and its `Sec-Fetch-Site`, when sent,
  must be same-origin or none (a link on another site may open one of ELI's pages, never call
  `/v1`). Native clients (ELI VR, the phone app, curl) send no `Origin`. Anything else is
  refused with 403, so a web page you open cannot drive ELI through your browser — not by a
  cross-site post, not by pointing its own name at this machine, not by a WebSocket.
- **netguard unaffected** — ELI's offline-by-default outbound network guard still fail-closes;
  an inbound server does not breach it. `--lan` changes *who on your own network* can reach
  ELI, never *where your data goes* (it stays local).

## 3. Quick start

**Linux / macOS:**
```bash
./scripts/eli_serve.sh                 # local-only  -> http://127.0.0.1:8081/
./scripts/eli_serve.sh --lan           # LAN access for a phone/tablet (binds 0.0.0.0 + token)
./scripts/eli_serve.sh --lan --port 9000
```

**Windows (PowerShell):**
```powershell
.\scripts\eli_serve.ps1                 # local-only
.\scripts\eli_serve.ps1 -Lan            # LAN access (+ token)
.\scripts\eli_serve.ps1 -Lan -Port 9000
```

**Via the unified launcher (Linux/macOS):**
```bash
./scripts/eli_launch.sh serve --lan     # server only
./scripts/eli_launch.sh both --lan      # desktop GUI + server together
```

With `--lan` the launcher prints a token-protected URL:
```
http://<your-host-ip>:8081/?token=XXXXXXXX
```
Open **that** once on the phone (same network). The page captures the token, scrubs it from the
address bar, and stores it — later visits just need `http://<your-host-ip>:8081/`.

## 4. Desktop launchers (app icon, not a terminal command)
```bash
./scripts/install_desktop_apps.sh                                  # Linux .desktop / macOS .command
powershell -ExecutionPolicy Bypass -File scripts\install_desktop_apps.ps1   # Windows Start Menu
```
Installs two launchers: **ELI Pro** (the GUI) and **ELI Server (Web App)** (runs `eli_serve --lan`
in a window so the phone URL + token are visible).

## 5. Endpoints
| Method | Path | Auth (when `--lan`) | Purpose |
|---|---|---|---|
| GET  | `/` | open | The web chat UI (HTML) |
| GET  | `/api` | open | Service info (JSON) |
| GET  | `/health` | open | Liveness check |
| GET  | `/docs` | open | OpenAPI / Swagger docs |
| POST | `/v1/chat` | **token** | Send a message, get ELI's reply |
| POST | `/v1/chat/stream` | **token** | Same, streamed token-by-token (SSE) |
| POST | `/v1/chat/completions` | **token** | Drop-in local-model endpoint (de-facto chat shape; `+/v1/models`) |
| POST | `/v1/execute` | **token** | Run a direct action (OPEN_APP, SCREENSHOT, …) |
| GET  | `/v1/status/{user_id}` | open | Runtime status (model, uptime) |
| GET  | `/v1/system` | **token** | Measured GPU/CPU/RAM/model telemetry |
| GET  | `/v1/audit` | **token** | Tamper-evident (HMAC-SHA-256 chained) action trail + chain verification |
| GET/POST | `/v1/admin/*` | **admin** | Enterprise console: `overview`, `user` (drill-down), `users/add`, `users/remove`. Admin role required. |
| GET/POST | `/v1/devices/*` | **token** | ELI's MQTT device server: `status`, `config`, `discover` (mDNS), `register`, `control`, `rooms`, `room/control` (no Home Assistant) |
| GET/POST | `/v1/home/*` | **token** | Home AI: `state`, `suggestions` (+`accept`), `automations/*` (+`create`), `scenes/*` (+`activate`), `location`, `sun` |
| GET/POST | `/v1/research/*` | **token** | Shared, collaborative corpora: `corpora`, `ingest`, `note`, `documents`, `activity`, `remove`, `query` (grounded, cited, attributed) |
| GET/POST/WS | `/v1/world/*` | **token** | The world protocol for a body such as ELI VR ([EMBODIMENT.md](EMBODIMENT.md)). The owner's message carries ELI's records; a member's carries the house, the models and their own thoughts, and the owner's pictures and books are not found for them. |
| GET  | `/v1/voice/voices` | **token** | List local voices (Kokoro, styles, clones, natural) + the active one |
| POST | `/v1/voice/heard` | **token** | The levels of what the page's mic is recording; answers `waiting`, `phrase` or `ended`, by the desktop listener's own rule, and the page sends what was said at `ended` |
| POST | `/v1/voice/stt` | **token** | Transcribe an audio clip (raw body) with the local whisper model; `?talking=1` also carries out what is meant for the conversation ("stop the conversation", "speak slower") and names it in `control` |
| POST | `/v1/voice/tts` | **token** | Render text to WAV with the local voice (returned, not played on host) |
| GET/POST | `/v1/settings` | **token** | ELI's settings, in groups (the Settings tab) |
| GET | `/v1/model` · `/v1/models` · `/v1/models/installed` | **token** | The loaded model and the installed ones |
| GET/POST | `/v1/tasks/*` · `/v1/autonomy/work` | **token** | Scheduled tasks and ELI's goals |
| GET | `/v1/capabilities` · `/v1/cognition/orchestration` | **token** | What ELI can do; how a turn was orchestrated |
| GET | `/v1/mcp/status` · `/v1/mcp/tools` | **token** | The MCP servers ELI is connected to and their tools |
| GET | `/v1/net` · `/v1/net/egress` · `/v1/connectivity/*` | **token** | Internet access, what went out, Wi‑Fi and audio devices |
| GET | `/v1/connect` · `/v1/connect/qr.svg` · `/v1/connect/port` | **token** | The Connect tab: the LAN address, its QR code, the firewall port |
| GET/POST | `/v1/media/*` | **member** | Now playing, and play/pause/skip |
| GET/POST | `/v1/devices/bluetooth` · `/pair` · `/connect` · `/drivers` | **member** | Bluetooth devices and device drivers, beside the MQTT ones above |
| GET/POST/DELETE | `/v1/bundles/{id}/shared` | **member** | What an application such as ELI Creation Station has shared with ELI: read it, add to it, forget it |
| POST | `/v1/graph` | **token** | A drawing or chart in a reply, as a picture |
| GET/POST | `/v1/learning` · `/v1/learning/candidate` | **token** | What ELI has learned; approve or decline a proposed fix |
| GET/POST | `/v1/ui/prefs` | **token** | How this user has arranged the page |
| GET | `/v1/me` | **token** | Who this token belongs to, and its role |

**Chat request:**
```bash
curl -X POST http://127.0.0.1:8081/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"hello","user_id":"me"}'
# with a LAN token, add:  -H 'Authorization: Bearer <token>'
```
Response: `{"response": "...", "session_id": "...", "user_id": "me", "timestamp": ...}`

## 6. Configuration (environment variables)
The launchers set these for you; you can also set them directly before `python -m api.server`:
| Var | Default | Meaning |
|---|---|---|
| `ELI_API_HOST` | `127.0.0.1` | Bind address (`0.0.0.0` = LAN). |
| `ELI_API_PORT` | `8081` | Listen port. |
| `ELI_API_TOKEN` | _(unset)_ | When set, required as `Authorization: Bearer <token>` on the action endpoints. The launcher sets this in `--lan` mode. |
| `ELI_API_ALLOW_TOKENLESS` | _(unset)_ | Permits tokenless serving. **The gate fails closed without it** — `main()` sets it to `1` only on a loopback bind, so an ASGI-direct launch (uvicorn/Docker) that skips `main()` stays locked down. Set `0` to require a token even on loopback. |
| `ELI_API_USERS_FILE` | `config/api_users.json` | RBAC user store (admin/member/viewer). Manage with `python -m eli.runtime.api_users add\|remove\|list` or the Admin tab. With no users defined, the API stays single-operator. |
| `ELI_RESEARCH_ROOT` | `artifacts/research/_sources/` | The only directory `/v1/research/ingest` may read documents from. Paths outside it are rejected. |
| `ELI_RESEARCH_MAX_FILES` / `ELI_RESEARCH_MAX_BYTES` | `2000` / `512 MB` | Caps on a single research ingest (directory-walk DoS guard). |
| `ELI_API_RELOAD` | `0` | `1` enables uvicorn auto-reload (dev only). |
| `ELI_API_ALLOWED_HOSTS` | _(unset)_ | Extra names the server answers to, besides its IP addresses, `localhost` and this machine's own name (comma- or space-separated, e.g. a reverse proxy's `eli.example.lan`). A request whose `Host` (or browser `Origin`) is any other name is refused (see §2). |

Run it directly (advanced):
```bash
ELI_API_HOST=0.0.0.0 ELI_API_PORT=8081 ELI_API_TOKEN=$(python -c 'import secrets;print(secrets.token_urlsafe(16))') \
  .venv/bin/python -m api.server
```

## 7. Reaching it from a phone — the path that actually works
**Do not** try to run inference on the phone (that needs an on-device llama.cpp build). Instead:
1. Run `eli_serve --lan` on a machine that *can* do inference (your desktop / a home server).
2. From the phone browser (same Wi‑Fi), open the printed `http://<host-ip>:8081/?token=…`.
3. Chat. The model runs on the host; the phone is a thin client.

**Recommended:** use the **PWA** in your browser (step 2) — no install, no store account.

**Optional native companion (v3):** for a home-screen app or sideloaded Android APK (no Play
Store required), see [`clients/mobile/`](../clients/mobile/README.md). Same `/v1/chat/stream`
API and `--lan` token; distribute via GitHub Releases or build-from-source. Play/App Store is
deferred and optional.

## 8. Cross-platform & dependencies
- **Server deps** (`fastapi`, `uvicorn`) are in `pyproject [full]` and every `requirements-*.txt`,
  so a normal install includes them on Linux, macOS, and Windows.
- The **web UI is plain HTML/JS** — works in any modern browser (Android, iOS, desktop), no app
  install.
- On **Android/Termux** the recommended use is as a *client* of a desktop-hosted server (above),
  not running the server on the phone.

## 9. Troubleshooting
- **Phone can't connect** → confirm same network; check the host firewall allows the port;
  use the host's LAN IP (not `127.0.0.1`).
- **401 on the phone** → the token wasn't captured; re-open the full `…/?token=…` URL.
- **Port in use** → `--port`/`-Port` to pick another.
- **403 "answers to its own address"** → you reached it by a name that is not this machine's;
  use its IP, or list that name in `ELI_API_ALLOWED_HOSTS`.
- **Want this-machine-only** → omit `--lan` (the default); it binds loopback.

## 10. Files
- `api/server.py` — the FastAPI app + the web UI.
- `scripts/eli_serve.sh` / `scripts/eli_serve.ps1` — launchers (loopback-safe; `--lan`/`-Lan`).
- `scripts/eli_launch.sh` — unified `gui` / `serve` / `both`.
- `scripts/install_desktop_apps.{sh,ps1}` — app-menu / Start-Menu launchers for both surfaces.
