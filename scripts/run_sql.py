"""依序執行 .sql 檔裡的每個查詢並印出結果。

用法：python scripts/run_sql.py sql/02_queries.sql
"""

import sys

import duckdb

con = duckdb.connect("raglens.duckdb")
sql = open(sys.argv[1], encoding="utf-8").read()

for stmt in sql.split(";"):
    lines = stmt.splitlines()
    # 去掉只有註解或空白的片段
    code = "\n".join(l for l in lines if not l.strip().startswith("--")).strip()
    if not code:
        continue
    # 用查詢上方最後一個「-- 數字.」註解當標題，沒有就印第一行程式碼
    titles = [l.strip()[3:] for l in lines if l.strip()[:4].startswith("-- ") and l.strip()[3:4].isdigit()]
    print("\n>>", titles[-1] if titles else code.splitlines()[0])
    rel = con.sql(code)
    if rel is not None and not code.upper().startswith("CREATE"):
        rel.show(max_width=250)
