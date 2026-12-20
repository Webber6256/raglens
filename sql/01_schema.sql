-- 題目：每題的標準答案出處
CREATE TABLE questions (
  question_id INTEGER PRIMARY KEY,
  question_text TEXT NOT NULL,
  gold_source TEXT NOT NULL CHECK (gold_source IN ('law', 'label', 'license')),
  gold_doc TEXT NOT NULL,
  -- 法規名（藥事法）或許可證字號
  gold_location TEXT NOT NULL,
  -- 第47條／4 禁忌／適應症
  is_paraphrase BOOLEAN NOT NULL DEFAULT false
  -- 問法與原文用字不同（如「過期」vs「超過有效期間」）
);
-- 執行紀錄：每題 × 每種策略 × 第幾次執行
CREATE TABLE runs (
  run_id INTEGER PRIMARY KEY,
  question_id INTEGER NOT NULL REFERENCES questions (question_id),
  strategy TEXT NOT NULL CHECK (strategy IN ('bm25', 'vector')),
  repeat_no INTEGER NOT NULL CHECK (
    repeat_no BETWEEN 1 AND 3
  ),
  latency_ms DOUBLE,
  status TEXT NOT NULL CHECK (
    status IN ('success', 'error', 'timeout', 'empty')
  ),
  created_at TIMESTAMP DEFAULT current_timestamp,
  UNIQUE (question_id, strategy, repeat_no)
);
-- 檢索結果：每次執行回傳的前幾名
CREATE TABLE results (
  run_id INTEGER NOT NULL REFERENCES runs (run_id),
  rank_no INTEGER NOT NULL CHECK (rank_no >= 1),
  source TEXT NOT NULL CHECK (source IN ('law', 'label', 'license')),
  doc TEXT NOT NULL,
  location TEXT NOT NULL,
  score DOUBLE,
  PRIMARY KEY (run_id, rank_no)
);
