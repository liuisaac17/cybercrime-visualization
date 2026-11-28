"""What kind of cybercrime a piece of text is about, and whether it is about cybercrime at all.

Rule-based and deterministic, so the same article always lands in the same categories and the rules can be read
and argued with. Each category is a set of phrase patterns; a text's score in a category is the number of distinct
patterns that match (title matches count double, because headlines state the topic). A text is "cybercrime" when
at least one crime category scores 2 or more (one title match, or two different phrases in the body), or the extractor found a known actor in it. "exploitation" and "state-linked"
are kept as context tags but never make a text relevant on their own: a patch-Tuesday round-up or an espionage
report is not cybercrime news.

  classify("LockBit affiliate arrested in Poland", "...")  ->  Classified(categories={"ransomware": 2, ...}, relevant=True)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# id -> (label, patterns). Order is the display order.
CATEGORIES: dict[str, tuple[str, list[str]]] = {
    "ransomware": ("Ransomware", [
        r"ransomware", r"ransom note", r"encryptor", r"leak sites?", r"data leak site", r"double extortion",
        r"locker\b", r"\braas\b", r"ransomware-as-a-service", r"decryptor",
    ]),
    "data-breach": ("Data breach", [
        r"data breach(?:es)?", r"breach(?:ed)? (?:of|at|exposes|affects|impacts)", r"\bbreached\b", r"exposed (?:the )?(?:data|records|information)",
        r"(?:records|customers|patients|users|accounts) (?:exposed|leaked|compromised|stolen)", r"stolen data", r"data (?:leak|theft|exposure)",
        r"leaked (?:data|database|records)", r"unauthori[sz]ed access", r"personal (?:data|information) (?:of|was|were)",
        r"\bdata of [\d,.]+", r"[\d,.]+ (?:million )?(?:customers|patients|records|users) (?:affected|impacted)",
    ]),
    "extortion": ("Extortion", [
        r"extort(?:ion|ed|ing|s)?", r"ransom (?:demand|payment|paid)", r"pay(?:ing)? (?:the )?ransom", r"threaten(?:ed|s)? to (?:leak|publish|release)",
        r"sextortion",
    ]),
    "phishing": ("Phishing & social engineering", [
        r"phish(?:ing|ers?|ed)?", r"smishing", r"vishing", r"quishing", r"spear-?phishing", r"credential (?:harvest|theft|phish)",
        r"phishing kit", r"social engineering", r"fake (?:login|invoice|captcha)", r"clickfix", r"impersonat(?:e|ed|ing|ion)",
        r"malvertising", r"seo poisoning",
    ]),
    "fraud": ("Fraud & scams", [
        r"scam(?:s|mers?|med)?\b", r"fraud(?:ulent|sters?)?", r"business email compromise", r"\bbec\b", r"pig[- ]butchering",
        r"money mules?", r"romance scam", r"investment scam", r"tech support scam", r"carding", r"card skimm",
        r"skimmer", r"magecart",
    ]),
    "identity-theft": ("Identity theft & account takeover", [
        r"identity theft", r"identity fraud", r"stolen identit(?:y|ies)", r"synthetic identit(?:y|ies)",
        r"account takeovers?", r"sim[- ]swap(?:ping|s)?", r"credential stuffing",
    ]),
    "harassment": ("Cyberstalking & harassment", [
        r"cyberstalk(?:ing|ers?)?", r"stalkerware", r"online harassment", r"harass(?:ment|ed|ing)", r"doxx?(?:ing|ed)?",
        r"swatting", r"sextortion", r"revenge porn", r"non-consensual intimate (?:image|imagery|images)",
        r"deepfake (?:porn|nudes?)", r"nudify", r"cyberbully(?:ing)?",
    ]),
    "malware": ("Malware & botnets", [
        r"malware", r"infostealers?", r"(?:info|password|credential) stealer", r"\bstealer\b", r"trojan", r"botnets?", r"\bloader\b",
        r"remote access trojan", r"\brat\b", r"backdoor", r"spyware", r"wiper", r"keylogger", r"banking trojan", r"dropper",
        r"command[- ]and[- ]control", r"\bc2\b", r"supply[- ]chain attack", r"malicious (?:package|extension|npm|pypi)",
    ]),
    "crypto": ("Crypto theft & laundering", [
        r"crypto(?:currency)? (?:heist|theft|stolen|scam|drain)", r"(?:stole|stolen|drained|siphoned) (?:\$[\d.,]+ (?:million|billion|m|bn) )?(?:in )?(?:crypto|bitcoin|ether|tokens)",
        r"wallet drainer", r"drainer", r"defi (?:exploit|hack)", r"(?:exchange|bridge) (?:hack|exploit|heist)", r"launder(?:ing|ed)?",
        r"mixer", r"tornado cash", r"crypto (?:exchange|platform) (?:was )?hacked", r"(?:token|protocol|defi|bridge|smart contract|lending) exploit",
        r"\$[\d.,]+ ?(?:million|billion|m|bn)? exploit", r"cryptojack(?:ing|ers?)", r"(?:compute|resource) hijacking", r"cryptomin(?:er|ing)",
    ]),
    "law-enforcement": ("Arrests & takedowns", [
        r"arrest(?:ed|s)?", r"extradit(?:ed|ion)", r"indict(?:ed|ment)", r"\bcharged\b", r"sentenced", r"plead(?:ed|s)? guilty",
        r"takedown", r"taken down", r"seiz(?:ed|ure|es)", r"dismantl(?:ed|es|ing)", r"disrupt(?:ed|s|ion)? (?:of )?(?:the )?(?:infrastructure|botnet|operation|network|group)",
        r"europol", r"interpol", r"\bfbi\b", r"\bdoj\b", r"department of justice", r"national crime agency", r"sanction(?:ed|s)",
        r"bounty", r"most wanted",
    ]),
    "ddos": ("DDoS & hacktivism", [
        r"\bddos\b", r"denial[- ]of[- ]service", r"hacktivis(?:t|ts|m)", r"defac(?:ed|ement)", r"noname057",
    ]),
    "underground": ("Underground markets", [
        r"dark ?web", r"darknet", r"cybercrime forum", r"hacking forum", r"breachforums", r"initial access brokers?", r"\biab\b",
        r"underground (?:market|forum)", r"marketplace", r"bulletproof hosting", r"telegram channel", r"for sale on",
        r"cybercriminals?", r"cybercrime", r"threat actors? (?:sell|selling|offer)",
    ]),
    "intrusion": ("Hacks & intrusions", [
        r"hack(?:ed|ers?|ing group)", r"cyber ?-?attacks?", r"cyber incident", r"security incident", r"compromised (?:systems?|networks?|servers?|accounts?)",
        r"breached the (?:network|systems?)", r"ransacked", r"took (?:systems|servers) offline",
    ]),
    "exploitation": ("Exploited vulnerabilities", [
        r"zero[- ]day", r"0-day", r"actively exploited", r"exploited in the wild", r"exploit(?:ed|ing|ation)", r"\bcve-\d{4}-\d{4,7}\b",
        r"known exploited vulnerabilit", r"remote code execution", r"\brce\b", r"vulnerabilit(?:y|ies)",
    ]),
    "state-linked": ("State-linked activity", [
        r"\bapt\s?\d+\b", r"state[- ]sponsored", r"nation[- ]state", r"state-backed", r"espionage", r"lazarus", r"north korea(?:n)?",
        r"cyber ?espionage", r"volt typhoon", r"salt typhoon", r"sandworm", r"fancy bear", r"cozy bear",
    ]),
}
CONTEXT_ONLY = {"exploitation", "state-linked"}           # never make a text relevant on their own
LABELS = {k: v[0] for k, v in CATEGORIES.items()}
# How serious a category is when ranking stories (not a severity scale; a tie-breaker between equally covered stories)
WEIGHT = {"ransomware": 3, "extortion": 3, "data-breach": 2.5, "crypto": 2.5, "law-enforcement": 2, "malware": 2,
          "fraud": 2, "identity-theft": 2, "harassment": 2, "phishing": 1.5, "intrusion": 1.5, "ddos": 1.5, "underground": 1.5, "exploitation": 1.5, "state-linked": 1}

_RX = {k: [re.compile(r"(?<![\w-])" + p + (r"" if p.endswith((r"\b", "?")) else r"(?![\w])"), re.I) for p in pats]
       for k, (_, pats) in CATEGORIES.items()}
# Words that alone mean an arrest/charge story is about cybercrime rather than ordinary crime
CYBER_CONTEXT = re.compile(r"hack|cyber|ransom|malware|phish|scam|fraud|crypto|botnet|dark ?web|breach|stealer|ddos|online|stalkerware|sextort|deepfake", re.I)


@dataclass
class Classified:
    categories: dict[str, int] = field(default_factory=dict)    # id -> score (>0 only)
    relevant: bool = False
    primary: str | None = None                                   # the best-scoring crime category

    def as_list(self) -> list[str]:
        return sorted(self.categories, key=lambda k: (-self.categories[k], list(CATEGORIES).index(k)))


def classify(title: str, body: str = "", actors: int = 0) -> Classified:
    """Score a text in every category. `actors` is how many known actors the extractor found in it."""
    title = title or ""
    text = f"{title}\n{body or ''}"
    scores: dict[str, int] = {}
    for k, rxs in _RX.items():
        n = 0
        for rx in rxs:
            if rx.search(title):
                n += 2
            elif rx.search(text):
                n += 1
        if n:
            scores[k] = n
    if "law-enforcement" in scores and not CYBER_CONTEXT.search(text):
        del scores["law-enforcement"]                     # a burglary arrest is not cybercrime news
    if "harassment" in scores and not CYBER_CONTEXT.search(text):
        del scores["harassment"]                          # a workplace harassment lawsuit is not cybercrime news
    # one passing body mention ("patched before attackers could...") is not what the text is about: a category makes the
    # text relevant only from the title or from two different phrases in the body
    crime = {k: v for k, v in scores.items() if k not in CONTEXT_ONLY and v >= 2}
    relevant = bool(crime) or actors > 0
    primary = max(crime, key=lambda k: (crime[k], -list(CATEGORIES).index(k))) if crime else None
    return Classified(scores, relevant, primary)
