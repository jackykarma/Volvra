WITH done AS (
  SELECT json_extract(value, '$.id') AS id FROM json_each(:payload, '$.decisions')
  WHERE json_extract(value, '$.action') = 'resolved'
)
SELECT i.value ->> 'id' AS id FROM json_each(:payload, '$.issues') i
LEFT JOIN done ON done.id = i.value ->> 'id'
WHERE done.id IS NULL AND i.value ->> 'priority' = 'P0' AND i.value ->> 'status' = 'open'
ORDER BY i.key;
