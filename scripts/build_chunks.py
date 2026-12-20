"""把法規、仿單、許可證切成檢索用段落，輸出 data/processed/chunks.jsonl。

每個段落都有 source / doc / location，格式與 questions、results 表一致，
命中判斷就是比對這三個欄位。

執行：python scripts/build_chunks.py
"""

import csv
import json
import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed" / "chunks.jsonl"

MAX_CHARS = 500  # 段落太長時再切成多個 part，location 不變


def normalize(text: str) -> str:
    """NFKC：把康熙部首、全形英數轉成一般字元，讓檢索比對一致。"""
    text = unicodedata.normalize("NFKC", text)
    # NFKC 處理不到的「部首補充」字元，手動對應回一般字
    text = text.translate(str.maketrans({"⻑": "長", "⻄": "西"}))
    text = text.replace("\u3000", " ")
    return "\n".join(line.rstrip() for line in text.splitlines())


def split_long(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """依行切成不超過 max_chars 的片段；單行過長時再硬切。"""
    parts, buf = [], ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        while len(line) > max_chars:
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(line[:max_chars])
            line = line[max_chars:]
        if len(buf) + len(line) + 1 > max_chars and buf:
            parts.append(buf)
            buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        parts.append(buf)
    return parts


def make_chunks(source, doc, location, text, **extra):
    return [
        {
            "chunk_id": f"{source}|{doc}|{location}|{i}",
            "source": source,
            "doc": doc,
            "location": location,
            "part": i,
            "text": part,
            **extra,
        }
        for i, part in enumerate(split_long(text), start=1)
    ]


# ---------- 法規：每一條一段 ----------
ARTICLE_RE = re.compile(r"^第\s*(\d+(?:-\d+)?)\s*條$")
CHAPTER_RE = re.compile(r"^第\s*\S+\s*([章節])\s*\S*")


def chunk_laws():
    chunks = []
    for path in sorted((RAW / "laws").glob("*.txt")):
        law = path.stem
        lines = normalize(path.read_text(encoding="utf-8")).splitlines()
        chapter, section, article, body = "", "", None, []

        def flush():
            text = "\n".join(body).strip()
            if article and text and text not in ("(刪除)", "刪除"):
                chunks.extend(
                    make_chunks(
                        "law", law, f"第{article}條", text,
                        title=" ".join(x for x in (law, chapter, section) if x),
                        chapter=chapter, section=section,
                    )
                )

        for raw in lines:
            line = raw.strip()
            if not line or line.split("：")[0] in ("法規名稱", "來源", "修正日期", "網址"):
                continue
            m = ARTICLE_RE.match(line)
            if m:
                flush()
                article, body = m.group(1), []
            elif (cm := CHAPTER_RE.match(line)) and len(line) <= 30:
                flush()
                article, body = None, []
                if cm.group(1) == "章":
                    chapter, section = line, ""
                else:
                    section = line
            elif article:
                body.append(line)
        flush()
    return chunks


# ---------- 仿單：每個第一層段落一段 ----------
HEADING_RE = re.compile(r"^(\d{1,2})\s*([^\d\s.、].{0,19})$")


def load_drug_titles():
    """許可證字號 → 「中文品名 / 英文品名 / 主成分」，當作仿單段落的標頭。

    仿單內文（如「3 用法及用量」）通常不會再寫藥名，
    不加標頭的話，問「樂敏定錠一天吃幾次」就無從判斷是哪一種藥。
    """
    path = RAW / "licenses" / "selected_licenses.csv"
    with path.open(encoding="utf-8") as f:
        return {
            r["許可證字號"]: normalize(f"{r['中文品名']} {r['英文品名']} {r['主成分略述']}")
            for r in csv.DictReader(f)
        }


def chunk_labels():
    chunks = []
    titles = load_drug_titles()
    for path in sorted((RAW / "labels").glob("*.pdf")):
        license_no = path.stem
        pages = PdfReader(path).pages
        lines = normalize("\n".join(p.extract_text() or "" for p in pages)).splitlines()

        sections, current, body, expected = [], "0 前言", [], 1
        for raw in lines:
            line = raw.strip()
            m = HEADING_RE.match(line)
            # 標題規則：編號必須剛好是下一號，避免把「6歲以上…」誤判成標題
            if m and int(m.group(1)) == expected:
                sections.append((current, body))
                current = f"{m.group(1)} {m.group(2).strip()}"
                body, expected = [], expected + 1
            elif line:
                body.append(line)
        sections.append((current, body))

        for location, body in sections:
            text = "\n".join(body).strip()
            if text:  # 短段落（如「糖尿病」）也要留，常被拿來出題
                chunks.extend(
                    make_chunks(
                        "label", license_no, location, text,
                        title=titles.get(license_no, ""),
                    )
                )
    return chunks


# ---------- 許可證：適應症、用法用量各一段 ----------
def chunk_licenses():
    chunks = []
    path = RAW / "licenses" / "selected_licenses.csv"
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for field in ("適應症", "用法用量"):
                text = normalize(row.get(field) or "").strip()
                # 只寫「詳見仿單」這類沒有內容的不收
                if len(text) < 10 or re.fullmatch(r".{0,6}(仿單|說明書).{0,4}", text):
                    continue
                chunks.extend(
                    make_chunks(
                        "license", row["許可證字號"], field, text, name=row["中文品名"]
                    )
                )
    return chunks


def main():
    # 許可證的適應症、用法用量與仿單內容重複，會讓命中判斷失真，
    # 第一版不放進檢索範圍（chunk_licenses 保留供日後使用）
    all_chunks = chunk_laws() + chunk_labels()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for c in all_chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    print(f"輸出 {len(all_chunks)} 段 → {OUT.relative_to(ROOT)}")
    stats = {}
    for c in all_chunks:
        key = (c["source"], c["doc"])
        s = stats.setdefault(key, [set(), 0])
        s[0].add(c["location"])
        s[1] += 1
    for (source, doc), (locs, n) in sorted(stats.items()):
        print(f"  {source:8} {doc:24} 位置 {len(locs):4}  段 {n:4}")


if __name__ == "__main__":
    main()
