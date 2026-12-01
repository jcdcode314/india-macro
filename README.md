# INDIA / MACRO INTELLIGENCE

**Research question.** Can India sustain its rapid economic growth as an emerging market while maintaining monetary and external financial stability amid rising import costs, geopolitical uncertainty and rupee depreciation?

The dashboard tracks real activity, prices, financing conditions and external liquidity. **Overview** opens by default with four groups of charts. Open a chart’s descriptive action for a larger plot, reading guidance and its observation table. **Learn** covers all eight series in four optional steps, with a check you can skip at each step. **Data & sources** explains availability, release timing, independent comparisons and refresh history. EIU and PRS informed the choice of energy, fiscal and external indicators. Bryan Taylor’s study informed the emerging-market context. The source adapters retrieve public official data and run independently of the assignment attachments.

## Reading dates and choosing indicators

The shared toolbar defaults to **Last 5 years** and **All 8 indicators**. **6 core indicators** omits the central government fiscal deficit and Indian basket crude oil from the Overview and combined export. Learn still covers both and identifies them in their lessons. The date and indicator choices carry across views.

- **All available dates** takes its bounds from the chosen indicators, including any published fiscal estimates. **Custom dates** includes both endpoints. A single-day range is valid. The principal figure, chart, comparison and default table and CSV all use the chosen dates. Historical periods use the latest releases for those periods, which may reflect later revisions.
- The date filter follows the dated source record. A published quarterly growth rate or completed monthly average keeps its original reporting period even if the selected dates begin during it. The app calculates any needed year-over-year rates upstream, using comparable unfiltered source history. Empty windows identify that no applicable observation falls within the range.
- **Selected chart observations** is the default data scope. **Selected native observations** exposes the selected period at the source frequency where the chart samples the series. **All source observations** exports the full retained native history for the selected indicator or indicators. Status, actual source date, display and source frequency, reported units, transformation, and provenance travel with each row.
- Detail charts offer keyboard-operable zoom. The viewport stays with the same indicator and analysis window through reruns. Use **Reset chart zoom** to restore the selected date range. A new date scope starts with its full viewport.

## Indicators and sources

