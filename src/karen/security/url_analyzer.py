"""Offline URL risk analysis (cybersecurity guardian).

The URL is parsed and scored with explainable heuristics. It is NEVER fetched,
resolved or visited. An optional reputation check (Google Safe Browsing v4)
runs only when the user configured an API key AND explicitly enabled it; the
key is never logged or shown.

Results are worded as *observed risk*; KAREN never claims a URL is safe.
"""

from __future__ import annotations

import ipaddress
import json
import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

LOW, SUSPICIOUS, HIGH, UNKNOWN = ("Low observed risk", "Suspicious indicators detected",
                                  "High observed risk", "Unable to determine")

BRANDS = {
    "paypal": "paypal.com", "microsoft": "microsoft.com", "office365": "office.com", "outlook": "outlook.com",
    "google": "google.com", "gmail": "google.com", "apple": "apple.com", "icloud": "icloud.com",
    "amazon": "amazon.com", "netflix": "netflix.com", "facebook": "facebook.com", "instagram": "instagram.com",
    "whatsapp": "whatsapp.com", "linkedin": "linkedin.com", "github": "github.com", "dropbox": "dropbox.com",
    "sbi": "onlinesbi.sbi", "hdfc": "hdfcbank.com", "icici": "icicibank.com", "paytm": "paytm.com",
    "binance": "binance.com", "coinbase": "coinbase.com", "steam": "steampowered.com",
}
POPULAR = sorted(set(BRANDS.values()) | {"youtube.com", "wikipedia.org", "twitter.com", "x.com", "yahoo.com",
                                          "bing.com", "reddit.com", "live.com", "office.com"})
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "is.gd", "ow.ly", "buff.ly", "rebrand.ly", "cutt.ly",
              "shorturl.at", "tiny.cc", "rb.gy", "s.id"}
RISKY_TLDS = {"zip", "mov", "xyz", "top", "tk", "ml", "ga", "cf", "gq", "click", "country", "work", "loan",
              "rest", "kim", "cam", "support", "monster", "quest", "cyou", "icu", "sbs"}
LURE_WORDS = ("login", "log-in", "signin", "sign-in", "verify", "verification", "account", "update", "secure",
              "security", "banking", "password", "wallet", "confirm", "suspend", "unlock", "billing", "invoice",
              "gift", "prize", "free", "bonus", "claim", "kyc", "otp", "reset")
DANGEROUS_EXT = (".exe", ".scr", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jar", ".msi", ".apk", ".hta", ".lnk",
                 ".iso", ".img")
MULTI_PART_SUFFIXES = {"co.uk", "co.in", "org.in", "ac.in", "gov.in", "com.au", "co.jp", "com.br"}


@dataclass(frozen=True, slots=True)
class Indicator:
    code: str
    weight: int
    explanation: str


@dataclass(frozen=True)
class URLAssessment:
    url: str
    classification: str
    score: int
    host: str
    registered_domain: str
    indicators: list[Indicator] = field(default_factory=list)
    reputation: str | None = None

    def summary(self) -> str:
        lines = [f"{self.classification} (score {self.score}) for {self.registered_domain or self.host or self.url}."]
        for ind in self.indicators:
            lines.append(f" - {ind.explanation}")
        if self.reputation:
            lines.append(f" - Reputation service: {self.reputation}")
        lines.append("This is a heuristic assessment, not a guarantee. The URL was not visited.")
        return "\n".join(lines)


def _levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def registered_domain(host: str) -> str:
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in MULTI_PART_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return bool(re.fullmatch(r"\d+", host) or re.fullmatch(r"0x[0-9a-f]+", host))  # decimal/hex IP tricks


