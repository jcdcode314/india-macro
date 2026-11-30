# India / Macro Intelligence

Interactive dashboard monitoring India's real GDP growth, CPI inflation, repo rate, fiscal deficit, INR/USD, FX reserves, current account balance, and Indian basket crude oil prices. Designed to assess economic resilience, currency risk and growth potential using official data and automated updates.

**Research question:** Can India sustain rapid growth while maintaining monetary and external financial stability amid import costs, geopolitical uncertainty and rupee depreciation?

## Installation
Target: Python 3.12. Create a virtual environment, activate it, then run:
```sh
python -m pip install -r requirements.txt
python -m py_compile app.py
python app.py --self-test
python app.py --refresh
python -m streamlit run app.py
```
On Streamlit Community Cloud choose this repository, main branch, app.py and Python 3.12 in advanced settings. No API key is required for the configured public sources. The existing deployment runs Python 3.14; the requirements select a compatible pandas wheel there and keep the separately tested Python 3.12 dependency set unchanged.

The **Core** view shows six indicators. Choose **Expanded** to add fiscal deficit and crude oil. Both views use the same refresh and verification pipeline.

## Indicators and provenance

| Indicator | Frequency / units | Retrieval and interpretation |
|---|---|---|
| Real GDP growth | Quarterly, YoY % | MoSPI PIB releases and RBI Handbook constant-price quarterly tables; same-period prior-year calculations within each table and base-year vintage |
| CPI inflation | Monthly, YoY % | RBI Handbook archives and MoSPI releases for national headline CPI |
| Repo rate | Daily, annual % | BIS WS_CBPOL D.IN; RBI policy rate, step chart |
| Fiscal deficit | Annual fiscal year, % GDP | RBI handbook central government fiscal indicators; positive deficit, actual/provisional distinguished from estimates |
| Indian basket crude | Monthly USD/barrel | PPAC public current-table feed and Ministry of Petroleum table IV.4 for historical coverage; April–March mapping, incomplete months distinguished |
| Current account | Quarterly, % GDP | RBI releases and historical balance of payments / nominal GDP tables; surplus positive |
| INR per USD | Daily, INR/USD | Federal Reserve Board H.10 direct, with FRED DEXINUS as a backup; last observed business day of completed month for default chart |
| Total FX reserves | Weekly, USD billions | RBI handbook and weekly statistical supplements; USD millions divided by 1,000 |

The application attempts official-source discovery and uses reference publication URLs when necessary. Historical coverage varies by series. The oil chart leaves a gap between the official archive and current table, and CPI/GDP methodology changes are labeled. No synthetic production observations are included. Source reports supplied for the assignment inform indicator selection; they are not bundled or used as feeds.

## Refresh and storage
Each indicator is refreshed independently, with bounded retries, atomic JSON cache replacement and file locks. Failed requests retain the previous valid observations and last successful retrieval timestamp. No cache means Data Unavailable. UTC retrieval times are separate from economic observation dates. Historical filters do not require a new data fetch. Active sessions check every 15 seconds for a due refresh, on a default 24-hour retrieval schedule; requests run separately so the charts can display previously retrieved data. An open session is needed for this trigger. The refresh logs distinguish automatic, manual, and headless runs. Set INDIA_MACRO_REFRESH_HOURS (default 24) and INDIA_MACRO_CACHE (default ~/.india-macro) to configure the interval and shared persistent cache. Community Cloud does not guarantee unattended scheduled execution or persistent local disk.

For scheduled refresh on a persistent host, use cron, for example:
```cron
0 7 * * * cd /absolute/path/india-macro && /absolute/path/venv/bin/python app.py --refresh
```
On Windows Task Scheduler create a daily trigger, action Start a program, program the virtual environment's python.exe, arguments app.py --refresh, and Start in the repository directory. Configure the same cache environment for both processes. Inspect the command exit code and refresh logs.

## Verification and testing
The app includes benchmark comparisons, isolated self-tests, CSV downloads, refresh and revision history. The benchmark values in app.py are reference checks, not seed observations. A comparison without retrieved data is Not Verified; a difference may reflect revisions and requires investigation. Open Verification & refresh evidence in the app to export the CSV and logs.

**Local verification, November 30, 2026 (UTC):** Python 3.12.14 and the pinned dependencies installed; compilation and all eight self-tests passed. The Streamlit app test rendered six default charts, eight expanded charts and the indicator inspector, and exercised date-window and frequency controls. A live-source headless run retrieved all eight series and matched the following published observations. This proves the source fetch and transformation checks, not unattended Community Cloud operation.

| Indicator | Observation checked | App and source match |
|---|---|---:|
| GDP | Apr–Jun 2026 | 7.8% YoY |
| CPI | Oct 2026 | 6.09% YoY |
| Repo | Oct 7, 2026 | 5.50% |
| Central fiscal deficit | FY 2024–25 | 4.76% of GDP |
| Indian basket crude | Oct 2026 | 119.91 USD/barrel |
| Current account | Apr–Jun 2026 | -0.50% of GDP |
| INR/USD | Nov 20, 2026 | 92.6700 INR per USD |
| FX reserves | Nov 20, 2026 | 700.898 USD billion |

The app's verification CSV contains the official reference URLs, units and transformations. **Hosted verification:** the public dashboard rendered all eight charts and completed its initial automatic data refresh without a button click at **2026-11-30 05:08:53 UTC**. All eight published-source comparisons passed in the hosted export. The separate local repeat test also confirmed that retrieval timestamps advance when values and observation dates do not change. The hosted app refreshes while active, not on an independently verified unattended schedule.

For a deployment-specific schedule demonstration, keep the deployed app open through the next due interval without clicking **Refresh data**. In **Verification & refresh evidence**, download the log showing an `automatic session` result with an advancing success timestamp and its series details. Do not label a manual or headless result as deployed automatic evidence.

## Economic interpretation
Energy import prices can influence inflation, external financing needs and exchange rates; monetary tightening can restrain demand and investment; reserve changes include valuation effects. These are conditional mechanisms, not established causal estimates. No investment advice or composite risk score. Historical gaps and differing base years limit comparisons.

## Assignment checklist
- [x] Eight indicators selected and organized.
- [x] Source links, units, frequency and observation-date display implemented.
- [x] Refresh controls, cache and headless refresh implemented.
- [x] Confirm Python 3.12 installation and self-tests locally.
- [x] Retrieve all eight live series locally and check one observation per series against the published source.
- [x] Demonstrate a successful local headless refresh; use its log as local evidence.
- [x] Capture a deployed automatic refresh log and verification CSV.
- [x] Verify the public deployment and eight rendered charts.
- [ ] Check the deployed layout on mobile.
- [ ] Submit dashboard, original prompt and verification evidence.
- [ ] Complete interpretation memo (maximum 500 words).

Memo outline: research question; evidence from growth/inflation; monetary/fiscal trade-offs; oil/current account/currency/reserves; conclusion and limitations; AI use.

Prompt-generation and coding model: GPT-6.2 (ChatGPT), November 29, 2026. AI was used for architecture, source research, code, test design, and documentation. The student must independently verify the results before submission.

