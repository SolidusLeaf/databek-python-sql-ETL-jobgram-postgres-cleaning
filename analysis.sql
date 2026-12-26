-- 1) Most in-demand skills: 
-- What are the top 5 most requested skills in the 
-- Uzbekistan IT market (or your chosen sector)?

-- Chosen field: Sales & Customer Service

SELECT ds.skill_name, COUNT(*) AS vacancies FROM dim_skills ds
INNER JOIN bridge_job_skills bjs ON bjs.skill_id = ds.skill_id
INNER JOIN fact_jobs fj ON fj.job_id = bjs.job_id 
INNER JOIN dim_locations dl ON fj.location_id = dl.location_id AND dl.country = 'Uzbekistan'
INNER JOIN dim_fields df ON fj.field_id=df.field_id AND df.field_name='Sales & Customer Service'
GROUP BY skill_name ORDER BY vacancies DESC LIMIT 5; 

-- 2) Regional salary disparities: 
-- A) What is the percentage difference in average salaries between Tashkent city and the regions?
-- B) Which region shows the highest growth in the number of job vacancies?

-- A) query
WITH avg_filter AS (
SELECT 
AVG(CASE WHEN l.region='Toshkent shahri' THEN fj.salary_uzs END) AS tashkent_city_avg,
AVG(CASE WHEN l.region<>'Toshkent shahri' THEN fj.salary_uzs END) AS other_reg_avg
FROM fact_jobs fj 
INNER JOIN dim_locations l ON fj.location_id = l.location_id AND l.country='Uzbekistan' 
WHERE l.region NOT IN ('Unknown', 'Outside Uzbekistan') AND NOT fj.is_salary_imputed
)
SELECT 
ROUND(100.0*(tashkent_city_avg-other_reg_avg)/other_reg_avg,2) AS Tashkent_City_diff, -- Tashkent City difference BY other regions
ROUND(100.0*(other_reg_avg-tashkent_city_avg)/tashkent_city_avg,2) AS Other_reg_diff -- Other regions difference BY Tashkent City
FROM avg_filter;

-- B) query
;WITH months_region_found AS(
    SELECT l.region, DATE_TRUNC('month',created_at)::date AS month, COUNT(*) AS vacancies
    FROM fact_jobs fj
    INNER JOIN dim_locations l ON l.location_id = fj.location_id
    WHERE l.region NOT IN ('Unknown', 'Outside Uzbekistan')
    GROUP BY region, DATE_TRUNC('month',created_at)
), previous AS (
    SELECT region, month, vacancies, 
    LAG(vacancies) OVER (PARTITION BY region ORDER BY month) AS prev_vacancies
    FROM months_region_found
)
SELECT region, month, prev_vacancies, vacancies, 
ROUND(100.0*(vacancies - prev_vacancies)/prev_vacancies,2) changed_percent
FROM previous
WHERE prev_vacancies IS NOT NULL AND prev_vacancies>=30 AND month = DATE '2024-11-01'
ORDER BY changed_percent DESC, vacancies DESC;


-- 3) “Golden” professions:
-- Which job categories have the fewest vacancies yet offer the highest salaries? 
-- (An analysis of talent shortages).

WITH low_vacancies AS (
    SELECT o.occupation_name, COUNT(*) AS vacancies, 
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY CASE WHEN NOT fj.is_salary_imputed THEN fj.salary_uzs END) AS median_salary 
FROM fact_jobs fj
    INNER JOIN dim_occupations o ON fj.occupation_id = o.occupation_id
    WHERE  occupation_name<>'Unknown'
    GROUP BY occupation_name
    HAVING COUNT(*) BETWEEN 3 AND 10 AND COUNT(CASE WHEN NOT fj.is_salary_imputed THEN 1 END) >= 3
)
SELECT occupation_name, vacancies, median_salary
FROM low_vacancies
WHERE median_salary > (SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY salary_uzs)FROM fact_jobs WHERE NOT is_salary_imputed)
ORDER BY median_salary DESC, occupation_name LIMIT 10;


-- 4) Company activity: 
-- Which channels post the highest-quality vacancies?
-- High quality = real (non-imputed) salary in the top 25% AND at least 3 stated requirements.
;WITH real_salaries AS (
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

-- 5) Do remote jobs pay more than on-site jobs in Uzbekistan?

WITH avg_filter AS (
SELECT 
AVG(CASE WHEN fj.is_remote_work THEN fj.salary_uzs END) AS remote_work_avg,
AVG(CASE WHEN NOT fj.is_remote_work  THEN fj.salary_uzs END) AS on_site_avg
FROM fact_jobs fj 
INNER JOIN dim_locations l ON fj.location_id = l.location_id AND l.country='Uzbekistan' 
WHERE l.region NOT IN ('Unknown', 'Outside Uzbekistan') AND NOT fj.is_salary_imputed
)
SELECT 
ROUND(100.0*(remote_work_avg-on_site_avg)/on_site_avg,2) AS remote_work_diff, -- Remote avg difference BY on site avg
ROUND(100.0*(on_site_avg-remote_work_avg)/remote_work_avg,2) AS on_site_diff -- On site avg difference BY remote avg
FROM avg_filter;

