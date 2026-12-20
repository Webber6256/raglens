"""重建資料庫並載入題目。

會刪掉舊的 raglens.duckdb，依 sql/01_schema.sql 建表，
再把 data/questions.csv 寫進 questions 表（參數化查詢）。

執行：python scripts/init_db.py
"""

import csv
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "raglens.duckdb"


def main():
    DB.unlink(missing_ok=True)
    con = duckdb.connect(str(DB))
    con.execute((ROOT / "sql" / "01_schema.sql").read_text(encoding="utf-8"))

    with (ROOT / "data" / "questions.csv").open(encoding="utf-8") as f:
        rows = [
            (
                int(r["question_id"]),
                r["question_text"],
                r["gold_source"],
                r["gold_doc"],
                r["gold_location"],
                r["paraphrase"] == "1",
            )
            for r in csv.DictReader(f)
        ]
    con.executemany("INSERT INTO questions VALUES (?, ?, ?, ?, ?, ?)", rows)

    con.sql("""
        SELECT gold_source, is_paraphrase, COUNT(*) AS n
        FROM questions
        GROUP BY ALL
        ORDER BY ALL
    """).show()
    con.close()


if __name__ == "__main__":
    main()
