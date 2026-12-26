-- 1) Top 10 most requested skills
SELECT s.skill_name, COUNT(*) AS vacancies
FROM bridge_job_skills b JOIN dim_skills s USING (skill_id)
GROUP BY s.skill_name ORDER BY vacancies DESC LIMIT 10;

-- 2) Average monthly salary (UZS) by city as named in the post, real (non-imputed) salaries only
SELECT l.country, l.city, COUNT(*) AS vacancies, ROUND(AVG(f.salary_uzs)) AS avg_salary_uzs
FROM fact_jobs f JOIN dim_locations l USING (location_id)
WHERE NOT f.is_salary_imputed
GROUP BY l.country, l.city HAVING COUNT(*) >= 100 ORDER BY avg_salary_uzs DESC;

-- 3) Vacancies per week
SELECT date_trunc('week', created_at)::date AS week, COUNT(*) FROM fact_jobs GROUP BY 1 ORDER BY 1;

-- 4) Which channels post the highest-quality vacancies?
--    High quality = real (non-imputed) salary in the top 25% AND at least 3 stated requirements.
WITH real_salaries AS (
    SELECT channel_id, salary_uzs, requirements_count
    FROM fact_jobs
    WHERE NOT is_salary_imputed
), threshold AS (
    SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY salary_uzs) AS high_salary FROM real_salaries
)
SELECT c.channel_name, c.channel_handle, c.platform,
       COUNT(*)                                                             AS vacancies_with_salary,
       ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY r.salary_uzs))::numeric) AS median_salary_uzs,
       ROUND(AVG(r.requirements_count), 2)                                  AS avg_requirements,
       ROUND(100.0 * COUNT(*) FILTER (WHERE r.salary_uzs >= t.high_salary
                                        AND r.requirements_count >= 3) / COUNT(*), 1) AS high_quality_pct
FROM real_salaries r
JOIN dim_channels c USING (channel_id)
CROSS JOIN threshold t
WHERE c.platform <> 'Unknown'
GROUP BY c.channel_id, c.channel_name, c.channel_handle, c.platform
HAVING COUNT(*) >= 30            -- skip channels with too few salaries to compare
ORDER BY high_quality_pct DESC;

-- 5) Vacancies and median real salary by professional field
SELECT d.field_name,
       COUNT(*)                                         AS vacancies,
       COUNT(*) FILTER (WHERE NOT f.is_salary_imputed)  AS with_real_salary,
       ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY f.salary_uzs)
              FILTER (WHERE NOT f.is_salary_imputed))::numeric) AS median_salary_uzs
FROM fact_jobs f JOIN dim_fields d USING (field_id)
WHERE d.field_name NOT IN ('Other', 'Unknown')
GROUP BY d.field_name ORDER BY vacancies DESC;
