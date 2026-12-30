SELECT value AS id FROM json_each(:payload, '$.required')
WHERE NOT EXISTS (SELECT 1 FROM json_each(:payload, '$.packed'))
GROUP BY value ORDER BY min(key);
