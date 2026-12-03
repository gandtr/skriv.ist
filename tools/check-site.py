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
  anything but a tag on main;
- the bundle: the "Assemble site bundle" step is run into a scratch folder, which must hold
  every page, root file, linked file and hero trailer file; deploy.yml checks its real dist
  with `--dist dist` before the upload.

- layout (SITE4-5): a tripwire for edits to index.html. Every declaration of an inherited
  line-breaking property must be listed exactly; rules that may set display or content on
  a guarded element, inline styles, stylesheet links, imports and script statements that can
  touch styles, classes or markup must be listed verbatim; CSS and markup the reader does
  not model fail. The claim and its limits are stated above the guard; built-in self-tests
  edit the page and require the guard to catch it.

`python3 tools/check-site.py --dist DIR` checks only an assembled bundle in DIR.
"""
import html
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
from collections import Counter
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "privacy.html", "terms.html", "support.html", "404.html", "sitemap/index.html"]
LOCALES = ["en", "ja", "tr", "es", "pt", "de", "fr"]
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SITE = "https://skriv.ist/"
# Served at the root besides the pages: crawlers, icons, manifest and the Pages headers.
ROOT_FILES = ["robots.txt", "sitemap.xml", "llms.txt", "favicon.ico", "apple-touch-icon.png", "site.webmanifest", "_headers"]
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
        self.external_scripts, self.external_styles = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("href", "src", "poster"):
            if a.get(k):
                self.links.append(a[k])
        if tag == "script":
            src = a.get("src", "")
            if src.startswith("https://"):
                self.external_scripts.append("/".join(src.split("/")[:3]))
        if tag == "link":
            rel = (a.get("rel") or "").lower().split()
            href = a.get("href", "")
            if "stylesheet" in rel and href.startswith("https://"):
                self.external_styles.append("/".join(href.split("/")[:3]))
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


def internal_target(link, base=ROOT):
    """True when a root-relative (or https://skriv.ist/) link resolves to a file under base
    the way Cloudflare Pages serves it (/x -> x, x.html or x/index.html); None for other links."""
    if link.startswith(SITE):
        link = link[len(SITE) - 1:]
    path = link.split("#")[0].split("?")[0]
    if not path.startswith("/") or path.startswith("//"):
        return None
    path = path.lstrip("/")
    for cand in (path, path + ".html", os.path.join(path, "index.html")):
        if cand and os.path.isfile(os.path.join(base, cand)):
            return True
    return path == "" and os.path.isfile(os.path.join(base, "index.html"))


page_checks = {}
for page in PAGES:
    c = Checker(page)
    c.feed(read(page))
    c.close()
    page_checks[page] = c
    for tag, line in c.stack:
        fail(f"{page}:{line}: <{tag}> is never closed")



def tree_problems(base):
    """What a copy of the site at base lacks: a page, a root file, a file a page, the manifest,
    robots.txt, sitemap.xml or llms.txt points at, or one of the 84 hero trailer files that
    index.html builds names for at run time (video x locale x cut x mp4/jpg/vtt)."""
    out = []
    for rel in PAGES + ROOT_FILES:
        if not os.path.isfile(os.path.join(base, rel)):
            out.append(f"missing {rel}")
    for page in PAGES:
        if not os.path.isfile(os.path.join(base, page)):
            continue
        with open(os.path.join(base, page), encoding="utf-8") as f:
            src = f.read()
        c = Checker(page)
        c.feed(src)
        links = c.links + re.findall(r'content="(https://skriv\.ist/[^"]*)"', src)
        for link in links:
            if internal_target(link, base) is False:
                out.append(f"{page}: internal link {link} points at no file")
    for rel in ("site.webmanifest", "robots.txt", "sitemap.xml", "llms.txt"):
        if not os.path.isfile(os.path.join(base, rel)):
            continue
        with open(os.path.join(base, rel), encoding="utf-8") as f:
            src = f.read()
        for link in re.findall(r'"src": "(/[^"]*)"|(https://skriv\.ist/[^\s<)"]*)', src):
            link = link[0] or link[1]
            if internal_target(link, base) is False:
                out.append(f"{rel}: {link} points at no file")
    for video in ("books", "comics"):
        for loc in LOCALES:
            for suffix in ("", "-vertical"):
                for ext in ("mp4", "jpg", "vtt"):
                    rel = f"media/skrivist-{video}-{loc}{suffix}.{ext}"
                    if not os.path.isfile(os.path.join(base, rel)):
                        out.append(f"missing {rel}")
    return out


# `--dist DIR`: check an assembled deploy bundle only (deploy.yml runs it on dist before upload).
if len(sys.argv) == 3 and sys.argv[1] == "--dist":
    found = tree_problems(sys.argv[2])
    if found:
        print("\n".join(f"{sys.argv[2]}: {p}" for p in found))
        print(f"\n{len(found)} problem(s)")
        sys.exit(1)
    print(f"OK: bundle {sys.argv[2]} has every page, root file, linked file and trailer")
    sys.exit(0)

for p in tree_problems(ROOT):
    fail(p)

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
# ---------- CSS rules (index.html) ----------
# Every rule in index.html's style blocks, with the at-rules around it, used by the Turkish
# casing check (SITE4-9) and the layout guards (SITE4-5).


def parse_css(text, problems=None):
    """[(order, context, selector, {prop: (value, important)}, [(prop, value, important)])].
    context is the tuple of enclosing at-rule preludes ("@media (max-width: 600px)", "@layer x",
    "@keyframes y", ...; at-rule names lower-cased): every at-rule block is read, whatever its
    kind. A rule nested inside another rule (CSS nesting) gets the selector
    "NESTED <outer> { <inner>", which no selector test can read. Property names are
    lower-cased. Anything this reader does not model is added to `problems` when given: a
    backslash escape in a selector, property or at-rule, an at-rule statement (@import,
    @charset, @layer a, b; ...), a declaration without a colon, a stray or missing brace."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    out = []
    problems = [] if problems is None else problems

    def scan(pos):
        """Index of the first top-level '{', ';' or '}' from pos (quotes and brackets skipped)."""
        depth, quote = 0, None
        while pos < len(text):
            ch = text[pos]
            if quote:
                if ch == "\\":
                    pos += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
            elif depth == 0 and ch in "{;}":
                return pos
            pos += 1
        return pos

    def at_name(chunk):
        return re.sub(r"^@[\w-]*", lambda m: m.group(0).lower(), " ".join(chunk.split()))

    def add(decl, rule):
        if not decl:
            return
        if decl.startswith("@"):
            problems.append(f"at-rule statement {at_name(decl)[:60]!r}")
            return
        if ":" not in decl:
            problems.append(f"unreadable declaration {decl[:60]!r}")
            return
        k, v = decl.split(":", 1)
        if "\\" in k:
            problems.append(f"escaped property name {k.strip()!r}")
        if rule is None:
            problems.append(f"declaration outside any rule {decl[:60]!r}")
            return
        imp = bool(re.search(r"!\s*important\s*$", v, re.I))
        rule[1].append((k.strip().lower(), re.sub(r"!\s*important\s*$", "", v, flags=re.I).strip(), imp))

    def body(pos, ctx, sel, rule, top=False):
        """Read a block's items until its '}'. rule is the [selector, decls] that bare
        declarations belong to (None at the top level or directly in an at-rule)."""
        while pos < len(text):
            end = scan(pos)
            chunk = text[pos:end].strip()
            if end >= len(text):
                add(chunk, rule)
                if not top:
                    problems.append("a block is never closed")
                return end
            ch = text[end]
            if ch == ";":
                add(chunk, rule)
                pos = end + 1
            elif ch == "}":
                add(chunk, rule)
                if top:
                    problems.append("a stray '}'")
                    pos = end + 1
                    continue
                return end + 1
            else:
                if "\\" in chunk:
                    problems.append(f"escape in a selector or at-rule {chunk[:60]!r}")
                if chunk.startswith("@"):
                    # Declarations straight inside an at-rule (@font-face, @page, or a nested
                    # @media in a rule) belong to the enclosing rule, or to one named by the at-rule.
                    inner = [sel if sel is not None else at_name(chunk), []]
                    records.append((ctx + (at_name(chunk),), inner))
                    pos = body(end + 1, ctx + (at_name(chunk),), sel, inner)
                else:
                    head = chunk if sel is None else f"NESTED {sel} {{ {chunk}"
                    inner = [head, []]
                    records.append((ctx, inner))
                    pos = body(end + 1, ctx, head, inner)
        if not top:
            problems.append("a block is never closed")
        return pos

    records = []
    body(0, (), None, None, top=True)
    for ctx, (head, decls) in records:
        sels = [head] if head.startswith(("NESTED ", "@")) else [s.strip() for s in split_top(head, ",")]
        for sel in sels:
            out.append((len(out), ctx, sel, {k: (v, i) for k, v, i in decls}, decls))
    return out


def split_top(s, sep):
    """Split s on sep outside parentheses and brackets."""
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return parts + [cur]


def compounds(sel):
    """A selector's compound selectors, left to right (combinators dropped)."""
    sel = re.sub(r"\s*([>+~])\s*", " ", sel.strip())
    return [c for c in split_top(sel, " ") if c]


def simple_parts(comp):
    """(kind, name, argument) for each simple selector in a compound."""
    parts, i = [], 0
    while i < len(comp):
        m = re.match(r"::?([\w-]+)(\()?|\.([\w-]+)|#([\w-]+)|\*|([a-zA-Z][\w-]*)|\[", comp[i:])
        if not m:
            raise ValueError(comp)
        if m.group(0) == "[":
            j = comp.index("]", i)
            parts.append(("attr", comp[i:j + 1], None))
            i = j + 1
            continue
        if m.group(1):
            name, arg = m.group(1).lower(), None
            i += len(m.group(0))
            if m.group(2):
                depth, j = 1, i
                while depth:
                    depth += {"(": 1, ")": -1}.get(comp[j], 0)
                    j += 1
                arg, i = comp[i:j - 1], j
            pseudo_element = m.group(0).startswith("::") or name in ("before", "after", "first-line", "first-letter")
            parts.append(("pseudo-element" if pseudo_element else "pseudo", name, arg))
            continue
        i += len(m.group(0))
        if m.group(3):
            parts.append(("class", m.group(3), None))
        elif m.group(4):
            parts.append(("id", m.group(4), None))
        elif m.group(5):
            parts.append(("type", m.group(5).lower(), None))
    return parts


css_rules = parse_css("".join(re.findall(r"<style>(.*?)</style>", index, re.S)))


# SITE3-2: under lang="tr", text-transform: uppercase turns i into İ ("COMİCS"), so a
# brand name inside an uppercased label must sit in lang="en" (or the element must):
# in the Turkish string, or in the markup when the label is not translated.
BRAND = re.compile(r"Skrivist|Comics|Armarium")
# SITE4-9: which elements render uppercase comes from the cascade, not from a list:
# .feature h2 says uppercase at first and none further down, so feature titles are not.
# Rules: `tag`, `.class` and `.ancestor tag`; the more specific wins, then the later; an
# element no rule matches inherits its parent's value. A rule inside @media that sets
# uppercase counts as uppercase (it does at some width).
rules = []  # (specificity, order, (ancestor class, tag, class), value)
for order, media, one, decls, _ in css_rules:
    if "text-transform" not in decls:
        continue
    val = decls["text-transform"][0]
    mm = re.fullmatch(r"(?:\.([\w-]+) )?([a-z][\w]*)?(?:\.([\w-]+))?", one)
    if not mm or not (mm.group(2) or mm.group(3)) or mm.group(1) and not mm.group(2):
        if val == "uppercase":
            fail(f"index.html: {one} renders uppercase; the Turkish brand check does not follow this selector, extend it")
        continue
    anc, tag, cls = mm.groups()
    spec = (anc is not None) + (cls is not None), (tag is not None)
    if media:
        if val != "uppercase":
            continue
        order += 10 ** 6
    rules.append((spec, order, (anc, tag, cls), val))

class Casing(HTMLParser):
    """Start offset, attributes and rendered text-transform of every element in the body."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.found = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        ancestors = set().union(*(c for _, c, _ in self.stack)) if self.stack else set()
        hits = [r for r in rules if (r[2][1] in (None, tag)) and (r[2][2] in (None, *classes))
                and (r[2][0] is None or r[2][0] in ancestors)]
        value = max(hits)[3] if hits else (self.stack[-1][2] if self.stack else "none")
        self.found.append((self.getpos(), tag, a, value))
        if tag not in VOID:
            self.stack.append((tag, classes, value))

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag:
            pass


casing = Casing()
casing.feed(index)
line_starts = [0] + [i + 1 for i, ch in enumerate(index) if ch == "\n"]
upper_at = {line_starts[line - 1] + col for (line, col), _, _, value in casing.found if value == "uppercase"}
for m in re.finditer(r"(?=<(\w+)\b([^>]*)>(.*?)</\1>)", index, re.S):
    attrs, body = m.group(2), m.group(3)
    key = (re.search(r'data-i18n="(\w+)"', attrs) or [None, None])[1]
    if m.start() not in upper_at:
        continue
    if 'lang="en"' in attrs:
        continue
    # Turkish is the locale with its own i/I casing; English is the fallback text.
    texts = [locale_strings["tr"].get(key, "")] if key else [body]
    for text in texts:
        if BRAND.search(re.sub(r'<span lang="en">.*?</span>', "", text)):
            fail(f"index.html: uppercased {key or body.strip()!r} has a brand name outside lang=\"en\": {text}")
            break
# SITE4-5: line-break and overflow fixes measured in Chromium (audit 2026-12-03, SITE3-3..6).
#
# The guard's claim: it is a tripwire for edits to index.html. It fails on any unlisted or
# changed declaration of an inherited line-breaking property (white-space, text-wrap and
# their longhands, overflow-wrap, word-wrap, word-break, line-break, hyphens, or `all`)
# anywhere in the page's styles; any unlisted rule that could set display or content on a
# guarded element (the CTA arrow, a Japanese .nb phrase, the headline <br>); any unlisted
# inline style, stylesheet link or @import; any CSS or markup the reader does not model
# (escapes, at-rule statements, unbalanced braces, duplicate attributes); and any unlisted
# or changed script statement that can touch styles, classes or markup.
# Outside it: scripts deliberately built to hide what they do (computed property names,
# eval of strings assembled at run time), anything loaded from outside index.html, fonts and
# their metrics, browser defaults, box geometry, and the rendered result itself. Only a
# rendered check (Chromium at 320-1440px, all 7 locales, ja also without auto-phrase) covers
# those; that is left to the owner.
#
# To change anything listed here: re-measure in Chromium as above, then update the list.
INHERITED = {"white-space", "white-space-collapse", "text-wrap", "text-wrap-mode", "text-wrap-style",
             "overflow-wrap", "word-wrap", "word-break", "line-break", "hyphens", "all"}
# Every rule that declares an inherited line-breaking property, whatever its selector, in
# source order: (selector, at-rule context) -> that rule's declarations of those properties.
INHERITED_LISTED = [
    (("h1", ()), [("overflow-wrap", "break-word", False)]),                         # SITE3-6
    (("h2", ()), [("overflow-wrap", "break-word", False)]),
    (("h3", ()), [("overflow-wrap", "break-word", False)]),
    ((".hero-what", ()), [("text-wrap", "balance", False)]),
    ((".eyebrow", ()), [("white-space", "nowrap", False)]),
    ((".badge-soon", ()), [("white-space", "nowrap", False)]),
    ((":lang(ja) main :is(h1, h2, h3, li, a, button)", ()), [("word-break", "auto-phrase", False)]),  # SITE3-4
    ((":lang(ja) main p", ()), [("text-wrap", "pretty", False)]),
    ((".nb", ()), [("white-space", "nowrap", False)]),
    ((".eyebrow", ("@media (max-width: 600px)",)), [("white-space", "normal", False)]),
]
# display and content are not inherited: a rule setting them matters only if it can select
# the element itself. Guarded elements: (name, tag, class it must carry or None, pseudo-element,
# properties). Their classes are read from the markup, the T strings and the listed script
# statements' string literals.
NOT_INHERITED = {"display", "content"}
GUARDED = [
    ("the CTA arrow (.app-btn::after)", "a", "app-btn", "after", {"display", "content"}),  # SITE3-3
    ("a Japanese .nb phrase", "span", "nb", None, {"display"}),                          # SITE3-4
    ("the headline <br>", "br", None, None, {"display"}),                                # SITE3-5
]
NOT_INHERITED_LISTED = [
    ((".app-btn::after", ()), [("content", '"\\2060\\2192"', False)]),
    (("h1:not(:lang(ja)) br", ("@media (max-width: 600px)",)), [("display", "none", False)]),
]
# External stylesheets (fonts only) and inline style attributes as they are today:
# (tag, style with whitespace collapsed) and how many elements carry it.
LISTED_STYLESHEETS = ["https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400;0,700;1,400&family=Lato:wght@300;400;700&family=Noto+Sans:wght@300;400&display=swap"]
LISTED_INLINE = {("main", "text-align: center;"): 1, ("h1", "animation-delay: 0.08s;"): 1,
                 ("p", "animation-delay: 0.12s;"): 1, ("p", "animation-delay: 0.16s;"): 1,
                 ("div", "animation-delay: 0.2s;"): 1, ("video", "animation-delay: 0.24s;"): 1,
                 ("div", "animation-delay: 0.32s;"): 1, ("p", "animation-delay: 0.4s;"): 1,
                 ("p", "animation-delay: 0.44s;"): 1, ("div", "animation-delay: -2s;"): 1,
                 ("div", "animation-delay: -4s;"): 1}
for _left, _rest in (("5%", "width: 22px; height: 22px; animation-duration: 16s; animation-delay: 0s;"),
                     ("15%", "width: 14px; height: 14px; animation: floatUpDrift 14s infinite linear; animation-delay: 3s;"),
                     ("25%", "width: 18px; height: 18px; animation-duration: 18s; animation-delay: 1s;"),
                     ("35%", "width: 12px; height: 12px; animation: floatUpSway 20s infinite linear; animation-delay: 5s;"),
                     ("45%", "width: 26px; height: 26px; animation-duration: 22s; animation-delay: 2s;"),
                     ("55%", "width: 16px; height: 16px; animation: floatUpDrift 17s infinite linear; animation-delay: 4s;"),
                     ("65%", "width: 20px; height: 20px; animation-duration: 15s; animation-delay: 0.5s;"),
                     ("75%", "width: 10px; height: 10px; animation: floatUpSway 19s infinite linear; animation-delay: 6s;"),
                     ("85%", "width: 24px; height: 24px; animation-duration: 21s; animation-delay: 1.5s;"),
                     ("92%", "width: 13px; height: 13px; animation: floatUpDrift 13s infinite linear; animation-delay: 3.5s;"),
                     ("18%", "font-size: 13px; animation-duration: 19s; animation-delay: 2s;"),
                     ("48%", "font-size: 16px; animation-duration: 24s; animation-delay: 7s;"),
                     ("70%", "font-size: 11px; animation-duration: 17s; animation-delay: 4s;"),
                     ("88%", "font-size: 14px; animation-duration: 22s; animation-delay: 9s;")):
    LISTED_INLINE[("div", f"left: {_left}; {_rest}")] = 1  # the floating particles
# Script statements holding any of these tokens (as an identifier, or as a string that is
# one identifier, as in el['style']) must be listed verbatim, whitespace collapsed.
SCRIPT_TOKENS = {"\\", "style", "cssText", "setAttribute", "setAttributeNS", "setAttributeNode", "attributes", "setProperty",
                 "insertRule", "adoptedStyleSheets", "styleSheets", "cssRules", "sheet", "attributeStyleMap", "animate",
                 "classList", "className", "innerHTML", "outerHTML", "insertAdjacentHTML", "setHTMLUnsafe",
                 "createContextualFragment", "DOMParser", "write", "writeln", "createElement", "createElementNS",
                 "eval", "Function", "setTimeout", "setInterval", "import"}
# ...and these as members (el.lang, el['hidden']): attributes and content that change which
# rules apply or what is laid out.
SCRIPT_TOKENS |= {"." + m for m in ("lang", "dir", "hidden", "dataset", "id", "toggleAttribute", "removeAttribute",
                                    "appendChild", "insertBefore", "append", "prepend", "replaceWith", "replaceChild",
                                    "replaceChildren", "before", "after", "textContent", "innerText", "outerText",
                                    "nodeValue", "removeChild", "remove")}
LISTED_SCRIPT = """
if (t) document.documentElement.setAttribute('data-theme', t)
document.documentElement.setAttribute('lang', l)
videoEl.setAttribute('data-i18n-aria', ariaKey)
if (T[currentLang] && T[currentLang][ariaKey]) videoEl.setAttribute('aria-label', T[currentLang][ariaKey])
videoEl.classList.remove('cut-kept')
sourceEl.setAttribute('src', newSrc)
videoEl.setAttribute('poster', base + '.jpg')
var newTrack = document.createElement('track')
newTrack.setAttribute('id', 'heroVideoTrack')
newTrack.setAttribute('kind', 'captions')
newTrack.setAttribute('src', base + '.vtt')
newTrack.setAttribute('srclang', currentLang)
if (opt) newTrack.setAttribute('label', opt.textContent)
els[i].innerHTML = strings[key]
placeholders[j].setAttribute('placeholder', strings[pKey])
arias[a].setAttribute('aria-label', strings[aKey])
if (arias[a].hasAttribute('title')) arias[a].setAttribute('title', strings[aKey])
document.documentElement.setAttribute('lang', lang)
options[k].classList.add('active')
options[k].setAttribute('aria-checked', 'true')
options[k].classList.remove('active')
options[k].setAttribute('aria-checked', 'false')
picker.classList.toggle('open', open)
pickerBtn.setAttribute('aria-expanded', open ? 'true' : 'false')
setPickerOpen(!picker.classList.contains('open'))
var open = picker.classList.contains('open')
videoEl.classList.toggle('cut-kept', !fits)
if (heroVideoEl.classList.contains('cut-kept')) updateHeroVideo()
trailerButtons[b].setAttribute('aria-pressed', trailerButtons[b] === this ? 'true' : 'false')
toggle.setAttribute('aria-pressed', active === 'dark' ? 'true' : 'false')
root.classList.add('theme-transitioning')
root.setAttribute('data-theme', next)
setTimeout(function()
root.classList.remove('theme-transitioning')
trackEl.parentNode.replaceChild(newTrack, trackEl)
document.getElementById('langLabel').textContent = strings.label
root.removeAttribute('data-theme')
document.body.classList.add('js-reveal')
entry.target.classList.add('is-visible')
"""
LISTED_SCRIPT = Counter(line for line in LISTED_SCRIPT.strip().splitlines())


def js_unescape(body):
    """A JS string literal's text with its escapes decoded (\\x79, \\u0079, \\u{79}, \\y)."""
    def one(m):
        e = m.group(1)
        if e[0] in "xu" and len(e) > 1:
            return chr(int(e[1:].strip("{}"), 16))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(e, e)
    return re.sub(r"\\(x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|.)", one, body, flags=re.S)


def js_statements(code):
    """The script cut into statements: split at every ; { } outside strings, template
    literals and comments; whitespace collapsed. Each comes with its tokens: identifiers in
    the code, and string literals that are one identifier (el['style'] holds 'style')."""
    out, cur, i = [], [], 0
    tokens = set()

    def flush():
        text = " ".join("".join(cur).split())
        if text:
            out.append((text, frozenset(tokens)))
        cur.clear()
        tokens.clear()

    while i < len(code):
        ch = code[i]
        if code.startswith("//", i):
            i = code.find("\n", i)
            i = len(code) if i < 0 else i
            continue
        if code.startswith("/*", i):
            j = code.find("*/", i + 2)
            i = len(code) if j < 0 else j + 2
            cur.append(" ")
            continue
        if ch in "\"'`":
            j = i + 1
            while j < len(code) and code[j] != ch:
                j += 2 if code[j] == "\\" else 1
            lit = code[i:j + 1]
            cur.append(lit)
            body = js_unescape(lit[1:-1])
            if re.fullmatch(r"\s*[\w$.-]+\s*", body):
                tokens.add(body.strip())
                tokens.add("." + body.strip())  # el['lang'] is a member too
            i = j + 1
            continue
        if code.startswith("\\u", i):
            tokens.add("\\")  # an escape in an identifier (st\u0079le): never listed
            cur.append(ch)
            i += 1
            continue
        m = re.match(r"[A-Za-z_$][\w$]*", code[i:])
        if m:
            tokens.add(m.group(0))
            if "".join(cur).rstrip().endswith("."):
                tokens.add("." + m.group(0))  # a member: el.lang
            cur.append(m.group(0))
            i += len(m.group(0))
            continue
        if ch in ";{}":
            flush()
        else:
            cur.append(ch)
        i += 1
    flush()
    return out


class PageReader(HTMLParser):
    """What index.html (or a T-string fragment) holds that can style it."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.styles, self.links, self.inline, self.elements, self.scripts, self.problems = [], [], [], [], [], []
        self.open = None

    def handle_starttag(self, tag, attrs):
        names = [k for k, _ in attrs]
        for dup in sorted({k for k in names if names.count(k) > 1}):
            self.problems.append(f"<{tag}> has the attribute {dup} more than once")
        a = {}
        for k, v in attrs:
            a.setdefault(k, v or "")  # browsers keep the first
        self.elements.append((tag, set(a.get("class", "").split())))
        if "style" in a:
            self.inline.append((tag, " ".join(a["style"].split())))
        for k, v in a.items():
            if k.startswith("on") or v.strip().lower().startswith("javascript:"):
                self.scripts.append(v)
        rel = set(a.get("rel", "").lower().split())
        if tag == "link" and (rel & {"stylesheet", "preload", "import"} or a.get("as", "").lower() == "style"):
            self.links.append(a.get("href", ""))
        if tag == "meta" and a.get("http-equiv", "").lower() in ("link", "default-style"):
            self.problems.append(f"<meta http-equiv=\"{a['http-equiv']}\"> can load or pick a stylesheet")
        if tag == "script" and "src" in a:
            self.problems.append(f"<script src=\"{a['src']}\"> loads code the checker cannot read")
        if tag in ("style", "script"):
            self.open = (tag, a, [])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("style", "script"):
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.open:
            self.open[2].append(data)

    def handle_endtag(self, tag):
        if self.open and self.open[0] == tag:
            kind, a, text = self.open
            if kind == "style":
                self.styles.append((a, "".join(text)))
            elif a.get("type", "").lower() != "application/ld+json":
                self.scripts.append("".join(text))
            self.open = None


def read_page(src):
    """The page and every HTML fragment in its script strings (the T translations go in
    through innerHTML), read as one."""
    page = PageReader()
    page.feed(src)
    page.close()
    if page.open:
        page.problems.append(f"<{page.open[0]}> is never closed")
    for script in list(page.scripts):
        for lit in re.findall(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`', script):
            if "<" in lit:
                frag = PageReader()
                frag.feed(re.sub(r"\\(.)", r"\1", lit[1:-1]))
                frag.close()
                for name in ("styles", "links", "inline", "elements", "scripts", "problems"):
                    getattr(page, name).extend(getattr(frag, name))
    return page


def unrelated(sel, tag, classes, pseudo):
    """True only when the selector's subject provably cannot be the element: a different
    pseudo-element, a different type, or a class the element never carries. Anything else
    (universal, attribute-, id- or pseudo-class-only subjects, :is()/:not() and the like,
    anything unreadable) may be the element."""
    try:
        parts = simple_parts(compounds(sel)[-1])
    except (ValueError, IndexError):
        return False
    pe = next((name for kind, name, _ in parts if kind == "pseudo-element"), None)
    if pe != pseudo:
        return True
    return any(kind == "type" and name != tag or kind == "class" and name not in classes for kind, name, _ in parts)


AGAIN = "; re-measure in Chromium at 320-1440px, then list it in tools/check-site.py (SITE4-5)"


def inventory(found, listed, what, out):
    """found: [(order, key, decls)]; every key listed exactly once, declarations equal, in order."""
    want = {key: (i, decls) for i, (key, decls) in enumerate(listed)}
    seen = {}
    for order, key, decls in found:
        if key not in want:
            continue
        seen.setdefault(key, []).append(order)
        if decls != want[key][1]:
            out.append(f"{key[0]}{' in ' + ' '.join(key[1]) if key[1] else ''} declares {decls}, but the measured "
                       f"{what} is {want[key][1]}" + AGAIN)
    orders = []
    for key, (i, decls) in want.items():
        if len(seen.get(key, [])) != 1:
            out.append(f"{key[0]}{' in ' + ' '.join(key[1]) if key[1] else ''}: expected one rule declaring {decls}, "
                       f"found {len(seen.get(key, []))}" + AGAIN)
        else:
            orders.append((seen[key][0], i, key[0]))
    if [i for _, i, _ in sorted(orders)] != sorted(i for _, i, _ in orders):
        out.append(f"the measured {what} rules are no longer in their measured order: "
                   + ", ".join(s for _, _, s in sorted(orders)) + AGAIN)


def layout_problems(src):
    page = read_page(src)
    out = list(page.problems)
    script_classes = set()
    for script in page.scripts:
        for text, tokens in js_statements(script):
            if tokens & SCRIPT_TOKENS:
                if LISTED_SCRIPT.get(text, 0) < 1:
                    out.append(f"script statement {text[:100]!r} can touch styles, classes or markup" + AGAIN)
                else:
                    script_classes |= {w for lit in re.findall(r"'([^']*)'|\"([^\"]*)\"", text) for w in " ".join(lit).split()}
    for href in page.links:
        if href not in LISTED_STYLESHEETS:
            out.append(f"stylesheet <link href=\"{href}\"> is not listed" + AGAIN)
    for item, n in Counter(page.inline).items():
        if n > LISTED_INLINE.get(item, 0):
            out.append(f"inline style=\"{item[1]}\" on <{item[0]}> is not listed" + AGAIN)
    rules = []
    for i, (attrs, text) in enumerate(page.styles):
        css_problems = []
        parsed = parse_css(text, css_problems)
        out += [f"<style> number {i + 1}: {p}, which the checker does not read" + AGAIN for p in css_problems]
        ctx = (f"<style {sorted(attrs.items())}>",) if attrs else ()
        rules += [(len(rules) + j, ctx + r[1], r[2], r[3], r[4]) for j, r in enumerate(parsed)]
    for order, ctx, sel, _, decls in rules:
        for p, v, _ in decls:
            if p in INHERITED | NOT_INHERITED and "var(" in v.lower():
                out.append(f"{sel} sets {p} through var(), which the checker does not follow" + AGAIN)
    # Inherited properties: a full inventory.
    inventory([(o, (s, c), [d for d in ds if d[0] in INHERITED]) for o, c, s, _, ds in rules
               if any(d[0] in INHERITED for d in ds)], INHERITED_LISTED, "line-breaking declaration", out)
    for order, ctx, sel, _, decls in rules:
        got = [d for d in decls if d[0] in INHERITED]
        if got and ((sel, ctx) not in dict(INHERITED_LISTED)):
            where = f" in {' '.join(ctx)}" if ctx else ""
            out.append(f"{sel} {{ {'; '.join(f'{p}: {v}' for p, v, _ in got)} }}{where} sets an inherited "
                       "line-breaking property" + AGAIN)
    # display and content: listed rules, and any other rule that may select a guarded element.
    inventory([(o, (s, c), [d for d in ds if d[0] in NOT_INHERITED]) for o, c, s, _, ds in rules
               if (s, c) in dict(NOT_INHERITED_LISTED) and any(d[0] in NOT_INHERITED for d in ds)],
              NOT_INHERITED_LISTED, "display/content declaration", out)
    els = []
    for name, tag, needs, pseudo, props in GUARDED:
        classes = set().union(*[c for t, c in page.elements if t == tag and (needs is None or needs in c)] or [set()])
        els.append((name, tag, classes | script_classes, pseudo, props))
    for order, ctx, sel, _, decls in rules:
        if (sel, ctx) in dict(NOT_INHERITED_LISTED):
            continue
        keyframes = any(c.startswith(("@keyframes", "@-webkit-keyframes")) for c in ctx)
        for name, tag, classes, pseudo, props in els:
            got = [d for d in decls if d[0] in props]
            if got and (keyframes or not unrelated(sel, tag, classes, pseudo)):
                where = f" in {' '.join(ctx)}" if ctx else ""
                out.append(f"{sel} {{ {'; '.join(f'{p}: {v}' for p, v, _ in got)} }}{where} may change {name}" + AGAIN)
                break
    return out


for p in layout_problems(index):
    fail(f"index.html: {p}")
if re.search(r"(?im)^\s+link\s*:", read("_headers")):
    fail("_headers: a Link header can load a stylesheet into the pages" + AGAIN)
# Self-tests: each case edits the real page; the 'fail' ones bring a regression back (or
# might), the 'pass' ones must not. They run only while the page itself passes.
CSS = lambda rule: ("</style>", rule + "\n</style>")                                   # noqa: E731
HTML = lambda markup: ("</main>", markup + "\n</main>")                                 # noqa: E731
JS = lambda line: ("function applyLang(lang) {", "function applyLang(lang) {\n" + line)  # noqa: E731
H1_STYLE = 'style="animation-delay: 0.08s;"'
GUARD_CASES = [
    # Codex r1
    ([CSS(".app-btn::after { display: inline-block; }")], True),
    ([CSS(".nb { white-space: normal; }")], True),
    ([CSS("@media (max-width: 600px) { .hero h1:not(:lang(ja)) br { display: inline; } }")], True),
    ([CSS("h1:not(:lang(ja)) br { display: inline; }")], True),
    # Codex r2
    ([CSS(".nb { white-space: nowrap; text-wrap: wrap; }")], True),
    ([(".nb {\n            white-space: nowrap;", ".nb {\n            white-space: nowrap;\n            text-wrap: wrap;")], True),
    ([CSS(':lang("ja") main p { text-wrap: wrap; }')], True),
    ([CSS(":lang(ja) .app-btn::after { display: inline-block; }")], True),
    ([CSS("@media (min-width: 601px), (max-width: 600px) { h1:not(:lang(ja)) br { display: inline; } }")], True),
    ([CSS("@layer more { .app-btn::after { display: inline-block; } }")], True),
    ([CSS('.app-btn::after { content: "\\2192"; }')], True),
    ([CSS(":lang(ja) main a { word-break: normal; }")], True),
    ([CSS(".feature h2 { overflow-wrap: normal; }")], True),
    ([CSS("* { white-space: normal !important; }")], True),
    ([CSS("[lang] p { all: unset; }")], True),
    ([CSS("@supports (display: grid) { br { display: inline; } }")], True),
    ([CSS("@container (min-width: 1px) { a::after { display: inline-block; } }")], True),
    ([CSS(".hero { & br { display: inline; } }")], True),
    ([CSS("@media (max-width: 600px) { @layer x { h1 br { display: inline; } } }")], True),
    ([(".nb {\n            white-space: nowrap;\n        }\n", ""), ("<style>", "<style>\n.nb {\n            white-space: nowrap;\n        }\n")], True),
    # Codex r3
    ([CSS(".armarium-section h2 { white-space: nowrap; }")], True),
    ([('class="app-btn"', 'class="app-btn cta-extra"'), CSS(".cta-extra::after { display: inline-block; }")], True),
    ([HTML('<style media="all">.nb { white-space: normal; }</style>')], True),
    ([(H1_STYLE, "style='white-space: nowrap;'")], True),
    ([JS("document.querySelector('h1 br').style.setProperty(\"display\", \"inline\");")], True),
    ([HTML('<style media="(max-width: 600px)">.hero-what { text-wrap: wrap; }</style>')], True),
    ([("</head>", '<link rel="stylesheet" href="/extra.css">\n</head>')], True),
    ([("<style>", '<style>\n@import url("/extra.css");')], True),
    ([HTML('<div style="margin: 0">x</div>')], True),
    ([HTML("<div style='margin: 0'>x</div>")], True),
    ([JS("document.body.style.whiteSpace = 'normal';")], True),
    ([JS('document.body.setAttribute("style", "display: inline");')], True),
    ([JS("document.head.appendChild(document.createElement('style'));")], True),
    ([('<h2 data-i18n="armariumTitle"', '<h2 class="x-title" data-i18n="armariumTitle"'), CSS(".x-title { white-space: nowrap; }")], True),
    # Codex r4
    ([CSS(".armarium-section { white-space: nowrap; }")], True),
    ([JS("document.querySelector('h1 br')['style']['display'] = 'inline';")], True),
    ([JS("document.querySelector('h1 br'). style.display = 'inline';")], True),
    ([JS("document.querySelector('h1 br').setAttribute(\n    'style',\n    'display: inline'\n);")], True),
    ([JS("document.querySelector('.app-btn').classList.add('active', 'extra-cta');"),
      CSS(".extra-cta::after { display: inline-block; }")], True),
    ([JS("var c = 'extra-cta'; document.querySelector('.app-btn').classList.add(c);"),
      CSS(".extra-cta::after { display: inline-block; }")], True),
    ([("options[k].classList.add('active')", "options[k].classList.add('active', 'extra-cta')")], True),
    ([CSS(".nb { white\\2d space: normal; }")], True),
    ([("<style>", '<style>\n@IMPORT url("https://fonts.googleapis.com/css2?family=Lato");')], True),
    ([(H1_STYLE, 'style="white-space: nowrap;" ' + H1_STYLE)], True),
    ([('class="app-btn"', 'class="app-btn extra-cta" class="app-btn"'), CSS(".extra-cta::after { display: inline-block; }")], True),
    # own attempts (round 5)
    ([HTML('<svg><style>.nb { white-space: normal; }</style></svg>')], True),
    ([HTML('<STYLE>.nb { white-space: normal; }</STYLE>')], True),
    ([(H1_STYLE, 'STYLE="white&#x2d;space: nowrap;"')], True),
    ([(".nb {\n            white-space: nowrap;", ".nb {\n            white-space: /* x */ normal;")], True),
    ([(".nb {\n            white-space: nowrap;", ".nb {\n            white-space: nowrap !IMPORTANT;")], True),
    ([(".nb {\n            white-space: nowrap;", ".nb {\n            white-space: var(--nb-wrap);")], True),
    ([CSS(":root { --x: inline-block; } .app-btn::after { display: var(--x); }")], True),
    ([CSS("@scope (main) { p { text-wrap: wrap; } }")], True),
    ([CSS("@media print { } } .nb { white-space: normal; }")], True),
    ([CSS(".app\\-btn::after { display: inline-block; }")], True),
    ([CSS("@layer a, b;")], True),
    ([HTML('<img alt="" src="x" onerror="this.parentNode.style.whiteSpace = \'nowrap\'">')], True),
    ([HTML('<a href="javascript:document.body.classList.add(\'x\')">x</a>')], True),
    ([HTML('<template><style>.nb { white-space: normal; }</style></template>')], True),
    ([("</head>", '<meta http-equiv="Link" content="</x.css>; rel=stylesheet">\n</head>')], True),
    ([("</head>", '<link rel="StyleSheet" href="/x.css">\n</head>')], True),
    ([JS("document.querySelector('h1 br').attributeStyleMap.set('display', 'inline');")], True),
    ([JS("document.querySelector('h1').animate([{ whiteSpace: 'nowrap' }], { fill: 'forwards' });")], True),
    ([("</head>", '<script src="/extra.js"></script>\n</head>')], True),
    ([JS("document.querySelector('h1 br').st\\u0079le.display = 'inline';")], True),
    ([JS("document.querySelector('h1 br')['st\\x79le'].display = 'inline';")], True),
    ([CSS("@keyframes k { to { display: inline; } } h1 br { animation: k 1s forwards; }")], True),
    ([CSS("@font-face { font-family: X; src: local(Arial); white-space: normal; }")], True),
    ([JS("document.querySelector('h1').lang = 'ja';")], True),
    ([JS("document.querySelector('h1 br')['hidden'] = false;")], True),
    ([CSS("@font-face { font-family: X; src: local(Arial); }")], False),
    # controls
    ([CSS(".lang-dropdown { display: grid; }")], False),
    ([CSS("@media (min-width: 900px) { .plan-card { padding: 2rem; } }")], False),
    ([JS("var unrelatedCount = 1 + 2;")], False),
]
for edits, should_fail in GUARD_CASES if not layout_problems(index) else []:
    page = index
    for old, new in edits:
        if old not in page:
            fail(f"check-site.py self-test: {old!r} is not in index.html any more; update GUARD_CASES")
        page = page.replace(old, new, 1)
    found = layout_problems(page)
    if bool(found) != should_fail:
        fail(f"check-site.py self-test ({' + '.join(new.strip()[:60] for _, new in edits)!r}) "
             f"{'passes' if should_fail else 'fails'} the layout guards" + (f": {found[0]}" if found else ""))

# SITE3-5: every locale but ja needs a space before <br> so the words do not run together
# when the phone rule hides it.
for loc in LOCALES:
    if loc != "ja" and re.search(r"\S<br>", locale_strings[loc].get("headline", "")):
        fail(f"index.html: {loc}.headline needs a space before <br>, or two words join when it is hidden on phones")
# SITE3-4: the phrases that ended up alone on a line where auto-phrase is missing are kept
# whole in .nb.
JA_NB = {"ctaButton": ["を見る"], "ctaNote": ["近日公開"], "feature3Title": ["カタログ"], "featBooks2": ["ライブラリ"],
         "featBooks3": ["から"], "ctaBooksCard": ["について"], "featComics1": ["表示"], "featComics2": ["に対応"],
         "featComics3": ["ライブラリ"], "ctaComicsCard": ["について"], "armariumTitle": ["ライブラリ", "サーバー"],
         "armarium3": ["と同期"], "armarium4": ["と同期"]}
for key, phrases in JA_NB.items():
    text = locale_strings["ja"].get(key, "")
    tail = "".join(f'<span class="nb">{p}</span>' for p in phrases)
    if not text.endswith(tail):
        fail(f"index.html: ja.{key} must end in {tail} (no lone kana where auto-phrase is missing); "
             "if the string changed, re-measure it at 320-1440px without auto-phrase and update JA_NB")
for loc in LOCALES:
    for key, text in locale_strings[loc].items():
        for phrase in re.findall(r'<span class="nb">(.*?)</span>', text):
            if len(phrase) > 5:
                fail(f"index.html: {loc}.{key}: no-wrap phrase {phrase!r} is long enough to overflow at 320px")
# SITE3-6: a heading or button word that cannot fit at 320px ran out of its card. Headings
# break long words (overflow-wrap), and a long word carries a soft hyphen where it may split.
big_keys = set(re.findall(r'<h[1-3]\b[^>]*data-i18n="(\w+)"', index)) | \
    set(re.findall(r'<a\b[^>]*class="[^"]*(?:app-btn|plan-cta)[^"]*"[^>]*data-i18n="(\w+)"', index))
for loc in LOCALES:
    for key in big_keys:
        for word in re.sub(r"<[^>]+>", " ", locale_strings[loc].get(key, "")).split():
            if "&shy;" not in word and len(html.unescape(word)) > 13 and re.match(r"[^\u3000-\u9fff]+$", word):
                fail(f"index.html: {loc}.{key}: {word!r} is too long for a 320px heading or button; add &shy; where it may break")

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
    """Light, explicit dark ([data-theme=dark]), and OS dark (@media prefers-color-scheme: dark) tokens."""
    blocks = {}
    patterns = (
        ("light", r":root,\s*\[data-theme=\"light\"\]\s*\{(.*?)\}"),
        ("dark", r"\[data-theme=\"dark\"\]\s*\{(.*?)\}"),
        ("os-dark", r"@media\s*\(\s*prefers-color-scheme:\s*dark\s*\)\s*\{\s*:root:not\(\[data-theme=\"light\"\]\)\s*\{(.*?)\}"),
    )
    for name, pat in patterns:
        tokens = {}
        for m in re.finditer(pat, src, re.S):
            tokens.update(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1)))
        if tokens:
            blocks[name] = tokens
    return blocks


for page in PAGES:
    src = read(page)
    for style in re.findall(r"<style>(.*?)</style>", src, re.S):
        for n, line in enumerate(style.splitlines()):
            if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", line) and not line.strip().startswith("--"):
                fail(f"{page}: hard-coded colour in a rule: {line.strip()}")
    if "localStorage.getItem('skrivist-theme')" not in src:
        fail(f"{page}: no anti-flash script applying the stored theme")
    blocks = token_blocks(src)
    if "dark" in blocks and "os-dark" in blocks:
        if blocks["dark"] != blocks["os-dark"]:
            diff = sorted(set(blocks["dark"]) ^ set(blocks["os-dark"]) | {k for k in blocks["dark"] if blocks["dark"].get(k) != blocks["os-dark"].get(k)})
            fail(f"{page}: @media (prefers-color-scheme: dark) tokens differ from [data-theme=\"dark\"]: {', '.join(diff)}")
    elif "os-dark" not in blocks:
        fail(f"{page}: no @media (prefers-color-scheme: dark) token block")
    if page == "404.html":
        continue
    for theme in ("light", "dark", "os-dark"):
        if theme not in blocks:
            fail(f"{page}: no {theme} token block")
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
    # SITE3-1: an absolutely positioned skip link hangs from <body>, whose top the
    # container's collapsed margin pushes down, so translateY(-100%) leaves it on screen.
    if 'class="skip-link"' in src:
        rule = re.search(r"\.skip-link \{(.*?)\}", src, re.S)
        if not rule or "position: fixed" not in rule.group(1):
            fail(f"{page}: .skip-link must be position: fixed, or it shows when not focused")
    # SITE4-8: every page but the 404 starts with a skip link, and it lands on the page's <main>.
    ids = re.findall(r'\sid="([^"]+)"', src)
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        fail(f"{page}: id=\"{dup}\" is used more than once")
    if page != "404.html":
        skip = re.search(r'<a href="#([^"]+)" class="skip-link"', src)
        main = re.search(r'<main\b[^>]*\sid="([^"]+)"', src)
        if not skip:
            fail(f"{page}: no skip link (<a href=\"#...\" class=\"skip-link\">)")
        elif not main or main.group(1) != skip.group(1):
            fail(f"{page}: the skip link points at #{skip.group(1)}, but <main> has "
                 + (f"id=\"{main.group(1)}\"" if main else "no id"))
    for frag in set(re.findall(r'href="#([^"]+)"', src)):
        if frag not in ids:
            fail(f"{page}: link to #{frag}, which no element on the page has as its id")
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
# SITE4-4: the files existing in the checkout says nothing about the bundle Pages receives.
# Run the "Assemble site bundle" step itself into a scratch folder and check what it made.
step = re.search(r"\n(\s+)- name: Assemble site bundle\n\s+run: \|\n((?:\1  .*\n|\s*\n)+)", wf)
if not step:
    fail("deploy.yml: no \"Assemble site bundle\" run: | step")
else:
    script = textwrap.dedent(step.group(2))
    with tempfile.TemporaryDirectory() as scratch:
        bundle = os.path.join(scratch, "dist")
        run = subprocess.run(["bash", "-euo", "pipefail", "-c", re.sub(r"\bdist\b", shlex.quote(bundle), script)],
                             cwd=ROOT, capture_output=True, text=True)
        if run.returncode:
            fail(f"deploy.yml: the \"Assemble site bundle\" step fails: {run.stderr.strip()}")
        for p in tree_problems(bundle):
            fail(f"deploy bundle: {p}")
# ...and the deploy job checks the bundle it built before it uploads it.
steps = re.split(r"\n\s+- (?:name|uses): ", wf)
def step_index(pred):
    return next((i for i, x in enumerate(steps) if pred(x)), -1)
i_assemble = step_index(lambda x: x.startswith("Assemble site bundle"))
i_dist = step_index(lambda x: "tools/check-site.py --dist dist" in x)
i_upload = step_index(lambda x: "pages deploy dist" in x)
if not (0 <= i_assemble < i_dist < i_upload):
    fail("deploy.yml must run `python3 tools/check-site.py --dist dist` after assembling the bundle and before deploying it")
if "refs/tags/*)" not in wf or "merge-base --is-ancestor HEAD refs/remotes/origin/main" not in wf:
    fail("deploy.yml must refuse anything but a tag on main")
headers = read("_headers") if os.path.isfile(os.path.join(ROOT, "_headers")) else ""
header_sections = {}
cur_path = None
for raw_line in headers.splitlines():
    stripped = raw_line.strip()
    if not stripped or stripped.startswith("#"):
        continue
    if not raw_line[0].isspace():
        cur_path = stripped
        header_sections.setdefault(cur_path, {})
    elif cur_path is not None and ":" in stripped:
        k, v = stripped.split(":", 1)
        header_sections[cur_path][k.strip()] = v.strip()

global_headers = header_sections.get("/*", {})
csp_val = global_headers.get("Content-Security-Policy", "")
if not csp_val:
    fail("_headers: no Content-Security-Policy")
directives = {d.split()[0]: d.split()[1:] for d in (x.strip() for x in csp_val.split(";")) if d}
if directives.get("frame-ancestors") != ["'none'"] or global_headers.get("X-Frame-Options") != "DENY":
    fail("_headers: framing must be refused")
if global_headers.get("X-Content-Type-Options") != "nosniff":
    fail("_headers: /* must set X-Content-Type-Options: nosniff")
if not global_headers.get("Referrer-Policy"):
    fail("_headers: /* must set Referrer-Policy")
if header_sections.get("/media/*", {}).get("Access-Control-Allow-Origin") != "*":
    fail("_headers: /media/* must set Access-Control-Allow-Origin: *")


def need(directive, origin, page):
    allowed = directives.get(directive, directives.get("default-src", []))
    if origin not in allowed:
        fail(f"_headers: {page} loads from {origin}, which {directive} does not allow")


for page in PAGES:
    src = read(page)
    for origin in page_checks[page].external_scripts:
        need("script-src", origin, page)
    for origin in page_checks[page].external_styles:
        need("style-src", origin, page)
    if "fonts.googleapis.com/css" in src:
        need("font-src", "https://fonts.gstatic.com", page)
need("script-src", "https://static.cloudflareinsights.com", "the edge-injected beacon")
need("connect-src", "https://cloudflareinsights.com", "the edge-injected beacon")

if problems:
    print("\n".join(problems))
    print(f"\n{len(problems)} problem(s)")
    sys.exit(1)
print(f"OK: {len(PAGES)} pages, {len(locale_keys['en'])} strings x {len(LOCALES)} locales, headers and deploy bundle")
