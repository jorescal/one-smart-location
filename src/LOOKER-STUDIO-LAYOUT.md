# Looker Studio report: Meraki-style Location Analytics, one page per site

Builds a report like Meraki Dashboard → Organization → Location Analytics, with one page per site:

| Page | Site filter | Devices |
|---|---|---|
| Site A | `site` = `Site A` | AP 1, AP 2, Site A firewall |
| Site B | `site` = `Site B` | Site B firewall, AP 3 |

Each page has the same layout, from top to bottom:

```
┌──────────────────────────────────────────────────────────────┐
│ Site A · Location analytics                [ date range ▾ ]  │  header
├──────────┬──────────┬──────────┬──────────┬──────────────────┤
│ Visitors │Passersby │ Capture  │ Median   │ Devices seen     │  scorecards
│          │          │ rate     │ dwell    │                  │
├──────────┴──────────┴──────────┴──────────┴──────────────────┤
│ PROXIMITY: passersby + visitors (bars), capture rate (line)  │
├──────────────────────────────┬───────────────────────────────┤
│ ENGAGEMENT: time spent       │ LOYALTY: first-time, daily,   │
│ (stacked bars)               │ weekly, monthly (stacked bars)│
├──────────────────────────────┴───────────────────────────────┤
│ VISITORS BY HOUR OF DAY (bars, 0–23 h)                       │
└──────────────────────────────────────────────────────────────┘
```

Graphs only become meaningful after a few days of data. Loyalty needs about 2 weeks.

---


> Site names in this guide (`Site A`, `Site B`) are placeholders: use exactly the names configured in `SITES` for your deployment.

## Step 0: fix the chart you already have

The tooltip showing **Record Count = 2** means the chart is adding the two sites together: v_daily has one row per site per day.

1. Select the chart. In **Metric**, remove **Record Count** (hover over it, then click the ✕).
2. The site filter (Step 3) keeps each page to a single site.

## Step 1: data sources (do this once)

### 1a. Add the other two views

Click **Add data → BigQuery → My projects → {{GCP_PROJECT_NAME}} → location** and add **v_hourly**. Repeat for **v_loyalty**. You'll then have v_daily, v_hourly and v_loyalty.

### 1b. Set data freshness

By default, BigQuery data refreshes only every 12 hours.

1. Go to **Resource → Manage added data sources**.
2. For each of the three sources, click **Edit**, open **Data freshness**, choose **Every 15 minutes**, and click **Done**.

### 1c. Add calculated fields to v_daily

Go to **Resource → Manage added data sources → v_daily → Edit → Add a field** and create each of these:

| Field name | Formula | Type |
|---|---|---|
| Capture rate | `SUM(visitors) / SUM(devices_seen)` | Number → Percent |
| Dwell 5–20 min | `dwell_5_20m` | Number |
| Dwell 20–60 min | `dwell_20_60m` | Number |
| Dwell 1–6 h | `dwell_1_6h` | Number |
| Dwell 6 h+ | `dwell_6h_plus` | Number |

Use **Capture rate** instead of the raw `capture_rate` column. The raw column is a daily ratio, and summing ratios over a week gives the wrong result.

The four dwell fields are just friendlier names for the legend.

In the same editor, set the aggregation of `median_dwell_minutes` to **Average**.

### 1d. v_hourly and v_loyalty field types

