# CLAUDE.md

## Project Overview

**skriv.ist** is the marketing landing page for the Skrivist readers and their companion server: Skrivist Books ([books.skriv.ist](https://books.skriv.ist)) and Skrivist Comics ([comics.skriv.ist](https://comics.skriv.ist)), apps for iPhone, iPad, Mac, Android and Windows with free downloads and optional one-time reminder removal (Books US$3.99, Comics US$7.99), with Apple versions coming soon (their free browser versions closed on 2026-11-23; books.skriv.ist and comics.skriv.ist are now each app's sales page), and [Armarium](https://armarium.skriv.ist/) (free, open-source, self-hosted library server that syncs reading progress with Skrivist Comics and with Skrivist Books for iPhone, iPad and Android). No account, subscription or tracking. The hero links to both sales pages; below it come the shelf (Books, Comics and Armarium cards), the features as a ledger, the trailer with its Books | Comics switch, the prices as a receipt and a closing band. Skrivist Cloud, the hosted app at app.skriv.ist with sync and hosted text-to-speech, was shut down (teardown plan: gandtr/skrivist.app `docs/teardown-2026-10.md`). app.skriv.ist redirects to skriv.ist, and the page does not link to it. Made by [Gand Technology Services](https://gand.tr).

- **Live URL:** https://skriv.ist
- **Hosting:** Cloudflare Pages (project `skriv-ist`, static files). Deploys are **manual** and **only from a tag on `main`**: dispatch the "Deploy" GitHub Actions workflow on the tag (`gh workflow run deploy.yml --ref <tag>` or the Actions UI). The workflow fails on a branch, or on a tag whose commit is not on `main`. Pushes do not deploy.
- **Repo:** `gandtr/skriv.ist`

## Tech Stack

- Pure HTML + CSS (no frameworks, no build tools, no package manager)
- Self-hosted Playfair Display (headings) and Lato (body), SIL OFL, in `fonts/` with their licences; no font CDN
- Minimal inline JS (theme toggle + language switcher + locale/orientation-aware hero trailers with a Books | Comics switch)
- The marketing page lives in `index.html`; legal/submission pages are standalone static files; trailer assets live in `media/`

## Project Structure

```
├── index.html                 # Marketing landing page (HTML + CSS + JS)
├── privacy.html               # Privacy Policy (app-store submission required)
├── terms.html                 # Terms of Service (app-store submission required)
├── support.html               # Support & account deletion (app-store submission required)
├── fonts/                     # Playfair Display 400/400 italic/700 (latin, latin-ext, cyrillic) and Lato 400/700
│   │                          # (latin, latin-ext) woff2 from @fontsource 5.3.1, OFL-*.txt licences, and
│   │                          # fonts.css (@font-face for the secondary pages; index.html inlines the same rules)
├── media/                     # Hero trailers, per video (books, comics) and locale (en, ja, tr, es, pt, de, fr)
│   ├── skrivist-{video}-{lang}.mp4           # landscape 16:9 (desktop), 1280x720
│   ├── skrivist-{video}-{lang}-vertical.mp4  # portrait 9:16 (mobile), 720x1280
│   ├── skrivist-{video}-{lang}[-vertical].vtt  # WebVTT captions
│   ├── skrivist-{video}-{lang}[-vertical].jpg  # poster frames (the title card at 2.5 s)
│   └── og-image.jpg                          # 1920x1080 share image (Books title card, en)
├── .github/workflows/deploy.yml  # Manual-dispatch Cloudflare Pages deploy
├── .project-instructions.md   # Design/SEO context for developers
├── robots.txt                 # Search engine directives (+ sitemap reference)
├── sitemap.xml                # Sitemap for https://skriv.ist/
├── 404.html                   # Real 404 page — disables Cloudflare Pages' SPA fallback
├── llms.txt                   # Plain-text product summary for LLM crawlers
├── favicon.ico, apple-touch-icon.png  # Rendered from media/favicon.svg (ImageMagick)
├── site.webmanifest           # Minimal web app manifest (name + icons)
├── _headers                   # Cloudflare Pages headers: CSP, X-Frame-Options, Permissions-Policy
├── tools/check-site.py        # Light checks (Python 3, no dependencies); not deployed
└── CLAUDE.md                  # This file
```

> Trailers are produced in the sibling project `../skrivist-promo-video/`. Its renders (`out/skrivist-{video}-{lang}[-vertical].mp4`, 1080p, about 230 MB) are too heavy for the page, so `media/` holds 720p re-encodes: `ffmpeg -i in.mp4 -vf scale=1280:-2 (vertical: scale=720:-2) -c:v libx264 -preset slow -crf 26 -profile:v high -pix_fmt yuv420p -movflags +faststart -c:a aac -b:a 96k out.mp4`, about 2 MB each. Posters: `ffmpeg -ss 2.5 -i in.mp4 -frames:v 1 -vf scale=… -q:v 4 out.jpg`. Captions are copied as they are.

## Design System

"Scriptorium" (December 2026, shared with books.skriv.ist, comics.skriv.ist and armarium.skriv.ist; spec in `../REDESIGN-2026-12.md`, mockups on the Moda canvas named there). Warm paper, green-black ink, hairline rules and a bookmark ribbon per product. The hub hangs all three ribbons (Books green, Comics vermilion, Armarium brass) from the nav rule. All pages follow the system colour preference until the user toggles the theme. Reader links pass the language by path and the theme by query string. The homepage accepts lang and theme parameters on return.

- **Type:** headings in Playfair Display (700 for the hero line, 400 elsewhere, 400 italic for the second voice: `<em>` in a heading is the italic phrase, in `--books-text`), body in Lato 400/700. Overlines and section indices ("I — The shelf") are Lato 700, uppercase, letter-spaced. Russian body text falls back to the system sans (Lato has no Cyrillic); Japanese and Chinese use the system Mincho/Song and Gothic stacks in `--serif`/`--sans` (`:lang(zh)` swaps in the Chinese families), and italics are turned off for them. Only `playfair-display-latin-700-normal.woff2` is preloaded.
- **Tokens (light / dark):** `--paper` #F3EEE3 / #17191A, `--band` #EAE3D4 / #1F2221, `--card` #FBF7EE / #262927, `--ink` #1E2723 / #EDE6D8, `--ink-2` #4A524D / #B9B4A8, `--muted` #5E635C / #9C978B (darker than the mockup's #7A7F78, which misses 4.5:1), `--rule`, `--rule-strong`, `--books` #2E5B47 (fill in both themes) with `--books-text` #2E5B47 / #7FB08F, `--comics` #C2452D, `--brass` #B4842A, the night band `--night` #1B1D1C / #0E100F with its own `--night-ink*` tokens, and `--on-books*`, `--on-comics` for text on the coloured cards and the green closing band. The art (phone, comic page, spines) has its own tokens (`--sheet*`, `--phone*`, `--panel-*`, `--slate`). Every text/surface pair is in `INDEX_CONTRAST` in `tools/check-site.py`.
- **Page structure:** nav (wordmark, family links, language, theme) over a hairline; hero (eyebrow, headline, `heroWhat`, two equal CTAs: Books filled, Comics outlined, `ctaNote`, three ribbons); "I — The shelf" (bento: a big Books card with a CSS phone, Comics with a guided-view comic page, Armarium on night with brass spines; `id="armarium"` is the Armarium card); "II — What we leave out" (the three features as a ledger on `--band`); "III — See it" (the trailer in the night band); "IV — What it costs" (`id="readers"`, a receipt: Books, Comics, Armarium free); the green closing band and footer. The art is CSS, decorative and `aria-hidden`.
- **Breakpoints:** 70rem (the bento goes to one column), 56rem (trailer and costs go to one column, ledger rows stack), 600px (mobile: the family links drop to their own row, ribbons shorten, CTAs go full width, the card art sits beside the card title, the vertical trailer cut).
- **Secondary pages** (privacy, terms, support, sitemap, 404) keep their own layout and token names (`--bg-gradient-*`, `--surface-primary`, `--text-*`) with Scriptorium values, and load `fonts/fonts.css`.

**Theme System:** Light and dark themes via CSS custom properties on `:root`. Three-state logic:
- No `data-theme` attribute: follows OS preference via `prefers-color-scheme`
- `data-theme="light"`: forced light
- `data-theme="dark"`: forced dark
- Manual preference stored in `localStorage` key `skrivist-theme`
- Anti-flash script in `<head>` applies stored theme before render

## Key Conventions

- **No build tools** - intentionally lightweight. Do not introduce bundlers, frameworks, or package managers.
- **Single-file architecture** - all HTML, CSS, and JS stay inline in `index.html`.
- **All colors via CSS custom properties** - never hardcode colors in rules. Use `var(--...)` so themes work.
- **Contrast** - text needs 4.5:1 against its surface in both themes: homepage links use `--books-text` on paper, `currentColor` on the coloured cards and bands. Links inside a sentence are underlined, not marked by colour alone. A new text token or surface goes into `INDEX_CONTRAST` in `tools/check-site.py`.
- **Top bar** - `.top` (the nav, full width over a hairline) holds the wordmark, the family links, the language picker and the theme toggle; on phones the family links take their own row.
- **Theme toggle** - sun/moon SVG icons. `.theme-toggle` styles must override inherited `button` styles.
- **Language picker** - dropdown with 13 languages (EN, JA, TR, ES, PT, DE, FR, IT, ZH, RU, FI, SV, NO). Stored in `localStorage` key `skrivist-lang`. All translatable text uses `data-i18n` attributes; placeholders use `data-i18n-placeholder`; accessible names use `data-i18n-aria`.
- **Reader links** - Give both sales pages equal prominence. All features are free. The US$9.99 bundle is planned only where supported, excluding Windows. The browser readers are retired. The store buttons live on books.skriv.ist and comics.skriv.ist (their `landing/stores.json`). Update the homepage store links in featBooks4 and featComics4 and Apple availability in ctaNote in all 13 languages. Typeface and reading-position-sync claims for Books stay limited to iPhone, iPad and Android: Books for Mac and Windows is the Books reader in a desktop app, with one typeface and no Armarium progress sync (it still pairs with Armarium to browse and download).
- **Legal pages describe what is live today** - `privacy.html`, `terms.html` and `support.html` cover the website, Skrivist Books and Comics (web, desktop and native apps) and Armarium pairing, and must match what those products do now, not plans. Skrivist Cloud (app.skriv.ist) closed on 2026-10-24 and its accounts and data were deleted the same day: privacy keeps a short "Skrivist Cloud (closed)" section saying what it held and that it was deleted, and support says there is nothing left to request. Google Cloud/Firebase and Polar are no longer processors. The store listings of the native apps link /privacy, /terms and /support, so those URLs must stay. Support contact is `contact@skriv.ist`.
- **Mobile responsive** - media queries at the 600px breakpoint for mobile layout (plus 70rem and 56rem for the bento and the two-column sections).
- **Hero trailers** - the "III — See it" night band plays the Skrivist Books trailer by default; the `.trailer-switch` beside it (two `aria-pressed` buttons) swaps to Skrivist Comics, and keeps playing if the video was playing. `updateHeroVideo()` is locale-aware (swaps per language across the 7 rendered trailer locales `en`, `ja`, `tr`, `es`, `pt`, `de`, `fr`, with other locales falling back to `en`) and orientation-aware: it serves the vertical 9:16 cut on mobile (≤600px) and the landscape 16:9 cut on desktop, keyed to the same 600px breakpoint as the CSS. The video, poster and captions share one name: `media/skrivist-{books|comics}-{lang}[-vertical].{mp4,jpg,vtt}`. The video's accessible name comes from `ariaVideoBooks` / `ariaVideoComics`.
- **Security headers** - `_headers` sets the CSP, `X-Frame-Options: DENY` and `Permissions-Policy` for every path. Fonts and styles come only from `'self'` (no font CDN since the 2026-12 redesign). A new external host (script, style, font, media, fetch) must be added to the CSP there, or the browser blocks it.
- **Analytics** - Cloudflare Web Analytics is injected by Cloudflare at the edge into every HTML page (automatic setup for the zone, token `214aa5…`), so the pages carry no beacon snippet of their own; a manual snippet would count `/` twice. If automatic injection is ever turned off in the dashboard, add one manual snippet to every page instead.
- **Contact addresses** - wrap every `mailto:` link in `<!--email_off-->` … `<!--/email_off-->`, or Cloudflare's Email Address Obfuscation turns it into `[email protected]` for anyone without JavaScript.
- **SEO is configured** - canonical tag, OG/Twitter cards, JSON-LD schema, keywords meta, robots.txt + sitemap.xml, and 404.html are all in place. New static files must also be added to the "Assemble site bundle" step in `deploy.yml` (it copies `media/`, `fonts/` and `sitemap/` whole). The www→apex 301 lives in a Cloudflare zone **Redirect Rule** (dashboard: Rules → Redirect Rules), NOT in a Pages `_redirects` file — Pages `_redirects` cannot match on hostname.

## Working With This Project

- No install or build step. Edit `index.html` directly.
- Before committing, run `python3 tools/check-site.py`: tag balance, internal links, i18n keys and fallbacks, hard-coded colours, token contrast, mailto wrapping, skip links, Turkish brand casing, the static facts behind the measured line-break fixes (CTA arrow, headline `<br>`, Japanese `.nb` phrases, long heading words), the deploy bundle (it runs the "Assemble site bundle" step into a scratch folder and checks it; deploy.yml checks its real `dist` with `--dist dist`), the CSP hosts and the deploy guard. Its layout guard is a tripwire for the styles of index.html only: it fails when a line-breaking declaration, a rule that could change display, content, float or position of the CTA arrow, a Japanese `.nb` phrase or the headline `<br>`, an inline style, a stylesheet link or an import changes or appears, and tells you to re-measure and then update its lists. It does not read scripts, the markup or the text, and nothing is rendered in CI. So after a change to the hero, cards or headings (copy, markup or CSS), and after any script change that touches styles, classes or attributes, re-measure yourself: lay the page out in Chromium at 320-1440px in all 13 locales (ja also without auto-phrase), as the 2026-12-03 audit and the 2026-12-15 Scriptorium redesign did (overflow, ribbon and card-art overlaps, a lone CTA arrow, a lone CJK tail in headings, list items, links and buttons); the checker will not notice.
- Deploying: land the work on `main`, tag a green `main` commit, then dispatch the "Deploy" workflow on that tag (`gh workflow run deploy.yml --ref <tag>`). Nothing deploys automatically.
- Test locally by serving the folder (e.g. `python3 -m http.server`) — the hero video and posters use absolute `/media/...` paths, so opening via `file://` won't load them.
- When adding colors, always add to both light and dark theme variable blocks (`:root`, `[data-theme="dark"]`, and `@media (prefers-color-scheme: dark)` block).
- When adding translatable text, add `data-i18n="keyName"` attribute to the element and add the key to all 13 language objects in the `T` translations object in the JS block. For placeholders, use `data-i18n-placeholder="keyName"`. For accessible names, use `data-i18n-aria="keyName"` (`applyLang` sets `aria-label`).

## i18n System

Client-side translation via a `T` object in the inline `<script>`. All translatable elements use `data-i18n` attributes that map to keys in `T`. Language preference persisted in `localStorage` key `skrivist-lang`.

**Supported languages:** English (en), Japanese (ja), Turkish (tr), Spanish (es), Portuguese (pt), German (de), French (fr), Italian (it), Simplified Chinese (zh), Russian (ru), Finnish (fi), Swedish (sv), Norwegian Bokmål (nb)

**Adding a new language:**
1. Add a new key to the `T` object with all required string keys
2. Add a new `<button class="lang-option" data-lang="xx">` in the `.lang-dropdown` HTML
