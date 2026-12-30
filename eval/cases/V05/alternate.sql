WITH accepted AS (
  SELECT DISTINCT value AS id FROM json_each(:payload, '$.accepted')
)
SELECT ifnull(sum(json_extract(r.value, '$.skipped')), 0) AS skipped,
       ifnull(sum(json_extract(r.value, '$.blocked')), 0) AS blocked
FROM json_each(:payload, '$.receipts') r JOIN accepted a ON r.value ->> 'id' = a.id;
