"""Telegram Bot 推播（標準庫 urllib）。token 在網址裡，所以任何錯誤訊息都不可以帶網址。"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

API = "https://api.telegram.org/bot{}/{}"
LIMIT = 4000                      # Telegram 單則上限 4096 字


class TelegramError(RuntimeError):
    pass


def _call(token: str, method: str, data: dict | None = None):
    token = (token or "").strip()
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", token):
        raise TelegramError("Bot token 格式不對（應該像 123456:ABC...，從 @BotFather 取得）")
    req = urllib.request.Request(API.format(token, method), data=json.dumps(data or {}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return json.loads(res.read().decode("utf-8"))["result"]
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read().decode("utf-8")).get("description")
        except (ValueError, OSError):
            why = None
        raise TelegramError(f"Telegram 回報錯誤：{why or e.code}") from None
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        raise TelegramError("連不上 Telegram，請確認網路") from None


def chunks(text: str, limit: int = LIMIT) -> list[str]:
    out, cur = [], ""
    for line in text.split("\n"):
        line = line[:limit]
        if cur and len(cur) + 1 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    return out + [cur] if cur else out


def send(token: str, chat_id: str, text: str) -> None:
    if not str(chat_id or "").strip():
        raise TelegramError("還沒填 chat id")
    for part in chunks(text):
        _call(token, "sendMessage", {"chat_id": str(chat_id).strip(), "text": part})


def find_chats(token: str) -> list[tuple[str, str]]:
    """最近跟這個 bot 講過話的對象 [(chat_id, 名稱)]。要先在 Telegram 對 bot 傳任意訊息。"""
    out = {}
    for u in _call(token, "getUpdates"):
        chat = (u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}).get("chat")
        if chat:
            out[str(chat["id"])] = chat.get("title") or chat.get("first_name") or chat.get("username") or "未命名"
    return list(out.items())
