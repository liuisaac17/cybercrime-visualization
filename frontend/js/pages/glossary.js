// Glossary (v20): what the words on this dashboard mean. The definitions are fixed text (no data, no network); App.glossary.TERMS is
// also read by the global search (core.js), which offers "Glossary: term" when the query is a whole term or alias.
// ?term=id scrolls to that entry and outlines it.
App.glossary = (() => {
  // [id, term, definition, see (ids), aliases]
  const RAW = [
    ["claim", "Claim", "A post on a ransomware or data-extortion group's leak site naming an organisation the group says it attacked. A claim is the group's statement, not a confirmed breach. When several crawlers saw the same post, the dashboard counts it once.", ["leak-site", "floor"], ["claims"]],
    ["leak-site", "Leak site", "A website, usually on Tor, where a criminal group lists organisations it says it breached, to push them to pay or to publish their stolen data. The dashboard reads leak sites only through aggregators' metadata and never visits them or downloads leaked files.", [], ["leak sites"]],
    ["ransomware", "Ransomware", "Malicious software that encrypts a victim's files or systems and demands payment for the key. Most groups now also steal data before encrypting it.", ["double-extortion"], []],
    ["data-extortion", "Data extortion", "Demanding payment not to publish stolen data, with or without encrypting anything.", [], []],
    ["double-extortion", "Double extortion", "Encrypting a victim's systems and also threatening to publish the data stolen from them.", [], []],
    ["raas", "Ransomware as a service (RaaS)", "A business model in which a ransomware's developers lease it to affiliates, who carry out the attacks and share the ransom with them.", ["affiliate"], ["ransomware as a service"]],
    ["affiliate", "Affiliate", "A criminal who attacks victims with someone else's ransomware under a RaaS arrangement. Affiliates can move between brands, which is one reason an organisation can be claimed by two groups.", [], ["affiliates"]],
    ["group-actor", "Group and actor", "A group is the name a leak site uses. An actor is the dashboard's resolved identity for it, which joins a group's aliases and renamed brands into one profile.", [], ["group", "actor"]],
    ["family", "Family", "Ransomware brands that share code or people, such as a brand and its renamed successor. The dashboard shows family links from MITRE ATT&CK and the MISP galaxy as possible successors, not proof.", [], []],
    ["crawler", "Crawler", "A service that watches leak sites and records their posts: RansomWatch, ThreatCluster, RansomLook and Ransomware.live. A claim's date is the day a crawler first saw the post.", [], ["crawlers"]],
    ["no-data", "No data", "A period in which no crawler recorded anything. The charts mark it as missing rather than drawing it as zero.", [], []],
    ["bulk-dump", "Bulk dump", "A day on which one group posted 40 or more claims. Some are campaigns posted at once, some are old breaches posted again. The Count bulk dumps switch on the Overview leaves them out of every count.", [], ["bulk dumps"]],
    ["floor", "Floor", "A lower bound. Leak sites list only organisations that did not pay, and payment records hold only wallets someone reported, so the real numbers are higher.", [], []],
    ["comparable", "Comparable period", "Two windows whose change can be read as a trend: the same crawlers covered both, with data on at least 90% of the days of each. Otherwise the dashboard shows the counts without a percentage.", [], []],
    ["surge", "Surge", "On this dashboard, at least 8 claims in the last 28 days and at least 3 standard deviations above the rate of the 84 days before (a Poisson approximation).", [], ["surging"]],
    ["lifeline-status", "New, active, quiet, gone", "A group's status on its lifeline: new if its first claim is within 90 days of the newest claim in the data, active if its last claim is within 30 days, quiet within 180 days, and gone after that.", [], ["lifeline", "status"]],
    ["re-extortion", "Claimed more than once", "An organisation listed by two or more groups. It may mean a second attack, data resold or posted again, or an affiliate who moved to another brand.", [], ["re-extortion"]],
    ["sector", "Sector", "The victim's industry, from ThreatCluster's labels mapped to the STIX industry-sector vocabulary.", [], ["sectors"]],
    ["bluf", "BLUF", "Bottom line up front: the judgment first, then the evidence for it. The Overview's summary uses the US intelligence community's form: judgment, key points, then confidence.", ["confidence"], []],
    ["confidence", "Confidence", "How far the Overview's bottom line can be trusted, set by fixed rules: High when the earlier period is comparable, at least 30% of claims were seen by two crawlers and the country is known for at least 60%; Moderate when it is comparable but one of those tests fails; Low when it is not comparable.", [], []],
    ["tlp", "TLP", "The Traffic Light Protocol (FIRST, version 2.0) says how far information may be shared: TLP:RED, TLP:AMBER, TLP:GREEN or TLP:CLEAR. TLP:CLEAR means it may be shared freely.", [], []],
    ["cve", "CVE", "Common Vulnerabilities and Exposures: the public identifier for a known software flaw, such as CVE-2024-21762.", [], ["cves"]],
    ["kev", "KEV", "CISA's Known Exploited Vulnerabilities catalogue: flaws with reliable evidence of exploitation in the wild. It also flags the ones known to be used in ransomware campaigns.", [], []],
    ["epss", "EPSS", "The Exploit Prediction Scoring System by FIRST: the estimated probability that a CVE will be exploited in the wild in the next 30 days. Its percentile ranks a CVE against every scored CVE.", [], []],
    ["ioc", "Indicator of compromise (IoC)", "A technical trace of an attack, such as a file hash, an IP address, a domain or a URL.", [], ["indicator of compromise", "iocs", "indicator"]],
    ["attack", "MITRE ATT&CK", "A public knowledge base of attackers' tactics and techniques. Technique IDs look like T1486, Data Encrypted for Impact.", [], ["att&ck", "mitre"]],
    ["stix", "STIX 2.1", "An OASIS standard JSON format for threat-intelligence objects such as actors, indicators and relationships. The dashboard serves its data in it.", [], []],
    ["taxii", "TAXII 2.1", "An OASIS standard HTTPS interface for serving STIX. The dashboard's is read-only, at /taxii2/.", [], []],
    ["wallet", "Wallet", "A cryptocurrency address. Ransom wallets here come from Ransomwhere, the MISP galaxy and US Treasury OFAC listings.", [], ["wallets"]],
    ["ransomwhere", "Ransomwhere", "An open, crowdsourced dataset of ransomware payments to Bitcoin addresses that victims and researchers reported. Its records here end in 2024.", [], []],
    ["ofac", "OFAC SDN list", "The US Treasury's Specially Designated Nationals list. US persons may not deal with those on it, which can include paying them a ransom.", [], ["ofac", "sdn"]],
    ["ic3", "FBI IC3", "The FBI's Internet Crime Complaint Center. Its annual reports count complaints and reported losses by type of crime.", [], ["ic3"]],
    ["hhs-ocr", "HHS OCR breach portal", "US health-data breaches affecting 500 or more people, which HIPAA-covered entities must report to the HHS Office for Civil Rights.", [], ["hhs"]],
    ["sec-8k", "SEC Form 8-K Item 1.05", "Since December 2023, US public companies must disclose a material cybersecurity incident within four business days of deciding that it is material.", [], ["8-k", "sec"]],
    ["state-ag", "State attorney-general notices", "Breach notices that organisations must file with a state attorney general when residents are affected. The dashboard holds Washington's and California's, both of which apply when more than 500 residents are affected.", [], ["attorney general"]],
    ["stopransomware", "#StopRansomware advisory", "A joint advisory from CISA, the FBI and partner agencies describing one ransomware variant's techniques and indicators.", [], ["stopransomware"]],
    ["hibp", "Have I Been Pwned", "Troy Hunt's service that collects breached account data. Its counts are accounts (email addresses) in each breach.", [], ["hibp"]],
    ["match", "Match", "An official breach record and a leak-site claim that name the same organisation. A match is a lead to check, not a confirmation.", [], ["matches"]],
    ["entity-resolution", "Entity resolution", "The step that decides that two names, posts or records refer to the same thing, such as one group's two aliases.", [], []],
    ["calendar-holidays", "Holidays on the calendar", "US federal holidays on their actual dates, and the Russian New Year holidays of 1 to 8 January set by the Russian Labour Code. Many ransomware groups are Russian-speaking, which is why the second set is shown.", [], ["holidays"]],
  ];
  const TERMS = RAW.map(([id, term, def, see, aliases]) => ({ id, term, def, see, aliases })).sort((a, b) => a.term.toLowerCase().localeCompare(b.term.toLowerCase(), "en"));
  return { TERMS };
})();