- **v_hourly:** set `local_hour` to **Number** and its aggregation to **None** (it's used as a dimension).
- **v_loyalty:** check that `loyalty` is **Text** and `local_date` is **Date**.

## Step 2: build the Site A page

### 2a. Canvas and theme

1. Go to **Theme and layout → Layout → Canvas size → Custom**, and set width **1200** and height **1650**.
2. Under **Theme**, pick a light theme.
3. Use the same colors on every chart:
   - Passersby: grey `#9AA5B1`
   - Visitors: teal `#17715B`
   - Capture rate line: orange `#E07A2E`
4. Rename the page: in the **Page** menu, open **Manage pages**, then **⋮ → Rename**, and type **Site A**.

### 2b. Header (top band, y 20–80)

1. **Insert → Text**, type `Site A · Location analytics`, set it to 24 px bold, and place it at the left.
2. **Add a control → Date range control**, placed at the top right.
3. Set the default range: **Advanced → Start: Today minus 7 days, End: Today**.

### 2c. Scorecards (y 100–200, five across, each about 220 px wide)

**Add a chart → Scorecard** five times, all with data source **v_daily**:

| Scorecard | Metric | Aggregation |
|---|---|---|
| Visitors | `visitors` | Sum |
| Passersby | `passersby` | Sum |
| Capture rate | `Capture rate` (calculated field) | (formula) |
| Median dwell (min) | `median_dwell_minutes` | Average |
| Devices seen | `devices_seen` | Sum |

On each scorecard, set **Date range dimension** to `local_date`. Optionally, turn on **Comparison date range → Previous period** to show the ▲▼ change, as Meraki does.

### 2d. Proximity (y 220–620, full width)

1. **Add a chart → Combo chart**, data source **v_daily**.
2. Set it up as follows:
   - **Dimension:** `local_date`
   - **Metrics:** `passersby`, `visitors`, `Capture rate`
   - **Date range dimension:** `local_date`
3. In the **Style** tab, set each series:
   - Series 1 (passersby): **Bars**, grey.
   - Series 2 (visitors): **Bars**, teal.
   - Series 3 (Capture rate): **Line**, orange, on the **Right** axis.
4. Turn on **Stacked bars**.
5. Title it **Proximity: visitors vs. passersby**.

### 2e. Engagement (y 640–1000, left half)

1. **Add a chart → Stacked column chart**, data source **v_daily**.
2. Set it up as follows:
   - **Dimension:** `local_date`
   - **Metrics:** `Dwell 5–20 min`, `Dwell 20–60 min`, `Dwell 1–6 h`, `Dwell 6 h+`
   - **Date range dimension:** `local_date`
3. Use 4 shades of one color, light to dark, for short to long stays.
4. Title it **Engagement: time spent by visitors**.

### 2f. Loyalty (y 640–1000, right half)

1. **Add a chart → Stacked column chart**, data source **v_loyalty**.
2. Set it up as follows:
   - **Dimension:** `local_date`
   - **Breakdown dimension:** `loyalty`
   - **Metric:** `visitors`
   - **Date range dimension:** `local_date`
3. Under **Sort → Breakdown dimension sort**, choose `loyalty`, ascending.
4. Colors:
   - first_time: light grey
   - monthly_plus: light teal
   - weekly: teal
   - daily: dark teal
5. Title it **Loyalty: how often visitors return**.
6. Optional: add a chart filter `history_complete` = true to hide the first 29 days after launch (7 Oct 2026), when there's not yet a full 30-day history. Alternatively, keep them and add a note under the chart.

### 2g. Visitors by hour (y 1020–1380, full width)

1. **Add a chart → Column chart**, data source **v_hourly**.
2. Set it up as follows:
   - **Dimension:** `local_hour`
   - **Metric:** `visitors`
   - **Date range dimension:** `local_date`
3. Under **Sort**, choose `local_hour`, ascending.
4. Title it **Visitors by hour of day (Costa Rica time)**.
5. With a 1-day date range this shows that day's hourly pattern. With longer ranges it adds the days together, which shows the typical busy hours.

### 2h. Footnote (y 1400)

Add a text box with this note:

> Visitor = strong signal (≥ −80 dBm) for 5+ minutes. Passerby = seen but not a visitor. Randomized (private) MACs excluded. Source: Meraki Scanning API → BigQuery `location`, refreshed every 15 min.

## Step 3: lock the page to its site

Looker Studio filters belong to one data source, so each page needs **three** filters, one per view.

1. Click an empty part of the canvas, then go to **Page → Current page settings → Setup → Filters → Add a filter**.
2. Create the first filter:
   - Name: `Site A (daily)`
   - Data source: **v_daily**
   - Rule: **Include** `site` **Equal to (=)** `Site A`
   - Click **Save**.
3. Repeat for **v_hourly** (`Site A (hourly)`) and **v_loyalty** (`Site A (loyalty)`).
4. Make sure the three filters are listed under the page's filters.

Check that the scorecards no longer include Site B. The site text must match exactly, including the space and capitals: `Site A`, `Site B`.

## Step 4: duplicate for Site B

1. Go to **Page → Manage pages**. On Site A, choose **⋮ → Duplicate**, and rename the copy **Site B**.
2. On the new page, remove its three filters: **Page → Current page settings → Filters**, then click ✕ on each.
3. Create three new filters, the same way as Step 3, with value `Site B` (for example `Site B (daily)`).
4. Change the header text to `Site B · Location analytics`.

Optional: add **Insert → Navigation** or set **Theme and layout → Navigation type → Left** so viewers can switch between pages, like Meraki's network selector.

## Step 5: finish

- Rename the report (top left) to **One Smart · Location Analytics**.
- Click **View** to check both pages.
- **Share:** add people as Viewers. Viewers see the data with the report owner's credentials, so they need no GCP access. Keep it within ONC until the external-user phase.

## Adding a site later

Add the site's AP MACs to `SITES` and redeploy. Then duplicate a page and change its three filters to the new site name.

## Troubleshooting

| What you see | Cause / fix |
|---|---|
| Numbers doubled or "Record Count 2" | Page filter missing or not applied to that chart's data source (Step 3) |
| Capture rate over 100% or odd | Using the raw `capture_rate` with SUM: switch to the calculated **Capture rate** |
| Today's data missing | Data freshness still 12 h (Step 1b), or date range ends yesterday |
| Loyalty all "first_time" | Normal for the first days; repeat classes need visits on more than one day. Loyalty updates hourly (at :10) from `visitor_days` |
| Empty hourly chart | Date range dimension not set to `local_date` on that chart |

## As built (2026-12-14)

The report **One Smart · Location Analytics** follows this guide, with these differences:

| Guide | As built | Why |
|---|---|---|
| Step 3: three page-level filters per page | One **Drop-down list** control per page on `site` (default `Site A` / `Site B`), next to the date range control | A page filter is tied to one data source; with three data sources on the page Looker Studio shows it struck through and filters nothing. A control filters every chart whose data source has a field with the same ID (`site` in all three views), so one control covers the whole page. Viewers can also switch site from it |
| Step 1b: freshness every 15 minutes | **Every hour** on all three sources | Since item 2 each read also evaluates the device profile; hourly keeps viewing well inside the free tier, and loyalty only changes hourly anyway |
| Step 1c: four calculated dwell fields | The four `dwell_*` fields **renamed** in `v_daily` (Dwell 5–20 min, Dwell 20–60 min, Dwell 1–6 h, Dwell 6 h+) | Same legend, fewer fields |
| Step 1d: `local_hour` as Number | Left as Looker's **Hour** type | Sorts 0–23 and labels as 12AM…11PM |
| Field names | Renamed in each data source: `visitors`→Visitors, `passersby`→Passersby, `devices_seen`→Devices seen, `median_dwell_minutes`→Median dwell (min), `avg_dwell_minutes`→Avg dwell (min), `local_date`→Date, `local_hour`→Hour, `site`→Site, `loyalty`→Loyalty | Scorecards and legends show readable labels; field IDs stay the same, so the shared `site` filter still works |
| Canvas size | Custom 1200 × 1460 px (report-wide) | No empty space below the footnote |
| Step 2f: loyalty colours | Set with **Resource → Manage dimension value colours** (daily dark teal, weekly teal, monthly_plus light teal, first_time grey) | They then hold on every chart and page |
| — | Date range control default: **last 7 days (excluding today)** | |
| — | Engagement and loyalty bars: **Number of bars 400**, "Others" off; hourly: 24 bars | Otherwise Looker shows 10 bars plus "Others" |

The Proximity chart is a *Stacked combo chart*: passersby grey `#9AA5B1` and visitors teal `#17715B` as stacked bars,
Capture rate an orange `#E07A2E` line on the right axis.
