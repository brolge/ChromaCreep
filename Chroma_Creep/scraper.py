#!/usr/bin/env python3
"""
Chroma Creep — Discord Server Archiver (GUI Scraper)

⚠️  TERMS OF SERVICE WARNING
────────────────────────────
Using a user (self-bot) token to automate Discord violates Discord's Terms of
Service. Your account may be permanently banned. Only use this tool:
  • On servers you own or have explicit written authorization to archive
  • For legitimate legal, compliance, or personal backup purposes
  • With full awareness of the risks

This tool performs READ-ONLY operations — it never sends messages, reacts,
changes your presence, or triggers notifications.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any
from urllib.parse import urlparse

import aiofiles
import aiohttp

CONNECT_TIMEOUT = 20  # seconds (HTTP — should respond in 2-5s)
DISCORD_API = "https://discord.com/api/v9"
CHANNEL_TYPES = {
    0: "text", 1: "dm", 2: "voice", 3: "group", 4: "category",
    5: "news", 10: "news_thread", 11: "public_thread", 12: "private_thread",
    13: "stage_voice", 14: "directory", 15: "forum", 16: "media",
}


class TokenError(Exception):
    pass


class GuildInfo:
    __slots__ = ("id", "name", "icon", "member_count")

    def __init__(self, id: int, name: str, icon: str | None = None, member_count: int | None = None):
        self.id = id
        self.name = name
        self.icon = icon
        self.member_count = member_count


def sanitize_token(raw: str) -> str:
    """Clean token pasted from DevTools (quotes, Bearer prefix, whitespace)."""
    token = raw.strip()
    if (token.startswith('"') and token.endswith('"')) or (token.startswith("'") and token.endswith("'")):
        token = token[1:-1].strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def cdn_url(kind: str, obj_id: str, asset: str | None, ext: str = "png") -> str | None:
    if not asset:
        return None
    base = "https://cdn.discordapp.com"
    if kind == "avatar":
        return f"{base}/avatars/{obj_id}/{asset}.{ext}"
    if kind == "icon":
        return f"{base}/icons/{obj_id}/{asset}.{ext}"
    if kind == "banner":
        return f"{base}/banners/{obj_id}/{asset}.{ext}"
    return None


# ── HTTP API (no websocket — fast & reliable) ───────────────────────────────

class DiscordHTTP:
    """Direct REST API client — avoids websocket hangs entirely."""

    def __init__(self, token: str):
        self.token = token
        self._session: aiohttp.ClientSession | None = None

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": self.token,
            "Content-Type": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }

    async def _session_get(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self._headers())
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    async def request(self, method: str, path: str, **kwargs) -> Any:
        session = await self._session_get()
        url = f"{DISCORD_API}{path}"
        for attempt in range(5):
            async with session.request(method, url, **kwargs) as resp:
                if resp.status == 401:
                    raise TokenError("Invalid or expired token. Get a fresh one from Local Storage.")
                if resp.status == 403:
                    raise PermissionError(f"No access: {path}")
                if resp.status == 429:
                    wait = float(resp.headers.get("Retry-After", 2))
                    await asyncio.sleep(wait)
                    continue
                if resp.status == 404:
                    return None
                if resp.status >= 400:
                    text = await resp.text()
                    raise RuntimeError(f"Discord API {resp.status}: {text[:200]}")
                if resp.status == 204:
                    return None
                return await resp.json()
        raise RuntimeError("Rate limited too many times")

    async def get_me(self) -> dict:
        return await self.request("GET", "/users/@me")

    async def get_guilds(self) -> list[dict]:
        return await self.request("GET", "/users/@me/guilds")

    async def get_guild(self, guild_id: int) -> dict:
        return await self.request("GET", f"/guilds/{guild_id}?with_counts=true")

    async def get_channels(self, guild_id: int) -> list[dict]:
        return await self.request("GET", f"/guilds/{guild_id}/channels")

    async def get_roles(self, guild_id: int) -> list[dict]:
        return await self.request("GET", f"/guilds/{guild_id}/roles")

    async def get_members(self, guild_id: int) -> list[dict]:
        members = []
        after = "0"
        while True:
            batch = await self.request(
                "GET", f"/guilds/{guild_id}/members",
                params={"limit": 1000, "after": after},
            )
            if not batch:
                break
            members.extend(batch)
            if len(batch) < 1000:
                break
            after = batch[-1]["user"]["id"]
            await asyncio.sleep(DELAY_BETWEEN_MEMBER_BATCHES)
        return members

    async def get_messages(
        self,
        channel_id: int,
        before: str | None = None,
        after: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        params: dict[str, Any] = {"limit": limit}
        if before:
            params["before"] = before
        if after:
            params["after"] = after
        result = await self.request("GET", f"/channels/{channel_id}/messages", params=params)
        return result or []


def serialize_api_user(user: dict, member: dict | None = None, roles_map: dict | None = None) -> dict:
    uid = user["id"]
    avatar = user.get("avatar")
    ext = "gif" if avatar and avatar.startswith("a_") else "png"
    profile: dict[str, Any] = {
        "id": uid,
        "username": user.get("username", "unknown"),
        "display_name": user.get("global_name") or user.get("username", "unknown"),
        "discriminator": user.get("discriminator", "0"),
        "avatar_url": cdn_url("avatar", uid, avatar, ext),
        "bot": user.get("bot", False),
    }
    if member:
        role_ids = member.get("roles", [])
        roles = []
        if roles_map:
            for rid in role_ids:
                if rid in roles_map and roles_map[rid]["name"] != "@everyone":
                    r = roles_map[rid]
                    roles.append({
                        "id": rid, "name": r["name"], "color": r.get("color", 0),
                        "position": r.get("position", 0),
                    })
            roles.sort(key=lambda r: r["position"], reverse=True)
        profile.update({
            "nick": member.get("nick"),
            "joined_at": member.get("joined_at"),
            "roles": roles,
            "premium_since": member.get("premium_since"),
        })
    return profile


def serialize_api_message(msg: dict) -> dict:
    author = serialize_api_user(msg.get("author", {}))
    ref = msg.get("message_reference")
    reply_to = None
    if ref and ref.get("message_id"):
        reply_to = {"id": str(ref["message_id"]), "channel_id": str(ref.get("channel_id", ""))}

    attachments = []
    for att in msg.get("attachments", []):
        attachments.append({
            "id": str(att["id"]), "filename": att.get("filename"),
            "url": att.get("url"), "proxy_url": att.get("proxy_url"),
            "size": att.get("size"), "content_type": att.get("content_type"),
            "width": att.get("width"), "height": att.get("height"), "local_path": None,
        })

    embeds = []
    for emb in msg.get("embeds", []):
        embeds.append({
            "title": emb.get("title"), "description": emb.get("description"),
            "url": emb.get("url"), "color": emb.get("color"),
            "timestamp": emb.get("timestamp"),
            "author": emb.get("author"), "footer": emb.get("footer"),
            "image": emb.get("image", {}).get("url") if emb.get("image") else None,
            "thumbnail": emb.get("thumbnail", {}).get("url") if emb.get("thumbnail") else None,
            "fields": emb.get("fields", []),
        })

    reactions = []
    for r in msg.get("reactions", []):
        emoji = r.get("emoji", {})
        reactions.append({
            "emoji": emoji.get("name") or str(emoji.get("id", "")),
            "count": r.get("count", 0),
            "animated": emoji.get("animated", False),
        })

    return {
        "id": str(msg["id"]),
        "channel_id": str(msg.get("channel_id", "")),
        "author": author,
        "content": msg.get("content", ""),
        "created_at": msg.get("timestamp"),
        "edited_at": msg.get("edited_at"),
        "pinned": msg.get("pinned", False),
        "type": str(msg.get("type", 0)),
        "reply_to": reply_to,
        "attachments": attachments,
        "embeds": embeds,
        "reactions": reactions,
        "mentions": [serialize_api_user(u) for u in msg.get("mentions", [])],
        "stickers": [],
    }


class HttpServerExporter:
    """Archives a server using REST API only — no websocket."""

    def __init__(self, api: DiscordHTTP, guild_id: int, base_dir: Path, log_fn, progress_fn):
        self.api = api
        self.guild_id = guild_id
        self.base_dir = base_dir / str(guild_id)
        self.log = log_fn
        self.progress = progress_fn
        self.links: list[dict] = []
        self.collected_users: dict[str, dict] = {}
        self.existing_link_keys: set[str] = set()
        self.new_links: list[dict] = []
        self.touched_users: set[str] = set()
        self.is_update = False
        self.stats = {"new_messages": 0, "updated_channels": 0, "skipped_channels": 0}
        self._download_sem = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)
        self._dl_session: aiohttp.ClientSession | None = None

    def _read_json_file(self, path: Path) -> dict | list | None:
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def _load_existing_state(self):
        """Load prior archive data so we only fetch what's new."""
        self.is_update = True
        self.log("📂 Existing archive found — update mode (new content only)")

        names = self._read_json_file(self.base_dir / "usernames.json")
        if names and isinstance(names, dict):
            for u in names.get("users", []):
                uid = str(u.get("id", ""))
                if uid:
                    self.collected_users[uid] = {
                        "id": uid,
                        "username": u.get("username", "unknown"),
                        "display_name": u.get("display_name") or u.get("username", "unknown"),
                        "avatar_url": u.get("avatar_url"),
                        "message_count": u.get("message_count", 0),
                        "channels": set(u.get("channels", [])),
                    }

        links_path = self.base_dir / "links.jsonl"
        if links_path.exists():
            with open(links_path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        link = json.loads(line)
                        self.existing_link_keys.add(
                            f"{link.get('message_id')}:{link.get('url')}"
                        )
                    except json.JSONDecodeError:
                        pass

    def _channel_meta_path(self, channel_id: int | str) -> Path:
        return self.base_dir / "messages" / f"{channel_id}.meta.json"

    def _read_channel_meta(self, channel_id: int | str) -> dict:
        return self._read_json_file(self._channel_meta_path(channel_id)) or {}

    def _save_channel_meta(self, channel_id: int | str, latest_id: str, message_count: int):
        self._write_json(f"messages/{channel_id}.meta.json", {
            "latest_id": str(latest_id),
            "message_count": message_count,
            "updated_at": iso(datetime.now(timezone.utc)),
        })

    def _read_last_jsonl_entry(self, path: Path) -> dict | None:
        """Read the last line of a JSONL file without scanning the whole file."""
        if not path.exists():
            return None
        try:
            size = path.stat().st_size
        except OSError:
            return None
        if size == 0:
            return None

        with open(path, "rb") as f:
            pos = size
            buf = b""
            while pos > 0:
                step = min(16384, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
                parts = buf.split(b"\n")
                for line in reversed(parts):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        return json.loads(line.decode("utf-8"))
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
                buf = parts[0] if parts else b""
        return None

    def _get_latest_message_id(self, channel_id: int | str) -> str | None:
        meta = self._read_channel_meta(channel_id)
        if meta.get("latest_id"):
            return str(meta["latest_id"])

        path = self.base_dir / "messages" / f"{channel_id}.jsonl"
        last = self._read_last_jsonl_entry(path)
        if last and last.get("id"):
            count = meta.get("message_count", 0)
            self._save_channel_meta(channel_id, last["id"], count)
            return str(last["id"])
        return None

    def _filter_newer_messages(self, msgs: list[dict], after_id: str) -> list[dict]:
        """Keep only messages newer than after_id (snowflake comparison)."""
        try:
            cutoff = int(after_id)
        except (TypeError, ValueError):
            return msgs
        return [m for m in msgs if int(m.get("id", 0)) > cutoff]

    async def _fetch_all_messages(self, channel_id: int) -> list[dict]:
        all_msgs: list[dict] = []
        before = None
        while True:
            batch = await self.api.get_messages(channel_id, before=before, limit=100)
            if not batch:
                break
            all_msgs.extend(batch)
            before = batch[-1]["id"]
            if len(batch) < 100:
                break
            if len(all_msgs) % MESSAGE_BATCH_SIZE == 0:
                await asyncio.sleep(DELAY_BETWEEN_MESSAGE_BATCHES)
        return all_msgs

    async def _fetch_new_messages(self, channel_id: int, after_id: str) -> list[dict]:
        all_new: list[dict] = []
        after = after_id
        seen: set[str] = set()
        for _ in range(200):  # safety cap
            batch = await self.api.get_messages(channel_id, after=after, limit=100)
            if not batch:
                break
            batch = self._filter_newer_messages(batch, after_id)
            if not batch:
                break
            for msg in batch:
                mid = str(msg.get("id", ""))
                if mid and mid not in seen:
                    seen.add(mid)
                    all_new.append(msg)
            if len(batch) < 100:
                break
            after = batch[-1]["id"]
            await asyncio.sleep(DELAY_BETWEEN_MESSAGE_BATCHES)
        return all_new

    async def _process_and_write_message(
        self, msg: dict, channel_id: str, f,
    ) -> bool:
        data = serialize_api_message(msg)
        mid = str(data["id"])

        self._track_user(data.get("author"), channel_id)
        if data.get("author", {}).get("id"):
            self.touched_users.add(str(data["author"]["id"]))
        for mentioned in data.get("mentions", []):
            self._track_user(mentioned, channel_id)

        for att in data["attachments"]:
            att["local_path"] = await self.download_media(att["url"])
        for embed in data["embeds"]:
            for key in ("image", "thumbnail"):
                if embed.get(key):
                    embed[f"{key}_local"] = await self.download_media(embed[key])

        for url in extract_urls(data.get("content", "")):
            key = f"{data['id']}:{url}"
            if key not in self.existing_link_keys:
                self.existing_link_keys.add(key)
                link = {
                    "url": url, "channel_id": channel_id,
                    "message_id": data["id"],
                    "author_id": data["author"]["id"] if data["author"] else "",
                }
                self.links.append(link)
                self.new_links.append(link)

        await f.write(json.dumps(data, ensure_ascii=False) + "\n")
        return True

    def _track_user(self, author: dict | None, channel_id: str):
        """Record a username seen in message history."""
        if not author or not author.get("id"):
            return
        uid = str(author["id"])
        if uid not in self.collected_users:
            self.collected_users[uid] = {
                "id": uid,
                "username": author.get("username", "unknown"),
                "display_name": author.get("display_name") or author.get("username", "unknown"),
                "avatar_url": author.get("avatar_url"),
                "message_count": 0,
                "channels": set(),
            }
        self.collected_users[uid]["message_count"] += 1
        self.collected_users[uid]["channels"].add(str(channel_id))

    async def _dl_session_get(self) -> aiohttp.ClientSession:
        if self._dl_session is None or self._dl_session.closed:
            self._dl_session = aiohttp.ClientSession(
                headers={"User-Agent": "ChromaCreep/1.0 (local archiver)"}
            )
        return self._dl_session

    async def close(self):
        if self._dl_session and not self._dl_session.closed:
            await self._dl_session.close()

    def _ensure_dirs(self):
        for sub in ("profiles", "messages", "media", "threads"):
            (self.base_dir / sub).mkdir(parents=True, exist_ok=True)

    def _write_json(self, rel_path: str, data: Any):
        path = self.base_dir / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _track_name_change(self, new_name: str, existing: dict) -> dict:
        """Detect and record server name changes across archive runs."""
        history = self._read_json_file(self.base_dir / "name_history.json") or {}
        changes: list[dict] = list(history.get("changes", []))
        all_names: list[str] = list(history.get("all_names", []))
        old_name = existing.get("name")

        if not all_names and new_name:
            all_names.append(new_name)
            if not changes:
                changes.append({
                    "from": None,
                    "to": new_name,
                    "detected_at": existing.get("first_exported_at") or iso(datetime.now(timezone.utc)),
                    "note": "initial",
                })

        if old_name and old_name != new_name:
            entry = {
                "from": old_name,
                "to": new_name,
                "detected_at": iso(datetime.now(timezone.utc)),
            }
            changes.append(entry)
            if new_name not in all_names:
                all_names.append(new_name)
            self.log(f"⚠ Server renamed: \"{old_name}\" → \"{new_name}\"")

        elif not old_name and new_name and new_name not in all_names:
            all_names.append(new_name)

        updated = {
            "server_id": str(self.guild_id),
            "current_name": new_name,
            "changes": changes,
            "all_names": all_names,
            "change_count": max(0, len(changes) - (1 if changes and changes[0].get("note") == "initial" else 0)),
            "last_checked_at": iso(datetime.now(timezone.utc)),
        }
        self._write_json("name_history.json", updated)
        return updated

    async def download_media(self, url: str, subfolder: str = "media") -> str | None:
        if not url:
            return None
        async with self._download_sem:
            try:
                session = await self._dl_session_get()
                async with session.get(url) as resp:
                    if resp.status != 200:
                        return None
                    content = await resp.read()
                    ext = Path(urlparse(url).path).suffix or ".bin"
                    if len(ext) > 6:
                        ext = ".bin"
                    digest = hashlib.sha256(content).hexdigest()[:16]
                    fname = f"{digest}{ext}"
                    dest = self.base_dir / subfolder / fname
                    if not dest.exists():
                        async with aiofiles.open(dest, "wb") as f:
                            await f.write(content)
                        await asyncio.sleep(DELAY_BETWEEN_MEDIA_DOWNLOADS)
                    return f"{subfolder}/{fname}"
            except Exception as e:
                self.log(f"  ⚠ Media download failed: {e}")
                return None

    async def export_server_meta(self, guild: dict, roles: list[dict]):
        action = "Updating" if self.is_update else "Exporting"
        self.log(f"{action} server metadata: {guild['name']}")
        gid = str(guild["id"])
        existing = self._read_json_file(self.base_dir / "server.json") or {}
        icon_url = cdn_url("icon", gid, guild.get("icon"))
        banner_url = cdn_url("banner", gid, guild.get("banner"))
        icon_local = existing.get("icon_local")
        banner_local = existing.get("banner_local")
        if icon_url and not icon_local:
            icon_local = await self.download_media(icon_url)
        if banner_url and not banner_local:
            banner_local = await self.download_media(banner_url)

        new_name = guild["name"]
        name_history = self._track_name_change(new_name, existing)

        self._write_json("server.json", {
            "id": gid, "name": new_name,
            "description": guild.get("description"),
            "icon_url": icon_url, "icon_local": icon_local,
            "banner_url": banner_url, "banner_local": banner_local,
            "member_count": guild.get("approximate_member_count") or guild.get("member_count"),
            "created_at": None,
            "owner_id": guild.get("owner_id"),
            "roles": sorted([
                {"id": str(r["id"]), "name": r["name"], "color": r.get("color", 0),
                 "position": r.get("position", 0), "hoist": r.get("hoist", False),
                 "mentionable": r.get("mentionable", False)}
                for r in roles
            ], key=lambda r: r["position"], reverse=True),
            "exported_at": iso(datetime.now(timezone.utc)),
            "last_updated_at": iso(datetime.now(timezone.utc)),
            "first_exported_at": existing.get("first_exported_at") or existing.get("exported_at") or iso(datetime.now(timezone.utc)),
            "previous_name": existing.get("name") if existing.get("name") != new_name else existing.get("previous_name"),
            "name_change_count": name_history.get("change_count", 0),
            "all_names": name_history.get("all_names", [new_name]),
        })

    async def export_channels(self, channels: list[dict]):
        self.log("Exporting channels & categories…")
        entries = []
        for ch in channels:
            entries.append({
                "id": str(ch["id"]), "name": ch.get("name", "unnamed"),
                "type": CHANNEL_TYPES.get(ch.get("type", 0), str(ch.get("type", 0))),
                "position": ch.get("position", 0),
                "parent_id": str(ch["parent_id"]) if ch.get("parent_id") else None,
                "topic": ch.get("topic"),
                "nsfw": ch.get("nsfw", False),
            })
        self._write_json("channels.json", {"channels": entries})

    async def export_members(self, members: list[dict], roles: list[dict]):
        self.log("Exporting member profiles…")
        roles_map = {str(r["id"]): r for r in roles}
        count = 0
        for member in members:
            profile = serialize_api_user(member["user"], member, roles_map)
            if profile.get("avatar_url"):
                profile["avatar_local"] = await self.download_media(profile["avatar_url"])
            dest = self.base_dir / "profiles" / f"{profile['id']}.json"
            dest.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
            count += 1
            if count % 50 == 0:
                self.log(f"  …{count} members saved")
        self.log(f"  ✓ {count} member profiles saved")

    async def export_messages_channel(self, channel_id: int, ch_name: str):
        out_path = self.base_dir / "messages" / f"{channel_id}.jsonl"
        meta = self._read_channel_meta(channel_id)
        latest_id = meta.get("latest_id") or self._get_latest_message_id(channel_id)
        mode = "a"
        prev_count = meta.get("message_count", 0)

        try:
            if latest_id:
                self.log(f"  Checking #{ch_name}…")
                raw_msgs = await self._fetch_new_messages(channel_id, str(latest_id))
                if not raw_msgs:
                    self.log(f"  ✓ #{ch_name}: up to date ({prev_count} msgs)")
                    self.stats["skipped_channels"] += 1
                    return
                self.stats["updated_channels"] += 1
                self.log(f"  #{ch_name}: found {len(raw_msgs)} new")
            else:
                self.log(f"  Scraping #{ch_name}…")
                raw_msgs = await self._fetch_all_messages(channel_id)
                mode = "w"
                if self.is_update:
                    self.stats["updated_channels"] += 1
        except PermissionError:
            self.log(f"  ⚠ No access to #{ch_name}")
            return
        except Exception as e:
            self.log(f"  ⚠ Error in #{ch_name}: {e}")
            return

        raw_msgs.reverse()
        msg_count = 0
        last_id = str(latest_id) if latest_id else None
        async with aiofiles.open(out_path, mode, encoding="utf-8") as f:
            for msg in raw_msgs:
                if await self._process_and_write_message(msg, str(channel_id), f):
                    msg_count += 1
                    last_id = str(msg.get("id", last_id))
                    if msg_count % 50 == 0:
                        self.progress(f"#{ch_name}: +{msg_count} new")

        total = prev_count + msg_count if mode == "a" else msg_count
        if last_id:
            self._save_channel_meta(channel_id, last_id, total)

        self.stats["new_messages"] += msg_count
        label = f"+{msg_count} new ({total} total)" if latest_id else f"{msg_count} messages"
        self.log(f"  ✓ #{ch_name}: {label}")

    async def export_all_messages(self, channels: list[dict]):
        text_types = {0, 5, 10, 11, 12, 15, 16}
        todo = [ch for ch in channels if ch.get("type") in text_types]
        label = "Updating" if self.is_update else "Exporting"
        self.log(f"{label} messages across {len(todo)} channels…")
        delay = DELAY_BETWEEN_CHANNELS_UPDATE if self.is_update else DELAY_BETWEEN_CHANNELS
        for i, ch in enumerate(todo, 1):
            self.progress(f"Channel {i}/{len(todo)}")
            await self.export_messages_channel(int(ch["id"]), ch.get("name", str(ch["id"])))
            await asyncio.sleep(delay)

    async def export_links(self):
        links_path = self.base_dir / "links.jsonl"
        if self.is_update:
            if not self.new_links:
                return
            async with aiofiles.open(links_path, "a", encoding="utf-8") as f:
                for link in self.new_links:
                    await f.write(json.dumps(link, ensure_ascii=False) + "\n")
            self.log(f"  ✓ {len(self.new_links)} new links saved")
        else:
            async with aiofiles.open(links_path, "w", encoding="utf-8") as f:
                for link in self.links:
                    await f.write(json.dumps(link, ensure_ascii=False) + "\n")
            self.log(f"  ✓ {len(self.links)} links saved")

    def _rebuild_user_counts_from_archive(self):
        """Recount all users from saved messages so counts stay accurate after updates."""
        self.collected_users.clear()
        messages_dir = self.base_dir / "messages"
        if not messages_dir.exists():
            return
        for msg_file in messages_dir.glob("*.jsonl"):
            channel_id = msg_file.stem
            with open(msg_file, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    self._track_user(data.get("author"), channel_id)
                    for mentioned in data.get("mentions", []):
                        self._track_user(mentioned, channel_id)

    async def export_profiles_from_messages(self):
        """Build profile files from users seen in messages (when member list is blocked)."""
        count = 0
        users = self.collected_users.items()
        if self.is_update:
            users = ((uid, info) for uid, info in self.collected_users.items() if uid in self.touched_users)
        for uid, info in users:
            profile = {
                "id": uid,
                "username": info["username"],
                "display_name": info["display_name"],
                "avatar_url": info.get("avatar_url"),
                "message_count": info["message_count"],
                "channels_seen": sorted(info["channels"]),
                "source": "message_history",
            }
            dest = self.base_dir / "profiles" / f"{uid}.json"
            dest.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
            count += 1
        if count:
            self.log(f"  ✓ {count} user profiles built from message history")

    async def export_username_list(self):
        """Save a deduplicated username list — key output for case files."""
        if self.is_update:
            self.log("  Updating username list (incremental)…")
        else:
            self.log("  Building username list from all messages…")
            self._rebuild_user_counts_from_archive()
        users = sorted(
            self.collected_users.values(),
            key=lambda u: (-u["message_count"], u["display_name"].lower()),
        )
        export_users = []
        for u in users:
            export_users.append({
                "id": u["id"],
                "username": u["username"],
                "display_name": u["display_name"],
                "message_count": u["message_count"],
                "channels": sorted(u["channels"]),
            })

        self._write_json("usernames.json", {
            "count": len(export_users),
            "exported_at": iso(datetime.now(timezone.utc)),
            "note": "Built from all scraped message history",
            "users": export_users,
        })

        txt_lines = [
            f"{u['display_name']} (@{u['username']}) — {u['message_count']} messages"
            for u in export_users
        ]
        (self.base_dir / "usernames.txt").write_text(
            "\n".join(txt_lines), encoding="utf-8"
        )
        self.log(f"  ✓ {len(export_users)} unique usernames saved → usernames.txt")

    async def _safe_fetch(self, label: str, coro):
        """Run an API call; log and return None on failure instead of crashing."""
        try:
            return await coro
        except PermissionError:
            self.log(f"  ⚠ No access to {label} — skipping")
            return None
        except Exception as e:
            self.log(f"  ⚠ {label} failed: {e} — skipping")
            return None

    def _bootstrap_channel_meta(self):
        """One-time: cache last message ID per channel so updates don't scan huge files."""
        messages_dir = self.base_dir / "messages"
        if not messages_dir.exists():
            return
        built = 0
        for msg_file in messages_dir.glob("*.jsonl"):
            cid = msg_file.stem
            if self._channel_meta_path(cid).exists():
                continue
            last = self._read_last_jsonl_entry(msg_file)
            if last and last.get("id"):
                self._save_channel_meta(cid, last["id"], 0)
                built += 1
        if built:
            self.log(f"  ⚡ Indexed {built} channels for fast updates")

    async def run(self):
        self._ensure_dirs()
        if (self.base_dir / "server.json").exists():
            self._load_existing_state()
            self._bootstrap_channel_meta()

        guild = await self._safe_fetch(
            "server info",
            self.api.get_guild(self.guild_id),
        ) or {"id": self.guild_id, "name": str(self.guild_id)}

        roles = await self._safe_fetch("roles", self.api.get_roles(self.guild_id)) or []
        channels = await self._safe_fetch("channels", self.api.get_channels(self.guild_id)) or []
        members = await self._safe_fetch("member list", self.api.get_members(self.guild_id))

        await self.export_server_meta(guild, roles)
        if channels:
            await self.export_channels(channels)
        else:
            self.log("  ⚠ No channels exported")

        if members and not self.is_update:
            await self.export_members(members, roles)
        elif self.is_update:
            self.log("  ⏩ Skipping member list (update mode — much faster)")
        else:
            self.log("  ⚠ Member list blocked — usernames will be built from messages")

        if channels:
            await self.export_all_messages(channels)
        else:
            self.log("  ⚠ No messages exported (no channel access)")

        await self.export_profiles_from_messages()
        await self.export_username_list()
        await self.export_links()
        await self.close()
        if self.is_update:
            self.log(
                f"✅ Update complete → {self.stats['new_messages']} new messages, "
                f"{self.stats['updated_channels']} channels checked, "
                f"{self.stats['skipped_channels']} already up to date"
            )
        else:
            self.log(f"✅ Export complete → {self.base_dir}")
        self.log(f"   Username list: {self.base_dir / 'usernames.txt'}")


# ── Paths ────────────────────────────────────────────────────────────────────
ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"

# ── Stealth / safety settings (read-only, low footprint) ─────────────────────
DELAY_BETWEEN_CHANNELS = 1.5       # seconds (full scrape)
DELAY_BETWEEN_CHANNELS_UPDATE = 0.3  # seconds (update mode)
DELAY_BETWEEN_MESSAGE_BATCHES = 0.8
DELAY_BETWEEN_MEMBER_BATCHES = 1.0
DELAY_BETWEEN_MEDIA_DOWNLOADS = 0.5
MESSAGE_BATCH_SIZE = 100
MAX_CONCURRENT_DOWNLOADS = 2


# ── Helpers ───────────────────────────────────────────────────────────────────

def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def safe_filename(name: str, max_len: int = 80) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return name[:max_len].strip() or "unnamed"


def extract_urls(text: str) -> list[str]:
    if not text:
        return []
    return re.findall(r"https?://[^\s<>\"']+", text)


# ── GUI ───────────────────────────────────────────────────────────────────────

class ChromaCreepGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Chroma Creep — Discord Archiver")
        self.root.geometry("900x700")
        self.root.minsize(700, 500)
        self.root.configure(bg="#1e1f22")

        self.api: DiscordHTTP | None = None
        self.token: str = ""
        self.guilds: list[GuildInfo] = []
        self.guild_vars: dict[int, tk.BooleanVar] = {}
        self.connected = False
        self._connecting = False
        self.output_dir = DATA_DIR

        self._build_ui()
        self._show_tos_warning()

    def _show_tos_warning(self):
        messagebox.showwarning(
            "⚠ Discord ToS Warning",
            "Using a user token to automate Discord violates Discord's Terms of Service.\n\n"
            "• Your account MAY be permanently banned\n"
            "• Only archive servers you own or have written authorization for\n"
            "• This tool is READ-ONLY — it never sends messages or changes your status visibly\n\n"
            "By continuing, you accept full responsibility."
        )

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#1e1f22")
        style.configure("TLabel", background="#1e1f22", foreground="#dbdee1", font=("Segoe UI", 10))
        style.configure("Header.TLabel", font=("Segoe UI", 14, "bold"), foreground="#ffffff")
        style.configure("TButton", font=("Segoe UI", 10))
        style.configure("TCheckbutton", background="#2b2d31", foreground="#dbdee1")

        main = ttk.Frame(self.root, padding=16)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="Chroma Creep", style="Header.TLabel").pack(anchor=tk.W)
        ttk.Label(main, text="Read-only Discord server archiver — for authorized use only").pack(anchor=tk.W, pady=(0, 12))

        # Token
        token_frame = ttk.Frame(main)
        token_frame.pack(fill=tk.X, pady=4)
        ttk.Label(token_frame, text="Discord Token:").pack(side=tk.LEFT)
        self.token_var = tk.StringVar()
        self.token_entry = ttk.Entry(token_frame, textvariable=self.token_var, show="•", width=60)
        self.token_entry.pack(side=tk.LEFT, padx=8, fill=tk.X, expand=True)
        ttk.Button(token_frame, text="How to get token?", command=self._show_token_help).pack(side=tk.LEFT)

        # Output dir
        dir_frame = ttk.Frame(main)
        dir_frame.pack(fill=tk.X, pady=4)
        ttk.Label(dir_frame, text="Output folder:").pack(side=tk.LEFT)
        self.dir_var = tk.StringVar(value=str(DATA_DIR))
        ttk.Entry(dir_frame, textvariable=self.dir_var, width=50).pack(side=tk.LEFT, padx=8, fill=tk.X, expand=True)
        ttk.Button(dir_frame, text="Browse…", command=self._browse_dir).pack(side=tk.LEFT)

        # Buttons
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X, pady=8)
        self.connect_btn = ttk.Button(btn_frame, text="Connect & Scan Servers", command=self._connect)
        self.connect_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.scrape_btn = ttk.Button(btn_frame, text="Archive Selected Servers", command=self._scrape, state=tk.DISABLED)
        self.scrape_btn.pack(side=tk.LEFT)
        self.disconnect_btn = ttk.Button(btn_frame, text="Disconnect", command=self._disconnect, state=tk.DISABLED)
        self.disconnect_btn.pack(side=tk.LEFT, padx=8)

        # Server list
        list_frame = ttk.Frame(main)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=8)

        ttk.Label(list_frame, text="Your Servers (select to archive):").pack(anchor=tk.W)
        self.server_canvas = tk.Canvas(list_frame, bg="#2b2d31", highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.server_canvas.yview)
        self.server_inner = ttk.Frame(self.server_canvas)

        self.server_inner.bind("<Configure>",
            lambda e: self.server_canvas.configure(scrollregion=self.server_canvas.bbox("all")))
        self.server_canvas.create_window((0, 0), window=self.server_inner, anchor=tk.NW)
        self.server_canvas.configure(yscrollcommand=scrollbar.set)

        self.server_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Select all/none
        sel_frame = ttk.Frame(main)
        sel_frame.pack(fill=tk.X)
        ttk.Button(sel_frame, text="Select All", command=self._select_all).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(sel_frame, text="Select None", command=self._select_none).pack(side=tk.LEFT)

        # Log
        ttk.Label(main, text="Log:").pack(anchor=tk.W, pady=(8, 0))
        self.log_box = scrolledtext.ScrolledText(main, height=12, bg="#111214", fg="#dbdee1",
                                                  font=("Consolas", 9), insertbackground="#dbdee1")
        self.log_box.pack(fill=tk.BOTH, expand=True, pady=4)

        # Status bar
        self.status_var = tk.StringVar(value="Ready — enter your token and connect")
        ttk.Label(main, textvariable=self.status_var, foreground="#949ba4").pack(anchor=tk.W)

    def _show_token_help(self):
        help_win = tk.Toplevel(self.root)
        help_win.title("How to get your Discord token")
        help_win.geometry("620x520")
        help_win.configure(bg="#1e1f22")

        text = scrolledtext.ScrolledText(help_win, wrap=tk.WORD, bg="#2b2d31", fg="#dbdee1",
                                         font=("Segoe UI", 10), padx=12, pady=12)
        text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        text.insert(tk.END, """HOW TO GET YOUR DISCORD TOKEN
(The old Console paste method is BROKEN — use these instead)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

METHOD 1 — NO CODE NEEDED (best option)

1. Open Chrome or Edge
2. Go to: https://discord.com/app
3. Log in

4. Open Developer Tools:
   • Right-click anywhere → "Inspect"
   • OR press Ctrl + Shift + I

5. Click the "Application" tab at the top
   (If you don't see it, click the >> arrows to find it)

6. On the LEFT sidebar, expand "Local Storage"
7. Click "https://discord.com"

8. On the RIGHT, you'll see a list of keys.
   Look for one called "token"

9. Double-click the token VALUE (long string in quotes)
   Copy it — remove the quote marks at the start and end

10. Paste into Chroma Creep

   Can't see "token"? Click the phone/tablet icon
   (top-left of DevTools, says "Toggle device toolbar")
   then refresh the page (Ctrl+R) and check again.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

METHOD 2 — Network tab (also no code)

1. Open https://discord.com/app and log in
2. Open DevTools (right-click → Inspect)
3. Click "Network" tab
4. In the filter box, type:  @me
5. Click on ANY server in Discord (open a channel)
6. A new line appears in the list — click it
7. On the right, click "Headers"
8. Scroll down to "Request Headers"
9. Find "authorization" — copy the long string
   (Do NOT include the word "authorization", just the token)
10. Paste into Chroma Creep

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

METHOD 3 — Console (only if Methods 1 & 2 fail)

1. In Console tab, type:  allow pasting   then Enter
2. Paste this instead of the old broken line:

const iframe = document.createElement('iframe');
document.body.appendChild(iframe);
console.log(JSON.parse(iframe.contentWindow.localStorage.token));
iframe.remove();

3. Your token prints in the console — copy it (no quotes)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

TIPS:
• Use Discord in the BROWSER, not the desktop app
• Your token is like a password — never share it
• Method 1 (Application tab) works even when Console scripts fail
""")
        text.config(state=tk.DISABLED)
        ttk.Button(help_win, text="Close", command=help_win.destroy).pack(pady=8)

    def _browse_dir(self):
        path = filedialog.askdirectory(initialdir=self.dir_var.get())
        if path:
            self.dir_var.set(path)

    def _log(self, msg: str):
        def _append():
            self.log_box.insert(tk.END, msg + "\n")
            self.log_box.see(tk.END)
        self.root.after(0, _append)

    def _progress(self, msg: str):
        self.root.after(0, lambda: self.status_var.set(msg))

    def _select_all(self):
        for var in self.guild_vars.values():
            var.set(True)

    def _select_none(self):
        for var in self.guild_vars.values():
            var.set(False)

    def _clear_server_list(self):
        for w in self.server_inner.winfo_children():
            w.destroy()
        self.guild_vars.clear()

    def _populate_servers(self, guilds: list[GuildInfo]):
        self._clear_server_list()
        for guild in sorted(guilds, key=lambda g: g.name.lower()):
            var = tk.BooleanVar(value=False)
            self.guild_vars[guild.id] = var
            members = guild.member_count if guild.member_count is not None else "?"
            frame = tk.Frame(self.server_inner, bg="#2b2d31", pady=2)
            cb = tk.Checkbutton(frame, text=f"{guild.name}  ({members} members)", variable=var,
                                bg="#2b2d31", fg="#dbdee1", selectcolor="#1e1f22",
                                activebackground="#2b2d31", activeforeground="#ffffff",
                                font=("Segoe UI", 10), anchor=tk.W)
            cb.pack(fill=tk.X, padx=8)
            frame.pack(fill=tk.X)

    def _connect_failed(self, title: str, message: str):
        self._log(f"❌ {title}: {message}")
        self.status_var.set("Connection failed")
        self.connect_btn.config(state=tk.NORMAL)
        messagebox.showerror(title, message)

    def _connect_timeout_watchdog(self):
        if self._connecting and not self.connected:
            self._connecting = False
            self._connect_failed(
                "Timed out",
                f"Discord did not respond within {CONNECT_TIMEOUT} seconds.\n"
                "Check your internet and try again."
            )

    def _connect(self):
        token = sanitize_token(self.token_var.get())
        if not token:
            messagebox.showerror("Error", "Please enter your Discord token.")
            return
        if "." not in token or len(token) < 50:
            messagebox.showerror(
                "Token looks wrong",
                "Token format looks incorrect.\n\n"
                "Copy from Application → Local Storage → token\n"
                "Remove the quote marks at the start and end."
            )
            return

        self.token_var.set(token)
        self.token = token
        self.connect_btn.config(state=tk.DISABLED)
        self._connecting = True
        self.connected = False
        self._log("Connecting via HTTP (fast mode, no websocket)…")
        self.status_var.set("Connecting to Discord…")

        watchdog = threading.Timer(CONNECT_TIMEOUT, self._connect_timeout_watchdog)
        watchdog.daemon = True
        watchdog.start()

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def do_connect():
                api = DiscordHTTP(token)
                me = await api.get_me()
                raw_guilds = await api.get_guilds()
                guilds = [
                    GuildInfo(
                        id=int(g["id"]),
                        name=g.get("name", "Unknown"),
                        icon=g.get("icon"),
                    )
                    for g in raw_guilds
                ]
                await api.close()
                return me, guilds

            try:
                me, guilds = loop.run_until_complete(
                    asyncio.wait_for(do_connect(), timeout=CONNECT_TIMEOUT)
                )
                watchdog.cancel()
                self._connecting = False
                self.guilds = guilds
                username = me.get("global_name") or me.get("username", "user")
                self._log(f"✓ Connected as {username}")
                self._log(f"Found {len(guilds)} servers")
                self.root.after(0, lambda: self._populate_servers(guilds))
                self.root.after(0, lambda: self.scrape_btn.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.disconnect_btn.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.status_var.set(
                    f"Connected — {len(guilds)} servers found"
                ))
                self.connected = True
            except asyncio.TimeoutError:
                watchdog.cancel()
                self._connecting = False
                self.root.after(0, lambda: self._connect_failed("Timed out", "Discord API too slow. Try again."))
            except TokenError as e:
                watchdog.cancel()
                self._connecting = False
                self.root.after(0, lambda: self._connect_failed("Invalid Token", str(e)))
            except Exception as e:
                watchdog.cancel()
                self._connecting = False
                self.root.after(0, lambda: self._connect_failed("Error", str(e)))

        threading.Thread(target=run, daemon=True).start()

    def _disconnect(self):
        self.connected = False
        self._connecting = False
        self.token = ""
        self.scrape_btn.config(state=tk.DISABLED)
        self.disconnect_btn.config(state=tk.DISABLED)
        self.connect_btn.config(state=tk.NORMAL)
        self._clear_server_list()
        self._log("Disconnected.")
        self.status_var.set("Disconnected")

    def _scrape(self):
        selected = [gid for gid, var in self.guild_vars.items() if var.get()]
        if not selected:
            messagebox.showinfo("No Selection", "Select at least one server to archive.")
            return

        output = Path(self.dir_var.get())
        output.mkdir(parents=True, exist_ok=True)
        token = sanitize_token(self.token_var.get())

        self.scrape_btn.config(state=tk.DISABLED)
        self._log(f"\nStarting archive of {len(selected)} server(s)…")
        self.status_var.set("Archiving…")

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def do_archive():
                api = DiscordHTTP(token)
                try:
                    for gid in selected:
                        name = next((g.name for g in self.guilds if g.id == gid), str(gid))
                        self._log(f"\n── Archiving: {name} ({gid}) ──")
                        exporter = HttpServerExporter(api, gid, output, self._log, self._progress)
                        await exporter.run()
                    self._log("\n🏁 All selected servers archived.")
                    return True
                finally:
                    await api.close()

            try:
                success = loop.run_until_complete(do_archive())
                self.root.after(0, lambda: self.scrape_btn.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.status_var.set("Archive complete!"))
                if success:
                    self.root.after(0, lambda: messagebox.showinfo(
                        "Complete",
                        f"Archive saved to:\n{output}\n\nRun 'python app.py' to view."
                    ))
            except TokenError as e:
                self._log(f"❌ Token error: {e}")
                self.root.after(0, lambda: self.scrape_btn.config(state=tk.NORMAL))
            except Exception as e:
                self._log(f"❌ Error: {e}")
                self.root.after(0, lambda: self.scrape_btn.config(state=tk.NORMAL))

        threading.Thread(target=run, daemon=True).start()

    def run(self):
        self.root.mainloop()


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    app = ChromaCreepGUI()
    app.run()
