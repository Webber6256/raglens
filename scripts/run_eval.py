"""跑兩種檢索策略（BM25、向量），每題每種策略跑 3 次，結果寫入 runs、results。

- BM25：中文字元二元組 + rank-bm25
- 向量：fastembed 本機模型 BAAI/bge-small-zh-v1.5，餘弦相似度
- 每段檢索文字 = 標頭（藥名或法規名＋章節）＋位置＋內文
- 只計檢索本身的耗時，不含建索引與載入模型

執行：python scripts/run_eval.py
"""

import json
import re
import time
from pathlib import Path

import duckdb
import numpy as np
from fastembed import TextEmbedding
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "raglens.duckdb"
CHUNKS = ROOT / "data" / "processed" / "chunks.jsonl"

TOP_K = 5
REPEATS = 3
TIMEOUT_MS = 5000
EMBED_MODEL = "BAAI/bge-small-zh-v1.5"

TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """中文切成字元二元組（有效期間 → 有效/效期/期間），英文數字整個詞保留。

    不用 jieba：它的內建詞典是簡體，繁體會斷錯（繼續製造 → 繼/續/製/造）。
    二元組不需要詞典，是中文 BM25 常見的基準做法（Lucene CJKAnalyzer 同理）。
    """
    tokens = []
    for run in TOKEN_RE.findall(text.lower()):
        if run[0].isascii():
            tokens.append(run)
        elif len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def index_text(c: dict) -> str:
    return f"{c.get('title', '')} {c['location']}\n{c['text']}"


class BM25Retriever:
    name = "bm25"

    def __init__(self, chunks):
        self.bm25 = BM25Okapi([tokenize(index_text(c)) for c in chunks])

    def search(self, query: str, k: int):
        scores = self.bm25.get_scores(tokenize(query))
        top = np.argsort(scores)[::-1][:k]
        return [(int(i), float(scores[i])) for i in top if scores[i] > 0]


class VectorRetriever:
    name = "vector"

    def __init__(self, chunks):
        self.model = TextEmbedding(EMBED_MODEL)
        vecs = np.array(list(self.model.passage_embed([index_text(c) for c in chunks])))
        self.matrix = vecs / np.linalg.norm(vecs, axis=1, keepdims=True)

    def search(self, query: str, k: int):
        q = np.array(list(self.model.query_embed([query])))[0]
        scores = self.matrix @ (q / np.linalg.norm(q))
        top = np.argsort(scores)[::-1][:k]
        return [(int(i), float(scores[i])) for i in top]


def main():
    chunks = [json.loads(line) for line in CHUNKS.open(encoding="utf-8")]
    con = duckdb.connect(str(DB))
    questions = con.execute(
        "SELECT question_id, question_text FROM questions ORDER BY question_id"
    ).fetchall()

    # 重跑時先清掉舊結果（有外鍵，要先刪 results 再刪 runs）
    con.execute("DELETE FROM results")
    con.execute("DELETE FROM runs")

    print(f"建立索引：{len(chunks)} 段")
    retrievers = [BM25Retriever(chunks), VectorRetriever(chunks)]

    run_id = 0
    for retriever in retrievers:
        retriever.search("暖機", TOP_K)  # 第一次呼叫較慢，不計入
        for repeat_no in range(1, REPEATS + 1):
            for qid, text in questions:
                run_id += 1
                hits, status = [], "success"
                start = time.perf_counter()
                try:
                    hits = retriever.search(text, TOP_K)
                except Exception as e:  # 失敗也要留紀錄，才算得出失敗率
                    status = "error"
                    print(f"  [error] q{qid} {retriever.name}: {e}")
                latency_ms = (time.perf_counter() - start) * 1000

                if status == "success" and latency_ms > TIMEOUT_MS:
                    status = "timeout"
                elif status == "success" and not hits:
                    status = "empty"

                con.execute(
                    "INSERT INTO runs (run_id, question_id, strategy, repeat_no, latency_ms, status) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [run_id, qid, retriever.name, repeat_no, latency_ms, status],
                )
                con.executemany(
                    "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        [run_id, rank, chunks[i]["source"], chunks[i]["doc"],
                         chunks[i]["location"], score]
                        for rank, (i, score) in enumerate(hits, start=1)
                    ],
                )
        print(f"  {retriever.name} 完成")

    con.sql("""
        SELECT strategy, COUNT(*) AS runs, ROUND(AVG(latency_ms), 2) AS avg_ms,
               COUNT(*) FILTER (WHERE status <> 'success') AS failed
        FROM runs GROUP BY strategy ORDER BY strategy
    """).show()
    con.close()


if __name__ == "__main__":
    main()
