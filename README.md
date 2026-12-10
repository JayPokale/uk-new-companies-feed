# New UK companies, every morning

A daily feed of companies newly registered at Companies House in the sectors you choose, delivered as a clean CSV, JSON or a Google Sheet that fills itself.

Who it's for: anyone who sells to brand-new UK businesses and wants to reach them in their first weeks. Accountants and bookkeepers, web and design agencies, business insurers, banks and payment providers, office and IT suppliers.

## What arrives each morning

At 06:30 UK time the feed checks the Companies House register for companies incorporated in the last few days with your chosen industry codes, and updates three files:

| File | What's in it |
|---|---|
| **new** | Only the companies that weren't in any earlier file. This is the "today's leads" list. |
| **latest** | Every company in the current window (the demo uses the last 3 days). |
| **history** | Every company first seen in the last 90 days, newest first. This is the file to connect to a Google Sheet. |

Each file has one row per company:

| Column | Example | Meaning |
|---|---|---|
| `firstSeen` | `2026-12-09T12:35:39+00:00` | When the feed first saw this company (UTC) |
| `companyName` | MERIDIAN PULSE LIMITED | Registered name |
| `companyNumber` | 17623271 | Companies House number (the unique key) |
| `incorporationDate` | 2026-12-07 | Date the company was registered |
| `companyType` | Private limited company | Ltd, LLP, CIC, and so on |
| `companyStatus` | Active | Status on the register |
| `sicCodes` | 62020 Information technology consultancy activities | Industry codes the company chose, with their official descriptions |
| `postcodeDistrict` | IP1 | The first half of the registered office postcode, for region filters. No street address. |
| `url` | https://find-and-update.company-information.service.gov.uk/company/17623271 | The company's public page on Companies House |

### Sample: 10 companies from one real run

The demo feed (UK IT companies, four SIC codes, whole UK) ran on 9 December 2026 and found 694 companies incorporated from 6 to 9 December. Ten of them:

