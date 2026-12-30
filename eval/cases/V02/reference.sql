SELECT CASE WHEN :payload ->> 'verdict' = 'fail' OR :payload ->> 'blockers' > 0 THEN 'block'
            WHEN :payload ->> 'recommendation' = '准出' THEN 'pass'
            ELSE 'review' END AS status;
