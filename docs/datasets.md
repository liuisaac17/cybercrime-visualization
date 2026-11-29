# Crime-statistics datasets

Besides the ransomware leak-site claims, news feeds, CISA KEV and Ransomwhere payments, the platform loads eleven
real-world datasets about other kinds of cybercrime. All of them are public, all keep their provenance in
`data/raw/<id>/SOURCE.json` (upstream URL, licence, SHA-256 of every file, retrieval time, caveats), and none is a
count of crime: each is a different, partial view, and each section below says what it is not.

```
python -m app.crimedata fetch [--only ID ...] [--from-dir DIR]   # download into data/raw/<id>/
python -m app.crimedata load  [--only ID ...]                    # (re)load the tables from data/raw, then rebuild the links
python -m app.crimedata link                                     # rebuild actor links and organisation matches only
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

## Washington Attorney General breach notices (`wa-ag-breaches`)

- **Publisher:** Washington State Office of the Attorney General, via data.wa.gov.
- **URL:** https://data.wa.gov/d/sb4j-ca4h (API `https://data.wa.gov/resource/sb4j-ca4h.json`).
- **Licence:** the portal's metadata names none; recorded as "Washington State open data (data.wa.gov terms of use)".
- **What it is:** every data breach notice an organisation filed because it affected 500 or more Washington residents, with
  the attack type as the organisation reported it, the dates the breach started, ended and was noticed, the industry and the
  number of Washingtonians affected.
- **What it is not:** all breaches in the US, or all of a breach's victims (residents counted are Washington residents only).
- **Rows / years:** 1,710 notices, 2015-08 to 2026-11. Attack types: ransomware 600, malware 226, phishing 117, skimmers 19,
  other 181, unclear 94, none given (not a cyberattack) 473. Families: data breach for every row, plus ransomware, malware,
  phishing, fraud (skimmers). Table `crime_state_breaches`.
- **Refresh:** every `update`, at most daily (one request, `$limit=50000`).
- **Caveats:** the portal's `year` field is Washington's fiscal year (a notice submitted in July 2026 says 2027), so it is
  never used: dates come from the submission date. Attack type is self-reported.

## SEC 8-K Item 1.05 (`sec-8k-105`)

- **Publisher:** U.S. Securities and Exchange Commission, EDGAR full-text search.
- **URL:** https://www.sec.gov/search-filings (search API `https://efts.sec.gov/LATEST/search-index`).
- **Licence:** public domain (US federal government work).
- **What it is:** Form 8-K and 8-K/A filings that declare Item 1.05 "Material Cybersecurity Incidents", required of listed US
  companies since 18 December 2023: company, ticker, CIK, filing date, items and the link to the filing on sec.gov.
- **What it is not:** a list of incidents. Only incidents the company judged material (or disclosed under 1.05 voluntarily)
  appear, an 8-K/A updates an earlier filing about the same incident, and the text of the filing is not stored.
- **Rows / years:** 85 filings (59 8-K, 26 8-K/A), 2023-12-18 to 2026-10-13. Table `crime_sec_disclosures`.
- **How it is found:** two phrase searches ("Item 1.05" and "material cybersecurity incident"), each for forms 8-K and 8-K/A
  separately (a comma-separated `forms` list returns only one of the two), paged 100 at a time, keeping hits whose Items list
  contains 1.05. SEC's fair-access policy asks automated clients to say who they are: set the environment variable
  `SEC_USER_AGENT` to "Your Lab Name your-email@domain"; without it the plain `cybercrime-research-dashboard/1.0` is sent and,
  if SEC refuses it, the fetch fails with a message asking for `SEC_USER_AGENT`. At most 4 requests a second.
- **Refresh:** every `update`, at most daily (about 10 requests).
- **Caveats:** full-text search matches the index, not the law: a filing can be missed, and companies that file under
  Item 8.01 instead are not listed.

## OFAC cyber-related sanctions (`ofac-sdn-cyber`)

- **Publisher:** U.S. Department of the Treasury, Office of Foreign Assets Control.
- **URL:** https://ofac.treasury.gov/specially-designated-nationals-and-blocked-persons-list-sdn-human-readable-lists
  (files `SDN.CSV`, `ALT.CSV`, `ADD.CSV`).
- **Licence:** public domain (US federal government work).
- **What it is:** people and organisations designated under the cyber-related programmes CYBER2, CYBER3 and CYBER4 (malicious
  cyber-enabled activity, election interference): every programme tag, aliases, nationality or address country, "Linked To"
  names and the digital-currency addresses OFAC lists.
- **What it is not:** a list of convicted people. A designation is a legal and policy action, and only current designations
  are on the list.
- **Rows:** 371 entries (the three source files are not stored whole; `sdn_cyber.csv`, `alt_cyber.csv` and `add_cyber.csv`
  keep the rows of those entries, with the SHA-256 of the full upstream files). 24 are linked to a dashboard actor (see
  Linking). Table `crime_sanctions`.
