"""Local, Windows user-scoped binding for the one authorized Feishu group."""

from __future__ import annotations

import ctypes
import getpass
import json
import os
import re
import sys
import tempfile
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from .paper import GROUP

HOOK = re.compile(
    r"https://open\.feishu\.cn/open-apis/bot/v2/hook/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
FILENAME = "investment-group.dpapi"


@dataclass(frozen=True, repr=False)
class Binding:
    url: str
    secret: str = ""

    def __post_init__(self):
        if not HOOK.fullmatch(self.url) or (self.secret and not re.fullmatch(r"[!-~]{1,256}", self.secret)):
            raise ValueError("请核对指定群的飞书自定义机器人地址和签名设置。")


def directory():
    return Path(os.environ["LOCALAPPDATA"]) / "QuantRadar2" / "after-close"


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, *, protect: bool):
    """Use current-user DPAPI. No machine scope, prompts or plaintext temp files."""
    if os.name != "nt":
        raise OSError("凭据只在 Windows 当前用户下可用。")
    crypto = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypto.CryptProtectData if protect else crypto.CryptUnprotectData
    ptr = ctypes.POINTER(Blob)
    fn.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    src, dst = Blob(len(data), buf), Blob()
    try:
        if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
            raise OSError("当前 Windows 用户无法处理机器人凭据。")
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.memset(buf, 0, len(data))
        if dst.data:
            ctypes.memset(dst.data, 0, dst.size)
            kernel.LocalFree(dst.data)


def save(folder, binding):
    folder.mkdir(exist_ok=True, parents=True)
    raw = json.dumps([GROUP, binding.url, binding.secret]).encode()
    sealed = _dpapi(raw, protect=True)
    if _dpapi(sealed, protect=False) != raw:
        raise OSError("凭据加密校验失败。")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as dest:
        dest.write(sealed)
    Path(dest.name).replace(folder / FILENAME)


def load(folder):
    group, url, secret = json.loads(_dpapi((folder / FILENAME).read_bytes(), protect=False))
    if group != GROUP:
        raise ValueError("机器人接收群不匹配。")
    return Binding(url, secret)


def bind():
    if not sys.stdin.isatty() or sys.stdin is not sys.__stdin__:
        raise ValueError("请在本机交互式控制台中绑定。")
    print(f"仅为「{GROUP}」保存群机器人配置，本操作不会发送消息。", flush=True)
    url = getpass.getpass("Webhook > ").strip()
    secret = getpass.getpass("签名密钥（未启用时直接回车）> ").strip()
    save(directory(), Binding(url, secret))
    load(directory())
    print(f"已加密保存并验证「{GROUP}」的本机绑定。")


if __name__ == "__main__":
    try:
        bind()
    except (ValueError, OSError, EOFError):
        sys.exit("绑定未完成，请在本机核对机器人地址及 Windows 用户。")
