"""HTTP 工具：只用標準庫 urllib（Windows 的 ssl 直接吃系統憑證庫，onefile 打包後也不用帶 certifi）。

- 每個主機有最小請求間隔（避免被證交所 / FinMind 擋）。
- 失敗自動重試（指數退避）；最後一次仍失敗就丟 NetError，由呼叫端決定要不要用快取頂著。
- 請求裡不放任何使用者個資（只有股票代號、日期這類公開查詢參數）。
"""
from __future__ import annotations

import gzip
import http.client
import http.cookiejar
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AlphaScope/0.1"

# 每個主機兩次請求之間至少隔幾秒
_HOST_INTERVAL = {
    "www.twse.com.tw": 2.0,
    "mopsov.twse.com.tw": 1.0,
    "openapi.twse.com.tw": 0.5,
    "www.tpex.org.tw": 0.5,
    "api.finmindtrade.com": 0.4,
    "query1.finance.yahoo.com": 0.25,
    "query2.finance.yahoo.com": 0.25,
}
_last_hit: dict[str, float] = {}
_lock = threading.Lock()


class NetError(RuntimeError):
    pass


# 證交所 / 櫃買的憑證缺 Subject Key Identifier，Python 3.13 起預設的 X509 嚴格格式檢查會直接拒絕。
# 只對這兩個網域關掉「嚴格格式」這一項；憑證鏈與主機名稱照常驗證（等同 Python 3.12 以前的預設）。
_RELAXED_DOMAINS = ("twse.com.tw", "tpex.org.tw")


def ssl_context(host: str) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if any(host == d or host.endswith("." + d) for d in _RELAXED_DOMAINS):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


def _throttle(host: str) -> None:
    gap = _HOST_INTERVAL.get(host, 0.2)
    with _lock:
        now = time.monotonic()
        wait = _last_hit.get(host, 0.0) + gap - now
        _last_hit[host] = max(now, _last_hit.get(host, 0.0) + gap)
    if wait > 0:
        time.sleep(wait)


def _decode(raw: bytes, encoding: str | None) -> bytes:
    if encoding == "gzip":
        return gzip.decompress(raw)
    if encoding == "deflate":
        return zlib.decompress(raw)
    return raw


def get_bytes(url: str, params: dict | None = None, timeout: float = 20.0, retries: int = 2,
              headers: dict | None = None, body: dict | None = None,
              cookies: bool | http.cookiejar.CookieJar = False) -> bytes:
    """body：有給就改用 POST 送 JSON。cookies：同一次請求的轉址過程要記得 cookie（有些網站先發 cookie 再轉址）；
    給 CookieJar 就能跨請求共用。"""
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    host = urllib.parse.urlsplit(url).hostname or ""
    h = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate", "Accept": "*/*"}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    handlers = [urllib.request.HTTPSHandler(context=ssl_context(host))]
    if cookies is not False:                  # 空的 CookieJar 是 falsy，不能只寫 if cookies
        jar = http.cookiejar.CookieJar() if cookies is True else cookies
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    opener = urllib.request.build_opener(*handlers)
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        _throttle(host)
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with opener.open(req, timeout=timeout) as resp:
                return _decode(resp.read(), resp.headers.get("Content-Encoding"))
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (400, 401, 403, 404):
                break            # 參數錯 / 沒權限：重試也沒用
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
        except (http.client.HTTPException, EOFError, zlib.error) as e:
            last_err = e         # 傳到一半斷線（IncompleteRead）或壓縮內容不完整：不是 OSError，要另外接
        if attempt < retries:
            time.sleep(1.5 * (2 ** attempt))
    raise NetError(f"連線失敗：{host}（{last_err}）")


def get_json(url: str, params: dict | None = None, timeout: float = 20.0, retries: int = 2,
             headers: dict | None = None, body: dict | None = None,
             cookies: bool | http.cookiejar.CookieJar = False):
    raw = get_bytes(url, params, timeout, retries, headers, body, cookies)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise NetError(f"回應不是 JSON：{url[:80]}（{e}）") from e