| Indicator | Observation and chart treatment | Source and retrieval |
| --- | --- | --- |
| Real GDP growth | Quarterly constant-price GDP growth, % YoY. The 2011–12 and 2022–23 GDP bases appear as separate line segments. The current base takes precedence where coverage overlaps. | MoSPI eSankhyiki NAS JSON. If the API is inaccessible, the adapter reads MoSPI releases and RBI Handbook tables for the same real GDP series. [Series](https://esankhyiki.mospi.gov.in/macroindicators?product=nas) · [API client documentation](https://github.com/nso-india/mospi-esankhyiki) |
| Headline CPI inflation | Monthly All India Combined General CPI, % YoY. Published inflation takes precedence. The 2024 linked history is visibly distinguished from the current series. Missing YoY rates use applicable comparable index levels. | MoSPI eSankhyiki CPI JSON, current and official linked back series. MoSPI releases and the RBI Handbook are fallback publications. [Series](https://esankhyiki.mospi.gov.in/macroindicators?product=cpi) · [CPI methodology FAQ](https://mospi.gov.in/uploads/documents/documents/1770891066052-Annexure_V.pdf) |
| RBI policy repo rate | Annual %. True steps at known effective change dates. The chart identifies an opening setting carried forward from before the range. The default rows retain dated changes and confirmations. The native table exposes the daily source records. | BIS SDMX CSV, series D.IN, dataset WS_CBPOL. The BIS compilation identifies the underlying RBI instrument as the official overnight repo rate since April 2001. [Series](https://data.bis.org/topics/CBPOL/BIS%2CWS_CBPOL%2C1.0/D.IN) · [API docs](https://stats.bis.org/api-doc/v2/) |
| Central government gross fiscal deficit | Annual, % of GDP. Positive figures indicate deficits. The headline uses the latest actual or provisional account in the selected window. Hatched bars and a separate label show estimates. Dots identify provisional bars. Fiscal-year labels use the March year-end. | RBI Handbook index discovers the latest central fiscal indicators table. Reads its official workbook or HTML, retaining the published ratio and status. Union Budget actuals provide a separate comparison. [RBI Handbook](https://www.rbi.org.in/Scripts/AnnualPublications.aspx?head=Handbook%20of%20Statistics%20on%20Indian%20Economy) · [Union Budget](https://www.indiabudget.gov.in/) |
| Indian basket crude oil | Monthly average, USD per barrel. Fiscal-year columns run April through March. The current month-to-date price uses the actual pricing cutoff and appears as an open marker. | PPAC’s English and Hindi workbooks, with the official public table as a fallback. Older periods come from PPAC’s archive and MoPNG’s published petroleum statistics. [PPAC prices](https://ppac.gov.in/prices/international-prices-of-crude-oil) · [MoPNG petroleum statistics](https://www.mopng.gov.in/files/TableManagements/2026-02-25-141451-b06fw-IPNG_Statistics-Report_2024-25.pdf) |
| Current account balance | Quarterly, % of GDP. Surpluses are positive and deficits are negative. The ratio covers goods, services and primary and secondary income, including transfers. The zero line represents balance. | RBI public quarterly BoP release archive. Extracts the published ratio and release vintage. [RBI press releases](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx) · [September 2026 BoP release](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63493) |
| Nominal INR per USD | Daily INR per U.S. dollar. Windows up to 92 days show daily quotes. Longer windows pick the last available dated quote in each selected month. A partial-month marker indicates a cutoff. Tables and tooltips retain the actual quote date. A higher quote means rupee depreciation. The USD value of one rupee is the reciprocal. | Federal Reserve Board H.10 via FRED DEXINUS CSV, with the Board’s direct historical table as a fallback. [CSV](https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXINUS) · [Original H.10 historical table](https://www.federalreserve.gov/releases/h10/hist/dat00_in.htm) |
| Total foreign exchange reserves | Weekly, USD billions. Total reserves include foreign currency assets, gold, SDRs and the IMF reserve position. Windows longer than 730 days pick the last available dated weekly observation in each selected month and flag partial months. Shorter windows show the weekly dates. Valuation effects can change the total. | RBI Handbook weekly tables and Weekly Statistical Supplement workbooks or HTML. Converts published USD millions by dividing by 1,000. [WSS archive](https://www.rbi.org.in/Scripts/WSSViewDetail.aspx?PARAM1=2&TYPE=Section) |

A same-methodology YoY calculation is 100 × (current level ÷ level one year earlier − 1). A quarterly comparison uses the same fiscal quarter four quarters earlier. India’s fiscal year starts in April. Q1 ends in June, Q2 in September, Q3 in December and Q4 in March. The CPI band marks the 4% target and 2%–6% tolerance only during the notified periods beginning on August 5, 2016. [2016 Gazette](https://dea.gov.in/files/circular_document/Inflation_target_Notification_dt_05082016.pdf) · [RBI framework](https://www.rbi.org.in/scripts/FS_Overview.aspx?fn=2752) · [2026–2031 Gazette](https://egazette.gov.in/WriteReadData/2026/271285.pdf)

Comparisons use the latest eligible chart observation and a preceding compatible observation in the same selection. Each sentence names the comparison period. GDP, CPI, and deficit changes use percentage points. Repo changes use basis points, with 100 basis points per percentage point. Currency differences are in rupees per dollar. The app skips comparisons across methodology breaks or incomplete months. A dated repo carry-in is a visual annotation and is excluded from the observation table and CSV.

## Run locally

The repository tracks three files. `app.py` contains the indicator registry, source parsers, validation, cache and refresh orchestration, Streamlit interface and executable self-tests. `requirements.txt` pins the Python packages. This README documents the workflow and evidence.

Install Python 3.12 and run the following commands. Create the virtual environment alongside the repository.

```sh
git clone https://github.com/jcdcode314/india-macro.git
cd india-macro
python3.12 -m venv ../india-macro-venv
source ../india-macro-venv/bin/activate
python --version
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows, use `py -3.12 -m venv ..\india-macro-venv` and `..\india-macro-venv\Scripts\Activate.ps1` in PowerShell. After startup, open the local URL printed by Streamlit, usually `http://localhost:8501`. The first load may take longer while it locates official archives and downloads historical workbooks.

```sh
python -m py_compile app.py
python app.py --self-test
python app.py --refresh
python app.py --verify
```

`--refresh` retrieves all eight series, prints a JSON event and updates the common cache. It exits with 0 after a complete or recently completed check, 2 after a partial refresh, and 3 after a failed refresh. `--verify` compares the cached records with separate official releases and returns 2 if a check fails or remains unverified. `--self-test` runs deterministic fixtures covering source parsing, historical scope, status and methodology distinctions, source failure and recovery, reference retries, cache behavior and Streamlit navigation.

## Streamlit Community Cloud

The GitHub repository is `jcdcode314/india-macro`. The public deployment uses `main` and `app.py`. The pinned dependencies and app are tested with Python 3.12 and 3.14. The existing service has reported Python 3.14 in **Data & sources → Refresh settings**. Selecting a different Python version for the existing URL requires deleting and redeploying the instance through Community Cloud. The GitHub update preserves the existing deployment. [Public dashboard](https://india-macro.streamlit.app/) · [Streamlit runtime documentation](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app/upgrade-python)

1. Open Streamlit Community Cloud and sign in. Authorize access to the GitHub repository if prompted. [Streamlit Community Cloud](https://share.streamlit.io/)
2. Choose **Create app**, then choose the option to deploy from GitHub. Select repository `jcdcode314/india-macro`, branch `main` and entry point `app.py`.
3. Enter `india-macro` as the subdomain. If it is unavailable, try `india-macro-intelligence`.
4. In **Advanced settings**, select **Python 3.12**. The public feeds require no secrets for the standard setup. Supply the optional settings below only when using shared storage or changing refresh behavior.
5. Deploy. Inspect the logs for dependency installation, application startup and feed errors. Open the actual deployed URL and check Overview, Learn and Data & sources. Expand the verification records and check the automatic refresh history.
6. Verify viewing permissions from a separate signed-out window or from the professor’s intended account. Record the working URL for submission. [Streamlit deployment documentation](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)

## Refresh, caching and scheduling

The app retrieves sources on a cold start and checks for overdue updates on session startup. A Streamlit fragment polls a shared store once per minute during an active session. It queues a background retrieval if the configured source interval has elapsed. The default source interval is 24 hours. Changing the view, dates or quiz answer uses the displayed cache. **Refresh official data** in Data & sources requests a manual check. A lock and minimum 60-second spacing coordinate checks on the same store.

Each source succeeds or fails independently. The last successful retrieval and last complete eight-source refresh advance on their corresponding successes. A failed source can keep its last validated observations and shows **Cached**. **Pause visible updates** keeps the displayed snapshot fixed while source checks continue. A separate notice identifies a newer snapshot, and **Apply newer data** updates the page with the selected reading context still in place.

For a demonstration, turn on **Automatic refresh demonstration** in Data & sources and keep the page open. The default demonstration interval is 60 seconds. When the displayed **Last complete refresh** advances, check **Refresh history** for an **Automatic** event. Expand **Per-source records for this event** or download the history CSV to capture the old and new retrieval timestamps, counts and observation dates. Turn off demonstration mode after collecting evidence. An unchanged official dataset can be a successful refresh.

The application saves the eight validated datasets, the last 80 refresh events and up to 250 recent changes in an atomically replaced JSON snapshot. With the default configuration, the runtime directory is under the system temporary directory and is shared by headless and UI processes running from the same checkout. Set the cache directory to a persistent writable location for a scheduled host. A Community Cloud restart can erase local files. An existing valid cache in the prior format can display while the new adapters retrieve fresh observations. When the hosted app hibernates, there is no active-session timer. It checks for overdue data on the next session. [Timed Streamlit fragments](https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment) · [Managing Community Cloud apps](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app)

| Setting | Default or purpose |
| --- | --- |
| `INDIA_MACRO_CACHE_DIR` | Optional writable local cache directory. Use the same absolute path for the UI and scheduler on one host. The prior `INDIA_MACRO_CACHE` setting remains supported. |
| `INDIA_MACRO_REFRESH_SECONDS` | Optional interval override. Defaults to 86400 seconds and has a 60-second minimum. The prior `INDIA_MACRO_REFRESH_HOURS` environment setting remains supported. |
| `INDIA_MACRO_DEMO` | Set to `true` to open sessions in demonstration mode temporarily. |
| `INDIA_MACRO_DEMO_SECONDS` | Optional demonstration interval. Defaults to 60 seconds. |
| `INDIA_MACRO_S3_BUCKET`, `INDIA_MACRO_S3_KEY`, `AWS_REGION` | Optional AWS S3 snapshot shared across the app and an external scheduler. Default object key is `india-macro/state.json`. Both processes must use the same bucket, region and key. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Optional AWS credentials from the environment or Streamlit Secrets. The AWS SDK also supports its standard credential chain. Restrict read and write access to the snapshot object. |

**Unattended scheduling.** Configure `python app.py --refresh` on an always-on host. For cron, substitute your own absolute paths.

```cron
0 8 * * * INDIA_MACRO_CACHE_DIR=/var/lib/india-macro /opt/india-macro-venv/bin/python /srv/india-macro/app.py --refresh >> /var/lib/india-macro/refresh.log 2>&1
```

On Windows, create a daily Task Scheduler task with the virtual environment’s `python.exe` as the program, `app.py --refresh` as the arguments and the checkout as **Start in**. Set `INDIA_MACRO_CACHE_DIR` in the scheduled account’s environment. A schedule refreshing a Community Cloud app must configure the same persistent S3 object on both hosts. The optional S3 path uses conditional writes and a refresh lease to coordinate hosts. The standard local tests exercise filesystem storage. No external schedule or S3 bucket was provisioned during development.

## Evidence and assignment materials

**Data & sources** gives separate statuses for data availability, freshness and reference checks. Freshness uses a per-series reporting-lag estimate and the latest eligible source period. The independent verification count covers one designated observation per indicator. **Rerun reference checks** contacts the separate reference publications again, including checks that previously failed. A routine data refresh can compare a refreshed cache with an existing reference value. The audit distinguishes the original publisher-check time from the cache comparison time.

The verification CSV records the publication vintage, period, official value, app value, tolerance, difference and both timestamps. The refresh table shows one row per event, and its detail and CSV retain every per-source record. Revision logs and dated source data have separate CSVs.

The original assignment and updated development prompt were supplied separately. The prompt identifies **GPT-6.2** as the prompt-generation model and **November 29, 2026** as its date. OpenAI Codex built the source adapters, interpreted the official documentation, implemented the interface, ran tests and recorded the verification. The observations and numerical references are attributable to the official publishers. The evidence records which checks the coding agent performed.

### Verified observations

The November 29, 2026 development session used primary statistical publications for the following comparisons. The log records times in UTC, which had already rolled over to November 30. Stock and price comparisons use the publishers’ displayed precision. Percentage-point differences are measured on the published scale.

| Indicator and period | Official and app value | Difference and tolerance | Result and independent reference |
| --- | --- | --- | --- |
| GDP, Apr–Jun 2026 | 7.8% and 7.8% | 0.00 pp · ±0.05 pp | Pass · [MoSPI quarterly release, Aug 31](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2304949&lang=1&reg=3) |
| CPI, Oct 2026 | 6.09% and 6.09%, provisional | 0.000 pp · ±0.005 pp | Pass · [MoSPI monthly release, Nov 12](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2335416&lang=1&reg=3) |
| Repo, effective Oct 7, 2026 | 5.50% and 5.50% | 0.000 pp · ±0.005 pp | Pass · [RBI decision](https://www.rbi.org.in/Scripts/FS_Notification.aspx?Id=13727&Mode=0) |
| Gross fiscal deficit, FY 2024–25 actual | 4.8% of GDP in the Budget and 4.76% in the July 2026 RBI table | −0.04 pp · ±0.05 pp | Pass at the Budget's one-decimal precision · [Union Budget 2026–27, Budget at a Glance](https://www.indiabudget.gov.in/doc/Budget_at_Glance/bag1.pdf) |
| Indian basket oil, Oct 2026 completed month | $119.91 and $119.908667 per barrel | −$0.001333 · ±$0.005 | Pass · [PPAC November oil and gas snapshot](https://ppac.gov.in/download.php?file=rep_studies/1795591196_1795087072_Final_Snapshot_of_Indias_Oil_Gas_data_Oct_2026_V2_A5%20%281%29.pdf) |
| Current account, Apr–Jun 2026 | −0.5% and −0.5% of GDP | 0.00 pp · ±0.05 pp | Pass · [RBI October policy publication](https://www.rbi.org.in/Scripts/FS_PressRelease.aspx?prid=63744) |
| INR per USD, Nov 20, 2026 | 92.6700 and 92.6700 | 0.00000 · ±0.00005 | Pass · [Federal Reserve Board H.10](https://www.federalreserve.gov/releases/h10/hist/dat00_in.htm) |
| Reserves, Nov 20, 2026 | USD 700.898 billion and USD 700.898 billion | 0.0000 billion · ±0.0005 billion | Pass · [RBI Nov 27 WSS extract](https://www.rbi.org.in/Scripts/BS_ViewWssExtractdetails.aspx?id=64057) |

### Software and source coverage

The Python 3.12 and 3.14 environments passed the 26 self-tests for this revision. On November 30, a fresh headless `--verify` matched all eight designated observations against their respective references in the validated cache. The November 29 development session also checked the official-source adapters and CSV evidence. The clean headless run `c46c0897-a2d8-4348-a3d3-67c09323af09` completed at **05:13:12 UTC on November 30**. The source log recorded 42 GDP quarters, 130 CPI months, 2,883 dated BIS policy settings, 43 fiscal years including estimates, 92 oil readings, 42 current-account quarters, 2,720 daily FX quotes and 568 weekly reserve observations.

- Quarterly real GDP crosses the 2011–12 and 2022–23 bases. There was no compatible new-base quarterly back series in the tested NAS metadata. CPI uses MoSPI's linked history and labels the boundary to current data. The RBI fiscal KPI represents FY 2024–25 actuals in the July 2026 table. That table labels FY 2025–26 a revised estimate and FY 2026–27 a budget estimate.
- The validated MoPNG oil table starts in April 2019. The latest November PPAC report was month-to-date, so comparisons use October’s completed-month average. The PPAC basket weights changed, including a switch to monthly imported crude weights in March 2026.
- Current-account points represent the quarterly release vintages read by the app. The April–June 2026 release reports a −0.5% preliminary balance and cites a revised −0.4% for April–June 2025. Prior quarters can be revised in later releases. The BIS feed in this development run ended on October 19, 2026. The published rate can be verified on October 7, but a later daily date was unavailable in that feed.
- The charts document associations across different release calendars. Reserves can change with valuation, gold prices and transactions. Growth, oil and currency figures alone cannot identify how much a particular shock contributed to inflation or policy.

### Draft interpretation memo

India is a useful case because strong domestic growth and dependence on imported energy can pull monetary and external conditions in different directions. I asked whether India can sustain rapid growth while preserving price and external stability as import costs and currency pressures rise.

The dashboard shows real GDP growth of **7.8% year over year in April–June 2026**, alongside a preliminary current-account deficit of **0.5% of GDP** in that quarter. Later observations show greater pressure on prices and the currency. October headline CPI inflation was **6.09%**, slightly above the RBI’s **6%** tolerance ceiling, and the RBI raised its repo rate to **5.50%** effective October 7. The completed October Indian basket crude average rose from **$65.08 per barrel in 2025 to $119.91 in 2026**. On November 20, the exchange rate was **₹92.67 per dollar**, compared with **₹88.69** one year earlier. It therefore took more rupees to purchase a dollar.

The observations show that rapid growth coexisted with a modest external deficit in the April–June quarter. They also show later pressure on import costs and inflation. More expensive crude and a weaker rupee can increase the domestic cost of imports, while higher policy rates may restrain demand and investment. Official reserves of **$700.898 billion** on November 20 provide an external liquidity buffer. The central government’s **4.76% of GDP** fiscal deficit is the FY 2024–25 actual and describes a different reference period.

The evidence supports resilience so far, with room for that assessment to change as newer GDP and external data arrive. The data frequencies, release lags, rebasing and potential revisions limit direct comparisons. Reserve movements can reflect valuation as well as transactions. Codex developed the dashboard and recorded the checks against official publications. The findings here use the dated observations and their stated vintages.

### Automatic browser refresh evidence

| Environment and event | Complete refresh time | Verified behavior |
| --- | --- | --- |
| Local baseline after headless retrieval | November 30, 2026, 05:13:12 UTC | The local Streamlit session rendered charts from eight genuine sources and displayed their actual reference periods. |
| Local `Automatic` event `c2b77191-aefa-4f4c-afdf-202b009fe524` | November 30, 2026, 05:16:37 UTC | All eight adapters succeeded. The last complete refresh advanced on screen without a manual refresh. All eight datasets and latest observation dates were unchanged. |
| Local `Automatic` event `63b0bf26-832f-4922-a235-87d505bfb0bf` | November 30, 2026, 13:59:29 UTC | All eight adapters succeeded. GDP updated and the other seven series were unchanged. The paused view retained its displayed timestamp. Applying the new snapshot advanced the timestamp and preserved the GDP detail and chart zoom. |

The intervening automatic event at 05:15:05 UTC recorded a PPAC HTTP 403. The dashboard retained the previous validated oil series and its last successful timestamp until the next complete run. The updated public deployment recorded automatic event `396d66b6-981b-4b21-b199-db1198e2ca07` at **05:24:13 UTC on November 30**. It refreshed all eight sources after demonstration mode was enabled and recorded all eight independent checks as Pass. The hosted export confirms the latest observation dates were unchanged. Seven series were unchanged, and the Federal Reserve series refreshed successfully after a source-format fix. The repository’s prior hosted release separately recorded a startup refresh at 05:08:53 UTC.

### Assignment checklist

| Requirement | Status |
| --- | --- |
| Country and international finance question | India and the growth, price stability and external resilience question are presented at the top of the dashboard and README. |
| Indicator scope | The selector offers **All 8 indicators** by default and **6 core indicators** for a shorter overview. Both selections use the same eight-source refresh cycle. Learn covers all eight. |
| Sources and definitions | Official source links, units, frequencies, latest observation dates and transformations are available in the cards, indicator details and exports. |
| Historical sample and interpretation | Five-year default, custom date range and longer windows. Methodology breaks, incomplete periods, estimates and release lags are disclosed. |
| Automatic retrieval | Passed real local and hosted automatic refreshes. The headless command and instructions support a separate scheduler. |
| Independent checks | The earlier local and hosted exports recorded a passing reference for each of the eight series. The live audit shows the latest result and timestamps for each designated observation. |
| Refresh evidence | Record the timed event from the dashboard's download or attach the local evidence above with its environment identified. |
| Dashboard and prompt | Submit the dashboard URL, repository and original development prompt. Capture a clean dashboard screenshot after the demonstration toggle is off. |
| Interpretation and AI use | The dated draft memo and original prompt provide context for the assignment submission. |

The final submission still needs the original prompt, a screenshot or downloaded refresh evidence, and the reviewed memo. Confirm that the dashboard URL opens for the professor and submit the version of the evidence that corresponds to the environment used.
