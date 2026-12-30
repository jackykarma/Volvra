WITH wanted AS (
  SELECT value AS id, min(key) AS seq FROM json_each(:payload, '$.required') GROUP BY value
)
SELECT w.id FROM wanted w LEFT JOIN json_each(:payload, '$.packed') p ON w.id = p.value
WHERE p.key IS NULL ORDER BY w.seq;
