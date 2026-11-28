import json
import sys
import tempfile
import unittest
from datetime import datetime
from email.message import Message
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import update  # noqa: E402

FEED = """<?xml version="1.0" encoding="utf-8"?>
<newsList>230728_1
<item><pubDate>2026/12/01 15:00</pubDate><title>地域未来交付金（地域未来推進型）の交付対象事業の決定について</title><link target="_blank">/sousei/about/x.html</link><newTab>no</newTab></item>
<item><pubDate>2026/11/30 9:00</pubDate><title>中心市街地活性化ラボを開催しました</title><link>https://example.jp/n</link><newTab>yes</newTab></item>
<item><pubDate>2026/11/27 15:00</pubDate><title>地域再生計画の認定について（第２弾（最終））</title><link>/tiiki/tiikisaisei/dai78nintei.html</link><newTab>no</newTab></item>
</newsList>""".encode("utf-8")

CAS = """<html><head><meta charset="utf-8"><script>var a='<a href="x">no</a>';</script></head><body>
<table class="tbl_giji"><tr><th>回数</th><th>日付</th></tr>
<tr><td>第８回</td><td>令和８年１０月３０日</td><td><a href="kankei_fukudaijin/dai8/gijishidai.html">議事次第・資料</a></td>
<td><a href="kankei_fukudaijin/dai8/gijigaiyo.pdf" target="_blank">議事要旨（PDF／283KB）</a></td></tr>
<tr><td>第９回</td><td>令和８年１１月２６日</td><td><a href="kankei_fukudaijin/dai9/gijishidai.html">議事次第・資料</a></td><td></td></tr>
%s
</table>
<div class="img_wrap"><a href="https://www.chisou.go.jp/d/index.html"><img src="d.png" alt="デジタル実装型"></a></div>
</body></html>"""
CAS_URL = "https://www.cas.go.jp/jp/seisaku/chiikimirai/index.html"
FEED_URL = "https://www.chisou.go.jp/tiiki/news/news_tiiki.xml"
PDF_URL = "https://www.chisou.go.jp/a/gaiyou.pdf"


