"""公共 HTTP 小库（纯标准库）：所有脚本共用。

- http_bytes / http_json：带 UA、gzip 解压、简单重试
- stdout_utf8()：Windows 控制台输出兜底，避免 GBK 编码崩溃
- format_json()：统一 JSON 输出格式化，支持 --compact 单行紧凑模式
"""
from __future__ import annotations

import gzip
from http.client import HTTPException
import io
import json
import sys
import time
from urllib.error import HTTPError
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def http_bytes(url: str, params: dict | None = None, headers: dict | None = None,
               cookies: dict | None = None, method: str = "GET", data=None,
               timeout: int = 25, retries: int = 1) -> bytes:
    """GET/POST。params 自动 urlencode 追加；cookies 拼 Cookie 头；失败重试后抛最后一次异常。"""
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    if headers:
        h.update(headers)
    if cookies:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    body = data.encode("utf-8") if isinstance(data, str) else data
    if retries < 0:
        raise ValueError("retries 不能小于 0")
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=h, data=body, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                return raw
        except HTTPError as exc:
            # HTTPError 也是 OSError，先区分永久请求错误与限流、服务端故障。
            if attempt == retries or not (exc.code == 429 or 500 <= exc.code < 600):
                raise
            exc.close()
        except (OSError, HTTPException, EOFError):
            if attempt == retries:
                raise
        # 只有下一次请求确实要发生时才退避。
        time.sleep(1.5 * (attempt + 1))


def http_json(url: str, **kw) -> dict:
    return json.loads(http_bytes(url, **kw).decode("utf-8", "replace"))


def format_json(data, *, compact: bool = False, indent: int | None = 2, allow_nan: bool = True) -> str:
    """Serialize JSON preserving all fields. compact=True emits single-line output without spaces."""
    if compact:
        return json.dumps(data, ensure_ascii=False, indent=None, separators=(",", ":"), allow_nan=allow_nan)
    return json.dumps(data, ensure_ascii=False, indent=indent, allow_nan=allow_nan)


def stdout_utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - 非 Windows 或已重配置时忽略
            pass
