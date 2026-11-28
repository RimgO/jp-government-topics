#!/usr/bin/env python3
"""内閣府・内閣官房の公式ページを確認し、地域未来交付金に関する新しい掲載を
docs/data/ のJSONへ反映する。標準ライブラリのみで動く。

検知の方法は3種類（config/sources.json の kind）:
  feed  新着情報のXML。前回までに見た項目にないものを新規とする
  page  HTMLページ。前回までに見たリンク（URLとリンク文字列の組）にないものを新規とする
  file  PDFなど。URLが同じまま差し替えられたことを Last-Modified / Content-Length で検知する

初めて見るページは基準として記録するだけで、新規扱いにしない。
"""
import hashlib
import json
import re
import sys
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
CONFIG = ROOT / "config" / "sources.json"
STATE = ROOT / "state" / "snapshots.json"
JST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; jp-government-topics/1.0; +https://github.com/RimgO/jp-government-topics)"

CATEGORY_RULES = [
    ("採択・交付決定", ("採択", "交付対象事業", "配分")),
    ("募集・申請", ("募集", "申請", "受付")),
    ("制度・要綱", ("要綱", "制度概要", "取扱い", "Q&A")),
    ("地域再生計画", ("地域再生計画",)),
    ("予算", ("予算",)),
    ("会議・戦略", ("会議", "議事", "本部", "戦略")),
]


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def http(url, method="GET"):
    """(headers, body) を返す。失敗時は間隔をあけて3回まで試す。"""
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept-Language": "ja"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.headers, (res.read() if method == "GET" else b"")
        except Exception as exc:  # 通信エラーは種類を問わず再試行する
            last = exc
            time.sleep(2 * (attempt + 1))
    raise last


def decode(headers, body):
    charset = headers.get_content_charset() if headers is not None else None
    if not charset:
        m = re.search(rb"charset=[\"']?([\w-]+)", body[:2000])
        charset = m.group(1).decode("ascii") if m else None
    for cs in (charset, "utf-8", "cp932"):
        if cs:
            try:
                return body.decode(cs)
            except (UnicodeDecodeError, LookupError):
                pass
    return body.decode("utf-8", "replace")


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


def find_date(text):
    """「令和8年11月26日」「2026/11/17」を YYYY-MM-DD にする。見つからなければ空文字。"""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    m = re.search(r"令和(\d+|元)年(\d+)月(\d+)日", t)
    if m:
        year = 2018 + (1 if m.group(1) == "元" else int(m.group(1)))
        return "%04d-%02d-%02d" % (year, int(m.group(2)), int(m.group(3)))
    m = re.search(r"(20\d\d)[/-](\d{1,2})[/-](\d{1,2})", t)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return ""


BLOCK_TAGS = {"tr", "li", "dt", "dd", "p", "h1", "h2", "h3", "h4", "h5", "ul", "ol", "table", "div", "section"}


class LinkParser(HTMLParser):
    """ページ内のリンクを、同じ行・項目にある直前の文字列（回数や日付）とともに集める。"""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.links, self.ctx, self.cur, self.skip = base, [], [], None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "a" and a.get("href"):
            self.cur = {"href": a["href"], "text": []}
        elif tag == "img" and self.cur is not None and a.get("alt"):
            self.cur["text"].append(a["alt"])
        elif tag in BLOCK_TAGS and self.cur is None:
            self.ctx = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.cur is not None:
            href = self.cur["href"].strip()
            text = norm(" ".join(self.cur["text"]).replace("別ウインドウで開きます", ""))
            if text and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                self.links.append({"url": urljoin(self.base, href), "text": text, "context": norm(" ".join(self.ctx))})
            self.cur = None

    def handle_data(self, data):
        if not self.skip:
            (self.cur["text"] if self.cur is not None else self.ctx).append(data)


def parse_page(html, base):
    parser = LinkParser(base)
    parser.feed(html)
    return parser.links


def parse_feed(body, base):
    """地方創生サイトの新着情報XML（<item><pubDate><title><link>）を読む。"""
    try:
        rows = [(i.findtext("pubDate"), i.findtext("title"), i.findtext("link")) for i in ET.fromstring(body).iter("item")]
    except ET.ParseError:
        rows = re.findall(r"<pubDate>(.*?)</pubDate>\s*<title>(.*?)</title>\s*<link[^>]*>(.*?)</link>", decode(None, body), re.S)
    items = []
    for pub, title, link in rows:
        if title and link:
            items.append({"url": urljoin(base, link.strip()), "text": norm(title), "context": "", "date": find_date(pub)})
    return items


def key(item):
    return item["url"] + "|" + item["text"]


