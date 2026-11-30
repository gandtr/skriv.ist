#!/usr/bin/env python3
"""Light checks for the static site: run `python3 tools/check-site.py` from the repo root.

No dependencies beyond Python 3. Exits non-zero and lists every problem it finds:
- every page parses with balanced tags, and every internal link points at a file;
- i18n: the 7 locales of `T` in index.html have the same keys, every data-i18n /
  data-i18n-aria key exists, the HTML fallback text equals the English string, and the
  English pageTitle equals <title>;
- colours: no CSS rule hard-codes a colour (only custom properties do), and the text,
  link and accent-text tokens reach 4.5:1 on their surfaces in light and dark;
- Books' typeface and position-sync claims name iPhone, iPad and Android in every locale;
- no manual analytics beacon (Cloudflare injects it), every mailto link sits inside
  email_off comments, the hero video keeps its focus outline, Lato 700 is requested;
- deploy: every file the "Assemble site bundle" step copies exists, _headers is one of
  them, its CSP allows every external host the pages load from, and the workflow refuses
  anything but a tag on main.
"""
import html
import json
import os
import re
import sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "privacy.html", "terms.html", "support.html", "404.html", "sitemap/index.html"]
LOCALES = ["en", "ja", "tr", "es", "pt", "de", "fr"]
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
problems = []


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def fail(msg):
    problems.append(msg)


# ---------- HTML structure and internal links ----------
class Checker(HTMLParser):
    def __init__(self, name):
        super().__init__(convert_charrefs=True)
        self.name, self.stack, self.links = name, [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("href", "src", "poster"):
            if a.get(k):
                self.links.append(a[k])
        if tag not in VOID:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            fail(f"{self.name}:{self.getpos()[0]}: </{tag}> does not close <{self.stack[-1][0] if self.stack else '-'}>")
            return
        self.stack.pop()


def internal_target(link):
    path = link.split("#")[0].split("?")[0]
    if not path.startswith("/") or path.startswith("//"):
        return None
    path = path.lstrip("/")
    for cand in (path, path + ".html", os.path.join(path, "index.html")):
        if cand and os.path.isfile(os.path.join(ROOT, cand)):
            return True
    return path == ""  # "/" is index.html


for page in PAGES:
    c = Checker(page)
    c.feed(read(page))
    c.close()
    for tag, line in c.stack:
        fail(f"{page}:{line}: <{tag}> is never closed")
    for link in c.links:
        if internal_target(link) is False:
            fail(f"{page}: internal link {link} points at no file")

# ---------- i18n ----------
index = read("index.html")
t_src = index[index.index("var T = {"):index.index("var currentLang")]
locale_keys, locale_strings = {}, {}
for i, loc in enumerate(LOCALES):
    start = t_src.index(f"\n            {loc}: {{")
    end = t_src.index(f"\n            {LOCALES[i + 1]}: {{") if i + 1 < len(LOCALES) else len(t_src)
    block = t_src[start:end]
    pairs = re.findall(r"^\s{16}(\w+): (\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", block, re.M)
    locale_keys[loc] = {k for k, _ in pairs}
    locale_strings[loc] = {k: (json.loads(v) if v[0] == '"' else v[1:-1].replace("\\'", "'")) for k, v in pairs}
for loc in LOCALES[1:]:
    for k in sorted(locale_keys["en"] ^ locale_keys[loc]):
        fail(f"index.html: key {k} is in {'en' if k in locale_keys['en'] else loc} but not {loc if k in locale_keys['en'] else 'en'}")
for attr in ("data-i18n", "data-i18n-aria"):
    for k in set(re.findall(attr + r'="(\w+)"', index)):
        if k not in locale_keys["en"]:
            fail(f"index.html: {attr}=\"{k}\" has no string in T")


def norm(s):
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


for m in re.finditer(r'<(\w+)[^>]*\sdata-i18n="(\w+)"[^>]*>(.*?)</\1>', index, re.S):
    key, fallback = m.group(2), m.group(3)
    en = locale_strings["en"].get(key)
    if en is not None and norm(fallback) != norm(en):
        fail(f"index.html: fallback text of {key} differs from T.en.{key}")
title = norm(re.search(r"<title>(.*?)</title>", index, re.S).group(1))
if locale_strings["en"].get("pageTitle") != title:
    fail("index.html: T.en.pageTitle differs from <title>")
# SITE-11: the language switch must carry the title, tooltips and footer landmark with it.
_al = index.index("function applyLang(")
apply_lang = index[_al:index.index("/* ===== LANGUAGE PICKER", _al)]
if "document.title = strings.pageTitle" not in apply_lang:
    fail("index.html: applyLang does not set document.title")
if not re.search(r"hasAttribute\('title'\)\) arias\[a\]\.setAttribute\('title', strings\[aKey\]\)", apply_lang):
    fail("index.html: applyLang does not translate the title tooltips")
for m in re.finditer(r"<(?:button|nav|div)\b[^>]*>", index):
    tag = m.group(0)
    if ("title=" in tag or "<nav" in tag) and "aria-label=" in tag and "data-i18n-aria=" not in tag:
        fail(f"index.html: {tag[:60]}... has an English name or tooltip but no data-i18n-aria")
for loc in LOCALES:
    for key in ("feature1Desc", "feature2Note", "armarium3"):
        if "Android" not in locale_strings[loc].get(key, ""):
            fail(f"index.html: {loc}.{key} must limit Books' typefaces / position sync to iPhone, iPad and Android")


# ---------- colours ----------
def hexrgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def parse_colour(v):
    v = v.strip()
    if v.startswith("#"):
        return hexrgb(v), 1.0
    m = re.match(r"rgba?\(([^)]*)\)", v)
    if m:
        p = [float(x) for x in m.group(1).split(",")]
        return tuple(p[:3]), (p[3] if len(p) > 3 else 1.0)
    return None


def over(fg, a, bg):
    return tuple(fg[i] * a + bg[i] * (1 - a) for i in range(3))


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = map(ch, c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def token_blocks(src):
    """Light block (:root / [data-theme=light]) and dark block ([data-theme=dark]) tokens."""
    blocks = {}
    for name, sel in (("light", r":root,\s*\[data-theme=\"light\"\]\s*\{"), ("dark", r"\[data-theme=\"dark\"\]\s*\{")):
        m = re.search(sel + r"(.*?)\}", src, re.S)
        if m:
            blocks[name] = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1)))
    return blocks


