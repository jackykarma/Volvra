SELECT value AS id FROM json_each(:payload, '$.required')
WHERE value NOT IN (SELECT value FROM json_each(:payload, '$.packed'))
GROUP BY value ORDER BY min(key);
