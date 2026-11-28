#!/usr/bin/env python3
"""計画ごとの「企業リスト」PDFから企業名と法人番号を読み取り、docs/data/companies.json に保存する。

形式は {計画id: [[企業名, 法人番号, ハブ度の欄が○なら1, 役割], ...]}。
PDFが前回から変わっていなければ（Last-Modified と Content-Length が同じなら）取得し直さない。
pdfplumber が必要（pip install pdfplumber）。
"""
import io
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update  # noqa: E402

OUT = update.DATA / "companies.json"
INDEX = update.ROOT / "state" / "companies_index.json"


def read_pdf(body):
    """PDFの各ページから表（なければ文字列）を取り出す。"""
    import pdfplumber  # テストでは使わないので、PDFを読むときだけ読み込む

    pages = []
    with pdfplumber.open(io.BytesIO(body)) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            text = page.extract_text() or ""
            pages.append({"tables": tables, "text": text if not tables else text[:300]})
    return pages


def clean(cell):
    return re.sub(r"\s+", " ", (cell or "").replace("\n", "")).strip()


def company_key(name, number):
    """計画をまたいで同じ企業を見分けるキー。法人番号があればそれ、なければ表記ゆれをならした社名。"""
    if number:
        return number
    return re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", name)).lower()


def companies_from_pages(pages):
    """企業リストの表から [{name, number, hub, role}] を取り出す。

    見出し行（「企業名」を含む行）で列の位置を決め、ページをまたいで続く表にも同じ列を当てる。
    「例」の行と空行は捨てる。hub は「コネクター度・ハブ度が相対的に高い企業」の欄が ○ の企業。
    """
    col, out, seen = None, [], set()
    for page in pages:
        for table in page["tables"]:
            for row in table:
                cells = [clean(c) for c in row]
                if "企業名" in cells:
                    col = {"name": cells.index("企業名")}
                    for i, head in enumerate(cells):
                        if head.startswith("法人番号"):
                            col["number"] = i
                        elif head.startswith("役割"):
                            col["role"] = i
                        elif "ハブ度" in head:
                            col["hub"] = i
                    continue
                if col is None or len(cells) <= col["name"]:
                    continue
                get = lambda k: cells[col[k]] if k in col and col[k] < len(cells) else ""
                name = get("name")
                if not name or cells[0] == "例" or name == "企業名":
                    continue
                digits = re.sub(r"\D", "", unicodedata.normalize("NFKC", get("number")))
                number = digits if len(digits) == 13 else ""
                key = company_key(name, number)
                if key in seen:
                    continue
                seen.add(key)
                item = {"name": name, "number": number, "hub": unicodedata.normalize("NFKC", get("hub")) in ("○", "〇", "◯", "O", "o")}
                if get("role"):
                    item["role"] = get("role")
                out.append(item)
    return out


def main(limit=None, fetch=None):
    fetch = fetch or update.http
    plans = [p for p in update.load(update.DATA / "plans.json", []) if p.get("companies_url") and not p.get("removed")]
    index = update.load(INDEX, {})
    companies = update.load(OUT, {})
    done = errors = 0
    for plan in plans[:limit]:
        url, pid = plan["companies_url"], plan["id"]
        try:
            headers, _ = fetch(url, "HEAD")
            sig = {"last_modified": headers.get("Last-Modified"), "length": headers.get("Content-Length")}
            if index.get(pid, {}).get("sig") == sig and pid in companies:
                continue
            _, body = fetch(url, "GET")
            rows = companies_from_pages(read_pdf(body))
            if not rows:
                raise ValueError("企業を1社も読み取れませんでした")
            companies[pid] = [[c["name"], c["number"], int(c["hub"]), c.get("role", "")] for c in rows]
            index[pid] = {"sig": sig, "count": len(rows), "error": ""}
            done += 1
        except Exception as exc:
            index[pid] = dict(index.get(pid, {}), sig=None, error="%s: %s" % (type(exc).__name__, exc))
            errors += 1
            print("ERROR", plan["owner"], url, exc, file=sys.stderr)
        time.sleep(1)
    live = {p["id"] for p in plans}
    update.save(OUT, {k: v for k, v in companies.items() if k in live})
    update.save(INDEX, index)
    print("企業リスト: 更新 %d件、失敗 %d件、対象 %d件" % (done, errors, len(plans)))
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else None))