- **Wallets:** the Bitcoin (154), Ether (31) and Monero (2) addresses OFAC lists are also added to the `wallets` table as
  source `ofac-sdn-cyber` (family = the sanctioned name). Addresses in other currencies (TRX, LTC, DASH, ZEC, USDT, ...) stay
  in the sanction's `crypto_addresses` only, because the wallet table supports bitcoin, ether and monero.
- **Refresh:** every `update`, at most daily (3 requests; the files come from OFAC's storage after a redirect).

## DeFiLlama hacks (`defillama-hacks`)

- **Publisher:** DeFiLlama. **URL:** https://defillama.com/hacks (API `https://api.llama.fi/hacks`).
- **Licence: not open.** DeFiLlama's terms of use (https://defillama.com/terms, effective 24 June 2025) allow its official
  public API to be used programmatically and grant a personal, non-commercial licence, and forbid republishing the data in any
  form without permission. No open licence is stated. Ask DeFiLlama before publishing this dataset or using it commercially.
- **Opt-in:** because of those terms the dashboard never redistributes it. `data/raw/defillama-hacks/` is in `.gitignore`,
  the published database has an empty `crime_crypto_hacks` table, and the scheduled refresh skips it. Each user who wants it
  fetches it for their own use: `python -m app.crimedata fetch --only defillama-hacks` then
  `python -m app.crimedata load --only defillama-hacks`.
- **What it is:** hacks and exploits of crypto protocols, bridges and exchanges: date, amount, chains, classification,
  technique, whether it was a bridge, target type, source link and a short description.
- **What it is not:** every loss in crypto (DeFi-protocol coverage is better than centralised exchanges), or an exact figure.
- **Rows / years:** 1,380 hacks, 2011-06 to 2026-11, US$27.7 billion in total. 40 are flagged as fraud (classification
  Rugpull or a technique that is a rug pull or scam); the others have no family. 13 name the Lazarus Group or APT38 in the
  description. Table `crime_crypto_hacks`.
- **Caveats:** US dollars at the time of the hack as estimated by DeFiLlama; funds returned are partial and often unknown
  (blank, not zero).

## EuRepoC Global Dataset of Cyber Incidents (`eurepoc`)

- **Publisher:** European Repository of Cyber Incidents. **URL:** https://zenodo.org/records/14965395 (Global Dataset 1.3,
  Zenodo version 1.3.2, 4 March 2025, DOI 10.5281/zenodo.14965395).
- **Licence: CC BY-NC 4.0, non-commercial use only.** The licence was changed to non-commercial on 2 April 2025. Do not use
  this dataset in a commercial product or service. Cite: Zettl-Schabath, K., Bund, J., Mueller, M., Borrett, C., Hemmelskamp,
  J., Alibegovic, A., Bajra, E., Jazxhi, A., Kellenter, E., Sachs, A., Shelley, C. (2025). Global Dataset of Cyber Incidents,
  version 1.3.2. EuRepoC. Zenodo.
- **What it is:** cyber incidents with political relevance (state-linked operations, hacktivism, DDoS, disruption, data theft,
  ransomware against critical targets), coded by researchers from public sources: dates, receiver countries and categories,
  attributed initiators, incident types.
- **What it is not:** a count of cyber incidents or of crime, or a statement that an attribution is correct.
- **Rows / years:** 3,414 incidents starting 2000 to 2024-12-19 (the release date limits coverage: the last months are
  incomplete), 2,483 with an attribution. Families: data breach 1,675, ransomware 502, denial of service 230, malware 46
  (a destructive MITRE impact; the dataset does not say "malware" itself). Table `crime_political_incidents`.
- **What we keep:** `eurepoc_incidents.csv`, one row per incident id with 13 of the 80 columns and descriptions cut to 500
  characters (the same licence applies). Families come from the incident type (Ransomware; Data theft, with or without
  doxing) and the MITRE impact column (Network or Endpoint Denial of Service = dos; Data Destruction, Disk Wipe, Firmware
  Corruption = malware).
- **Refresh:** every `update`, at most monthly (one 11 MB download from Zenodo).

## Canadian Anti-Fraud Centre (`cafc-fraud`)

- **Publisher:** Canadian Anti-Fraud Centre (RCMP, Competition Bureau, OPP), via open.canada.ca.
- **URL:** https://open.canada.ca/data/en/dataset/6a09c998-cddb-4a22-beff-4dca67ab892f
- **Licence:** Open Government Licence - Canada.
- **What it is:** reports of fraud and cybercrime made to the CAFC since 2021, counted per month, thematic category,
  solicitation method, Canadian province (or "Outside Canada") and complaint type (Victim, Attempt, Other), with victims and
  dollar losses (CAD).
- **What it is not:** the amount of fraud: CAFC estimates only 5 to 10 percent of fraud is reported, the latest months are
  incomplete, and categories are assigned by CAFC.
- **Rows / years:** 350,361 reports aggregated into 58,112 rows (under the 150,000 limit, so the method is kept for every
  row), 2021-01 to 2025-09, CA$2.69 billion reported lost. Families: identity fraud and personal info = identity theft;
  phishing; extortion; everything else = fraud. Table `crime_fraud_reports`.
- **What we keep:** only `cafc_monthly.csv` (3.6 MB). The 75 MB per-report file is read and not stored; the upstream SHA-256
  is in `SOURCE.json`.
