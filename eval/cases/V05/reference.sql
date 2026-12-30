SELECT coalesce(sum(value ->> 'skipped'), 0) AS skipped,
       coalesce(sum(value ->> 'blocked'), 0) AS blocked
FROM json_each(:payload, '$.receipts')
WHERE value ->> 'id' IN (SELECT value FROM json_each(:payload, '$.accepted'));
