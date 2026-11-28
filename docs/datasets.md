# Crime-statistics datasets

Besides the ransomware leak-site claims, news feeds, CISA KEV and Ransomwhere payments, the platform loads five
real-world datasets about other kinds of cybercrime. All of them are public, all keep their provenance in
`data/raw/<id>/SOURCE.json` (upstream URL, licence, SHA-256 of every file, retrieval time, caveats), and none is a
count of crime: each is a different, partial view, and each section below says what it is not.

```
python -m app.crimedata fetch [--only ID ...] [--from-dir DIR]   # download into data/raw/<id>/
python -m app.crimedata load  [--only ID ...]                    # (re)load the tables from data/raw
python -m app.crimedata status                                   # rows per table, date range, retrieved_at
python -m app.pipeline update                                    # does fetch + load as the "crimedata" stage (--skip crimedata)
python -m app.news reclassify                                    # recompute news categories after a taxonomy change
```

Run these from `backend/`. A failed fetch never replaces the previous copy, and one failing dataset never stops the
others. The families used across the datasets are: ransomware, phishing & spoofing, data breaches, identity theft &
account takeover, cyberstalking/harassment & threats, denial of service, extortion & sextortion, malware & botnets,
fraud & scams, exploited vulnerabilities, insider misuse (`crimedata.FAMILIES`).

## HHS OCR breach portal (`hhs-ocr-breaches`)

- **Publisher:** U.S. Department of Health and Human Services, Office for Civil Rights.
- **URL:** https://ocrportal.hhs.gov/ocr/breach/breach_report_hip.jsf
- **Licence:** public domain (US federal government work).
- **What it is:** every breach of unsecured protected health information that a HIPAA covered entity or business associate
  reported to OCR as affecting 500 or more people: who, where, how many people, what kind of breach, where the data was.
- **What it is not:** all health-data incidents (smaller breaches are not published), or a measurement of people harmed.
- **Rows / years:** 8,093 reports, 2009-10 to 2026-10 (672 under investigation, 7,421 archived). Table `crime_health_breaches`.
- **Refresh:** every `update` re-exports both CSV lists from the portal (a PrimeFaces form: the tab change and button ids
  are read from the page, never hard-coded) and validates them before replacing the old copy.
- **Caveats:** only 500+ breaches; the "under investigation" list covers roughly the last 24 months; the description
  (archive rows only) is written by OCR when a case closes; individuals affected are the entity's own estimates. The
  `mentions` column is a keyword match on that description (ransomware 1,275 rows, phishing 1,181, identity theft 206,
  malware 156, extortion 1), so it counts what OCR chose to write, not every ransomware case.

## Have I Been Pwned (`hibp-breaches`)

- **Publisher:** Have I Been Pwned (Troy Hunt). **URL:** https://haveibeenpwned.com (API `GET /api/v3/breaches`, no key).
- **Licence:** CC BY 4.0, attribution "Have I Been Pwned", https://haveibeenpwned.com.
- **What it is:** the breaches that were loaded into the service: name, domain, breach date, date added, accounts
  exposed, kinds of data, and a plain-text description (HTML removed).
- **What it is not:** a list of all breaches, a count of people, or a record of when data was stolen versus first seen.
- **Rows / years:** 1,055 breaches, breach dates 2007 to 2026, 17.9 billion accounts in total. Table `crime_credential_breaches`.
- **Refresh:** every `update` downloads the full list again (about 1 MB).
- **Caveats:** counts are accounts (email addresses), not people; the breach date is when it happened and is often years
  before it was loaded; fabricated (3) and spam-list (16) entries are flagged, not removed; sensitive breaches are included.

## FBI Internet Crime Complaint Center (`fbi-ic3`)

- **Publisher:** FBI Internet Crime Complaint Center (IC3). **URL:** https://www.ic3.gov/AnnualReport/Reports
  (`<year>_IC3Report.pdf`).
- **Licence:** public domain (US federal government work).
- **What it is:** complaints and reported losses per crime type and year, from the three-year comparison tables of the
  annual reports 2020 to 2025 (so 2018 to 2025), with the crime type names as each report prints them.
- **What it is not:** crime counts. These are complaints victims chose to file; under-reporting is large.
- **Rows / years:** 243 year x crime-type rows, 2018 to 2025. Table `crime_complaint_stats`.
- **Refresh:** the CSV (`data/raw/fbi-ic3/ic3_crime_types.csv`) is the artefact kept in git; the PDFs are not stored.
  `scripts/extract_ic3.py` rebuilds it from the PDFs (needs `pdftotext`, which Git for Windows ships). `fetch` rebuilds it
  only with `--from-dir` or when `pdftotext` is on PATH, and then at most monthly; otherwise it keeps the shipped CSV and
  says so. The extraction reads only the first table of each kind in a report (later pages repeat it for victims aged 60+)
  and refuses to write anything if two reports print different figures for the same year and crime type. A new annual
  report needs its year added to `crimedata.IC3_YEARS`.
- **Caveats:** names and definitions changed between reports (phishing and spoofing were merged, harassment and threats of
  violence were split in 2021), so series breaks are shown, not merged. In a changeover year the same figure can appear
  under both the old and the new name (for example Corporate Data Breach and Data Breach in 2020), so do not add the crime
  types of a family together across a rename. Crime types with no family (Other, Civil Matter, Gambling, Hacktivist,
  Terrorism, Health Care Related, IPR/Copyright and Counterfeit, Crimes Against Children) are kept but not assigned.

