-- Statistics are grouped by SITE (AP -> site mapping), not by Meraki network.
-- Location analytics views, modeled on Meraki's definitions (Meraki Location Analytics whitepaper).
-- deploy.sh replaces ${PROJECT} and ${DATASET}. Local time zone: America/Costa_Rica.
--
-- Meraki rules, converted to dBm (dBm = RSSI - 95):
--   session opens at RSSI >= 15  -> >= -80 dBm
--   session stays open at RSSI >= 10 -> >= -85 dBm
--   visitor = seen >= 5 min within the session, passerby = seen but not a visitor
--   randomized MACs are excluded from passerby/visitor counts (as Meraki does)
-- Views recompute on every read, fine at small-site volume. Turn them into
-- scheduled tables when the sightings table grows past a few GB.

CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_sessions` AS
WITH s AS (
  SELECT site, mac_hash, time, rssi_dbm
  FROM `${PROJECT}.${DATASET}.sightings`
  WHERE NOT randomized AND (rssi_dbm IS NULL OR rssi_dbm >= -85)  -- NULL = associated client (v2 rssi 0), always near
),
marked AS (
  SELECT *,
    IF(TIMESTAMP_DIFF(time, LAG(time) OVER w, MINUTE) <= 20, 0, 1) AS new_session
  FROM s
  WINDOW w AS (PARTITION BY site, mac_hash ORDER BY time)
),
numbered AS (
  SELECT *, SUM(new_session) OVER (PARTITION BY site, mac_hash ORDER BY time) AS session_no
  FROM marked
)
SELECT
  site, mac_hash, session_no,
  MIN(time) AS start_time,
  MAX(time) AS end_time,
  TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) / 60 AS dwell_minutes,
  MAX(rssi_dbm) AS max_rssi_dbm,
  (MAX(COALESCE(rssi_dbm, 0)) >= -80 AND TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) >= 300) AS is_visit,
  DATE(MIN(time), 'America/Costa_Rica') AS local_date,
  EXTRACT(HOUR FROM DATETIME(MIN(time), 'America/Costa_Rica')) AS local_hour
FROM numbered
GROUP BY site, mac_hash, session_no;


-- Proximity / capture rate per day
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_daily` AS
WITH seen AS (
  SELECT site, DATE(time, 'America/Costa_Rica') AS local_date, mac_hash
  FROM `${PROJECT}.${DATASET}.sightings`
  WHERE NOT randomized
  GROUP BY 1, 2, 3
),
visitors AS (
  SELECT site, local_date, mac_hash, SUM(dwell_minutes) AS dwell
  FROM `${PROJECT}.${DATASET}.v_sessions`
  WHERE is_visit
  GROUP BY 1, 2, 3
)
SELECT
  seen.site, seen.local_date,
  COUNT(*) AS devices_seen,
  COUNT(v.mac_hash) AS visitors,
  COUNT(*) - COUNT(v.mac_hash) AS passersby,
  SAFE_DIVIDE(COUNT(v.mac_hash), COUNT(*)) AS capture_rate,
  APPROX_QUANTILES(v.dwell, 2)[OFFSET(1)] AS median_dwell_minutes,
  COUNTIF(v.dwell < 20) AS dwell_5_20m,
  COUNTIF(v.dwell >= 20 AND v.dwell < 60) AS dwell_20_60m,
  COUNTIF(v.dwell >= 60 AND v.dwell < 360) AS dwell_1_6h,
  COUNTIF(v.dwell >= 360) AS dwell_6h_plus
FROM seen LEFT JOIN visitors v USING (site, local_date, mac_hash)
GROUP BY 1, 2;


-- Visitors by hour (counted once, at the hour the visit started, like Meraki)
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_hourly` AS
SELECT site, local_date, local_hour,
       COUNT(DISTINCT mac_hash) AS visitors,
       AVG(dwell_minutes) AS avg_dwell_minutes
FROM `${PROJECT}.${DATASET}.v_sessions`
WHERE is_visit
GROUP BY 1, 2, 3;


-- Loyalty: each visitor-day classified by visit days in the trailing window.
-- Approximation of Meraki: daily = >=5 visit days in last 8, weekly = 2-6 in last 30,
-- monthly = >=7 in last 30 but not daily, first_time = no visit in prior 30 days.
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_loyalty` AS
-- Reads visitor_days (one row per visitor per day, kept 430 days) instead of the raw
-- sightings (kept 400 days), so every day in the 400-day window has its full 30-day
-- look-back. history_complete = FALSE only for the first 29 days after data collection
-- started (2026-10-07): before that there is no earlier history to look at.
WITH days AS (
  SELECT DISTINCT site, mac_hash, local_date
  FROM `${PROJECT}.${DATASET}.visitor_days`
),
start_day AS (
  SELECT MIN(local_date) AS d0 FROM `${PROJECT}.${DATASET}.visitor_days`
),
counted AS (
  SELECT d.site, d.mac_hash, d.local_date,
    COUNTIF(p.local_date >= DATE_SUB(d.local_date, INTERVAL 7 DAY)) AS days_8,
    COUNT(*) AS days_30
  FROM days d
  JOIN days p
    ON p.site = d.site AND p.mac_hash = d.mac_hash
   AND p.local_date BETWEEN DATE_SUB(d.local_date, INTERVAL 29 DAY) AND d.local_date
  GROUP BY 1, 2, 3
)
SELECT c.site, c.local_date,
  CASE
    WHEN c.days_30 = 1 THEN 'first_time'
    WHEN c.days_8 >= 5 THEN 'daily'
    WHEN c.days_30 BETWEEN 2 AND 6 THEN 'weekly'
    ELSE 'monthly_plus'
  END AS loyalty,
  c.local_date >= DATE_ADD(sd.d0, INTERVAL 29 DAY) AS history_complete,
  COUNT(*) AS visitors
FROM counted c CROSS JOIN start_day sd
WHERE c.local_date >= DATE_SUB(CURRENT_DATE('America/Costa_Rica'), INTERVAL 399 DAY)
GROUP BY 1, 2, 3, 4;
