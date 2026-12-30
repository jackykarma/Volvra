SELECT coalesce(sum(value ->> 'skipped'), 0) AS skipped,
       coalesce(sum(value ->> 'blocked'), 0) AS blocked
FROM json_each(:payload, '$.receipts');
