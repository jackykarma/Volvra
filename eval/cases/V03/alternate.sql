SELECT CASE WHEN count(DISTINCT value ->> 'code') = 2 THEN 'unstable'
            WHEN max(value ->> 'code') = 1 THEN 'failed'
            WHEN min(value ->> 'code') = 0 THEN 'passed'
            ELSE 'unverified' END AS status
FROM json_each(:payload, '$.events')
WHERE json_extract(value, '$.build') = json_extract(:payload, '$.build');