## JPCERT/CC phishing URL list (`jpcert-phishurl`)

- **Publisher:** JPCERT/CC. **URL:** https://github.com/JPCERTCC/phishurl-list (files `YYYY/YYYYMM.csv`).
- **Licence:** none stated by the publisher. Only aggregate counts are stored (`phishing_monthly.csv`: month, brand, urls,
  hosts); the URLs themselves are never stored, shown or logged.
- **What it is:** how many phishing URLs, and how many distinct host names, JPCERT/CC confirmed each month for each
  spoofed brand.
- **What it is not:** phishing worldwide, or a trend of phishing volume: it reflects what JPCERT/CC collected, mostly
  campaigns aimed at Japan.
- **Rows / years:** 6,643 month x brand rows, 2019-01 to 2026-09, 833 brands, 290,692 URLs in total. Table `crime_phishing_monthly`.
- **Refresh:** every `update` reads the GitHub tree once and each month file (about 93 requests, 0.3 s apart).
- **Caveats:** URLs JPCERT/CC confirmed; counts reflect collection effort; one campaign can register many URLs; brand is
  JPCERT's free-text description (empty becomes "(not stated)").

## VERIS Community Database (`vcdb`)

- **Publisher:** VERIS Community (Verizon `vz-risk`). **URL:** https://github.com/vz-risk/VCDB (`data/csv/vcdb.csv.zip`).
- **Licence:** `LICENSE.txt` in the repository is Creative Commons Attribution-ShareAlike 4.0 (GitHub's detector shows
  "Other"). The reduced file is an adaptation and so carries the same licence.
- **What it is:** publicly reported incidents (news, regulators, breach notices) coded in the VERIS schema: actor, action,
  variety, victim industry and country, records exposed. We keep 13 of the 2,683 columns (`vcdb_reduced.csv`, 5.4 MB) and
  derive families from the VERIS columns: Ransomware variety = ransomware; Phishing or Pretexting = phishing; Social
  Extortion or "data ransomed" = extortion; Scam = fraud; hacking DoS = dos; any Misuse action = insider; a Malware action
  that is not ransomware = malware; confidentiality "data disclosure: Yes" = data breach; hacking "Exploit vuln" =
  exploitation. "Use of stolen creds" is kept as a variety but is not assigned to identity theft.
- **What it is not:** a sample of incidents, or evidence of trends.
- **Rows / years:** 11,669 incidents, mostly 2010 to 2025. Families: data breach 8,498; insider 1,879; ransomware 1,342;
  exploitation 1,138; malware 600; phishing 592; extortion 256; dos 171; fraud 3. Table `crime_incidents`.
- **Refresh:** every `update` re-downloads the 16 MB zip, but at most weekly.
- **Caveats:** coded from public reports; not a random selection (healthcare incidents, sub-source `phidbr`, 1,698, and
  `priority`, 946, were chosen on purpose; 25 are `covid19`); counts by year reflect coding effort, not crime trends. The
  upstream file reuses a few `incident_id` values for many incidents: they are kept and suffixed -2, -3.

## Coverage by crime type

x = the source has data on it; the note says how. "news" is the taxonomy in `taxonomy.py` applied to the feeds.

| Family | Leak-site claims | News | CISA KEV | Ransomwhere | HHS OCR | HIBP | FBI IC3 | JPCERT | VCDB |
|---|---|---|---|---|---|---|---|---|---|
| Leak-site claims (ransomware victims) | x (the data) | | | | | | | | |
| Ransomware | x (claims) | x | x (flag: used in ransomware campaigns) | x (payments) | description mentions | | x (Ransomware) | | x |
| Phishing & spoofing | | x | | | description mentions | | x (phishing, spoofing) | x | x (phishing, pretexting) |
| Data breaches | | x | | | x (every row) | x | x (breach types) | | x (data disclosed) |
| Identity theft & account takeover | | x | | | description mentions | | x (Identity Theft, SIM Swap) | | |
| Cyberstalking, harassment & threats | | x | | | | | x (Harassment, Threats) | | |
| Denial of service | | x (DDoS & hacktivism) | | | | | x (2018-2021 only) | | x |
| Extortion & sextortion | | x | | | description mentions | | x | | x |
| Malware & botnets | | x | | | description mentions | | x (Malware, Botnet) | | x |
| Fraud & scams | | x | | | | | x (BEC, investment, romance, ...) | | x (scams, 3 rows) |
| Exploited vulnerabilities | | x | x | | | | | | x |
| Insider misuse | | | | | | | | | x |

## Datasets checked and NOT used

| Dataset | Why not |
|---|---|
| BIT 3484 course files (`ps*`/`wk*` CSVs) | Instructor-generated synthetic data, not real incidents. |
| Final Project FP1, FP3, FP4, FP6 | Instructor-built seeded simulations, as their own READMEs say. |
| FP5 `GlobalCyberThreats_2015-2024` | A curated teaching dataset, not real named incidents; the same as the synthetic Kaggle "Global Cybersecurity Threats 2015-2024" set. |
| FP2 UNSW-NB15 | Real network traffic, but generated in a lab testbed: not real-world incidents and not a crime statistic. |
| URLhaus / abuse.ch exports | Need an Auth-Key since 21 Oct 2026 (the platform's ThreatFox pull already uses one when `ABUSECH_AUTH_KEY` is set). |
| `infostealers-stats/data-breach` | A secondary aggregator of other sources, and it lists a breach dated in the future. |
| PhishTank | Registration required. |