| Company | Number | Incorporated | SIC codes | Postcode district |
|---|---|---|---|---|
| MERIDIAN PULSE LIMITED | [17623271](https://find-and-update.company-information.service.gov.uk/company/17623271) | 2026-12-07 | 58210, 58290, 62011, 62012 | IP1 |
| ONESHALLOT LTD | [SC911208](https://find-and-update.company-information.service.gov.uk/company/SC911208) | 2026-12-07 | 62011, 62012 | EH14 |
| CIRCLES TECH LTD | [17622126](https://find-and-update.company-information.service.gov.uk/company/17622126) | 2026-12-07 | 58290, 62012 | EC1V |
| AVENRIX TECHNOLOGIES LTD | [17621465](https://find-and-update.company-information.service.gov.uk/company/17621465) | 2026-12-07 | 62012, 62020, 62090 | WV6 |
| CHKD AI LIMITED | [17625842](https://find-and-update.company-information.service.gov.uk/company/17625842) | 2026-12-09 | 62012 | W1W |
| ARGENIX SYSTEMS LTD | [17624626](https://find-and-update.company-information.service.gov.uk/company/17624626) | 2026-12-08 | 62012, 62020, 62090 | GL4 |
| PLANNINGSCIENCES LTD | [SC911251](https://find-and-update.company-information.service.gov.uk/company/SC911251) | 2026-12-07 | 62012 | G42 |
| UNBOUND AUTOMATION LTD | [17623769](https://find-and-update.company-information.service.gov.uk/company/17623769) | 2026-12-07 | 62020, 62090 | NR1 |
| TENDER CHALLENGE LIMITED | [17625340](https://find-and-update.company-information.service.gov.uk/company/17625340) | 2026-12-08 | 62020 | BA2 |
| EPHIRIA TECHNOLOGIES LTD | [17626255](https://find-and-update.company-information.service.gov.uk/company/17626255) | 2026-12-09 | 62090 | EC3V |

All ten are private limited companies with status Active. In the files, `sicCodes` also carries each code's description.

Output of that run: [`sample/latest.csv`](sample/latest.csv) and [`sample/latest.json`](sample/latest.json) (200 of the 694 rows, spread evenly through the file), plus the run's health report [`sample/status.json`](sample/status.json) (link signatures removed).

## What's checked before you get the file

- **No duplicates.** A company registered under several industry codes appears once. Across days, a company is matched on its company number, so it's "new" exactly once.
- **New since yesterday.** The feed remembers every company it has seen (for 90 days), so the `new` file only holds companies you haven't been sent before.
- **Health checks that fail loudly.** If the source run fails, returns fewer rows than expected, or a required column (company name, number, incorporation date) is empty in more than 5% of rows, the run is marked failed and `status.json` says why. The last good files stay in place, so your Sheet never fills with a half-empty or broken file. A separate monitoring check marks a feed red when its last run failed, is more than 26 hours old, or its webhook delivery failed.
- **History.** `history` keeps the last 90 days (up to 5,000 rows), newest first, so you can see what you got on any day.
- **Spreadsheet-safe.** Any text cell that starts with `=`, `+`, `-` or `@` gets a leading `'`, so a company name can't run as a formula when the file is opened in Excel or Sheets. Numbers and phone-style values are left alone.

## How you receive it

| Option | How it works |
|---|---|
| **Google Sheet** | Paste one formula into cell A1: `=IMPORTDATA("<your history.csv link>")`. The Sheet reloads the file by itself. No add-on, no login. |
| **CSV / JSON link** | Each file has a fixed private link that always serves the latest version. Download it, or point your own tools at it. |
| **Webhook** | After each run, the feed POSTs the counts, the file links and up to 500 new rows as JSON to a URL you give. Nothing is sent on days with no new companies, unless you want a daily "nothing new" message. |
| **Slack or Teams** | A small n8n (or Zapier) workflow turns the webhook's new rows into a message for your channel. |
| **CRM** (HubSpot, Pipedrive, Salesforce, Airtable) | An n8n workflow receives the webhook and creates one record per new company. |

The links are signed: they work without an account, and a link without its signature is refused.

## Choosing your sector and region

**Sector** is set with SIC codes, the industry codes every UK company picks when it registers. The demo uses the four IT codes:

| Code | Description |
|---|---|
| 62011 | Ready-made interactive leisure and entertainment software development |
| 62012 | Business and domestic software development |
| 62020 | Information technology consultancy activities |
| 62090 | Other information technology service activities |

Other examples: restaurants (56101 Licenced restaurants), salons (96020 Hairdressing and other beauty treatment), online shops (47910 Retail sale via mail order houses or via Internet), trades (43210 Electrical installation, 43220 Plumbing, heat and air-conditioning installation), builders (41202 Construction of domestic buildings), hauliers (49410 Freight transport by road). Any of the 731 codes can be combined.

**Region** is set with postcode areas or districts. `["M", "OL", "BL", "SK", "WN"]` keeps Greater Manchester; `["BA1", "BA2"]` keeps central Bath. Rows outside the list are dropped before the checks run. You can also filter on company type (for example, Ltd only), status, or words in the company name.

**Window and timing.** The demo looks back 3 days and runs daily at 06:30 UK time. A weekly feed (every Monday, last 7 days) works the same way.

## Cost to run

Measured on the run above (Apify cloud, 256 MB per step): **$0.016** in platform usage. That figure includes one extra scraper run: Apify moved the job to another server partway through, so the feed step restarted and fetched the list a second time. The scraper runs cost $0.0069 (233 seconds, most of it waiting for Companies House to prepare the CSV export) and $0.0042 (40 seconds), and the feed step $0.0054.

A run without a restart costs about 1 US cent, so a daily feed is roughly $0.30 a month in platform costs. Most of that is run time while Companies House prepares one CSV export per industry code, plus storing the rows, so a few thousand rows a day stays in the low cents.

## Not just company registrations

The same pipeline works for any public source that allows it: listings, tenders, prices. Swap the source scraper; dedupe, "new since yesterday", health checks, history files and delivery stay as they are.

## Data source and licence

Company data comes from the public Companies House register, available under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The feed uses company-level fields only. It never opens officer or "persons with significant control" pages, and it drops street addresses, keeping just the postcode district, because a new micro company's registered office is often the founder's home.

## Contact

[jaypokale.me/automation](https://jaypokale.me/automation)

---

## Technical notes

### Architecture

```
 Apify schedule (daily, 06:30 Europe/London)
        |
        v
 feed-runner Actor  --calls-->  uk-companies-house Actor  --HTTPS-->  Companies House advanced search
        |                              |                               (one CSV export per SIC code)
        |  <------ dataset rows -------+
        v
 postcode district + area filter  ->  dedupe on companyNumber  ->  health checks
        |                                                          (fail: keep last good files,
        v                                                           mark the run failed)
 key-value store "feed-<name>":
   latest.csv/.json   new.csv/.json   history.csv/.json   status.json   seen.json
        |
        +--> signed links --> Google Sheet (=IMPORTDATA), CSV/JSON download
        +--> webhook POST (new rows) --> n8n --> Slack / CRM
```

- **Source scraper** (`src/actors/uk-companies-house`): turns filters (incorporation dates, SIC codes, status, company type, name, address) into Companies House advanced-search queries and downloads each result set as one CSV export (up to 5,000 rows per query), falling back to the paged results if the export is unavailable. At most 3 requests at a time, with retries and backoff on errors. Parsers raise an error when a page's structure changes instead of returning empty rows.
- **Feed runner** (`src/tools/feed-runner`): calls the source Actor, adds `postcodeDistrict`, flattens nested fields (SIC lists become `"62020 Information technology...; 62090 ..."`), dedupes, runs the checks, writes the files and sends the webhook. The webhook URL is a secret input stored encrypted on Apify, never in the repo or the logs. `src/feed.py` has no Apify imports, so it is tested offline.
- **Feed config** (`src/feeds/demo-uk-new-it-companies/feed.json`): source input, key fields, columns, required fields, postcode filter and schedule. A new client feed is a new `feed.json`.
- **Deploy helper** (`src/bin/feeds`): `deploy` creates or updates the Apify task and its daily schedule from `feed.json`; `run` runs it now; `links` prints the signed links and the Sheets formula; `status` prints a health table. It calls the Apify API through the logged-in Apify CLI, so no token is stored in code.

### Run it yourself

1. `apify login`, then push both Actors (they stay private): `apify push --dir src/actors/uk-companies-house` and `apify push --dir src/tools/feed-runner`.
2. In `feed.json`, replace `YOUR_APIFY_USERNAME` with your Apify username.
3. `src/bin/feeds deploy demo-uk-new-it-companies` (this also creates the daily schedule), then `src/bin/feeds run demo-uk-new-it-companies` and `src/bin/feeds links demo-uk-new-it-companies`.

### Tests

Offline, no network: `python3 -m pytest tests` inside each Actor folder (needs the packages in its `requirements.txt` plus `pytest`). Feed runner: 10 tests. Scraper: 14 tests, of which 3 are skipped here: their saved pages list newly registered companies with full street addresses, so they're kept out of this repo.