for page in PAGES:
    src = read(page)
    for style in re.findall(r"<style>(.*?)</style>", src, re.S):
        for n, line in enumerate(style.splitlines()):
            if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", line) and not line.strip().startswith("--"):
                fail(f"{page}: hard-coded colour in a rule: {line.strip()}")
    if "localStorage.getItem('skrivist-theme')" not in src:
        fail(f"{page}: no anti-flash script applying the stored theme")
    if page == "404.html":
        continue
    blocks = token_blocks(src)
    for theme in ("light", "dark"):
        if theme not in blocks:
            fail(f"{page}: no {theme} [data-theme] token block")
    for theme, tok in blocks.items():
        surf = parse_colour(tok["--surface-primary"])
        stops = [hexrgb(tok[f"--bg-gradient-{i}"]) for i in (1, 2, 3)]
        for name in ("--text-secondary", "--text-tertiary", "--link-color", "--accent-text"):
            if name not in tok:
                continue
            fg = hexrgb(tok[name])
            # Every text sits on the container surface, composited over each gradient stop;
            # the legal pages' contact boxes sit on --bg-gradient-2.
            grounds = [over(surf[0], surf[1], s) for s in stops]
            if page != "index.html":
                grounds.append(hexrgb(tok["--bg-gradient-2"]))
            worst = min(ratio(fg, g) for g in grounds)
            if worst < 4.5:
                fail(f"{page}: {theme} {name} {tok[name]} is {worst:.2f}:1 on its surface (needs 4.5)")

# ---------- page details ----------
for page in PAGES:
    src = read(page)
    if "beacon.min.js" in src or "data-cf-beacon" in src:
        fail(f"{page}: manual analytics beacon (Cloudflare injects it at the edge)")
    for m in re.finditer(r'<a [^>]*href="mailto:', src):
        before = src[:m.start()]
        if before.rfind("<!--email_off-->") <= before.rfind("<!--/email_off-->"):
            fail(f"{page}: mailto link outside <!--email_off--> ... <!--/email_off-->")
hero = re.search(r"\.hero-video \{(.*?)\}", index, re.S).group(1)
if "outline: none" in hero or ".hero-video:focus-visible" not in index:
    fail("index.html: the hero video must keep a visible focus outline")
fonts = re.search(r'href="(https://fonts\.googleapis\.com/[^"]+)"', index)
if fonts and not re.search(r"Lato:wght@[\d;]*700", fonts.group(1)):
    fail("index.html: Lato 700 is used but not requested")

# ---------- deploy bundle and headers ----------
wf = read(".github/workflows/deploy.yml")
cp = re.search(r"\n\s+cp ([^\n]+) dist/\n", wf).group(1).split()
for f in cp:
    if not os.path.exists(os.path.join(ROOT, f)):
        fail(f"deploy.yml copies {f}, which does not exist")
if "_headers" not in cp:
    fail("deploy.yml does not copy _headers into the bundle")
if "refs/tags/*)" not in wf or "merge-base --is-ancestor HEAD refs/remotes/origin/main" not in wf:
    fail("deploy.yml must refuse anything but a tag on main")
headers = read("_headers") if os.path.isfile(os.path.join(ROOT, "_headers")) else ""
csp = re.search(r"Content-Security-Policy: (.+)", headers)
if not csp:
    fail("_headers: no Content-Security-Policy")
directives = {d.split()[0]: d.split()[1:] for d in (x.strip() for x in (csp.group(1) if csp else "").split(";")) if d}
if directives.get("frame-ancestors") != ["'none'"] or "X-Frame-Options: DENY" not in headers:
    fail("_headers: framing must be refused")


def need(directive, origin, page):
    allowed = directives.get(directive, directives.get("default-src", []))
    if origin not in allowed:
        fail(f"_headers: {page} loads from {origin}, which {directive} does not allow")


for page in PAGES:
    src = read(page)
    for m in re.finditer(r'<script[^>]+src="(https://[^/"]+)', src):
        need("script-src", m.group(1), page)
    for m in re.finditer(r'<link[^>]+href="(https://[^/"]+)[^"]*"[^>]*rel="stylesheet"', src):
        need("style-src", m.group(1), page)
    if "fonts.googleapis.com/css" in src:
        need("font-src", "https://fonts.gstatic.com", page)
need("script-src", "https://static.cloudflareinsights.com", "the edge-injected beacon")
need("connect-src", "https://cloudflareinsights.com", "the edge-injected beacon")

if problems:
    print("\n".join(problems))
    print(f"\n{len(problems)} problem(s)")
    sys.exit(1)
print(f"OK: {len(PAGES)} pages, {len(locale_keys['en'])} strings x {len(LOCALES)} locales, headers and deploy bundle")
