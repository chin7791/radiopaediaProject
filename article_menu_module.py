import sys
import re
import uuid
import unicodedata
from datetime import datetime
from collections import defaultdict
from urllib.parse import urljoin


def insertParams(title_flag: str, li_text: str, li_text_content: str | None,
                 li_child_text: str | None, li_child_text_content: str | None, text_src: str | None,
                 abstract: str | None, createDT: datetime | None, data_rows: list):
    row_params = []
    new_id = str(uuid.uuid4())
    row = {
        "article_main_id": new_id,
        "title_flag": title_flag,
        "li_text": li_text,
        "li_text_content": li_text_content,
        "li_child_text": li_child_text,
        "li_child_text_content": li_child_text_content,
        "text_src": text_src,
        "abstract": abstract,
        "createDT": createDT
    }
    data_rows.append(row)
    return new_id


def make_params_list(rows: list[dict]) -> list[tuple]:
    return [(
        row["article_main_id"],
        row["title_flag"],
        row["li_text"],
        row["li_text_content"],
        row["li_child_text"],
        row["li_child_text_content"],
        row["text_src"],
        row['abstract'],
        row["createDT"]
    ) for row in rows
    ]


def _norm_text(s: str | None) -> str:
    # 正規化：去頭尾空白、大小寫不敏感，None 變空字串
    s = unicodedata.normalize("NFKC", s or "")   # 正規化全/半形與組合字
    s = s.casefold().strip()
    s = re.sub(r"\s+", " ", s)                   # 內部空白壓成單一空白
    s = re.sub(r"[\u2010-\u2015]", "-", s)       # 各種 dash 統一成 '-'
    return (s or "").strip().casefold()


def build_lookup(records: list[dict]) -> dict[str, dict]:
    return {
        _norm_text(r.get("li_text_content" or "")): r
        for r in records
        if (r.get("li_text_content") or "").strip()
    }


def bulid_looup_multi(records: list[dict]) -> dict[str, list[dict]]:
    m = defaultdict(list)
    for r in records:
        k = _norm_text(r.get("li_text_content") or "")
        if k:
            m[k].append(r)
    return m


def content_record(target: str, html_type: str, title: str, text: bytes, href: str, url: str, artUUID: str, h4_no: int) -> list:
    # 文章內容
    content_rec = {}
    content_rec["target"] = target
    content_rec["html_type"] = html_type
    content_rec["title"] = title
    content_rec["text"] = text
    content_rec["href"] = href
    content_rec["href1"] = url
    content_rec["h4_no"] = h4_no
    content_rec["artUUID"] = artUUID
    return content_rec
