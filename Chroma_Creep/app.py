#!/usr/bin/env python3
"""
Chroma Creep — Local Discord Archive Viewer
Serves a Discord-like web UI at http://localhost:5000
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
DEFAULT_PORT = 5000

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["DATA_DIR"] = str(DATA_DIR)


def get_data_dir() -> Path:
    custom = request.args.get("data_dir") or request.headers.get("X-Data-Dir")
    if custom and Path(custom).is_dir():
        return Path(custom)
    env = os.environ.get("CHROMA_DATA_DIR")
    if env and Path(env).is_dir():
        return Path(env)
    return DATA_DIR


def read_json(path: Path) -> dict | list | None:
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, PermissionError):
        return None


def count_jsonl_lines(path: Path) -> int:
    if not path.exists():
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def read_jsonl(path: Path, offset: int = 0, limit: int = 50) -> tuple[list, int]:
    """Read a page of JSONL lines. Offset is from the start (oldest-first export)."""
    if not path.exists():
        return [], 0
    messages = []
    idx = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            if idx >= offset and len(messages) < limit:
                try:
                    messages.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
            idx += 1
    return messages, idx


def find_servers(data_dir: Path) -> list[dict]:
    servers = []
    if not data_dir.exists():
        return servers
    for entry in sorted(data_dir.iterdir()):
        if entry.is_dir() and (entry / "server.json").exists():
            meta = read_json(entry / "server.json") or {}
            servers.append({
                "id": meta.get("id", entry.name),
                "name": meta.get("name", entry.name),
                "icon_url": meta.get("icon_url"),
                "icon_local": meta.get("icon_local"),
                "member_count": meta.get("member_count", 0),
                "path": str(entry),
            })
    return servers


def server_dir(data_dir: Path, server_id: str) -> Path | None:
    direct = data_dir / server_id
    if direct.is_dir() and (direct / "server.json").exists():
        return direct
    for entry in data_dir.iterdir():
        if entry.is_dir():
            meta = read_json(entry / "server.json")
            if meta and str(meta.get("id")) == str(server_id):
                return entry
    return None


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/servers")
def api_servers():
    data_dir = get_data_dir()
    return jsonify({"servers": find_servers(data_dir), "data_dir": str(data_dir)})


@app.route("/api/servers/<server_id>")
def api_server(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404
    meta = read_json(sdir / "server.json")
    channels = read_json(sdir / "channels.json") or {"channels": []}
    name_history = read_json(sdir / "name_history.json") or {}
    return jsonify({
        "server": meta,
        "channels": channels.get("channels", []),
        "name_history": name_history,
    })


@app.route("/api/servers/<server_id>/members")
def api_members(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    profiles_dir = sdir / "profiles"
    members = []
    if profiles_dir.exists():
        for pf in sorted(profiles_dir.glob("*.json")):
            profile = read_json(pf)
            if profile:
                members.append(profile)

    members.sort(key=lambda m: (m.get("display_name") or m.get("username", "")).lower())
    return jsonify({"members": members, "count": len(members)})


@app.route("/api/servers/<server_id>/channels/<channel_id>/messages")
def api_messages(server_id, channel_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    offset = int(request.args.get("offset", -1))
    limit = min(int(request.args.get("limit", 50)), 200)

    msg_path = sdir / "messages" / f"{channel_id}.jsonl"
    total = count_jsonl_lines(msg_path)
    if offset < 0:
        offset = max(0, total - limit)

    messages, _ = read_jsonl(msg_path, offset, limit)
    return jsonify({
        "messages": messages,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset > 0,
    })


@app.route("/api/servers/<server_id>/usernames")
def api_usernames(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    users = []
    names_path = sdir / "usernames.json"
    if names_path.exists():
        data = read_json(names_path) or {}
        users = data.get("users", [])

    if not users:
        profiles_dir = sdir / "profiles"
        if profiles_dir.exists():
            for pf in profiles_dir.glob("*.json"):
                profile = read_json(pf)
                if profile:
                    users.append({
                        "id": profile.get("id"),
                        "username": profile.get("username"),
                        "display_name": profile.get("display_name") or profile.get("username"),
                        "message_count": profile.get("message_count", 0),
                    })

    users.sort(key=lambda u: (-(u.get("message_count") or 0), (u.get("display_name") or "").lower()))
    return jsonify({"users": users, "count": len(users)})


@app.route("/api/servers/<server_id>/users/<user_id>/messages")
def api_user_messages(server_id, user_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    limit = min(int(request.args.get("limit", 100)), 500)
    offset = int(request.args.get("offset", 0))

    all_msgs = []
    messages_dir = sdir / "messages"
    if messages_dir.exists():
        for msg_file in messages_dir.glob("*.jsonl"):
            channel_id = msg_file.stem
            with open(msg_file, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    author = msg.get("author") or {}
                    if str(author.get("id")) != str(user_id):
                        continue
                    all_msgs.append({**msg, "channel_id": channel_id})

    all_msgs.sort(key=lambda m: m.get("created_at") or "", reverse=True)
    page = all_msgs[offset:offset + limit]
    author = None
    if page:
        author = page[0].get("author")
    elif all_msgs:
        author = all_msgs[0].get("author")

    return jsonify({
        "messages": page,
        "total": len(all_msgs),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(all_msgs),
        "user_id": user_id,
        "author": author,
    })


def _search_users(sdir: Path, query: str, limit: int = 20) -> list[dict]:
    q = query.lower().strip().lstrip("@")
    if not q:
        return []

    seen: set[str] = set()
    users: list[dict] = []

    def add_user(u: dict):
        uid = str(u.get("id", ""))
        if not uid or uid in seen:
            return
        username = (u.get("username") or "").lower()
        display = (u.get("display_name") or u.get("username") or "").lower()
        if q in username or q in display or f"{display} (@{username})".find(q) >= 0:
            seen.add(uid)
            users.append({
                "id": uid,
                "username": u.get("username"),
                "display_name": u.get("display_name") or u.get("username"),
                "message_count": u.get("message_count", 0),
                "avatar_url": u.get("avatar_url"),
            })

    names_path = sdir / "usernames.json"
    if names_path.exists():
        data = read_json(names_path) or {}
        for u in data.get("users", []):
            add_user(u)
            if len(users) >= limit:
                return users

    profiles_dir = sdir / "profiles"
    if profiles_dir.exists():
        for pf in profiles_dir.glob("*.json"):
            profile = read_json(pf)
            if profile:
                add_user(profile)
            if len(users) >= limit:
                break

    users.sort(key=lambda u: (-(u.get("message_count") or 0), (u.get("display_name") or "").lower()))
    return users[:limit]


@app.route("/api/servers/<server_id>/search")
def api_search(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    query = request.args.get("q", "").strip()
    if not query or len(query) < 2:
        return jsonify({"users": [], "messages": [], "query": query})

    q_lower = query.lower()
    user_limit = min(int(request.args.get("user_limit", 15)), 30)
    msg_limit = min(int(request.args.get("limit", 50)), 100)

    users = _search_users(sdir, query, user_limit)
    messages = []
    messages_dir = sdir / "messages"
    if messages_dir.exists():
        for msg_file in messages_dir.glob("*.jsonl"):
            channel_id = msg_file.stem
            with open(msg_file, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    content = (msg.get("content") or "").lower()
                    author_name = ""
                    if msg.get("author"):
                        author_name = (
                            msg["author"].get("display_name") or msg["author"].get("username", "")
                        ).lower()
                    if q_lower in content or q_lower in author_name:
                        messages.append({**msg, "channel_id": channel_id})
                        if len(messages) >= msg_limit:
                            break
            if len(messages) >= msg_limit:
                break

    return jsonify({
        "users": users,
        "messages": messages,
        "results": messages,
        "query": query,
        "user_count": len(users),
        "message_count": len(messages),
    })


@app.route("/api/servers/<server_id>/members/<user_id>")
def api_member_profile(server_id, user_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    profile = read_json(sdir / "profiles" / f"{user_id}.json")
    if not profile:
        return jsonify({"error": "Member not found"}), 404
    return jsonify({"profile": profile})


@app.route("/api/servers/<server_id>/media")
def api_media(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    offset = int(request.args.get("offset", 0))
    limit = min(int(request.args.get("limit", 40)), 100)
    media_items = []

    messages_dir = sdir / "messages"
    if messages_dir.exists():
        for msg_file in messages_dir.glob("*.jsonl"):
            with open(msg_file, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    for att in msg.get("attachments", []):
                        if att.get("local_path") or att.get("url"):
                            media_items.append({
                                "type": "attachment",
                                "url": att.get("url"),
                                "local_path": att.get("local_path"),
                                "filename": att.get("filename"),
                                "content_type": att.get("content_type"),
                                "message_id": msg.get("id"),
                                "channel_id": msg.get("channel_id"),
                                "author": msg.get("author"),
                            })
                    for embed in msg.get("embeds", []):
                        for key in ("image", "thumbnail"):
                            url = embed.get(key) or embed.get(f"{key}_local")
                            if url:
                                media_items.append({
                                    "type": "embed",
                                    "url": embed.get(key),
                                    "local_path": embed.get(f"{key}_local"),
                                    "message_id": msg.get("id"),
                                    "channel_id": msg.get("channel_id"),
                                })

    page = media_items[offset:offset + limit]
    return jsonify({"media": page, "total": len(media_items), "offset": offset, "has_more": offset + limit < len(media_items)})


@app.route("/api/servers/<server_id>/links")
def api_links(server_id):
    data_dir = get_data_dir()
    sdir = server_dir(data_dir, server_id)
    if not sdir:
        return jsonify({"error": "Server not found"}), 404

    links = []
    links_path = sdir / "links.jsonl"
    if links_path.exists():
        with open(links_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        links.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return jsonify({"links": links, "count": len(links)})


@app.route("/data/<path:filepath>")
def serve_data(filepath):
    """Serve archived media files."""
    data_dir = get_data_dir()
    # filepath like: {server_id}/media/abc123.png
    parts = filepath.split("/", 1)
    if len(parts) == 2:
        server_part, rest = parts
        sdir = server_dir(data_dir, server_part)
        if sdir:
            full = sdir / rest
            if full.exists() and full.is_file():
                return send_from_directory(full.parent, full.name)
    # Fallback: direct path under data_dir
    full = data_dir / filepath
    if full.exists() and full.is_file():
        return send_from_directory(full.parent, full.name)
    return jsonify({"error": "File not found"}), 404


@app.route("/api/set-data-dir", methods=["POST"])
def api_set_data_dir():
    body = request.get_json(silent=True) or {}
    path = body.get("path", "")
    if path and Path(path).is_dir():
        return jsonify({"ok": True, "path": path})
    return jsonify({"error": "Invalid directory"}), 400


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\n  Chroma Creep Viewer: http://localhost:{DEFAULT_PORT}")
    print(f"  Data directory: {DATA_DIR}\n")
    app.run(host="127.0.0.1", port=DEFAULT_PORT, debug=False)
