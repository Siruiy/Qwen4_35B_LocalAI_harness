# -*- coding: utf-8 -*-
"""Minimal, dependency-free web tools for the local agent.

``web_search`` queries Bing (DuckDuckGo HTML as a fallback) and returns a
compact numbered result list; ``fetch_url`` downloads a public page and
returns cleaned text. Private/loopback targets and non-HTTP schemes are
rejected so the agent cannot probe the local network through this tool.
"""

from __future__ import annotations

import base64
import gzip
import html as html_lib
import ipaddress
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

try:  # the bundled Python has no OS CA store configured; use certifi if present
    import certifi

    SSL_CONTEXT: ssl.SSLContext | None = ssl.create_default_context(cafile=certifi.where())
except Exception:  # noqa: BLE001
    SSL_CONTEXT = None

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MAX_BYTES = 1_500_000
MAX_RESULTS = 8
_TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    text = _TAG_RE.sub(" ", text or "")
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _decode(raw: bytes, content_type: str) -> str:
    charset = "utf-8"
    match = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    if match:
        charset = match.group(1)
    for encoding in (charset, "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def _request(url: str, timeout: float = 12, headers: dict[str, str] | None = None) -> str:
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as response:
        raw = response.read(MAX_BYTES)
        encoding = (response.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding:
            raw = gzip.decompress(raw)
        elif "deflate" in encoding:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return _decode(raw, response.headers.get("Content-Type") or "")


def _validate_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("只允许 http/https 地址")
    host = parsed.hostname
    if not host:
        raise ValueError("URL 缺少主机名")
    if host.lower() in ("localhost",) or host.lower().endswith(".local"):
        raise ValueError("拒绝访问本地地址")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError as exc:
        raise ValueError(f"无法解析主机：{exc}") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (address.is_private or address.is_loopback or address.is_link_local
                or address.is_reserved or address.is_multicast):
            raise ValueError("拒绝访问内网/保留地址")
    return urllib.parse.urlunsplit(parsed)


def _decode_bing_url(href: str) -> str:
    """Bing sometimes wraps results in /ck/a?...&u=a1<base64>."""
    if "bing.com/ck/a" not in href:
        return href
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
    encoded = (query.get("u") or [""])[0]
    if encoded.startswith("a1"):
        try:
            raw = encoded[2:]
            raw += "=" * (-len(raw) % 4)
            return urllib.parse.unquote(base64.urlsafe_b64decode(raw).decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            return href
    return href


def _search_bing(query: str) -> list[dict[str, str]]:
    url = "https://cn.bing.com/search?" + urllib.parse.urlencode(
        {"q": query, "FORM": "BESBTB", "setlang": "zh-Hans"})
    page = _request(url, headers={"Cookie": "SRCHHPGUSR=SRCHLANG=zh-Hans;"})
    results: list[dict[str, str]] = []
    for block in re.findall(r'<li class="b_algo".*?</li>', page, re.S):
        match = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        snippet = re.search(r'<p[^>]*>(.*?)</p>', block, re.S)
        results.append({
            "title": _clean(match.group(2)),
            "url": _decode_bing_url(html_lib.unescape(match.group(1))),
            "snippet": _clean(snippet.group(1)) if snippet else "",
        })
        if len(results) >= MAX_RESULTS:
            break
    return results


def _search_bing_news(query: str) -> list[dict[str, str]]:
    url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    page = _request(url)
    try:
        root = ET.fromstring(page)
    except ET.ParseError:
        return []
    results: list[dict[str, str]] = []
    for item in root.findall(".//item"):
        title = _clean(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        if title and link:
            results.append({"title": title, "url": link,
                            "snippet": _clean(item.findtext("description") or "")})
        if len(results) >= MAX_RESULTS:
            break
    return results


def _search_ddg(query: str) -> list[dict[str, str]]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    page = _request(url)
    links = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    snippets = re.findall(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    results: list[dict[str, str]] = []
    for index, (href, title) in enumerate(links):
        href = html_lib.unescape(href)
        if href.startswith("//"):
            href = "https:" + href
        parsed = urllib.parse.urlsplit(href)
        if parsed.hostname and parsed.hostname.endswith("duckduckgo.com"):
            target = urllib.parse.parse_qs(parsed.query).get("uddg")
            if target:
                href = urllib.parse.unquote(target[0])
        results.append({
            "title": _clean(title),
            "url": href,
            "snippet": _clean(snippets[index]) if index < len(snippets) else "",
        })
        if len(results) >= MAX_RESULTS:
            break
    return results


def web_search(query: str, max_results: int = 5) -> str:
    query = (query or "").strip()
    if not query:
        return "错误：搜索内容为空。"
    if len(query) > 300:
        query = query[:300]
    errors: list[str] = []
    results: list[dict[str, str]] = []
    for engine, fn in (("bing", _search_bing), ("bing-news", _search_bing_news), ("ddg", _search_ddg)):
        try:
            results = fn(query)
        except Exception as exc:  # noqa: BLE001 - report to the model
            errors.append(f"{engine}: {type(exc).__name__}: {exc}"[:160])
            continue
        if results:
            break
    if not results:
        return "搜索失败或没有结果。" + (" " + "; ".join(errors) if errors else "")
    limit = max(1, min(int(max_results or 5), MAX_RESULTS))
    lines = ["以下是实时搜索结果，请优先依据这些内容回答（不要凭记忆否定结果）：", f"搜索：{query}", ""]
    for index, item in enumerate(results[:limit], 1):
        lines.append(f"{index}. {item['title']}")
        lines.append(f"   {item['url']}")
        if item["snippet"]:
            lines.append(f"   {item['snippet'][:300]}")
    return "\n".join(lines)


def fetch_url(url: str, max_chars: int = 6_000) -> str:
    try:
        safe_url = _validate_url(url)
    except ValueError as exc:
        return f"错误：{exc}"
    try:
        page = _request(safe_url)
    except urllib.error.HTTPError as exc:
        return f"抓取失败：HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return f"抓取失败：{type(exc).__name__}: {exc}"[:200]
    page = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page)
    text = _clean(page)
    limit = max(500, min(int(max_chars or 6_000), 20_000))
    if len(text) > limit:
        text = text[:limit] + "\n…（已截断）"
    return f"URL: {safe_url}\n\n{text}"