def categorize(title, default):
    for name, words in CATEGORY_RULES:
        if any(w in title for w in words):
            return name
    return default


def check_source(src, state, fetch, prev_checked, today):
    """1つの監視対象を確認し、新規とみなした項目のリストを返す。state を更新する。"""
    if src["kind"] == "file":
        headers, _ = fetch(src["url"], "HEAD")
        sig = {"last_modified": headers.get("Last-Modified"), "length": headers.get("Content-Length")}
        old = state["files"].get(src["url"])
        state["files"][src["url"]] = sig
        changed = old and any(sig[k] and old.get(k) and sig[k] != old[k] for k in sig)
        if not changed:
            return []
        try:
            date = parsedate_to_datetime(sig["last_modified"]).astimezone(JST).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            date = today
        return [{"url": src["url"], "text": src["name"] + "のファイルが差し替えられました", "context": "", "date": date, "plain": True}]

    headers, body = fetch(src["url"], "GET")
    items = parse_feed(body, src["url"]) if src["kind"] == "feed" else parse_page(decode(headers, body), src["url"])
    if not items:
        raise ValueError("項目を1件も読み取れませんでした（ページ構成が変わった可能性）")
    seen = state["sources"].get(src["id"])
    if seen is None:
        # 初回。新着XMLだけは、前回の確認日より後の日付の項目を新規として拾う
        found = [i for i in items if src["kind"] == "feed" and prev_checked and i.get("date", "") > prev_checked]
        seen = []
    else:
        known = set(seen)
        found = [i for i in items if key(i) not in known]
    state["sources"][src["id"]] = sorted(set(seen) | {key(i) for i in items})
    words = src.get("keywords")
    if words:
        found = [i for i in found if any(w in i["text"] for w in words)]
    return found


def run(fetch=http, now=None):
    now = now or datetime.now(JST)
    today = now.strftime("%Y-%m-%d")
    config = load(CONFIG, {"sources": []})
    state = load(STATE, {"sources": {}, "files": {}})
    updates = load(DATA / "updates.json", [])
    pages = load(DATA / "pages.json", [])
    status = load(DATA / "status.json", [{}])
    prev_checked = (status[0] if status else {}).get("checked_at", "")
    page_rows = {p["id"]: p for p in pages}
    ids = {u["id"] for u in updates}
    for row in pages:
        row.pop("error", None)

    new_entries, errors, ok = [], [], 0
    for src in config["sources"]:
        row = page_rows.get(src.get("page"))
        try:
            found = check_source(src, state, fetch, prev_checked, today)
            ok += 1
        except Exception as exc:
            message = "%s: %s" % (type(exc).__name__, exc)
            errors.append({"name": src["name"], "url": src["url"], "error": message})
            if row is not None:
                row["error"] = message
            continue
        finally:
            time.sleep(config.get("delay_seconds", 1))
        if row is not None:
            row["checked"] = today
        for item in found:
            if item.get("plain") or src["kind"] == "feed":
                title = item["text"]
            else:
                title = "%s：%s" % (src["name"], " ".join(x for x in (item["context"], item["text"]) if x))
            title = title[:200]
            entry_id = "a" + hashlib.sha1((item["url"] + "|" + title).encode("utf-8")).hexdigest()[:10]
            if entry_id in ids:
                continue
            ids.add(entry_id)
            date = item.get("date") or find_date(item["context"] + item["text"]) or today
            entry = {
                "id": entry_id, "date": date, "date_label": date.replace("-", "/"), "org": src["org"],
                "category": categorize(title, src.get("category", "新着情報")), "title": title,
                "url": item["url"], "detected_at": today,
            }
            new_entries.append(entry)
            if row is not None:
                row["latest"] = "%s %s" % (entry["date_label"], title[:70])

    if new_entries:
        heads = "／".join(e["title"][:60] for e in new_entries[:3])
        summary = "新しい掲載が%d件あります：%s%s" % (len(new_entries), heads, " ほか" if len(new_entries) > 3 else "")
    else:
        summary = "前回の確認から新しい掲載はありません。"
    if errors:
        summary += " 取得できなかった監視対象が%d件あります。" % len(errors)

    save(DATA / "updates.json", new_entries + updates)
    save(DATA / "pages.json", pages)
    save(DATA / "status.json", [{
        "checked_at": today, "checked_label": "%d年%d月%d日" % (now.year, now.month, now.day),
        "summary": summary, "new_count": len(new_entries), "errors": errors, "auto": True,
    }])
    save(STATE, state)
    print(summary)
    for e in errors:
        print("ERROR", e["name"], e["error"], file=sys.stderr)
    return 0 if ok or not config["sources"] else 1


if __name__ == "__main__":
    sys.exit(run())
