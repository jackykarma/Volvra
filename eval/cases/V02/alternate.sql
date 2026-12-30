WITH decision AS (
  SELECT json_extract(:payload, '$.recommendation') AS report,
         json_extract(:payload, '$.verdict') AS verdict,
         json_extract(:payload, '$.blockers') AS blockers
)
SELECT iif(verdict = 'pass' AND blockers = 0, iif(report = '准出', 'pass', 'review'), 'block') AS status
FROM decision;
