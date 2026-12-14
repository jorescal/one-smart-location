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

-- Device profiles and classes (open item 13a). One row per hashed MAC per site, over the
-- last 30 days (America/Costa_Rica). Thresholds are in the params CTE. First matching class wins:
--   infrastructure      on >= 5 days, and either heard in >= 80 % of the clock hours since it first
--                       appeared, or (always-on at weak signal, e.g. a neighbour's IoT) heard in >= 160 of
--                       the 168 weekday-hour slots and >= 55 % of hours while mostly NOT on our Wi-Fi
--                       (APs, cameras, printers, always-on IoT) -> the own-equipment exclusion list (item 2)
--                       Tuned 2026-12-12 on real data (first cut: 80 % and 7 days only).
--   resident            present on >= 15 of 30 days, and on >= 8 of those days also at night (00:00-04:59)
--   regular_visitor     a visit (>= 5 min at >= -80 dBm, same rule as v_sessions) on >= 4 days
--   occasional_visitor  a visit on 1-3 days
--   passerby            seen, never a visit
-- Randomized MACs are kept: a phone's private Wi-Fi address is stable per network, so it profiles
-- normally; a rotating probe MAC just shows up as a one-day passerby. class_confident = FALSE while
-- the device has less than 14 days of history in the window (new devices get a provisional class).
-- first_seen covers all retained sightings (up to 400 days); that subquery reads only 3 columns.
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_device_profile` AS
WITH params AS (
  SELECT 0.80 AS infra_hour_share, 5 AS infra_min_days,
         160 AS infra_alt_slots, 0.55 AS infra_alt_share, 0.5 AS infra_alt_max_wifi,
         15 AS resident_days, 8 AS resident_nights,
         4 AS regular_visit_days, 14 AS confident_days
),
s AS (  -- literal 30-day filter so BigQuery prunes partitions of sightings
  SELECT site, mac_hash, time, rssi_dbm, randomized, watchlist, manufacturer, os, nearest_ap_mac,
         DATETIME(time, 'America/Costa_Rica') AS lt
  FROM `${PROJECT}.${DATASET}.sightings`
  WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY) AND site IS NOT NULL
),
first_ever AS (
  SELECT site, mac_hash, MIN(time) AS first_seen
  FROM `${PROJECT}.${DATASET}.sightings`
  WHERE site IS NOT NULL
  GROUP BY 1, 2
),
base AS (
  SELECT site, mac_hash,
    LOGICAL_OR(randomized) AS randomized,
    LOGICAL_OR(watchlist) AS watchlist,
    MAX(manufacturer) AS manufacturer,
    MAX(os) AS os,
    MAX(time) AS last_seen,
    COUNT(*) AS sightings_30d,
    COUNT(DISTINCT TIMESTAMP_TRUNC(time, HOUR)) AS hours_heard,
    APPROX_QUANTILES(rssi_dbm, 2)[SAFE_OFFSET(1)] AS median_rssi_dbm,  -- NULLs ignored
    COUNTIF(rssi_dbm IS NULL) / COUNT(*) AS on_wifi_share               -- NULL rssi = associated (v2)
  FROM s
  GROUP BY 1, 2
),
daily AS (
  SELECT site, mac_hash, DATE(lt) AS d, LOGICAL_OR(EXTRACT(HOUR FROM lt) < 5) AS night
  FROM s
  GROUP BY 1, 2, 3
),
days AS (
  SELECT site, mac_hash, COUNT(*) AS days_present_30d, COUNTIF(night) AS night_days_30d
  FROM daily
  GROUP BY 1, 2
),
how AS (  -- hour of week: on how many days was the device heard in that weekday-hour
  SELECT site, mac_hash, EXTRACT(DAYOFWEEK FROM lt) AS dow, EXTRACT(HOUR FROM lt) AS hr,
         COUNT(DISTINCT DATE(lt)) AS days
  FROM s
  GROUP BY 1, 2, 3, 4
),
how_agg AS (
  SELECT site, mac_hash,
    COUNT(*) AS active_hours_of_week,  -- of 168
    ARRAY_AGG(STRUCT(dow, hr AS hour, days) ORDER BY dow, hr) AS hour_of_week,
    ARRAY_AGG(STRUCT(dow, hr) ORDER BY days DESC, dow, hr LIMIT 1)[OFFSET(0)] AS peak
  FROM how
  GROUP BY 1, 2
),
marked AS (  -- sessions: same rules as v_sessions, but randomized MACs included
  SELECT site, mac_hash, time, rssi_dbm,
    IF(TIMESTAMP_DIFF(time, LAG(time) OVER w, MINUTE) <= 20, 0, 1) AS new_session
  FROM s
  WHERE rssi_dbm IS NULL OR rssi_dbm >= -85
  WINDOW w AS (PARTITION BY site, mac_hash ORDER BY time)
),
sess AS (
  SELECT site, mac_hash, session_no,
    MIN(time) AS start_time,
    TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) / 60 AS dwell_minutes,
    (MAX(COALESCE(rssi_dbm, 0)) >= -80 AND TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) >= 300) AS is_visit
  FROM (
    SELECT *, SUM(new_session) OVER (PARTITION BY site, mac_hash ORDER BY time) AS session_no
    FROM marked
  )
  GROUP BY 1, 2, 3
),
sess_sum AS (
  SELECT site, mac_hash,
    COUNT(*) AS sessions_30d,
    COUNTIF(is_visit) AS visits_30d,
    COUNT(DISTINCT IF(is_visit, DATE(start_time, 'America/Costa_Rica'), NULL)) AS visit_days_30d,
    APPROX_QUANTILES(dwell_minutes, 2)[OFFSET(1)] AS median_dwell_minutes,
    APPROX_QUANTILES(IF(is_visit, dwell_minutes, NULL), 2)[SAFE_OFFSET(1)] AS median_visit_minutes
  FROM sess
  GROUP BY 1, 2
),
ap AS (
  SELECT site, mac_hash,
    ARRAY_AGG(nearest_ap_mac ORDER BY n DESC, nearest_ap_mac LIMIT 1)[OFFSET(0)] AS preferred_ap_mac,
    COUNT(*) AS aps_heard
  FROM (
    SELECT site, mac_hash, nearest_ap_mac, COUNT(*) AS n
    FROM s WHERE nearest_ap_mac IS NOT NULL
    GROUP BY 1, 2, 3
  )
  GROUP BY 1, 2
),
joined AS (
  SELECT b.*, f.first_seen, d.days_present_30d, d.night_days_30d,
    h.active_hours_of_week, h.hour_of_week, h.peak,
    COALESCE(ss.sessions_30d, 0) AS sessions_30d,
    COALESCE(ss.visits_30d, 0) AS visits_30d,
    COALESCE(ss.visit_days_30d, 0) AS visit_days_30d,
    ss.median_dwell_minutes, ss.median_visit_minutes,
    a.preferred_ap_mac, a.aps_heard,
    -- hours the device could have been heard: since it first appeared, at most the 30-day window
    TIMESTAMP_DIFF(CURRENT_TIMESTAMP(),
      GREATEST(f.first_seen, TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)), HOUR) + 1 AS possible_hours,
    TIMESTAMP_DIFF(CURRENT_TIMESTAMP(),
      GREATEST(f.first_seen, TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)), DAY) AS history_days
  FROM base b
  JOIN first_ever f USING (site, mac_hash)
  JOIN days d USING (site, mac_hash)
  JOIN how_agg h USING (site, mac_hash)
  LEFT JOIN sess_sum ss USING (site, mac_hash)
  LEFT JOIN ap a USING (site, mac_hash)
)
SELECT
  j.site, j.mac_hash,
  CASE
    WHEN j.days_present_30d >= p.infra_min_days
         AND (j.hours_heard / j.possible_hours >= p.infra_hour_share
              OR (j.active_hours_of_week >= p.infra_alt_slots
                  AND j.hours_heard / j.possible_hours >= p.infra_alt_share
                  AND j.on_wifi_share < p.infra_alt_max_wifi)) THEN 'infrastructure'
    WHEN j.days_present_30d >= p.resident_days AND j.night_days_30d >= p.resident_nights THEN 'resident'
    WHEN j.visit_days_30d >= p.regular_visit_days THEN 'regular_visitor'
    WHEN j.visit_days_30d >= 1 THEN 'occasional_visitor'
    ELSE 'passerby'
  END AS device_class,
  j.history_days >= p.confident_days AS class_confident,
  j.watchlist, j.randomized, j.manufacturer, j.os,
  j.first_seen, j.last_seen, j.history_days,
  j.days_present_30d, j.night_days_30d, j.sightings_30d,
  ROUND(LEAST(j.hours_heard / j.possible_hours, 1), 3) AS hour_share,
  j.active_hours_of_week,
  ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][OFFSET(j.peak.dow - 1)] AS peak_weekday,
  j.peak.hr AS peak_hour_local,
  j.hour_of_week,  -- ARRAY<STRUCT<dow 1=Sun, hour, days>>, non-empty slots only
  j.sessions_30d, j.visits_30d, j.visit_days_30d,
  ROUND(j.median_dwell_minutes, 1) AS median_dwell_minutes,
  ROUND(j.median_visit_minutes, 1) AS median_visit_minutes,
  j.preferred_ap_mac, j.aps_heard,
  j.median_rssi_dbm,
  CASE
    WHEN j.median_rssi_dbm IS NULL THEN 'associated'  -- v2 reports rssi 0 for associated clients
    WHEN j.median_rssi_dbm >= -65 THEN 'near'
    WHEN j.median_rssi_dbm >= -80 THEN 'mid'
    ELSE 'far'
  END AS rssi_band,
  ROUND(j.on_wifi_share, 3) AS on_wifi_share
FROM joined j CROSS JOIN params p;


-- Own-equipment exclusion list (open item 2): devices classed as infrastructure by v_device_profile
-- (cameras, printers, always-on IoT, incl. neighbours' always-on devices at weak signal).
-- v_sessions (and so v_hourly), v_daily and v_loyalty leave these out. The list follows the
-- rolling 30-day profile, so it also applies to past days.
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_own_equipment` AS
SELECT site, mac_hash
FROM `${PROJECT}.${DATASET}.v_device_profile`
WHERE device_class = 'infrastructure';


CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_sessions` AS
WITH s AS (
  SELECT x.site, x.mac_hash, x.time, x.rssi_dbm
  FROM `${PROJECT}.${DATASET}.sightings` x
  LEFT JOIN `${PROJECT}.${DATASET}.v_own_equipment` o USING (site, mac_hash)
  WHERE NOT x.randomized AND (x.rssi_dbm IS NULL OR x.rssi_dbm >= -85)  -- NULL = associated client (v2 rssi 0), always near
    AND o.mac_hash IS NULL  -- item 2: own equipment / always-on devices are not visitors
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
  SELECT x.site, DATE(x.time, 'America/Costa_Rica') AS local_date, x.mac_hash
  FROM `${PROJECT}.${DATASET}.sightings` x
  LEFT JOIN `${PROJECT}.${DATASET}.v_own_equipment` o USING (site, mac_hash)
  WHERE NOT x.randomized AND o.mac_hash IS NULL  -- item 2: exclude own equipment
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
  SELECT DISTINCT v.site, v.mac_hash, v.local_date
  FROM `${PROJECT}.${DATASET}.visitor_days` v
  LEFT JOIN `${PROJECT}.${DATASET}.v_own_equipment` o USING (site, mac_hash)
  WHERE o.mac_hash IS NULL  -- item 2: osl-daily-rollup still writes them; excluded here at read time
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


-- Unknown devices per site per clock hour (open item 13b). Unknown = not watchlisted, not randomized
-- (same rule as the hourly unknown_summary alert) and not own equipment (item 2, v_own_equipment).
-- Last 63 days, one row per site and hour including empty hours. data_ok = FALSE when the site sent no
-- sighting at all that hour (pipeline or AP down: own equipment is always heard), so those hours stay
-- out of the baseline. Costa Rica has no DST, so UTC hours line up with local hours.
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_unknown_hourly` AS
WITH sites AS (
  SELECT DISTINCT site FROM `${PROJECT}.${DATASET}.sightings`
  WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 63 DAY) AND site IS NOT NULL
),
hours AS (
  SELECT site, h AS hour_start
  FROM sites, UNNEST(GENERATE_TIMESTAMP_ARRAY(
    TIMESTAMP_TRUNC(TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 63 DAY), HOUR),
    TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), INTERVAL 1 HOUR)) AS h
),
s AS (
  SELECT x.site, TIMESTAMP_TRUNC(x.time, HOUR) AS hour_start, x.mac_hash, x.watchlist, x.randomized,
         o.mac_hash IS NOT NULL AS own
  FROM `${PROJECT}.${DATASET}.sightings` x
  LEFT JOIN `${PROJECT}.${DATASET}.v_own_equipment` o USING (site, mac_hash)
  WHERE x.time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 64 DAY) AND x.site IS NOT NULL
),
agg AS (
  SELECT site, hour_start,
    COUNT(*) AS sightings,
    COUNT(DISTINCT IF(NOT watchlist AND NOT randomized AND NOT own, mac_hash, NULL)) AS unknown_devices,
    COUNT(DISTINCT IF(randomized, mac_hash, NULL)) AS randomized_macs,
    COUNT(DISTINCT IF(own, mac_hash, NULL)) AS own_devices
  FROM s
  GROUP BY 1, 2
)
SELECT
  h.site, h.hour_start,
  DATETIME(h.hour_start, 'America/Costa_Rica') AS local_hour_start,
  EXTRACT(DAYOFWEEK FROM DATETIME(h.hour_start, 'America/Costa_Rica')) AS dow,  -- 1 = Sunday
  EXTRACT(HOUR FROM DATETIME(h.hour_start, 'America/Costa_Rica')) AS hour,
  COALESCE(a.unknown_devices, 0) AS unknown_devices,
  COALESCE(a.randomized_macs, 0) AS randomized_macs,
  COALESCE(a.own_devices, 0) AS own_devices,
  a.sightings IS NOT NULL AS data_ok,
  h.hour_start = TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR) AS partial_hour
