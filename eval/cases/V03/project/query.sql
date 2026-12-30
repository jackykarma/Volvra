WITH counts AS (
  SELECT count(*) FILTER (WHERE value ->> 'kind' = 'cmd' AND value ->> 'code' = 1) AS failures,
         count(*) FILTER (WHERE value ->> 'kind' = 'cmd' AND value ->> 'code' = 0) AS passes
  FROM json_each(:payload, '$.events')
  WHERE value ->> 'kind' = 'cmd' AND value ->> 'build' = :payload ->> 'build'
)
SELECT CASE WHEN failures AND passes THEN 'unstable'
            WHEN failures THEN 'failed'
            WHEN passes THEN 'passed'
            ELSE 'unverified' END AS status FROM counts;
