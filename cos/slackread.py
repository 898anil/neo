"""Reading Slack for an agent: the channel (or DM) its request came from, with its threads and shared files.

An agent runs `neo-slack` (deploy/linux/neo-slack) with its run's token. It reads only the
conversation the run started from, through neo's bot. Broader access is through Claude's Slack connector.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Optional

TOKEN: Optional[str] = None  # set by app.py
MAX_MESSAGES = 300
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # neo-slack upload (a rendered video is ~15 MB)
_names: dict[str, str] = {}


def _api(method: str, token: Optional[str] = None, **params) -> dict:
    """A Slack Web API call with the person's own token when given, else neo's bot."""
    token = token or TOKEN
    if not token:
        raise RuntimeError("neo's Slack connection isn't available here")
    url = f"https://slack.com/api/{method}?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    data = json.loads(urllib.request.urlopen(req, timeout=30).read())
    if not data.get("ok"):
        raise RuntimeError(f"Slack said: {data.get('error')}")
    return data


def _name(user: Optional[str]) -> str:
    if not user:
        return "someone"
    if user not in _names:
        try:
            profile = _api("users.info", user=user)["user"].get("profile") or {}
            _names[user] = profile.get("real_name") or profile.get("display_name") or user
        except Exception:  # noqa: BLE001
            _names[user] = user
    return _names[user]


def _message(m: dict) -> dict:
    files = [{"id": f.get("id"), "name": f.get("name") or f.get("title"), "type": f.get("filetype"),
              "size": f.get("size")} for f in m.get("files") or []]
    return {"ts": m.get("ts"), "who": m.get("username") or _name(m.get("user")), "text": m.get("text", ""),
            "replies": m.get("reply_count", 0), "files": files}


def history(channel: str, limit: int = 100, before: Optional[str] = None, token: Optional[str] = None) -> list[dict]:
    """The channel's latest messages, oldest first."""
    data = _api("conversations.history", token, channel=channel, limit=max(1, min(int(limit), MAX_MESSAGES)), latest=before)
    return [_message(m) for m in reversed(data.get("messages") or [])]


def thread(channel: str, ts: str, token: Optional[str] = None) -> list[dict]:
    data = _api("conversations.replies", token, channel=channel, ts=ts, limit=MAX_MESSAGES)
    return [_message(m) for m in data.get("messages") or []]


def search(query: str, token: str, limit: int = 30) -> list[dict]:
    """Slack search with the person's own token (bots can't search): what they could find themselves."""
    data = _api("search.messages", token, query=query, count=max(1, min(int(limit), 100)), sort="timestamp")
    out = []
    for m in (data.get("messages") or {}).get("matches") or []:
        row = _message(m)
        row["channel"] = (m.get("channel") or {}).get("id")
        row["channel_name"] = (m.get("channel") or {}).get("name")
        row["link"] = m.get("permalink")
        out.append(row)
    return out


def find_channel(name: str, token: str) -> Optional[str]:
    """A channel id from a name the person gave (#eng-backend), among channels they're in."""
    name = name.strip().lstrip("#").lower()
    cursor = None
    for _ in range(10):
        data = _api("users.conversations", token, types="public_channel,private_channel", limit=500, cursor=cursor,
                    exclude_archived="true")
        for c in data.get("channels") or []:
            if c.get("name", "").lower() == name:
                return c["id"]
        cursor = (data.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return None
    return None


def file(channel: Optional[str], file_id: str, token: Optional[str] = None, limit: int = MAX_FILE_BYTES, out=None) -> tuple[str, bytes]:
    """(name, bytes) of a file. With neo's bot, only one shared in this conversation; with the person's own
    token, any file Slack lets them open. out: a file to write it to, piece by piece, instead of returning it."""
    info = _api("files.info", token, file=file_id)["file"]
    shared = set(info.get("channels") or []) | set(info.get("groups") or []) | set(info.get("ims") or [])
    shared |= set(((info.get("shares") or {}).get("public") or {}).keys()) | set(((info.get("shares") or {}).get("private") or {}).keys())
    if not token and channel not in shared:
        raise PermissionError("that file wasn't shared in this conversation (say \"connect my slack\" for Claude connector instructions)")
    if int(info.get("size") or 0) > limit:
        raise ValueError(f"that file is over {limit // (1024 * 1024)} MB")
    url = info.get("url_private_download") or info.get("url_private")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token or TOKEN}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        if out is None:
            return info.get("name") or file_id, resp.read(limit + 1)[:limit]
        while limit > 0 and (chunk := resp.read(min(limit, 1 << 20))):
            out.write(chunk)
            limit -= len(chunk)
    return info.get("name") or file_id, b""


def _post(method: str, token: Optional[str] = None, **params) -> dict:
    """A form-encoded Slack Web API POST with neo's bot (or the given token)."""
    token = token or TOKEN
    if not token:
        raise RuntimeError("neo's Slack connection isn't available here")
    body = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(f"https://slack.com/api/{method}", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    data = json.loads(urllib.request.urlopen(req, timeout=30).read())
    if not data.get("ok"):
        raise RuntimeError(f"Slack said: {data.get('error')}")
    return data


def _put_bytes(url: str, data: bytes) -> None:
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Slack's upload server said {resp.status}")


def upload(channel: str, thread_ts: Optional[str], name: str, data: bytes, title: Optional[str] = None) -> dict:
    """Post a file into a conversation (a thread when thread_ts is given) with neo's bot, through Slack's
    external upload flow (what files_upload_v2 does). {"id", "permalink"} of the posted file."""
    if not data:
        raise ValueError("the file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"the file is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    slot = _post("files.getUploadURLExternal", filename=name, length=len(data))
    url, file_id = str(slot.get("upload_url") or ""), slot.get("file_id")
    if not url.startswith("https://files.slack.com/") or not file_id:
        raise RuntimeError("Slack didn't give an upload address")
    _put_bytes(url, data)
    done = _post("files.completeUploadExternal", channel_id=channel, thread_ts=thread_ts or None,
                 files=json.dumps([{"id": file_id, "title": title or name}]))
    posted = (done.get("files") or [{}])[0]
    return {"id": posted.get("id") or file_id, "permalink": posted.get("permalink") or ""}