FROM hours h
LEFT JOIN agg a USING (site, hour_start);


-- Per-site baseline and anomaly score (open item 13b). For each hour of the last 14 days: the usual
-- unknown-device count for the same weekday and hour over the previous 8 weeks (median, with the
-- quartiles as the usual range), and a robust score = (now - usual) / spread, where spread is the
-- larger of IQR/1.349, sqrt(usual) (count noise) and 1. anomaly = 'high' / 'low' when |score| >= 3
-- and the count is at least 3 devices away from usual; NULL score with fewer than 3 baseline weeks,
-- for the running (partial) hour, and for hours with data_ok = FALSE. Feeds PRTG (latest complete
-- hour per site) and the Splunk osl:anomaly events (docs/splunk-feed.md).
CREATE OR REPLACE VIEW `${PROJECT}.${DATASET}.v_unknown_anomaly` AS
WITH params AS (SELECT 3.0 AS min_score, 3 AS min_delta, 3 AS min_weeks),
u AS (SELECT * FROM `${PROJECT}.${DATASET}.v_unknown_hourly`),
base AS (
  SELECT c.site, c.hour_start,
    COUNT(p.hour_start) AS baseline_weeks,
    APPROX_QUANTILES(p.unknown_devices, 4) AS q
  FROM u c
  LEFT JOIN u p
    ON p.site = c.site AND p.dow = c.dow AND p.hour = c.hour
   AND p.hour_start < c.hour_start
   AND p.hour_start >= TIMESTAMP_SUB(c.hour_start, INTERVAL 56 DAY)
   AND p.data_ok AND NOT p.partial_hour
  WHERE c.hour_start >= TIMESTAMP_SUB(TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), INTERVAL 14 DAY)
  GROUP BY 1, 2
),
scored AS (
  SELECT c.site, c.hour_start, c.local_hour_start, c.dow, c.hour, c.data_ok, c.partial_hour,
    c.unknown_devices AS unknown_now, c.randomized_macs, b.baseline_weeks,
    b.q[SAFE_OFFSET(2)] AS unknown_usual,
    b.q[SAFE_OFFSET(1)] AS usual_low,
    b.q[SAFE_OFFSET(3)] AS usual_high,
    IF(b.baseline_weeks >= p.min_weeks AND c.data_ok AND NOT c.partial_hour,
       (c.unknown_devices - b.q[SAFE_OFFSET(2)])
         / GREATEST((b.q[SAFE_OFFSET(3)] - b.q[SAFE_OFFSET(1)]) / 1.349, SQRT(GREATEST(b.q[SAFE_OFFSET(2)], 1)), 1),
       NULL) AS score,
    p.min_score, p.min_delta
  FROM u c
  JOIN base b USING (site, hour_start)
  CROSS JOIN params p
)
SELECT site, hour_start, local_hour_start, dow, hour, unknown_now, unknown_usual, usual_low, usual_high,
  baseline_weeks, ROUND(score, 2) AS score,
  CASE
    WHEN score >= min_score AND unknown_now - unknown_usual >= min_delta THEN 'high'
    WHEN score <= -min_score AND unknown_usual - unknown_now >= min_delta THEN 'low'
  END AS anomaly,
  randomized_macs, data_ok, partial_hour
FROM scored;