- **Refresh:** every `update`, at most weekly. If the file server refuses a scripted client the fetch fails with
  "download <url> in your browser and run: python -m app.crimedata fetch --only cafc-fraud --from-dir <folder>"; the loader
  looks for a `*cafc*.csv` in `<folder>/cafc/` or `<folder>`. (A plain request worked when this was written.)

## Linking the datasets

Everything below is a **lead, not a confirmation**: names collide, leak sites post claims that may be false or old, and an
official notice does not say who attacked. The links are rebuilt on every load (`python -m app.crimedata link` does only
that).

- **Actors** (`crimedata.match_actor`): a name is matched to a dashboard actor only when its key (the keys `resolve.py` uses
  to say two names are one actor, at least 4 characters) equals a key of the actor's name or one of its aliases exactly; a
  key shared by two actors, or names that point at two actors, give nothing. Used for sanctions (name, aliases and "Linked
  To": 24 of 371, mostly people linked to Evil Corp), EuRepoC incidents (initiator names split into the group's own
  aliases; 374 incidents) and crypto hacks (a *threat-group* actor named as a whole word of at least 5 characters in the
  description: 13 hacks, all Lazarus Group or APT38; ransomware-brand actors are not used because many are ordinary words
  such as "Global" or "Genesis"). A match is only as good as the dashboard's own alias merging (for example the sanctioned
  "HYDRA MARKET" currently resolves to BianLian because BianLian carries the alias "Hydra").
- **Organisations** (`crimedata.rebuild_org_matches`, table `crime_org_matches`): an HHS breach, a Washington notice or an
  SEC filing is paired with a leak-site claim when the organisation key the resolver gives victims (`normalize_title`, then
  `org_compact`) is the same, the key has at least 6 characters and is not generic (a stop list such as "medical center",
  "school district", "city of", and names made only of generic words), the claim date (published, else discovered) is within
  365 days of the record date, and, for HHS and Washington, the claim's country is the US or unknown. One row per record and
  claim, with days apart (claim minus record). Currently 492 HHS, 197 Washington and 27 SEC rows;
  `crime_sec_disclosures.actor_id` is the actor of the closest claim.
- **IC3 overlap** (`crimedata.complaint_family_series`): IC3 prints overlapping crime types in changeover years (2021:
  Phishing 323,972, Phishing/Spoofing 342,494, Phishing/Vishing/Smishing/Pharming 323,972, Spoofing 18,522, where
  Phishing/Spoofing = Phishing + Spoofing). `crimedata.SUPERSEDED` lists, for each type, the types that contain it; a type is
  dropped in a year when one of them is printed that year (also Terrorism/Threats of Violence, which in 2019 and 2020 is
  Harassment/Threats of Violence plus Terrorism). The function returns the family series with each year's included types,
  so a family is never summed twice.

## Coverage by crime type

x = the source has data on it; the note says how. "news" is the taxonomy in `taxonomy.py` applied to the feeds.

| Family | Leak-site claims | News | CISA KEV | Ransomwhere | HHS OCR | HIBP | FBI IC3 | JPCERT | VCDB | WA AG | SEC 8-K | OFAC | DeFiLlama | EuRepoC | CAFC |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Leak-site claims (ransomware victims) | x (the data) | | | | | | | | | | | | | | |
| Ransomware | x (claims) | x | x (flag: used in ransomware campaigns) | x (payments) | description mentions | | x (Ransomware) | | x | x (attack type) | | | | x (Ransomware) | |
| Phishing & spoofing | | x | | | description mentions | | x (phishing, spoofing) | x | x (phishing, pretexting) | x (attack type) | | | | | x (Phishing) |
| Data breaches | | x | | | x (every row) | x | x (breach types) | | x (data disclosed) | x (every row) | x (material incidents) | | | x (data theft) | |
| Identity theft & account takeover | | x | | | description mentions | | x (Identity Theft, SIM Swap) | | | | | | | | x (Identity Fraud, Personal Info) |
| Cyberstalking, harassment & threats | | x | | | | | x (Harassment, Threats) | | | | | | | | |
| Denial of service | | x (DDoS & hacktivism) | | | | | x (2018-2021 only) | | x | | | | | x (network/endpoint DoS) | |
| Extortion & sextortion | | x | | | description mentions | | x | | x | | | | | | x (Extortion) |
| Malware & botnets | | x | | | description mentions | | x (Malware, Botnet) | | x | x (attack type) | | | | x (destructive impact) | |
| Fraud & scams | | x | | | | | x (BEC, investment, romance, ...) | | x (scams, 3 rows) | x (skimmers) | | | x (rug pulls and scams, 40) | | x (all other categories) |
| Exploited vulnerabilities | | x | x | | | | | | x | | | | | | |
| Insider misuse | | | | | | | | | x | | | | | | |
| Crypto theft (no family) | | | | x (ransom payments) | | | | | | | | x (addresses) | x (1,380 hacks) | | |
| Sanctions and state operations (no family) | | | | | | | | | | | | x (371 designations) | | x (attributed incidents) | |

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