// v21: a link to a glossary entry, for the first mention of a term on any page. Callers write (App.term ? App.term(id, text) : text).
App.term = (id, text) => App.h("a", { class: "term", href: `#/glossary?term=${encodeURIComponent(id)}`, title: "What this means", text });

App.pages.glossary = {
  render(main, st) {
    const { h } = App;
    const TERMS = App.glossary.TERMS, byId = new Map(TERMS.map((t) => [t.id, t]));
    main.replaceChildren();
    App.head(main, "Glossary", "What the words on this dashboard mean.");
    main.appendChild(h("p", { class: "note gl-intro", text: "Terms used on this dashboard. Linked words on other pages open their entry here." }));
    const count = h("p", { class: "note gl-count", id: "gl-count", text: `${TERMS.length} terms` });
    const none = h("p", { class: "empty hidden", id: "gl-none", text: "No term matches. Try a shorter word." });
    const dl = h("dl", { class: "gl-list" });
    const rows = TERMS.map((t) => {
      const see = t.see.filter((id) => byId.has(id));
      const wrap = h("div", { class: "gl-item" },
        h("dt", { id: `term-${t.id}`, tabindex: "-1", text: t.term }),
        h("dd", {}, t.def, see.length ? h("span", { class: "gl-see" }, " See: ", ...see.flatMap((id, i) => [i ? ", " : "",
          h("a", { href: App.href("glossary", "", { term: id }), text: byId.get(id).term })]), ".") : null));
      return { t, wrap, hay: [t.term, t.id, t.def, ...t.aliases].join(" ").toLowerCase() };
    });
    rows.forEach((r) => dl.appendChild(r.wrap));
    let timer = null;
    const input = h("input", { type: "search", id: "gl-filter", autocomplete: "off", maxlength: "60", placeholder: "For example, KEV or surge",
      oninput: () => {
        const q = input.value.trim().toLowerCase();
        let n = 0;
        for (const r of rows) { const show = !q || r.hay.includes(q); r.wrap.hidden = !show; if (show) n++; }
        count.textContent = q ? `${n} of ${TERMS.length} terms` : `${TERMS.length} terms`;
        none.classList.toggle("hidden", n > 0);
        clearTimeout(timer);
        timer = setTimeout(() => App.announce(`${n} ${n === 1 ? "term" : "terms"}`), 400);
      } });
    main.append(h("div", { class: "filters gl-filter" }, h("div", { class: "field grow" }, h("label", { for: "gl-filter", text: "Filter terms" }), input)), count, none, dl);
    const want = st.params.term;
    const hit = want && rows.find((r) => r.t.id === want);
    if (hit) {
      hit.wrap.classList.add("gl-target");
      requestAnimationFrame(() => {
        const dt = hit.wrap.querySelector("dt");
        dt.scrollIntoView({ block: "start", behavior: App.motion.behavior() });
        dt.focus({ preventScroll: true });
      });
    }
  },
};
