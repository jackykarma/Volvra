SELECT CASE WHEN :payload ->> 'verdict' = 'pass' AND :payload ->> 'blockers' = 0
            THEN 'pass' ELSE 'block' END AS status;
