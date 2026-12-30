"""Use the existing Windows user binding and fixed-origin Feishu endpoint."""

import base64
import ctypes
import hmac
import json
import os
import re
import ssl
from ctypes import wintypes
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from . import GROUP, Conflict, cards
from .store import legacy_path

HOOK = re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/"
                  r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True, repr=False)
class Binding:
    url: str
    secret: str

    def __post_init__(self):
        if not HOOK.fullmatch(self.url) or (self.secret and not re.fullmatch(r"[!-~]{1,256}", self.secret)):
            raise ValueError("飞书机器人绑定无效")


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def unprotect(data):
    if os.name != "nt":
        raise OSError("飞书绑定仅在原 Windows 用户下可用")
    decrypt = ctypes.WinDLL("crypt32", use_last_error=True).CryptUnprotectData
    free = ctypes.WinDLL("kernel32").LocalFree
    ptr = ctypes.POINTER(Blob)
    decrypt.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
    decrypt.restype = wintypes.BOOL
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, output = Blob(len(data), buf), Blob()
    try:
        if not decrypt(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
            raise OSError("无法读取当前 Windows 用户的飞书绑定")
        return ctypes.string_at(output.data, output.size)
    finally:
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            free(output.data)


def load_binding():
    path = legacy_path("investment-group.dpapi")
    if path is None:
        raise FileNotFoundError("本机没有飞书绑定")
    group, url, secret = json.loads(unprotect(path.read_bytes()))
    if group != GROUP or not isinstance(url, str) or not isinstance(secret, str):
        raise ValueError("飞书绑定格式或接收群不匹配")
    return Binding(url, secret)


def binding_status():
    try:
        load_binding()
        return dict(bound=True, group_name=GROUP, error=None)
    except FileNotFoundError:
        error = "本机尚未绑定飞书机器人"
    except (OSError, ValueError, TypeError):
        error = "无法读取当前 Windows 用户的飞书绑定"
    return dict(bound=False, group_name=GROUP, error=error)


@dataclass(frozen=True)
class PreparedCard:
    text: str
    preview: dict
    content: dict


def payload(text, secret, timestamp):
    data = {"msg_type": "interactive",
            "card": text.content if isinstance(text, PreparedCard) else cards.interactive(text)}
    if secret:
        key = f"{timestamp}\n{secret}".encode()
        data.update(timestamp=str(timestamp), sign=base64.b64encode(hmac.digest(key, b"", "sha256")).decode())
    return json.dumps(data, ensure_ascii=False).encode()


def validate_card(body, signal=None):
    try:
        preview = cards.layout(body, signal)
        card = PreparedCard(body, preview, cards.interactive(preview))
        # Reserve room for the signature before a delivery attempt exists.
        if len(payload(card, "", 0)) > 19_000:
            raise Conflict("飞书卡片过长，请缩短策略名或内容")
        return card
    except Conflict:
        raise
    except Exception:
        raise Conflict("飞书卡片生成失败，未提交发送") from None


def read_receipt(http_status, raw):
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        return "unknown", None
    if not isinstance(result, dict):
        return "unknown", None
    codes = [result[key] for key in ("code", "StatusCode") if key in result]
    if not codes or any(type(code) is not int for code in codes) or len(set(codes)) != 1:
        return "unknown", None
    if http_status == 200 and codes[0] == 0:
        return "accepted", 0
    if codes[0] and (http_status == 200 or 400 <= http_status < 500):
        return "rejected", codes[0]
    return "unknown", None


def post(binding, body, now):
    raw = payload(body, binding.secret, int(now.timestamp()))
    conn = HTTPSConnection("open.feishu.cn", 443, timeout=12, context=ssl.create_default_context())
    try:
        try:
            conn.connect()
        except (OSError, HTTPException):
            return "unreachable", None
        conn.request("POST", urlsplit(binding.url).path, raw,
                     {"Content-Type": "application/json; charset=utf-8"})
        response = conn.getresponse()
        return read_receipt(response.status, response.read(32768))
    except (OSError, HTTPException):
        return "unknown", None
    finally:
        conn.close()
