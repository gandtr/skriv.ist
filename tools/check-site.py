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

- layout: the declarations the measured line-break fixes rest on (CTA arrow, headline <br>
  on phones, Japanese phrases, heading word breaks) are listed exactly (LISTED); any other
  declaration in any rule, at-rule, inline style or script that could change one of those
  properties on a guarded element fails, unless its selector is provably about something
  else. Built-in self-tests edit the styles and require the guards to catch it.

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


def parse_css(text):
    """[(order, context, selector, {prop: (value, important)}, [(prop, value, important)])].
    context is the tuple of enclosing at-rule preludes ("@media (max-width: 600px)", "@layer x",
    "@keyframes y", ...): every at-rule block is read, whatever its kind. A rule nested inside
    another rule (CSS nesting) gets the selector "NESTED <outer> { <inner>", which no selector
    test can read."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    out = []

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

    def add(decl, rule):
        if rule is not None and ":" in decl:
            k, v = decl.split(":", 1)
            imp = bool(re.search(r"!\s*important\s*$", v))
            rule[1].append((k.strip().lower(), re.sub(r"!\s*important\s*$", "", v).strip(), imp))

    def body(pos, ctx, sel, rule):
        """Read a block's items until its '}'. rule is the [selector, decls] that bare
        declarations belong to (None at the top level or directly in an at-rule)."""
        while pos < len(text):
            end = scan(pos)
            chunk = text[pos:end].strip()
            if end >= len(text):
                add(chunk, rule)
                return end
            ch = text[end]
            if ch == ";":
                add(chunk, rule)
                pos = end + 1
            elif ch == "}":
                add(chunk, rule)
                return end + 1
            else:
                if chunk.startswith("@"):
                    inner = None if sel is None else [sel, []]
                    if inner:
                        records.append((ctx + (" ".join(chunk.split()),), inner))
                    pos = body(end + 1, ctx + (" ".join(chunk.split()),), sel, inner)
                else:
                    head = chunk if sel is None else f"NESTED {sel} {{ {chunk}"
                    inner = [head, []]
                    records.append((ctx, inner))
                    pos = body(end + 1, ctx, head, inner)
        return pos

    records = []
    body(0, (), None, None)
    for ctx, (head, decls) in records:
        sels = [head] if head.startswith("NESTED ") else [s.strip() for s in split_top(head, ",")]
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
# CI runs no browser, so the checker fails closed: the declarations each fix rests on are
# listed exactly as they are today, and any other declaration anywhere in the styles (any
# at-rule, nested rule, inline style or script) that could change a guarded property of a
# guarded element is a failure, unless its selector is provably about something else.
# Re-measure in Chromium (320-1440px, all 7 locales, ja also without auto-phrase) before
# adding a rule to LISTED.
GROUPS = {
    "display": {"display", "all"},
    "content": {"content", "all"},
    "wrap": {"white-space", "white-space-collapse", "text-wrap", "text-wrap-mode", "text-wrap-style", "all"},
    "break": {"overflow-wrap", "word-wrap", "word-break", "line-break", "all"},
}
# The rules the fixes rest on, in source order: (selector, at-rule context, group) -> the
# rule's declarations of that group, exactly.
LISTED = [
    (("h1", (), "break"), [("overflow-wrap", "break-word", False)]),               # SITE3-6
    (("h2", (), "break"), [("overflow-wrap", "break-word", False)]),
    (("h3", (), "break"), [("overflow-wrap", "break-word", False)]),
    ((".hero-what", (), "wrap"), [("text-wrap", "balance", False)]),               # loses to :lang(ja) main p in ja
    ((".app-btn::after", (), "content"), [("content", '"\\2060\\2192"', False)]),  # SITE3-3
    ((":lang(ja) main :is(h1, h2, h3, li, a, button)", (), "break"), [("word-break", "auto-phrase", False)]),  # SITE3-4
    ((":lang(ja) main p", (), "wrap"), [("text-wrap", "pretty", False)]),
    ((".nb", (), "wrap"), [("white-space", "nowrap", False)]),
    (("h1:not(:lang(ja)) br", ("@media (max-width: 600px)",), "display"), [("display", "none", False)]),  # SITE3-5
]


def tag_classes(src):
    """Classes each tag carries in the markup and the T strings, plus every class the
    script adds, since it may add them to any element."""
    found = {}
    for tag, cls in re.findall(r'<(\w+)\b[^>]*?\sclass=\\?"([^"\\]*)\\?"', src):
        found.setdefault(tag.lower(), set()).update(cls.split())
    js = set(re.findall(r"classList\.(?:add|toggle)\('([\w-]+)'", src))
    return lambda tag: found.get(tag, set()) | js


def guarded_elements(src):
    """(name, tag, classes, pseudo-element, groups) for every element a fix protects."""
    cls = tag_classes(src)
    els = [("the CTA arrow (.app-btn::after)", "a", {"app-btn"} | cls("_js"), "after", ("display", "content")),
           ("a Japanese .nb phrase", "span", {"nb"} | cls("_js"), None, ("wrap",)),
           ("a Japanese paragraph", "p", cls("p"), None, ("wrap",)),
           ("the headline <br>", "br", cls("br"), None, ("display",))]
    els += [(f"a {t} (heading words, ja phrase breaks)", t, cls(t), None, ("break",))
            for t in ("h1", "h2", "h3", "li", "a", "button")]
    return els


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


def layout_problems(rules, src):
    out = []
    listed = {key: (i, want) for i, (key, want) in enumerate(LISTED)}
    seen = {}
    els = guarded_elements(src)
    for order, ctx, sel, _, decls in rules:
        where = f" in {' '.join(ctx)}" if ctx else ""
        for group, props in GROUPS.items():
            got = [d for d in decls if d[0] in props]
            if not got:
                continue
            key = (sel, ctx, group)
            if key in listed:
                seen.setdefault(key, []).append(order)
                if got != listed[key][1]:
                    out.append(f"{sel}{where} sets {got} for {group}, but the measured fix is {listed[key][1]}")
                continue
            for name, tag, classes, pseudo, groups in els:
                if group in groups and not unrelated(sel, tag, classes, pseudo):
                    out.append(f"{sel} {{ {'; '.join(f'{p}: {v}' for p, v, _ in got)} }}{where} may change {name}; "
                               "re-measure in Chromium at 320-1440px and add it to LISTED in tools/check-site.py")
                    break
    orders = []
    for key, (i, want) in listed.items():
        found = seen.get(key, [])
        if len(found) != 1:
            out.append(f"{key[0]}{' in ' + ' '.join(key[1]) if key[1] else ''}: expected one rule setting {want}, found {len(found)}")
        else:
            orders.append((found[0], i, key[0]))
    if [i for _, i, _ in sorted(orders)] != sorted(i for _, i, _ in orders):
        out.append("the measured rules are no longer in their measured order: " + ", ".join(s for _, _, s in sorted(orders)))
    # Inline styles and script can set the same properties on any element.
    guarded = set().union(*GROUPS.values())
    for st in re.findall(r'\sstyle=\\?"([^"\\]*)', src):
        for d in st.split(";"):
            if ":" in d and d.split(":", 1)[0].strip().lower() in guarded:
                out.append(f'inline style="{st}" sets {d.strip()}, which the layout guards cannot place')
    for prop in re.findall(r"\.style\.(\w+)\s*=|setProperty\('([\w-]+)'", src):
        name = re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), prop[0] or prop[1])
        if name in guarded or prop[0] == "cssText":
            out.append(f"the script sets style {name}, which the layout guards cannot place")
    return out


STYLES = "".join(re.findall(r"<style>(.*?)</style>", index, re.S))
for p in layout_problems(css_rules, index):
    fail(f"index.html: {p}")
# Self-test: each case edits the real styles; the 'fail' ones bring a regression back (or
# might), the 'pass' ones are unrelated. They run only while the page itself passes.
GUARD_CASES = [
    # Codex r1
    ("append", ".app-btn::after { display: inline-block; }", True),
    ("append", ".nb { white-space: normal; }", True),
    ("append", "@media (max-width: 600px) { .hero h1:not(:lang(ja)) br { display: inline; } }", True),
    ("append", "h1:not(:lang(ja)) br { display: inline; }", True),
    # Codex r2
    ("append", ".nb { white-space: nowrap; text-wrap: wrap; }", True),
    ("edit", ".nb {\n            white-space: nowrap;", True),
    ("append", ':lang("ja") main p { text-wrap: wrap; }', True),
    ("append", ":lang(ja) .app-btn::after { display: inline-block; }", True),
    ("append", "@media (min-width: 601px), (max-width: 600px) { h1:not(:lang(ja)) br { display: inline; } }", True),
    ("append", "@layer more { .app-btn::after { display: inline-block; } }", True),
    # more shapes
    ("append", '.app-btn::after { content: "\\2192"; }', True),
    ("append", ":lang(ja) main a { word-break: normal; }", True),
    ("append", ".feature h2 { overflow-wrap: normal; }", True),
    ("append", "* { white-space: normal !important; }", True),
    ("append", "[lang] p { all: unset; }", True),
    ("append", "@supports (display: grid) { br { display: inline; } }", True),
    ("append", "@container (min-width: 1px) { a::after { display: inline-block; } }", True),
    ("append", ".hero { & br { display: inline; } }", True),
    ("append", "@media (max-width: 600px) { @layer x { h1 br { display: inline; } } }", True),
    ("inline", '<p style="white-space: normal">x</p>', True),
    ("move", ".nb {\n            white-space: nowrap;\n        }\n", True),
    # controls: unrelated selectors and blocks
    ("append", ".lang-dropdown { display: grid; }", False),
    ("append", "@media (min-width: 900px) { .plan-card { padding: 2rem; } }", False),
    ("append", ".badge-soon::after { content: \"x\"; }", False),
    ("append", ".app-btn { display: inline-flex; }", False),
    ("append", "@layer extra { .theme-toggle svg { display: block; } }", False),
]
for how, case, should_fail in GUARD_CASES if not layout_problems(css_rules, index) else []:
    styles, src = STYLES + "\n" + case, index
    if how == "edit":
        styles = STYLES.replace(case, case + "\n            text-wrap: wrap;", 1)
    elif how == "move":
        styles = case + STYLES.replace(case, "", 1)
    elif how == "inline":
        styles, src = STYLES, index.replace("</main>", case + "</main>", 1)
    found = layout_problems(parse_css(styles), src)
    if bool(found) != should_fail:
        fail(f"check-site.py self-test ({how} {case!r}) {'passes' if should_fail else 'fails'} the layout guards"
             + (f": {found[0]}" if found else ""))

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