def analyze_url(url: str) -> URLAssessment:
    """Score a URL offline. Never performs network access."""
    raw = (url or "").strip()
    if not raw or len(raw) > 8000 or any(c.isspace() for c in raw):
        return URLAssessment(raw[:200], UNKNOWN, 0, "", "", [Indicator("invalid", 0, "The input is not a usable URL.")])
    assumed_scheme = not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw)
    if assumed_scheme:
        raw = "http://" + raw  # bare domain typed by the user; scheme unknown
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return URLAssessment(raw[:200], UNKNOWN, 0, "", "", [Indicator("unparsable", 0, "The URL could not be parsed.")])
    scheme = parts.scheme.lower()
    ind: list[Indicator] = []

    def add(code: str, weight: int, why: str) -> None:
        ind.append(Indicator(code, weight, why))

    if scheme in ("javascript", "data", "vbscript", "file"):
        add("dangerous_scheme", 60, f"Uses the '{scheme}:' scheme, which can run code or open local files.")
        return URLAssessment(raw[:500], HIGH, 60, host, registered_domain(host), ind)
    if scheme not in ("http", "https"):
        return URLAssessment(raw[:500], UNKNOWN, 0, host, "", [Indicator("scheme", 0, f"Unsupported scheme '{scheme}'.")])
    if not host or ("." not in host and not _is_ip(host) and host != "localhost"):
        return URLAssessment(raw[:500], UNKNOWN, 0, host, "", [Indicator("no_host", 0, "No valid host name was found.")])

    domain = host if _is_ip(host) else registered_domain(host)
    labels = host.split(".")
    tld = labels[-1]
    path_query = unquote(f"{parts.path}?{parts.query}".lower())

    if scheme == "http" and not assumed_scheme:
        add("no_https", 10, "Does not use HTTPS, so traffic is not encrypted.")
    if parts.username or "@" in parts.netloc:
        add("userinfo", 30, "Contains '@' before the host - the real destination is hidden after it.")
    if _is_ip(host):
        add("ip_host", 30, "Uses a raw IP address instead of a domain name.")
    if port and port not in (80, 443):
        add("odd_port", 10, f"Uses an unusual port ({port}).")
    if "xn--" in host:
        add("punycode", 30, "Uses punycode (internationalized) characters that can imitate other domains.")
    elif any(ord(c) > 127 for c in host):
        add("unicode_host", 30, "Contains non-ASCII look-alike characters in the domain.")
    if tld in RISKY_TLDS:
        add("risky_tld", 15, f"Top-level domain '.{tld}' is frequently abused for phishing/malware.")
    if domain in SHORTENERS:
        add("shortener", 15, "Is a link shortener - the final destination is hidden.")
    if len(labels) >= 5:
        add("many_subdomains", 15, f"Has many subdomains ({len(labels) - 2}), a common disguise technique.")
    if host.replace("xn--", "").count("-") >= 3:
        add("many_hyphens", 10, "Domain contains many hyphens.")
    if len(raw) > 120:
        add("long_url", 5, f"Is unusually long ({len(raw)} characters).")
    if raw.count("%") >= 8:
        add("encoded", 10, "Contains heavy URL encoding that can hide the real content.")
    if path_query.rstrip("?").endswith(DANGEROUS_EXT) or re.search(r"\.(pdf|docx?|jpg|png)\.(exe|scr|js|bat)\b", path_query):
        add("dangerous_file", 35, "Points to an executable or double-extension file download.")
    if re.search(r"https?://", path_query):
        add("embedded_url", 10, "Contains another URL inside it (possible open redirect).")

    lure = sorted({w for w in LURE_WORDS if w in host or w in path_query})
    if lure:
        add("lure_words", min(20, 6 * len(lure)), f"Uses lure words often seen in phishing: {', '.join(lure[:5])}.")

    domain_label = domain.split(".")[0]
    for brand, official in BRANDS.items():
        official_label = official.split(".")[0]
        mentioned = brand in host or brand in path_query
        if mentioned and domain != official and not host.endswith("." + official) and domain_label != official_label:
            where = "domain" if brand in host else "path"
            add("brand_impersonation", 35,
                f"Mentions '{brand}' in the {where} but the site is {domain}, not {official}.")
            break

    if not any(i.code == "brand_impersonation" for i in ind):
        ascii_label = unicodedata.normalize("NFKD", domain_label).encode("ascii", "ignore").decode()
        tokens = [ascii_label] + [t for t in ascii_label.split("-") if len(t) >= 5]
        for pop in POPULAR:
            pop_label = pop.split(".")[0]
            if domain != pop and len(pop_label) >= 5 and any(
                    0 < _levenshtein(tok, pop_label) <= 2 for tok in tokens):
                add("typosquat", 35, f"Domain '{domain}' looks like a misspelling of '{pop}'.")
                break
            if domain != pop and ascii_label == pop_label and domain.split(".")[-1] != pop.split(".")[-1]:
                add("lookalike_tld", 20, f"Uses the name '{pop_label}' with a different ending than {pop}.")
                break

    score = min(100, sum(i.weight for i in ind))
    classification = HIGH if score >= 50 else SUSPICIOUS if score >= 20 else LOW
    return URLAssessment(raw[:500], classification, score, host, domain, ind)


def extract_urls(text: str) -> list[str]:
    """Find URLs (and bare www. domains) in free text."""
    found = re.findall(r"(?:https?://|www\.)[^\s<>\"')\]]+", text or "", flags=re.IGNORECASE)
    return [u.rstrip(".,;:!?") for u in found]


def check_reputation(url: str, api_key: str, *, timeout: float = 8.0) -> str:
    """Optional Google Safe Browsing v4 lookup. Sends ONLY the URL; caller must have user consent."""
    if not api_key:
        return "not configured"
    body = json.dumps({
        "client": {"clientId": "karen-assistant", "clientVersion": "1.0"},
        "threatInfo": {"threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE",
                                       "POTENTIALLY_HARMFUL_APPLICATION"],
                       "platformTypes": ["ANY_PLATFORM"], "threatEntryTypes": ["URL"],
                       "threatEntries": [{"url": url}]},
    }).encode()
    req = urllib.request.Request(
        "https://safebrowsing.googleapis.com/v4/threatMatches:find?key=" + api_key,
        data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, ValueError):
        return "lookup failed (no verdict)"
    matches = data.get("matches") or []
    if matches:
        kinds = sorted({m.get("threatType", "THREAT") for m in matches})
        return "LISTED as " + ", ".join(kinds)
    return "not listed (absence from a list is not proof of safety)"


class URLGuardian:
    """Governed entry point: audits analyses (domain only) and gates reputation lookups."""

    def __init__(self, policy, audit, *, reputation_key: str = "", reputation_enabled: bool = False) -> None:
        self._policy, self._audit = policy, audit
        self._key, self._enabled = reputation_key, reputation_enabled

    @property
    def reputation_available(self) -> bool:
        return bool(self._key) and self._enabled

    def analyze(self, url: str, *, use_reputation: bool = False) -> URLAssessment:
        result = analyze_url(url)
        self._policy.evaluate("security", "analyze_url", actor="user",
                              target=f"domain:{result.registered_domain or 'n/a'}",
                              reason=f"offline heuristics: {result.classification} (score {result.score})")
        if use_reputation and self.reputation_available and result.classification != UNKNOWN:
            self._audit.record_event("security", "reputation_lookup", "allowed", actor="user",
                                     target=f"domain:{result.registered_domain}",
                                     reason="User-enabled external reputation check (URL sent to Google Safe Browsing).")
            verdict = check_reputation(result.url, self._key)
            score, cls = result.score, result.classification
            if verdict.startswith("LISTED"):
                score, cls = 100, HIGH
            result = URLAssessment(result.url, cls, score, result.host, result.registered_domain,
                                   result.indicators, verdict)
        return result
