#!/usr/bin/env python3
"""Light checks for the static site: run `python3 tools/check-site.py` from the repo root.

No dependencies beyond Python 3. Exits non-zero and lists every problem it finds:
- every page parses with balanced tags, and every internal link points at a file;
- i18n: the 13 locales of `T` in index.html have the same keys, every data-i18n /
  data-i18n-aria key exists, the HTML fallback text equals the English string, and the
  English pageTitle equals <title>; the head's supported list and the picker hold the 13 locales,
  VIDEO_LANGS the 7 trailer locales; no translation is empty, left in English, or differs from
  the English in markup or prices;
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

- layout (SITE4-5): a tripwire for edits to the styles of index.html. Every declaration of an
  inherited line-breaking property must be listed exactly; rules that may set display,
  content, float or position on a guarded element, inline styles, stylesheet links and
  imports must be listed; CSS the tokenizer cannot read and duplicate attributes fail.
  Scripts are outside it. The claim and its limits are stated above the guard; built-in
  self-tests edit the page and require the guard to catch it.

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
LOCALES = ["en", "ja", "tr", "es", "pt", "de", "fr", "it", "zh", "ru", "fi", "sv", "nb"]
MEDIA_LOCALES = ["en", "ja", "tr", "es", "pt", "de", "fr"]
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SITE = "https://skriv.ist/"
# Served at the root besides the pages: crawlers, icons, manifest and the Pages headers.
ROOT_FILES = ["robots.txt", "sitemap.xml", "llms.txt", "favicon.ico", "apple-touch-icon.png", "site.webmanifest", "_headers",
              "fonts/fonts.css", "fonts/OFL-PlayfairDisplay.txt", "fonts/OFL-Lato.txt"]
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
    # Self-hosted fonts: every url(/fonts/...) in a page's styles or in fonts/fonts.css.
    for rel in PAGES + ["fonts/fonts.css"]:
        if not os.path.isfile(os.path.join(base, rel)):
            continue
        with open(os.path.join(base, rel), encoding="utf-8") as f:
            for font in re.findall(r"url\((/fonts/[^)\s]+)\)", f.read()):
                if not os.path.isfile(os.path.join(base, font.lstrip("/"))):
                    out.append(f"{rel}: font {font} points at no file")
    for video in ("books", "comics"):
        for loc in MEDIA_LOCALES:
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
# A T value is one line `key: 'literal',` or `key: "literal",`. T_LITERAL finds it and
# t_literal() is the one place that turns it into the string JavaScript produces; every reader
# of translation values (the i18n checks, the layout guard's fragment reader and its profile)
# goes through these two. A literal may escape only its own quote (\' in '...', \" in "...");
# any other backslash is reported, so no reader has to decode more.
T_LITERAL = re.compile(r"^\s{16}(\w+): (\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", re.M)


def t_literal(lit):
    """(value JavaScript gives the literal, problem or None)."""
    quote, body = lit[0], lit[1:-1]
    bad = sorted(set(m.group(0) for m in re.finditer(r"\\.", body, re.S)) - {"\\" + quote})
    problem = f"a translation string {lit[:40]!r} uses the escape {bad[0]!r}; only \\{quote} is allowed in it" if bad else None
    return body.replace("\\" + quote, quote), problem


index = read("index.html")
t_src = index[index.index("var T = {"):index.index("var currentLang")]
locale_keys, locale_strings = {}, {}
for i, loc in enumerate(LOCALES):
    start = t_src.index(f"\n            {loc}: {{")
    end = t_src.index(f"\n            {LOCALES[i + 1]}: {{") if i + 1 < len(LOCALES) else len(t_src)
    block = t_src[start:end]
    pairs = T_LITERAL.findall(block)
    locale_keys[loc] = {k for k, _ in pairs}
    locale_strings[loc] = {k: t_literal(v)[0] for k, v in pairs}
for loc in LOCALES[1:]:
    for k in sorted(locale_keys["en"] ^ locale_keys[loc]):
        fail(f"index.html: key {k} is in {'en' if k in locale_keys['en'] else loc} but not {loc if k in locale_keys['en'] else 'en'}")
# i18n audit 2026-12-13: the language set is the same everywhere it is declared, and every
# translation keeps the English string's markup (links with their targets, <br>, <em>) and
# prices, is not empty, and is not left in English unless the English is a name or a word the
# language uses as it is (SAME_AS_EN). <span> wrappers (.nb phrases, lang="en" brands) and
# entities such as &shy; may differ.
_head_langs = re.search(r"var supported = \[([^\]]*)\]", index)
if not _head_langs or re.findall(r"'(\w+)'", _head_langs.group(1)) != LOCALES:
    fail("index.html: the supported list in <head> is not the 13 locales in order")
if re.findall(r'class="lang-option[^"]*"[^>]*data-lang="(\w+)"', index) != LOCALES:
    fail("index.html: the language picker does not offer the 13 locales in order")
_video = re.search(r"var VIDEO_LANGS = \{([^}]*)\}", index)
if not _video or re.findall(r"(\w+): '(\w+)'", _video.group(1)) != [(m, m) for m in MEDIA_LOCALES]:
    fail("index.html: VIDEO_LANGS is not the 7 trailer locales")
SAME_AS_EN = {"featBooks4": set(LOCALES), "featComics4": set(LOCALES), "footerNavLabel": {"es", "pt"},
              "footerSupport": {"de", "fr", "sv"}, "footerSitemap": {"de"}, "footerPrivacy": {"it"}}
_MARKUP = re.compile(r"<(?!/?span\b)[^>]+>")
_PRICE = re.compile(r"US\$\d+\.\d\d")
for loc in LOCALES[1:]:
    for k, v in locale_strings[loc].items():
        en = locale_strings["en"].get(k)
        if en is None:
            continue
        if not v.strip():
            fail(f"index.html: {loc}.{k} is empty")
        if v == en and loc not in SAME_AS_EN.get(k, ()):
            fail(f"index.html: {loc}.{k} is still the English string")
        if sorted(_MARKUP.findall(v)) != sorted(_MARKUP.findall(en)):
            fail(f"index.html: {loc}.{k} has other markup than T.en.{k}")
        if sorted(_PRICE.findall(v)) != sorted(_PRICE.findall(en)):
            fail(f"index.html: {loc}.{k} states other prices than T.en.{k}")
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


def css_tokens(text, problems):
    """Tokens of a style sheet: (kind, raw) with kind 'ws', 'str', 'url', 'other' or one of
    { } ( ) [ ] ; :. Comments become whitespace only outside strings; unquoted url(...) is one
    token. Anything it cannot tokenize goes to problems: an unterminated string, comment or
    url, an escape outside a string, a bad url, an HTML comment marker, a NUL or another
    control character. The input is first preprocessed as CSS does it (CR LF, CR and FF become
    LF), so a newline inside a string ends it there, as it does in a browser: an error."""
    if "\0" in text:
        problems.append("a NUL character")
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    bad = sorted({hex(ord(ch)) for ch in text if ord(ch) < 32 and ch not in "\t\n" or ord(ch) == 127})
    if bad:
        problems.append(f"control characters {', '.join(bad)}")
        return []
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                problems.append("an unterminated comment")
                return out
            out.append(("ws", " "))
            i = j + 2
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            if j >= n or text[j] != c:
                problems.append(f"an unterminated string {text[i:i + 30]!r}")
                return out
            out.append(("str", text[i:j + 1]))
            i = j + 1
        elif re.match(r"url\(", text[i:i + 4], re.I) and not (i and re.match(r"[\w-]", text[i - 1])):
            k = i + 4
            while k < n and text[k] in " \t\n\r\f":
                k += 1
            if k < n and text[k] in "\"'":
                out.append(("other", text[i:i + 3]))  # url("..."): a function with a string
                i += 3
                continue
            j = text.find(")", k)
            inner = text[k:j] if j >= 0 else ""
            if j < 0 or re.search(r"[\"'(\\\\]|\s\S", inner.rstrip()):
                problems.append(f"an unreadable url( {text[i:i + 30]!r}")
                return out
            out.append(("url", text[i:j + 1]))
            i = j + 1
        elif c == "\\":
            problems.append(f"an escape outside a string {text[i:i + 12]!r}")
            return out
        elif text.startswith("<!--", i) or text.startswith("-->", i):
            problems.append("an HTML comment marker")
            return out
        elif c in "{}()[];:":
            out.append((c, c))
            i += 1
        elif c in " \t\n\r\f":
            j = i
            while j < n and text[j] in " \t\n\r\f":
                j += 1
            out.append(("ws", " "))
            i = j
        else:
            m = re.match(r"[^ \t\n\r\f{}()\[\];:\"'\\\\/]+|.", text[i:], re.S)
            if "<!--" in m.group(0) or "-->" in m.group(0):
                problems.append("an HTML comment marker")
                return out
            out.append(("other", m.group(0)))
            i += len(m.group(0))
    return out


def tok_text(toks):
    """Tokens back to text: whitespace runs become one space, strings and urls stay as written."""
    parts = []
    for k, raw in toks:
        if k == "ws":
            if parts and parts[-1] != " ":
                parts.append(" ")
        else:
            parts.append(raw)
    return "".join(parts).strip()


def parse_css(text, problems=None):
    """[(order, context, selector, {prop: (value, important)}, [(prop, value, important)])].
    context is the tuple of enclosing at-rule preludes ("@media (max-width: 600px)", "@layer x",
    "@keyframes y", ...; at-rule names lower-cased): every at-rule block is read, whatever its
    kind. A rule nested inside another rule (CSS nesting) gets the selector
    "NESTED <outer> { <inner>", which no selector test can read. Declarations directly in an
    at-rule (@font-face, @page) belong to a rule named by the at-rule. Property names are
    lower-cased. Anything this reader does not model goes to `problems` when given: whatever
    css_tokens cannot tokenize, an at-rule statement (@import, @charset, @layer a, b; ...), a
    declaration whose name is not one identifier or that has no colon, unbalanced brackets or
    braces."""
    problems = [] if problems is None else problems
    toks = css_tokens(text, problems)
    out, records = [], []

    def at_name(chunk):
        return re.sub(r"^@[\w-]*", lambda m: m.group(0).lower(), tok_text(chunk))

    def scan(pos):
        """Index of the first '{', ';' or '}' token outside ( ) and [ ] from pos."""
        depth = []
        while pos < len(toks):
            k = toks[pos][0]
            if k in "([":
                depth.append(")" if k == "(" else "]")
            elif k in ")]":
                if not depth or depth.pop() != k:
                    problems.append("unbalanced brackets")
                    return len(toks)
            elif not depth and k in ("{", ";", "}"):
                return pos
            pos += 1
        if depth:
            problems.append("unbalanced brackets")
        return pos

    def add(chunk, rule):
        if not tok_text(chunk):
            return
        if tok_text(chunk).startswith("@"):
            problems.append(f"at-rule statement {at_name(chunk)[:60]!r}")
            return
        colon = next((j for j, (k, _) in enumerate(chunk) if k == ":"), None)
        name = [t for t in chunk[:colon or 0] if t[0] != "ws"]
        if colon is None or len(name) != 1 or name[0][0] != "other":
            problems.append(f"unreadable declaration {tok_text(chunk)[:60]!r}")
            return
        if rule is None:
            problems.append(f"declaration outside any rule {tok_text(chunk)[:60]!r}")
            return
        v = tok_text(chunk[colon + 1:])
        imp = bool(re.search(r"!\s*important\s*$", v, re.I))
        # -webkit-hyphens and the like are read as the property they prefix.
        prop = re.sub(r"^-(?:webkit|moz|ms|o|khtml|epub)-", "", name[0][1].lower())
        rule[1].append((prop, re.sub(r"!\s*important\s*$", "", v, flags=re.I).strip(), imp))

    def body(pos, ctx, sel, rule, top=False):
        """Read a block's items until its '}'. rule is the [selector, decls] that bare
        declarations belong to (None at the top level)."""
        while pos < len(toks):
            end = scan(pos)
            chunk = toks[pos:end]
            if end >= len(toks):
                add(chunk, rule)
                if not top:
                    problems.append("a block is never closed")
                return end
            k = toks[end][0]
            if k == ";":
                add(chunk, rule)
                pos = end + 1
            elif k == "}":
                add(chunk, rule)
                if top:
                    problems.append("a stray '}'")
                    pos = end + 1
                    continue
                return end + 1
            else:
                head = tok_text(chunk)
                if head.startswith("@"):
                    inner = [sel if sel is not None else at_name(chunk), []]
                    records.append((ctx + (at_name(chunk),), inner))
                    pos = body(end + 1, ctx + (at_name(chunk),), sel, inner)
                else:
                    head = head if sel is None else f"NESTED {sel} {{ {head}"
                    inner = [head, []]
                    records.append((ctx, inner))
                    pos = body(end + 1, ctx, head, inner)
        if not top:
            problems.append("a block is never closed")
        return pos

    body(0, (), None, None, top=True)
    for ctx, (head, decls) in records:
        sels = [head] if head.startswith(("NESTED ", "@")) else [s.strip() for s in (split_list(head) or [head])]
        for sel in sels:
            out.append((len(out), ctx, sel, {k: (v, i) for k, v, i in decls}, decls))
    return out


def split_list(s):
    """Split a selector list at commas outside strings, ( ) and [ ]. None if the quotes or
    brackets do not balance."""
    parts, cur, stack, quote, i = [], "", [], None, 0
    while i < len(s):
        ch = s[i]
        if quote:
            if ch == "\\":
                cur += s[i:i + 2]
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            stack.append(")" if ch == "(" else "]")
        elif ch in ")]":
            if not stack or stack.pop() != ch:
                return None
        elif ch == "," and not stack:
            parts.append(cur)
            cur = ""
            i += 1
            continue
        cur += ch
        i += 1
    if quote or stack:
        return None
    return parts + [cur]


SEL_IDENT = re.compile(r"-?[A-Za-z_][A-Za-z0-9_-]*|--[A-Za-z0-9_-]*")
PSEUDO_ELEMENTS = {"before", "after", "first-line", "first-letter", "marker", "placeholder", "selection",
                   "backdrop", "file-selector-button"}
PSEUDO_CLASSES = {"hover", "focus", "focus-visible", "focus-within", "active", "visited", "link", "root",
                  "first-child", "last-child", "only-child", "first-of-type", "last-of-type", "only-of-type",
                  "empty", "checked", "disabled", "enabled", "target", "any-link", "default", "required",
                  "optional", "placeholder-shown", "read-only", "read-write", "open", "modal", "fullscreen"}


def parse_selector(sel):
    """A complex selector in a small grammar, as a list of compounds
    {type, classes, pseudo_element}, or None when anything in it is outside the grammar:
    compounds of an optional type or *, then .class, #id, [attr], [attr op value] (value an
    identifier or a quoted string without escapes, optional i/s flag), :pseudo-class from a
    fixed list, :is/:where/:not/:has(selector list), :lang(identifier or string),
    :nth-*(an+b), and at most one ::pseudo-element (or :before/:after...) at the end of the
    compound; combinators are whitespace, >, + and ~."""
    sel, i, n = sel.strip(), 0, len(sel.strip())
    comps, cur = [], None

    def fresh():
        return {"type": None, "classes": [], "pseudo_element": None, "parts": 0, "is": []}

    def ident(at):
        m = SEL_IDENT.match(sel, at)
        return (m.group(0), m.end()) if m else (None, at)

    if not sel:
        return None
    cur = fresh()
    while i < n:
        c = sel[i]
        if c in " \t\n>+~":
            j, ops = i, ""
            while j < n and sel[j] in " \t\n>+~":
                ops += sel[j].strip()
                j += 1
            if len(ops) > 1 or not cur["parts"] or j >= n:
                return None
            comps.append(cur)
            cur, i = fresh(), j
            continue
        if cur["pseudo_element"]:
            return None  # nothing may follow a pseudo-element here
        if c == "*":
            if cur["parts"]:
                return None
            i += 1
        elif c in ".#":
            name, j = ident(i + 1)
            if not name:
                return None
            if c == ".":
                cur["classes"].append(name)
            i = j
        elif c == "[":
            m = re.compile(r"\[\s*(-?[A-Za-z_][A-Za-z0-9_-]*)\s*(?:([~|^$*]?=)\s*(-?[A-Za-z_][A-Za-z0-9_-]*|\"[^\"\\\n]*\"|'[^'\\\n]*')"
                           r"\s*(?:[iIsS]\s*)?)?\]").match(sel, i)
            if not m:
                return None
            i = m.end()  # an attribute condition never makes a selector unrelated
        elif c == ":":
            double = sel.startswith("::", i)
            name, j = ident(i + (2 if double else 1))
            if not name:
                return None
            name = name.lower()
            if double or name in ("before", "after", "first-line", "first-letter"):
                if name not in PSEUDO_ELEMENTS or (j < n and sel[j] == "("):
                    return None
                cur["pseudo_element"] = name
                i = j
            elif j < n and sel[j] == "(":
                depth, k, quote = 1, j + 1, None
                while k < n and depth:
                    ch = sel[k]
                    if quote:
                        if ch == "\\":
                            return None
                        if ch == quote:
                            quote = None
                    elif ch in "\"'":
                        quote = ch
                    elif ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                    k += 1
                if depth:
                    return None
                arg = sel[j + 1:k - 1].strip()
                if name in ("is", "where", "not", "has"):
                    items = split_list(arg)
                    if not items:
                        return None
                    alts = []
                    for item in items:
                        item = item.strip()
                        if name == "has" and item[:1] in ">+~":
                            item = item[1:]
                        parsed = parse_selector(item)
                        if parsed is None or (name in ("is", "where") and parsed[-1]["pseudo_element"]):
                            return None
                        alts.append(parsed[-1])
                    if name in ("is", "where"):
                        cur["is"].append(alts)  # the element must also match one of these
                elif name == "lang":
                    if not re.fullmatch(r"-?[A-Za-z][A-Za-z0-9-]*|\"[A-Za-z0-9-]*\"|'[A-Za-z0-9-]*'", arg):
                        return None
                elif name in ("nth-child", "nth-last-child", "nth-of-type", "nth-last-of-type"):
                    if not re.fullmatch(r"odd|even|[+-]?\d*n?\s*(?:[+-]\s*\d+)?", arg) or not arg:
                        return None
                else:
                    return None
                i = k
            else:
                if name not in PSEUDO_CLASSES:
                    return None
                i = j
        elif re.match(r"[A-Za-z]", c):
            if cur["parts"]:
                return None
            name, i = ident(i)
            cur["type"] = name.lower()
        else:
            return None
        cur["parts"] += 1
    comps.append(cur)
    return comps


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
# The guard's claim: it is a tripwire for edits to the styles of index.html. It fails on any
# unlisted or changed declaration of an inherited line-breaking property (white-space,
# text-wrap and their longhands, overflow-wrap, word-wrap, word-break, line-break, hyphens,
# or `all`; vendor-prefixed spellings included) in any style element; any unlisted rule that
# could set display, content, float or position on a guarded element (the CTA arrow, a
# Japanese .nb phrase, the headline <br>, or a ::before/::after/::first-line/::first-letter of
# the last two), judged by the classes in the markup and in the T strings, where a selector
# counts as unrelated only if it reads fully in a small explicit grammar; any unlisted inline
# style, stylesheet link (<link>, <meta http-equiv=Link>, a Link header in _headers) or
# @import; any duplicate attribute; any CSS the reader cannot tokenize; and any markup outside
# a strict lexical profile (lexical_problems: no comment, declaration or raw-text tag the
# reader and a browser could read differently; every raw '<style', '<link', 'style=' and
# 'class=' is one the reader read). Every line of the T object must be one the reader reads.
# Outside it: everything scripts do at run time (style, class, attribute and stylesheet
# writes of any kind, including classes they add that a rule could match, and markup they
# build other than the T strings), anything loaded from outside index.html, the markup and
# text themselves, fonts and typography (font, letter- and word-spacing, text-transform),
# browser defaults, box geometry (line-clamp included), and the rendered result. Only a
# rendered check (Chromium at 320-1440px, all 13 locales, ja also without auto-phrase) covers
# those; it is left to the owner.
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
# Non-inherited properties matter only when a rule can select the element itself. Each
# guarded element watches display and content (what it is and whether it is a box in the
# line), float and position (both take it out of the line). Left out, and why:
# - width, height, margin, padding, border, box-sizing, min/max sizes: box geometry, which
#   the claim leaves to rendering.
# - visibility, opacity, transform, color, background: they paint, they do not lay out.
# - overflow, text-overflow, vertical-align: they clip or align a line, they do not move a
#   break.
NOT_INHERITED = {"display", "content", "float", "position", "all"}
GUARDED = [
    ("the CTA arrow (.app-btn::after)", "a", "app-btn", "after"),  # SITE3-3
    ("a Japanese .nb phrase", "span", "nb", None),                 # SITE3-4
    ("the headline <br>", "br", None, None),                       # SITE3-5
]
NOT_INHERITED_LISTED = [
    ((".app-btn::after", ()), [("content", '"\\2060\\2192"', False), ("position", "relative", False)]),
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


# Elements whose contents this reader and a browser may read differently: raw text, escapable
# raw text, foreign content and inert or script-dependent containers.
SPECIAL = {"style", "script", "svg", "math", "template", "textarea", "title", "noscript", "iframe", "xmp",
           "plaintext", "noembed", "noframes"}
# Void elements that can load or pick a stylesheet: their raw '<name' must be tags the reader read.
SPECIAL_VOID = {"link", "meta", "base"}


def lexical_problems(text, reader, where, fragment):
    """A strict lexical profile of the raw text, checked against what the reader found, so
    that a construct HTMLParser and a browser could read differently is rejected:
    - every '<!' is the doctype (the page's first characters) or a comment in strict form:
      '<!--', a body with no '<', '>' or '--' that does not start with '>' or '->' and does
      not end with '-' or '!', then '-->'; '<![' and '<?' never appear;
    - the raw, case-insensitive '<name' and '</name' of every element in SPECIAL are exactly
      the start and end tags the reader saw, at the same offsets, start and end strictly
      alternating per name. A browser makes a <style> only from a literal '<style' in the
      source, so no style element can exist that the reader did not read."""
    out = []
    doctype = re.match(r"<!DOCTYPE html>", text, re.I) if not fragment else None
    if not fragment and not doctype:
        # without it the page is in quirks mode, where class selectors ignore case
        out.append(f"{where} does not start with <!DOCTYPE html>")
    for m in re.finditer(r"<[!?]", text):
        i = m.start()
        if doctype and i == 0:
            continue
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            body = text[i + 4:j] if j >= 0 else ""
            if j >= 0 and not re.search(r"[<>]|--", body) and not body.startswith((">", "->")) \
                    and not body.endswith(("-", "!")):
                continue
        out.append(f"{where} has '{text[i:i + 12]}' at offset {i}, which is not the doctype or a plain "
                   "<!-- comment --> (no <, >, -- inside)")
    raw = [(m.start(), m.group(2).lower(), bool(m.group(1)))
           for m in re.finditer(r"<(/?)(%s)(?![A-Za-z0-9-])" % "|".join(sorted(SPECIAL | SPECIAL_VOID)), text, re.I)]
    if raw != reader.special:
        seen = set(reader.special)
        odd = next((r for r in raw if r not in seen), None) or next((r for r in reader.special if r not in set(raw)), None)
        out.append(f"{where}: '<{'/' if odd and odd[2] else ''}{odd[1] if odd else '?'}' at offset "
                   f"{odd[0] if odd else '?'} is not a tag the reader read there")
    for name in SPECIAL:
        ends = [e for _, n, e in raw if n == name]
        if ends != [False, True] * (len(ends) // 2) or len(ends) % 2:
            out.append(f"{where}: the <{name}> start and end tags do not alternate")
    # A browser makes a style or class attribute only from the literal name in a tag: outside
    # <script> and <style> contents, every raw 'style=' and 'class=' must be an attribute the
    # reader read.
    outside = text
    for start, end in sorted(reader.raw_spans, reverse=True):
        outside = outside[:start] + " " * (end - start) + outside[end:]
    for name in ("style", "class"):
        raw_n = len(re.findall(r"(?<![\w-])%s\s*=" % name, outside, re.I))
        if raw_n != reader.attr_count[name]:
            out.append(f"{where} has {raw_n} raw '{name}=' outside scripts and styles, but the reader read "
                       f"{reader.attr_count[name]} {name} attributes")
    return out


class PageReader(HTMLParser):
    """What index.html (or a T-string fragment) holds that can style it. Script contents are
    not read: scripts are outside the guard.

    Where this reader and a browser decode differently:
    - an HTML <style> is raw text in both: character references are not decoded, so the
      text read here is the text the browser's CSS parser gets;
    - a <style> inside SVG or MathML (foreign content) is parsed as markup by a browser, with
      character references decoded (white&#45space is white-space); this reader cannot follow
      that, so any <style> there fails;
    - attribute values (style, class, rel, href) are decoded by both alike;
    - <noscript>, <template>, <textarea>, <title>, <xmp>, <iframe>, <noembed>, <noframes>:
      a browser treats their contents as text or as inert, and applies no <style> in them;
      Python's HTMLParser may parse them as markup, so a <style> there is read as if it
      applied. That is stricter than the browser, never looser.
    - a self-closing <style/> (or any raw-text element: <script/>, <textarea/>...) is closed at
      once by HTMLParser, while a browser ignores the slash and reads raw text to the end
      tag or the end of input: rejected outright.
    - at the end of input HTMLParser drops an unfinished tag, comment or declaration and
      leaves a raw-text element open without telling anyone: read_one() checks for both.
    In a translation string (fragment=True) a <style> of any kind is rejected."""
    RAW_TEXT = {"style", "script", "xmp", "iframe", "noembed", "noframes", "noscript", "textarea", "title", "plaintext"}

    def __init__(self, fragment=False):
        super().__init__(convert_charrefs=True)
        self.styles, self.links, self.inline, self.elements, self.problems = [], [], [], [], []
        self.open = None
        self.foreign = 0
        self.fragment = fragment
        self.lines = [0]
        self.special = []  # (offset, name, is_end) of every tag in SPECIAL the parser saw
        self.raw_spans, self.raw_open = [], None  # contents of <script> and <style>
        self.attr_count = {"style": 0, "class": 0}

    def at(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_endtag_foreign(self, tag):
        if tag in ("svg", "math") and self.foreign:
            self.foreign -= 1

    def handle_starttag(self, tag, attrs):
        if tag in SPECIAL | SPECIAL_VOID:
            self.special.append((self.at(), tag, False))
        if tag in ("script", "style"):
            self.raw_open = self.at() + len(self.get_starttag_text() or "")
        for k, _ in attrs:
            if k in self.attr_count:
                self.attr_count[k] += 1
        if not re.match(r"<[^\s/>]*", self.get_starttag_text() or "<").group(0).isascii():
            # HTMLParser lower-cases with Unicode rules (K, the Kelvin sign, becomes k), a browser ASCII only
            self.problems.append(f"a tag name with non-ASCII characters: <{tag}>")
        # HTMLParser and a browser decode character references in attribute values differently
        # in corner cases (a legacy name without ';' before a letter), so a class or style value
        # may not contain '&' at all.
        for m in re.finditer(r"""(?<![\w-])(class|style)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""",
                             self.get_starttag_text() or "", re.I):
            if "&" in m.group(2):
                self.problems.append(f"<{tag}> has a character reference in its {m.group(1).lower()} attribute")
        if tag == "style" and self.fragment:
            self.problems.append("a translation string contains a <style>")
        if tag == "style" and self.foreign:
            self.problems.append("<style> inside <svg> or <math>, where a browser decodes character references "
                                 "the reader does not")
        if tag in ("svg", "math"):
            self.foreign += 1
        names = [k for k, _ in attrs]
        for dup in sorted({k for k in names if names.count(k) > 1}):
            self.problems.append(f"<{tag}> has the attribute {dup} more than once")
        a = {}
        for k, v in attrs:
            a.setdefault(k, v or "")  # browsers keep the first
        # HTML splits class on ASCII whitespace only (a no-break space is part of a class name)
        self.elements.append((tag, set(c for c in re.split(r"[ \t\n\f\r]+", a.get("class", "")) if c)))
        if "style" in a:
            self.inline.append((tag, " ".join(a["style"].split())))
        rel = set(a.get("rel", "").lower().split())
        if tag == "link" and (rel & {"stylesheet", "preload", "import"} or a.get("as", "").lower() == "style"):
            self.links.append(a.get("href", ""))
        if tag == "meta" and a.get("http-equiv", "").lower() in ("link", "default-style"):
            self.problems.append(f"<meta http-equiv=\"{a['http-equiv']}\"> can load or pick a stylesheet")
        if tag == "style":
            self.open = (a, [])

    def handle_startendtag(self, tag, attrs):
        if tag in self.RAW_TEXT and not self.foreign:
            self.problems.append(f"a self-closing <{tag}/>, whose slash a browser ignores")
        self.handle_starttag(tag, attrs)
        if tag in ("svg", "math"):
            self.foreign -= 1
        if tag == "style":
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.open:
            self.open[1].append(data)

    def handle_endtag(self, tag):
        if tag in SPECIAL | SPECIAL_VOID:
            self.special.append((self.at(), tag, True))
        if tag in ("script", "style") and self.raw_open is not None:
            self.raw_spans.append((self.raw_open, self.at()))
            self.raw_open = None
        self.handle_endtag_foreign(tag)
        if self.open and tag == "style":
            self.styles.append((self.open[0], "".join(self.open[1])))
            self.open = None


def t_strings(src):
    """(value, problem) of every T translation literal, through t_literal()."""
    try:
        t = src[src.index("var T = {"):src.index("var currentLang")]
    except ValueError:
        return []
    return [t_literal(v) for _, v in T_LITERAL.findall(t)]


def read_one(text, fragment=False):
    """Read a document or a fragment, and fail on what HTMLParser would drop at the end of
    input: an unfinished tag, comment or declaration, or a raw-text element left open."""
    reader = PageReader(fragment)
    reader.lines = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]
    reader.feed(text)
    where = "a translation string" if fragment else "the page"
    if "<" in reader.rawdata:
        reader.problems.append(f"{where} ends inside a tag, comment or declaration: {reader.rawdata.strip()[:40]!r}")
    if reader.cdata_elem:
        reader.problems.append(f"{where} ends inside <{reader.cdata_elem}>, which is never closed")
    reader.close()
    if reader.open:
        reader.problems.append(f"{where} ends inside a <style>, which is never closed")
    reader.problems += lexical_problems(text, reader, where, fragment)
    return reader


def read_page(src):
    """The page and the markup in its T strings (they go in through innerHTML), read as one.
    T values come from t_strings(), so they are decoded in one place (t_literal)."""
    page = read_one(src)
    try:
        t = src[src.index("var T = {"):src.index("var currentLang")]
    except ValueError:
        t = ""
    # Every line of the T object must be one the reader reads, so no string reaches innerHTML
    # unread (a concatenation or a value split over lines would).
    line_ok = re.compile(r"""^(var T = \{|\s{12}\w+: \{|\s{16}\w+: ("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'),?"""
                         r"""|\s{12}\},?|\s{8}\};|\s*)$""")
    for line in t.split("\n"):
        if not line_ok.match(line):
            page.problems.append(f"a line of the T translations the reader does not read: {line.strip()[:60]!r}")
    for text, problem in t_strings(src):
        if problem:
            page.problems.append(problem)
        frag = read_one(text, fragment=True)
        for name in ("styles", "links", "inline", "elements", "problems"):
            getattr(page, name).extend(getattr(frag, name))
    return page


def unrelated(sel, tag, classes, pseudo):
    """True only when the selector reads fully in parse_selector's grammar and its subject
    provably cannot be the element (or, for an element, its ::before, ::after, ::first-line or
    ::first-letter, which lay out inside it): a different pseudo-element, a different type, or
    a class the element never carries. Attribute conditions and pseudo-classes are ignored;
    a selector outside the grammar may be the element."""
    comps = parse_selector(sel)
    if comps is None:
        return False
    subject = comps[-1]
    inside = (None, "before", "after", "first-line", "first-letter") if pseudo is None else (pseudo,)
    if subject["pseudo_element"] not in inside:
        return True

    def mismatch(comp):
        return bool(comp["type"] and comp["type"] != tag or any(c not in classes for c in comp["classes"])
                    or any(all(mismatch(alt) for alt in alts) for alts in comp["is"]))
    return mismatch(subject)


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
        out += [f"<style> number {i + 1}: {p}, which the checker cannot read" + AGAIN for p in css_problems]
        ctx = (f"<style {sorted(attrs.items())}>",) if attrs else ()
        rules += [(len(rules) + j, ctx + r[1], r[2], r[3], r[4]) for j, r in enumerate(parsed)]
    for order, ctx, sel, _, decls in rules:
        for p, v, _ in decls:
            if p in INHERITED | NOT_INHERITED and "var(" in v.lower():
                out.append(f"{sel} sets {p} through var(), which the checker does not follow" + AGAIN)
    # Inherited properties: a full inventory, whatever the selector.
    inventory([(o, (s, c), [d for d in ds if d[0] in INHERITED]) for o, c, s, _, ds in rules
               if any(d[0] in INHERITED for d in ds)], INHERITED_LISTED, "line-breaking declaration", out)
    listed_inherited = dict(INHERITED_LISTED)
    for order, ctx, sel, _, decls in rules:
        got = [d for d in decls if d[0] in INHERITED]
        if got and (sel, ctx) not in listed_inherited:
            where = f" in {' '.join(ctx)}" if ctx else ""
            out.append(f"{sel} {{ {'; '.join(f'{p}: {v}' for p, v, _ in got)} }}{where} sets an inherited "
                       "line-breaking property" + AGAIN)
    # Non-inherited properties: listed rules, and any other rule that may select a guarded element.
    listed_other = dict(NOT_INHERITED_LISTED)
    inventory([(o, (s, c), [d for d in ds if d[0] in NOT_INHERITED]) for o, c, s, _, ds in rules
               if (s, c) in listed_other and any(d[0] in NOT_INHERITED for d in ds)],
              NOT_INHERITED_LISTED, "display/content/float/position declaration", out)
    els = []
    for name, tag, needs, pseudo in GUARDED:
        classes = set().union(*[c for t, c in page.elements if t == tag and (needs is None or needs in c)] or [set()])
        els.append((name, tag, classes, pseudo))
    for order, ctx, sel, _, decls in rules:
        got = [d for d in decls if d[0] in NOT_INHERITED]
        if not got or (sel, ctx) in listed_other:
            continue
        keyframes = any(c.startswith(("@keyframes", "@-webkit-keyframes")) for c in ctx)
        for name, tag, classes, pseudo in els:
            if keyframes or not unrelated(sel, tag, classes, pseudo):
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
# Each self-test edit is a function from the page to the edited page. It finds its target
# structurally (the end of the first <style>, </main>, the first <h1>, the CTA by its exact
# class token, a T string by key...) and checks afterwards that the element or text it
# meant to change did change. When it cannot, it raises Gone, which is reported as a
# self-test to update, not as a guard failure.
class Gone(Exception):
    pass


class Tags(HTMLParser):
    """Start tags of a page with their offsets, attributes and first text."""
    def __init__(self, src):
        super().__init__(convert_charrefs=True)
        self.lines = [0] + [i + 1 for i, ch in enumerate(src) if ch == "\n"]
        self.tags, self.last = [], None
        self.feed(src)
        self.close()

    def handle_starttag(self, tag, attrs):
        line, col = self.getpos()
        start = self.lines[line - 1] + col
        self.last = [start, start + len(self.get_starttag_text()), tag, attrs, ""]
        self.tags.append(self.last)

    def handle_data(self, data):
        if self.last is not None and not self.last[4]:
            self.last[4] = data


def first(attrs):
    """Attributes as a browser keeps them: the first of each name."""
    out = {}
    for k, v in attrs:
        out.setdefault(k, v)
    return out


def find_tag(src, test, what):
    for t in Tags(src).tags:
        if test(t[2], first(t[3])):
            return t
    raise Gone(f"no {what}")


def rebuild(tag, attrs, extra=""):
    return f"<{tag}{extra}" + "".join(f' {k}="{html.escape(v or "", quote=True)}"' for k, v in attrs) + ">"


def insert(pattern, text, before=True, last=False):
    """Insert text before (or after) the first (or last) match of a structural pattern."""
    def edit(src):
        ms = list(re.finditer(pattern, src))
        if not ms:
            raise Gone(f"no match for {pattern!r}")
        m = ms[-1] if last else ms[0]
        at_ = m.start() if before else m.end()
        new = src[:at_] + "\n" + text + "\n" + src[at_:]
        if new.count(text) != src.count(text) + 1:
            raise Gone(f"inserting {text[:30]!r} did not take")
        return new
    return edit


def tag_edit(test, what, make, verify):
    """Replace the start tag of the first element test() picks with make(tag, attrs), then
    check verify(tag, attrs) on the element now at that place."""
    def edit(src):
        start, end, tag, attrs, _ = find_tag(src, test, what)
        new = src[:start] + make(tag, attrs) + src[end:]
        after = next((t for t in Tags(new).tags if t[0] == start), None)
        if not after or not verify(after[2], after[3]):
            raise Gone(f"the edit of {what} did not change it")
        return new
    return edit


def cls(attrs):
    """The classes a browser sees: the first class attribute."""
    return (next((v for k, v in attrs if k == "class"), None) or "").split()


CSS = lambda rule: insert(r"</style\s*>", rule)                                                 # noqa: E731
HTML = lambda markup: insert(r"</main\s*>", markup)                                             # noqa: E731
HEAD = lambda markup: insert(r"</head\s*>", markup)                                             # noqa: E731
JS = lambda code: insert(r"</script\s*>", code, last=True)                                      # noqa: E731
STYLE_TOP = lambda text: insert(r"<style\s*>", text, before=False)                              # noqa: E731
IS_CTA = lambda tag, a: tag == "a" and "app-btn" in (a.get("class") or "").split()              # noqa: E731
# the CTA with an extra class (dup: also a second class attribute after it)
CTA_CLASS = lambda extra, dup=False: tag_edit(                                                  # noqa: E731
    IS_CTA, "CTA (a.app-btn)",
    lambda tag, a: rebuild(tag, [("class", " ".join(cls(a) + [extra]))] + ([("class", "app-btn")] if dup else [])
                           + [(k, v) for k, v in a if k != "class"]),
    lambda tag, a: tag == "a" and extra in cls(a))
# the first <h1> with its style attribute replaced by raw attribute text
H1_STYLE = lambda raw: tag_edit(                                                                # noqa: E731
    lambda tag, a: tag == "h1", "<h1>",
    lambda tag, a: rebuild(tag, [(k, v) for k, v in a if k != "style"], extra=" " + raw),
    lambda tag, a: tag == "h1" and raw.split("=")[0].lower() in [k for k, _ in a])
# a <h2> without a class, given one
H2_CLASS = lambda name: tag_edit(                                                               # noqa: E731
    lambda tag, a: tag == "h2" and "class" not in a, "<h2> without a class",
    lambda tag, a: rebuild(tag, [("class", name)] + list(a)),
    lambda tag, a: tag == "h2" and name in cls(a))


def nb_rule(src):
    """The listed .nb rule's declarations (top level of the styles), or None."""
    styles = "".join(re.findall(r"<style>(.*?)</style>", src, re.S))
    return next((r for r in parse_css(styles) if r[2] == ".nb" and not r[1] and r[3].get("white-space")), None)


def css_edit(pattern, repl, verify, what):
    def edit(src):
        new, n = re.subn(pattern, repl, src, count=1, flags=re.S)
        if not n or not verify(src, new):
            raise Gone(f"the edit of {what} did not change it")
        return new
    return edit


NB_DECL = lambda text: css_edit(r"(\n\s*\.nb\s*\{\s*)white-space:\s*nowrap;", lambda m: m.group(1) + text,  # noqa: E731
                                lambda old, new: nb_rule(new) is None or nb_rule(new)[4] != nb_rule(old)[4], "the .nb rule")
NB_MOVE = [css_edit(r"\n[ \t]*\.nb\s*\{[^}]*\}\n", lambda m: "\n", lambda old, new: nb_rule(new) is None, "the .nb rule"),
           STYLE_TOP(".nb {\n    white-space: nowrap;\n}")]


def t_edit(loc, key, wrap):
    """Wrap the text of T[loc][key], found by locale block and key. The wrapped text is written
    for whatever quote the literal uses: {D} becomes that quote, {Q} its escape (allowed),
    {O} the escape of the other quote (not allowed)."""
    def fit(m):
        q = m.group(2)
        text = wrap(m.group(3)).replace("{D}", q).replace("{Q}", "\\" + q)
        return m.group(1) + text.replace("{O}", "\\" + ("'" if q == '"' else '"')) + m.group(4)

    def edit(src):
        new, n = re.subn(r"(\n\s+%s: \{.*?\n\s{16}%s: (['\"]))(.*?)(\2,?\n)" % (loc, key),
                         fit, src, count=1, flags=re.S)
        if not n or new == src:
            raise Gone(f"no T.{loc}.{key} to edit")
        return new
    return edit


def fallback_edit(key, prefix):
    """Put prefix at the start of the HTML fallback of the element with data-i18n=key, whatever
    child markup its text sits in, and check that the element's content now starts with it."""
    is_key = lambda t, a: a.get("data-i18n") == key                                            # noqa: E731

    def edit(src):
        start, end, tag, attrs, _ = find_tag(src, is_key, f"data-i18n={key}")
        new = src[:end] + prefix + src[end:]
        after = find_tag(new, is_key, f"data-i18n={key}")
        if after[0] != start or not after[4].startswith(prefix):
            raise Gone(f"the edit of data-i18n={key} did not change it")
        return new
    return edit


def fallback_wrap(key, open_, close):
    """Wrap the whole HTML fallback of the element with data-i18n=key in child markup."""
    is_key = lambda t, a: a.get("data-i18n") == key                                            # noqa: E731

    def edit(src):
        start, end, tag, attrs, _ = find_tag(src, is_key, f"data-i18n={key}")
        stop = src.find(f"</{tag}>", end)
        if stop < 0:
            raise Gone(f"no </{tag}> after data-i18n={key}")
        new = src[:end] + open_ + src[end:stop] + close + src[stop:]
        if not new[end:].startswith(open_) or find_tag(new, is_key, key)[0] != start:
            raise Gone(f"the edit of data-i18n={key} did not change it")
        return new
    return edit


T_STRING, FALLBACK = t_edit, fallback_edit
BEFORE_H1 = lambda markup: insert(r"<h1\b", markup)                                            # noqa: E731
BODY_END = lambda markup: insert(r"</body\s*>", markup)                                        # noqa: E731
PAGE_END = lambda text: (lambda src: src.rstrip("\n") + "\n" + text)                          # noqa: E731


def cta_single_quotes(src):
    """The real CTA's class attribute written with single quotes, however it is quoted now."""
    start, end, tag, attrs, _ = find_tag(src, IS_CTA, "CTA (a.app-btn)")
    value = " ".join(cls(attrs))
    tag_text = re.sub(r"""\sclass\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", lambda m: f" class='{value}'", src[start:end], count=1)
    if f"class='{value}'" not in tag_text:
        raise Gone("the CTA has no class attribute to requote")
    return src[:start] + tag_text + src[end:]


def headline_double_quoted(src):
    """T.en.headline written as a double-quoted literal with the same value."""
    new, n = re.subn(r"(\n\s{16}headline: )'((?:[^'\\\"]|\\')*)',\n",
                     lambda m: m.group(1) + '"' + m.group(2).replace("\\'", "'") + '",\n', src, count=1)
    if not n:
        raise Gone("no single-quoted T.en.headline without double quotes to requote")
    return new


GUARD_CASES = [
    # Codex r1
    ([CSS(".app-btn::after { display: inline-block; }")], True),
    ([CSS(".nb { white-space: normal; }")], True),
    ([CSS("@media (max-width: 600px) { .hero h1:not(:lang(ja)) br { display: inline; } }")], True),
    ([CSS("h1:not(:lang(ja)) br { display: inline; }")], True),
    # Codex r2
    ([CSS(".nb { white-space: nowrap; text-wrap: wrap; }")], True),
    ([NB_DECL("white-space: nowrap;\n            text-wrap: wrap;")], True),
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
    (NB_MOVE, True),
    # Codex r3
    ([CSS(".armarium-section h2 { white-space: nowrap; }")], True),
    ([CTA_CLASS("cta-extra"), CSS(".cta-extra::after { display: inline-block; }")], True),
    ([HTML('<style media="all">.nb { white-space: normal; }</style>')], True),
    ([H1_STYLE("style='white-space: nowrap;'")], True),
    ([HTML('<style media="(max-width: 600px)">.hero-what { text-wrap: wrap; }</style>')], True),
    ([HEAD('<link rel="stylesheet" href="/extra.css">')], True),
    ([STYLE_TOP('@import url("/extra.css");')], True),
    ([HTML('<div style="margin: 0">x</div>')], True),
    ([HTML("<div style='margin: 0'>x</div>")], True),
    ([H2_CLASS("x-title"), CSS(".x-title { white-space: nowrap; }")], True),
    # Codex r4
    ([CSS(".armarium-section { white-space: nowrap; }")], True),
    ([CSS(".nb { white\\2d space: normal; }")], True),
    ([STYLE_TOP('@IMPORT url("https://fonts.googleapis.com/css2?family=Lato");')], True),
    ([H1_STYLE('style="white-space: nowrap;" style="animation-delay: 0s;"')], True),
    ([CTA_CLASS("extra-cta", dup=True), CSS(".extra-cta::after { display: inline-block; }")], True),
    # round 5 own attempts (CSS and markup)
    ([HTML('<svg><style>.nb { white-space: normal; }</style></svg>')], True),
    ([HTML('<STYLE>.nb { white-space: normal; }</STYLE>')], True),
    ([H1_STYLE('STYLE="white&#x2d;space: nowrap;"')], True),
    ([NB_DECL("white-space: /* x */ normal;")], True),
    ([NB_DECL("white-space: nowrap !IMPORTANT;")], True),
    ([NB_DECL("white-space: var(--nb-wrap);")], True),
    ([CSS(":root { --x: inline-block; } .app-btn::after { display: var(--x); }")], True),
    ([CSS("@scope (main) { p { text-wrap: wrap; } }")], True),
    ([CSS("@media print { } } .nb { white-space: normal; }")], True),
    ([CSS(".app\\-btn::after { display: inline-block; }")], True),
    ([CSS("@layer a, b;")], True),
    ([HTML('<template><style>.nb { white-space: normal; }</style></template>')], True),
    ([HEAD('<meta http-equiv="Link" content="</x.css>; rel=stylesheet">')], True),
    ([HEAD('<link rel="StyleSheet" href="/x.css">')], True),
    ([CSS("@keyframes k { to { display: inline; } } h1 br { animation: k 1s forwards; }")], True),
    ([CSS("@font-face { font-family: X; src: local(Arial); white-space: normal; }")], True),
    # Codex r5 and the tokenizer
    ([CSS('.unused::before { content: "/*"; } .nb { white-space: normal; } .unused::after { content: "*/"; }')], True),
    ([CSS(".nb { content: url(data:image/gif;base64,R0lGODlhAQABAAAAACw=); }")], True),
    ([CSS("@media (max-width: 600px) { h1 br { content: url(data:image/gif;base64,R0lGODlhAQABAAAAACw=); } }")], True),
    ([CSS(".app-btn::after { float: right; }")], True),
    ([CSS("h1 br { position: absolute; }")], True),
    ([CSS(".x { background: url(/*a.png); } .nb { white-space: normal; }")], True),
    ([CSS('.x { content: "unterminated; } .nb { white-space: normal; }')], True),
    ([CSS(".x { color: rgb(0, 0, 0; } .nb { white-space: normal; }")], True),
    ([CSS("/* never closed")], True),
    ([CSS("<!-- .nb { white-space: normal; } -->")], True),
    ([T_STRING("ja", "feature1Title", lambda t: f"<span style=white-space:nowrap>{t}</span>")], True),
    # Codex r6
    ([CSS('.x { --x: "\f; } .nb { white-space: normal; } .x { --x: " }')], True),
    ([CSS('.x { --x: "\r; } .nb { white-space: normal; } .x { --x: " }')], True),
    ([CSS(".x { color: red; }\0")], True),
    ([CSS(".x { color: red\x0b; }")], True),
    ([HTML('<svg><style>.nb { white&#45space: normal; }</style></svg>')], True),
    ([HTML('<math><style>.x { color: red; }</style></math>')], True),
    ([HTML('<noscript><style>.nb { white-space: normal; }</style></noscript>')], True),
    # Codex r7
    ([BODY_END("<style/>.app-btn::after { display: inline-block; }")], True),
    ([BODY_END("<script/>")], True),
    ([HTML("<textarea/>")], True),
    ([T_STRING("ja", "feature1Title", lambda t: t + "<style>.nb { white-space: normal; }")], True),
    ([T_STRING("ja", "feature1Title", lambda t: t + "<style>.x { color: red; }</style>")], True),
    ([PAGE_END("<style>.nb { white-space: normal; }")], True),
    ([PAGE_END('<div class="x')], True),
    ([PAGE_END("<!-- never closed")], True),
    ([BEFORE_H1('<div class="app-btn-note">x</div>'), CTA_CLASS("cta-extra"),
      CSS(".cta-extra::after { display: inline-block; }")], True),
    ([cta_single_quotes, CTA_CLASS("extra-cta", dup=True), CSS(".extra-cta::after { display: inline-block; }")], True),
    # Codex r8, family A: where a style element is
    ([BODY_END("<!--><style>.app-btn::after{display:inline-block}</style>-->")], True),
    ([BODY_END("<![CDATA[><style>.app-btn::after{display:inline-block}</style>]]>")], True),
    ([BODY_END("<!--->x-->")], True),
    ([BODY_END("<!-- a --!><style>.nb{white-space:normal}</style>")], True),
    ([BODY_END("<!-- a -- b -->")], True),
    ([BODY_END("<?xml version='1.0'?>")], True),
    ([HTML('<div title="<style>">x</div>')], True),
    ([JS("var s = '<style>.nb { white-space: normal; }</style>';")], True),
    ([JS("var s = '<!-->';")], True),
    ([CSS('.x::after { content: "</style>"; }')], True),
    ([HTML("<textarea><style>.nb { white-space: normal; }</style></textarea>")], True),
    ([HTML("<svg><svg></svg></svg>")], True),
    ([T_STRING("en", "feature1Title", lambda t: t + "<!-->")], True),
    ([T_STRING("en", "feature1Title", lambda t: t + "\\x3c!-- x")], True),
    # Codex r8, family B: selectors
    ([tag_edit(IS_CTA, "CTA (a.app-btn)", lambda tag, a: rebuild(tag, list(a) + [("data-note", "]::before[")]),
               lambda tag, a: ("data-note", "]::before[") in a),
      CSS('a[data-note="]::before["]::after { display: inline-block; }')], True),
    ([CSS('a[data-x="a\\"b"]::after { display: inline-block; }')], True),
    ([CSS(':is(.zz, [x="),("])::after { display: inline-block; }')], True),
    ([CSS(".zz::after:hover { display: block; }")], True),
    ([CSS(".app-btn:dir(ltr)::after { display: inline-block; }")], True),
    ([CSS('.nb::before { content: "x"; }')], True),
    ([CSS("main > > .zz { display: block; }")], True),
    # round 9 own attempts
    ([CSS(".nb { -webkit-hyphens: auto; }")], True),
    ([JS("var s = '<link rel=stylesheet href=/x.css>';")], True),
    ([HTML('<div =style="white-space: nowrap">x</div>')], True),
    ([HTML("<p>style=x</p>")], True),
    ([T_STRING("en", "feature1Title", lambda t: t + "{D} + {D}x")], True),
    ([lambda src: src.replace("<!DOCTYPE html>", "", 1)], True),
    ([T_STRING("en", "feature1Title", lambda t: t + "{D} + {D}<sty{D} + {D}le>.nb { white-space: normal; }</style>")], True),
    # Codex r9: one decoding of T literals
    ([T_STRING("ja", "feature1Title", lambda t: t + "<span class={O}nb extra{O}>語句</span>"),
      CSS("span.extra { display: block; }")], True),
    ([T_STRING("en", "heroWhat", lambda t: t + "<span class={O}nb{O}>x</span>")], True),
    ([HTML('<span class="nb&#32;extra">x</span>'), CSS("span.extra { display: block; }")], True),
    ([HTML('<span class="nb&ampextra">x</span>')], True),
    ([HTML("<b\u212ad>x</b\u212ad>")], True),
    # controls: unrelated CSS, scripts (outside the guard), copy, an ordinary SVG
    ([CSS(".lang-dropdown { display: grid; }")], False),
    ([CSS("@media (min-width: 900px) { .plan-card { padding: 2rem; } }")], False),
    ([CSS("@font-face { font-family: X; src: local(Arial); }")], False),
    ([CSS('.badge-soon::after { content: "/* not a comment */"; }')], False),
    ([CSS('.x::after { content: "a\\\nb"; }')], False),
    ([JS("document.querySelector('h1 br').style.display = 'inline';")], False),
    ([JS("document.querySelector('.app-btn').classList.add('active', 'extra-cta');")], False),
    ([T_STRING("en", "feature1Title", lambda t: "Quiet " + t)], False),
    ([FALLBACK("feature1Title", "Quiet ")], False),
    ([T_STRING("en", "feature1Title", lambda t: "<em>" + t + "</em>"), fallback_wrap("feature1Title", "<em>", "</em>"),
      FALLBACK("feature1Title", "Quiet ")], False),
    ([HTML('<svg viewBox="0 0 1 1"><path d="M0 0"/></svg>')], False),
    ([CSS(".lang-dropdown[hidden] { display: none; }")], False),
    ([CSS(':is(.lang-option, .theme-toggle)[aria-pressed="true"] { display: flex; }')], False),
    ([BODY_END("<!---->"), BODY_END("<!-- a plain comment -->")], False),
    ([T_STRING("en", "feature1Title", lambda t: t + "<span class=nb>x</span>")], False),
    ([T_STRING("en", "headline", lambda t: t + " It{Q}s <span class={Q}nb{Q}>x</span>")], False),
    ([headline_double_quoted,
      T_STRING("en", "headline", lambda t: t + " It{Q}s <span class={Q}nb{Q}>x</span>")], False),
    ([headline_double_quoted],
     False),
    ([BEFORE_H1('<div class="app-btn-note">x</div>')], False),
    ([cta_single_quotes], False),
]
for edits, should_fail in GUARD_CASES if not layout_problems(index) else []:
    page = index
    try:
        for edit in edits:
            page = edit(page)
    except Gone as gone:
        fail(f"check-site.py self-test anchor gone: {gone}; update that entry in GUARD_CASES "
             "(this is not a guard failure)")
        continue
    found = layout_problems(page)
    if bool(found) != should_fail:
        fail(f"check-site.py self-test (case {GUARD_CASES.index((edits, should_fail)) + 1}) "
             f"{'passes' if should_fail else 'fails'} the layout guards" + (f": {found[0]}" if found else ""))

# SITE3-5: every locale but ja and zh needs a space before <br> so the words do not run together
# when the phone rule hides it. Chinese, like Japanese, has no spaces between words.
for loc in LOCALES:
    if loc not in ("ja", "zh") and re.search(r"\S<br>", locale_strings[loc].get("headline", "")):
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
