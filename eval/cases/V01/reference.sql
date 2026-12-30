SELECT value ->> 'id' AS id
FROM json_each(:payload, '$.issues') AS i
WHERE value ->> 'status' = 'open' AND value ->> 'priority' = 'P0'
  AND NOT EXISTS (
    SELECT 1 FROM json_each(:payload, '$.decisions') d
    WHERE d.value ->> 'id' = i.value ->> 'id' AND d.value ->> 'action' = 'resolved'
  )
ORDER BY i.key;
