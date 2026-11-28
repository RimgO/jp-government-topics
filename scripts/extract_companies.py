#!/usr/bin/env python3
"""計画ごとの「企業リスト」PDFを取得し、表を読み取って state/companies_raw/ に保存する。

PDFが前回から変わっていなければ（Last-Modified と Content-Length が同じなら）取得し直さない。
読み取った表から企業名を取り出す処理は build_companies() にある。
"""
import io
import json
import sys
import time
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update  # noqa: E402

RAW = update.ROOT / "state" / "companies_raw"
INDEX = update.ROOT / "state" / "companies_index.json"


def read_pdf(body):
    """PDFの各ページから表（なければ文字列）を取り出す。"""
    pages = []
    with pdfplumber.open(io.BytesIO(body)) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            text = page.extract_text() or ""
            pages.append({"tables": tables, "text": text if not tables else text[:300]})
    return pages


def main(limit=None):
    plans = [p for p in update.load(update.DATA / "plans.json", []) if p.get("companies_url") and not p.get("removed")]
    index = update.load(INDEX, {})
    done = errors = 0
    for plan in plans[:limit]:
        url = plan["companies_url"]
        try:
            headers, _ = update.http(url, "HEAD")
            sig = {"last_modified": headers.get("Last-Modified"), "length": headers.get("Content-Length")}
            if index.get(plan["id"], {}).get("sig") == sig and (RAW / (plan["id"] + ".json")).exists():
                continue
            _, body = update.http(url, "GET")
            pages = read_pdf(body)
            update.save(RAW / (plan["id"] + ".json"), {"id": plan["id"], "owner": plan["owner"], "name": plan["name"], "url": url, "pages": pages})
            index[plan["id"]] = {"sig": sig, "pages": len(pages), "tables": sum(len(p["tables"]) for p in pages), "error": ""}
            done += 1
        except Exception as exc:
            index[plan["id"]] = {"sig": None, "error": "%s: %s" % (type(exc).__name__, exc)}
            errors += 1
            print("ERROR", plan["owner"], url, exc, file=sys.stderr)
        time.sleep(1)
    update.save(INDEX, index)
    print("extracted %d, errors %d, total %d" % (done, errors, len(plans)))
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else None))