class Parsing(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(update.find_date("令和８年１１月２６日"), "2026-11-26")
        self.assertEqual(update.find_date("令和８年 ６月３０日"), "2026-06-30")
        self.assertEqual(update.find_date("2026/11/17 13:30"), "2026-11-17")
        self.assertEqual(update.find_date("令和８年10月"), "")

    def test_feed_with_stray_text(self):
        items = update.parse_feed(FEED, FEED_URL)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["url"], "https://www.chisou.go.jp/sousei/about/x.html")
        self.assertEqual(items[0]["date"], "2026-12-01")

    def test_page_links_keep_row_context(self):
        links = update.parse_page(CAS % "", CAS_URL)
        self.assertEqual(len(links), 4)  # script内の文字列は拾わない
        self.assertEqual(links[1]["context"], "第８回 令和８年１０月３０日")
        self.assertEqual(links[1]["url"], "https://www.cas.go.jp/jp/seisaku/chiikimirai/kankei_fukudaijin/dai8/gijigaiyo.pdf")
        self.assertEqual(links[3]["text"], "デジタル実装型")  # 画像リンクは alt を使う


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        update.DATA, update.CONFIG, update.STATE = self.tmp / "data", self.tmp / "sources.json", self.tmp / "snap.json"
        update.save(update.CONFIG, {"delay_seconds": 0, "sources": [
            {"id": "feed", "kind": "feed", "org": "内閣府", "page": "p1", "name": "新着", "url": FEED_URL, "keywords": ["地域未来", "地域再生計画"]},
            {"id": "cas", "kind": "page", "org": "内閣官房", "page": "p9", "name": "地域未来戦略本部", "category": "会議・戦略", "url": CAS_URL},
            {"id": "pdf", "kind": "file", "org": "内閣府", "page": "p2", "name": "制度概要", "url": PDF_URL},
        ]})
        update.save(update.DATA / "updates.json", [{"id": "u01", "date": "2026-11-27", "title": "既存", "url": "https://x"}])
        update.save(update.DATA / "pages.json", [{"id": "p1", "latest": "-"}, {"id": "p2", "latest": "-"}, {"id": "p9", "latest": "-"}])
        update.save(update.DATA / "status.json", [{"checked_at": "2026-11-28"}])
        self.cas_extra, self.pdf_len, self.fail = "", "100", set()

    def fetch(self, url, method="GET"):
        if url in self.fail:
            raise OSError("HTTP 403")
        h = Message()
        if url == PDF_URL:
            h["Last-Modified"] = "Tue, 01 Dec 2026 03:00:00 GMT"
            h["Content-Length"] = self.pdf_len
            return h, b""
        return None, FEED if url == FEED_URL else (CAS % self.cas_extra).encode("utf-8")

    def read(self, name):
        return json.loads((update.DATA / name).read_text(encoding="utf-8"))

    def test_first_run_then_changes(self):
        # 初回: 新着XMLは前回確認日より後でキーワードに合う1件だけ。ページとPDFは基準を記録するだけ
        self.assertEqual(update.run(self.fetch, datetime(2026, 12, 2, 7, 17, tzinfo=update.JST)), 0)
        ups = self.read("updates.json")
        self.assertEqual([u["date"] for u in ups], ["2026-12-01", "2026-11-27"])
        self.assertEqual(ups[0]["category"], "採択・交付決定")
        self.assertEqual(self.read("status.json")[0]["new_count"], 1)

        # 変化なし
        update.run(self.fetch, datetime(2026, 12, 3, 7, 17, tzinfo=update.JST))
        st = self.read("status.json")[0]
        self.assertEqual((st["new_count"], st["checked_at"], len(self.read("updates.json"))), (0, "2026-12-03", 2))

        # 第10回の追加、第9回の議事要旨の掲載、PDFの差し替え
        self.cas_extra = ('<tr><td>第１０回</td><td>令和８年１２月 ３日</td><td><a href="kankei_fukudaijin/dai10/gijishidai.html">議事次第・資料</a></td>'
                          '<td><a href="kankei_fukudaijin/dai9/gijigaiyo.pdf">議事要旨（PDF／250KB）</a></td></tr>')
        self.pdf_len = "200"
        update.run(self.fetch, datetime(2026, 12, 4, 7, 17, tzinfo=update.JST))
        new = self.read("updates.json")[:3]
        self.assertEqual(self.read("status.json")[0]["new_count"], 3)
        self.assertEqual(new[0]["title"], "地域未来戦略本部：第１０回 令和８年１２月 ３日 議事次第・資料")
        self.assertEqual(new[0]["date"], "2026-12-03")
        self.assertEqual(new[0]["org"], "内閣官房")
        self.assertIn("差し替え", new[2]["title"])
        self.assertEqual(new[2]["date"], "2026-12-01")
        self.assertTrue(self.read("pages.json")[2]["latest"].startswith("2026/12/03"))

    def test_fetch_failure_is_reported_and_snapshot_kept(self):
        update.run(self.fetch, datetime(2026, 12, 2, tzinfo=update.JST))
        self.fail = {CAS_URL}
        self.assertEqual(update.run(self.fetch, datetime(2026, 12, 3, tzinfo=update.JST)), 0)
        st = self.read("status.json")[0]
        self.assertEqual(len(st["errors"]), 1)
        self.assertIn("error", self.read("pages.json")[2])
        self.fail = set()
        update.run(self.fetch, datetime(2026, 12, 4, tzinfo=update.JST))
        self.assertEqual(self.read("status.json")[0]["new_count"], 0)  # 復旧後に既存リンクを新規扱いしない
        self.assertNotIn("error", self.read("pages.json")[2])

    def test_all_failed_returns_1(self):
        self.fail = {CAS_URL, FEED_URL, PDF_URL}
        self.assertEqual(update.run(self.fetch, datetime(2026, 12, 2, tzinfo=update.JST)), 1)


if __name__ == "__main__":
    unittest.main()
