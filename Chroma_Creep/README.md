# Chroma Creep

A local Discord server archiver with a GUI scraper and a Discord-like web viewer. Export servers to disk, then browse them offline at `http://localhost:5000`.

---

## ⚠️ Terms of Service Warning

**Using a user (self-bot) token to automate Discord violates [Discord's Terms of Service](https://discord.com/terms).** Your account may be permanently banned.

Only use this tool when:
- You own the server **or** have **explicit written authorization** to archive it
- You are conducting legitimate legal, compliance, or personal backup work
- You accept full responsibility for any consequences

Chroma Creep is **read-only** — it never sends messages, reacts, creates invites, or modifies server data.

---

## Features

### GUI Scraper (`scraper.py`)
- Log in with your Discord user token
- Scan and list all servers your account is in
- Select one or multiple servers to archive
- Exports to `/data/{server_id}/`:
  - `server.json` — server metadata, roles, icon
  - `channels.json` — all channels & categories
  - `profiles/` — member profiles with avatars
  - `messages/{channel_id}.jsonl` — all messages (replies, reactions, embeds)
  - `media/` — downloaded images, videos, files
  - `links.jsonl` — all URLs found in messages
  - `threads/` — thread metadata

### Web Viewer (`app.py`)
- Discord-dark UI with server rail, channel sidebar, chat area, member list
- Clickable channels with lazy-loaded messages
- Search messages across the server
- Click avatars for full profile modal
- Media gallery view
- Fully local — no internet required after export

### Low-Footprint Design
- **Read-only** API calls — no writes, no reactions, no typing events
- **Invisible presence** — does not broadcast online status
- **Rate limiting** — delays between channel/member/media requests to avoid API abuse flags
- **Local storage** — all data stays on your machine

> **Note:** No tool can guarantee a server admin will never notice archival activity. Large servers generate many API reads. Use conservative settings and only on authorized servers.

---

## Project Structure

```
Chroma_Creep/
├── scraper.py          # GUI archiver (run first)
├── app.py              # Flask web viewer
├── data/               # Exported archives (auto-created)
├── static/
│   ├── css/discord.css
│   └── js/
│       ├── api.js
│       └── app.js
├── templates/
│   └── index.html
├── requirements.txt
└── README.md
```

---

## Setup

### 1. Prerequisites
- Python 3.10+
- A Discord account with access to the servers you want to archive

### 2. Install dependencies

```bash
cd Chroma_Creep
pip install -r requirements.txt
```

### 3. Get your Discord token

> **Security:** Never share your token. Treat it like a password.

1. Open Discord in your browser
2. Press `F12` → **Network** tab
3. Refresh the page (`Ctrl+R`)
4. Click any request to `discord.com`
5. In **Request Headers**, find `Authorization` — that value is your token

### 4. Run the scraper (GUI)

```bash
python scraper.py
```

1. Paste your token
2. Click **Connect & Scan Servers**
3. Check the servers you want to archive
4. Click **Archive Selected Servers**
5. Wait for the export to complete (large servers may take hours)

### 5. Start the web viewer

```bash
python app.py
```

Open **http://localhost:5000** in your browser.

1. Click **Load Server**
2. Select an archived server from the list
3. Browse channels, search messages, view profiles and media

---

## Configuration

### Scraper rate limits (`scraper.py`)

```python
DELAY_BETWEEN_CHANNELS = 1.5
DELAY_BETWEEN_MESSAGE_BATCHES = 0.8
DELAY_BETWEEN_MEMBER_BATCHES = 1.0
DELAY_BETWEEN_MEDIA_DOWNLOADS = 0.5
```

Increase these values for very large servers to reduce API load.

### Custom data directory

Set an environment variable before starting the viewer:

```bash
set CHROMA_DATA_DIR=C:\path\to\your\exports
python app.py
```

Or pass `?data_dir=C:\path` on any API request.

---

## API Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /api/servers` | List archived servers |
| `GET /api/servers/:id` | Server metadata + channels |
| `GET /api/servers/:id/members` | All member profiles |
| `GET /api/servers/:id/channels/:cid/messages` | Paginated messages |
| `GET /api/servers/:id/search?q=` | Search messages |
| `GET /api/servers/:id/media` | Media gallery items |
| `GET /data/:server_id/media/:file` | Serve local media files |

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `LoginFailure` | Token is invalid or expired — get a fresh token |
| `Forbidden` on channels | Your account lacks permission for that channel |
| Empty member list | Server may restrict member list; profiles are saved as accessible |
| Slow export | Normal for large servers — increase delay constants |
| Port 5000 in use | Change `DEFAULT_PORT` in `app.py` |

---

## Legal Notice

This software is provided for authorized archival and investigative purposes only. Users are solely responsible for ensuring they have legal right to access and store the data they archive. The authors assume no liability for misuse.
