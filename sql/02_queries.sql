-- RAGLens v1：檢索策略評估的 5 個查詢
-- 執行：python scripts/run_sql.py sql/02_queries.sql
--
-- 命中定義：檢索結果的 source、doc、location 三個欄位都與題目的標準答案相同。
-- 每題每種策略跑 3 次（repeat_no 1–3），命中率取 3 次的平均。

-- 0. 共用檢視：每次執行的「第一個命中名次」，沒命中為 NULL
CREATE OR REPLACE VIEW run_hits AS
WITH matched AS (
    SELECT
        r.run_id,
        MIN(x.rank_no) AS first_hit
    FROM runs r
    JOIN questions q USING (question_id)
    JOIN results x USING (run_id)
    WHERE x.source = q.gold_source
      AND x.doc = q.gold_doc
      AND x.location = q.gold_location
    GROUP BY r.run_id
)
SELECT
    r.run_id,
    r.question_id,
    r.strategy,
    r.repeat_no,
    r.status,
    q.is_paraphrase,
    m.first_hit                                  -- LEFT JOIN 後沒命中的會是 NULL
FROM runs r
JOIN questions q USING (question_id)
LEFT JOIN matched m USING (run_id);

-- 1. 命中率：各策略第 1 名、前 3 名、前 5 名命中率
--    COALESCE 把 NULL（沒命中）當成 false，否則 AVG 會把沒命中的題目略過
SELECT
    strategy,
    COUNT(*)                                                    AS runs,
    ROUND(AVG(COALESCE(first_hit = 1,  false)::INT), 3)         AS hit_at_1,
    ROUND(AVG(COALESCE(first_hit <= 3, false)::INT), 3)         AS hit_at_3,
    ROUND(AVG(COALESCE(first_hit <= 5, false)::INT), 3)         AS hit_at_5
FROM run_hits
GROUP BY strategy
ORDER BY hit_at_3 DESC;

-- 2. 延遲：只算成功的執行，看平均、中位數與 P95
SELECT
    strategy,
    COUNT(*)                                          AS success_runs,
    ROUND(AVG(latency_ms), 2)                         AS avg_ms,
    ROUND(MEDIAN(latency_ms), 2)                      AS median_ms,
    ROUND(QUANTILE_CONT(latency_ms, 0.95), 2)         AS p95_ms,
    ROUND(MAX(latency_ms), 2)                         AS max_ms
FROM runs
WHERE status = 'success'
GROUP BY strategy
ORDER BY median_ms;

-- 3. 失敗率：失敗（error / timeout / empty）與「成功但未命中」分開算
SELECT
    strategy,
    COUNT(*)                                                         AS runs,
    COUNT(*) FILTER (WHERE status = 'error')                         AS errors,
    COUNT(*) FILTER (WHERE status = 'timeout')                       AS timeouts,
    COUNT(*) FILTER (WHERE status = 'empty')                         AS empties,
    ROUND(AVG((status <> 'success')::INT), 3)                        AS failure_rate,
    ROUND(AVG((status = 'success' AND first_hit IS NULL)::INT), 3)   AS miss_rate_top5
FROM run_hits
GROUP BY strategy
ORDER BY strategy;

-- 4. 未命中題目：任一策略前 3 名沒命中的題目，並列出兩種策略實際排第 1 的出處
WITH per_question AS (
    SELECT
        question_id,
        MIN(first_hit) FILTER (WHERE strategy = 'bm25')    AS bm25_rank,
        MIN(first_hit) FILTER (WHERE strategy = 'vector')  AS vector_rank
    FROM run_hits
    GROUP BY question_id
),
top1 AS (
    SELECT
        r.question_id,
        r.strategy,
        x.doc || '｜' || x.location AS top1_found
    FROM runs r
    JOIN results x USING (run_id)
    WHERE r.repeat_no = 1 AND x.rank_no = 1
)
SELECT
    q.question_id,
    q.question_text,
    q.gold_doc || '｜' || q.gold_location               AS gold,
    p.bm25_rank,
    p.vector_rank,
    b.top1_found                                         AS bm25_top1,
    v.top1_found                                         AS vector_top1
FROM per_question p
JOIN questions q USING (question_id)
LEFT JOIN top1 b ON b.question_id = p.question_id AND b.strategy = 'bm25'
LEFT JOIN top1 v ON v.question_id = p.question_id AND v.strategy = 'vector'
WHERE COALESCE(p.bm25_rank > 3, true)
   OR COALESCE(p.vector_rank > 3, true)
ORDER BY q.question_id;

-- 5. 策略比較：依題型（全部／一般／換句話說）比較前 3 名命中率，並統計勝負題數
WITH per_question AS (
    SELECT
        question_id,
        is_paraphrase,
        BOOL_OR(strategy = 'bm25'   AND COALESCE(first_hit <= 3, false)) AS bm25_hit,
        BOOL_OR(strategy = 'vector' AND COALESCE(first_hit <= 3, false)) AS vector_hit
    FROM run_hits
    GROUP BY question_id, is_paraphrase
)
SELECT
    CASE
        WHEN GROUPING(is_paraphrase) = 1 THEN '全部'
        WHEN is_paraphrase THEN '換句話說'
        ELSE '一般'
    END                                                       AS question_type,
    COUNT(*)                                                  AS questions,
    ROUND(AVG(bm25_hit::INT), 3)                              AS bm25_hit_at_3,
    ROUND(AVG(vector_hit::INT), 3)                            AS vector_hit_at_3,
    COUNT(*) FILTER (WHERE vector_hit AND NOT bm25_hit)       AS vector_only,
    COUNT(*) FILTER (WHERE bm25_hit AND NOT vector_hit)       AS bm25_only,
    COUNT(*) FILTER (WHERE bm25_hit AND vector_hit)           AS both_hit,
    COUNT(*) FILTER (WHERE NOT bm25_hit AND NOT vector_hit)   AS both_miss
FROM per_question
GROUP BY GROUPING SETS ((), (is_paraphrase))
ORDER BY GROUPING(is_paraphrase) DESC, is_paraphrase;
