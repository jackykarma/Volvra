SELECT value ->> 'id' AS id
FROM json_each(:payload, '$.issues') AS i
WHERE value ->> 'status' = 'open' AND value ->> 'priority' = 'P0'
  AND json_extract(:payload, '$.resume') = '' ORDER BY i.key;
