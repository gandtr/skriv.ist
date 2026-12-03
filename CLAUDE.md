# CLAUDE.md

## Project Overview

**skriv.ist** is the marketing landing page for the Skrivist readers and their companion server: Skrivist Books ([books.skriv.ist](https://books.skriv.ist)) and Skrivist Comics ([comics.skriv.ist](https://comics.skriv.ist)), apps for iPhone, iPad, Mac, Android and Windows at $3 one-time each, coming soon (their free browser versions closed on 2026-11-23; books.skriv.ist and comics.skriv.ist are now each app's sales page), and [Armarium](https://armarium.skriv.ist/) (free, open-source, self-hosted library server that syncs reading progress with Skrivist Comics and with Skrivist Books for iPhone, iPad and Android). No account, subscription or tracking. The page has a hero trailer (Books or Comics, picked with a switch), three feature highlights, Books and Comics cards, and an Armarium section, and drives the primary CTA to the Books sales page, [books.skriv.ist](https://books.skriv.ist). Skrivist Cloud, the hosted app at app.skriv.ist with sync and hosted text-to-speech, was shut down (teardown plan: gandtr/skrivist.app `docs/teardown-2026-10.md`). app.skriv.ist redirects to skriv.ist, and the page does not link to it. Made by [Gand Technology Services](https://gand.tr).

- **Live URL:** https://skriv.ist
- **Hosting:** Cloudflare Pages (project `skriv-ist`, static files). Deploys are **manual** and **only from a tag on `main`**: dispatch the "Deploy" GitHub Actions workflow on the tag (`gh workflow run deploy.yml --ref <tag>` or the Actions UI). The workflow fails on a branch, or on a tag whose commit is not on `main`. Pushes do not deploy.
- **Repo:** `gandtr/skriv.ist`

## Tech Stack

- Pure HTML + CSS (no frameworks, no build tools, no package manager)
- Google Fonts: Playfair Display (headings), Lato (body)
- Minimal inline JS (theme toggle + language switcher + locale/orientation-aware hero trailers with a Books | Comics switch + scroll-reveal)
- The marketing page lives in `index.html`; legal/submission pages are standalone static files; trailer assets live in `media/`

## Project Structure

```
├── index.html                 # Marketing landing page (HTML + CSS + JS)
├── privacy.html               # Privacy Policy (app-store submission required)
├── terms.html                 # Terms of Service (app-store submission required)
├── support.html               # Support & account deletion (app-store submission required)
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

**Aesthetic:** Nordic-inspired, refined minimalism — warm and approachable, but calm. Frosted glass container, floating particles (with occasional ✦ sparkles), morphing organic icons that cradle line-art glyphs, soft frosted feature cards, layered shadows, and gentle choreographed motion (hero entrance + scroll-reveal). All motion respects `prefers-reduced-motion`.

**Typography:**
- Playfair Display (serif, italic 400) for h1 headline
- Playfair Display (serif, bold 700) for logo and feature-card headings (Title Case)
- Lato (sans-serif, 300/400) for body text and UI; 700 for the CTAs, plan names and the trailer switch (`font-synthesis: none`, so the 700 face must be loaded)

**Theme System:** Light and dark themes via CSS custom properties on `:root`. Three-state logic:
- No `data-theme` attribute: follows OS preference via `prefers-color-scheme`
- `data-theme="light"`: forced light
- `data-theme="dark"`: forced dark
- Manual preference stored in `localStorage` key `skrivist-theme`
- Anti-flash script in `<head>` applies stored theme before render

**Light Palette (CSS custom properties):**
- `--bg-gradient-1: #dae8f3` / `--bg-gradient-2: #f5f7f5` / `--bg-gradient-3: #d5ecd0`
- `--text-primary: #1a2b3c` / `--text-secondary: #5a6e7a` / `--text-tertiary: #5f7280`
- `--accent-primary: #6a9fc0` / `--accent-secondary: #7db88a` (fills and decoration only: 2.3-2.9:1 as text)
- `--accent-text: #2f6a8a` / `--link-color: #2f6a8a` (accent-coloured text, links, outlined buttons and focus rings; 4.8:1 or more)
- `--surface-primary: rgba(255,255,255,0.9)`
- `--button-text: #1a2b3c` (dark ink on the accent-gradient CTAs; white failed WCAG AA)

**Dark Palette:**
- `--bg-gradient-1: #0f1923` / `--bg-gradient-2: #141e28` / `--bg-gradient-3: #111d1a`
- `--text-primary: #e2e8f0` / `--text-secondary: #94a3b8` / `--text-tertiary: #8a99ad`
- `--accent-primary: #7cb5d6` / `--accent-secondary: #8ec99a`
- `--accent-text: #7cb5d6` / `--link-color: #7cb5d6`
- `--surface-primary: rgba(20,30,40,0.85)`
- `--button-text: #0f1923`

## Key Conventions

- **No build tools** - intentionally lightweight. Do not introduce bundlers, frameworks, or package managers.
- **Single-file architecture** - all HTML, CSS, and JS stay inline in `index.html`.
- **All colors via CSS custom properties** - never hardcode colors in rules. Use `var(--...)` so themes work.
- **Contrast** - text needs 4.5:1 against its surface in both themes: accent-coloured text uses `--accent-text`, never `--accent-primary`. Links inside a sentence are underlined, not marked by colour alone.
- **Preserve the aesthetic** - refined Nordic minimalism. Layered shadows, 16px container radius, 10px input/button radius.
- **Top bar** - `.top-bar` in top-right of container holds the language picker and theme toggle side by side.
- **Theme toggle** - sun/moon SVG icons. `.theme-toggle` styles must override inherited `button` styles.
- **Language picker** - dropdown with 7 languages (EN, JA, TR, ES, PT, DE, FR). Stored in `localStorage` key `skrivist-lang`. All translatable text uses `data-i18n` attributes; placeholders use `data-i18n-placeholder`; accessible names use `data-i18n-aria`.
- **Primary CTA** - "Meet Skrivist Books" links to `books.skriv.ist`, the Books sales page; the hero promo video, the Books and Comics cards (`#readers`) and the Armarium section (`#armarium`) support it. There is no free tier and no browser reader to send people to. The store buttons live on books.skriv.ist and comics.skriv.ist (their `landing/stores.json`); when the apps are out, drop the "Coming soon" badges in `featBooks4` / `featComics4` and the "coming soon" in `ctaNote` (all 7 languages). Typeface and reading-position-sync claims for Books stay limited to iPhone, iPad and Android: Books for Mac and Windows is the Books reader in a desktop app, with one typeface and no Armarium progress sync (it still pairs with Armarium to browse and download).
- **Legal pages describe what is live today** - `privacy.html`, `terms.html` and `support.html` cover the website, Skrivist Books and Comics (web, desktop and native apps) and Armarium pairing, and must match what those products do now, not plans. Skrivist Cloud (app.skriv.ist) closed on 2026-10-24 and its accounts and data were deleted the same day: privacy keeps a short "Skrivist Cloud (closed)" section saying what it held and that it was deleted, and support says there is nothing left to request. Google Cloud/Firebase and Polar are no longer processors. The store listings of the native apps link /privacy, /terms and /support, so those URLs must stay. Support contact is `contact@skriv.ist`.
- **Mobile responsive** - media queries at the 600px breakpoint for mobile layout.
- **Hero trailers** - the hero plays the Skrivist Books trailer by default; the `.trailer-switch` above it (two `aria-pressed` buttons) swaps to Skrivist Comics, and keeps playing if the video was playing. `updateHeroVideo()` is locale-aware (swaps per language) and orientation-aware: it serves the vertical 9:16 cut on mobile (≤600px) and the landscape 16:9 cut on desktop, keyed to the same 600px breakpoint as the CSS. The video, poster and captions share one name: `media/skrivist-{books|comics}-{lang}[-vertical].{mp4,jpg,vtt}`. The video's accessible name comes from `ariaVideoBooks` / `ariaVideoComics`.
- **Security headers** - `_headers` sets the CSP, `X-Frame-Options: DENY` and `Permissions-Policy` for every path. A new external host (script, style, font, media, fetch) must be added to the CSP there, or the browser blocks it.
- **Analytics** - Cloudflare Web Analytics is injected by Cloudflare at the edge into every HTML page (automatic setup for the zone, token `214aa5…`), so the pages carry no beacon snippet of their own; a manual snippet would count `/` twice. If automatic injection is ever turned off in the dashboard, add one manual snippet to every page instead.
- **Contact addresses** - wrap every `mailto:` link in `<!--email_off-->` … `<!--/email_off-->`, or Cloudflare's Email Address Obfuscation turns it into `[email protected]` for anyone without JavaScript.
- **SEO is configured** - canonical tag, OG/Twitter cards, JSON-LD schema, keywords meta, robots.txt + sitemap.xml, and 404.html are all in place. New static files must also be added to the "Assemble site bundle" step in `deploy.yml`. The www→apex 301 lives in a Cloudflare zone **Redirect Rule** (dashboard: Rules → Redirect Rules), NOT in a Pages `_redirects` file — Pages `_redirects` cannot match on hostname.

## Working With This Project

- No install or build step. Edit `index.html` directly.
- Before committing, run `python3 tools/check-site.py`: tag balance, internal links, i18n keys and fallbacks, hard-coded colours, token contrast, mailto wrapping, skip links, Turkish brand casing, the static facts behind the measured line-break fixes (CTA arrow, headline `<br>`, Japanese `.nb` phrases, long heading words), the deploy bundle (it runs the "Assemble site bundle" step into a scratch folder and checks it; deploy.yml checks its real `dist` with `--dist dist`), the CSP hosts and the deploy guard. Its layout guard is a tripwire for the styles of index.html only: it fails when a line-breaking declaration, a rule that could change display, content, float or position of the CTA arrow, a Japanese `.nb` phrase or the headline `<br>`, an inline style, a stylesheet link or an import changes or appears, and tells you to re-measure and then update its lists. It does not read scripts, the markup or the text, and nothing is rendered in CI. So after a change to the hero, cards or headings (copy, markup or CSS), and after any script change that touches styles, classes or attributes, re-measure yourself: lay the page out in Chromium at 320-1440px in all 7 locales (ja also without auto-phrase), as the 2026-12-03 audit did; the checker will not notice.
- Deploying: land the work on `main`, tag a green `main` commit, then dispatch the "Deploy" workflow on that tag (`gh workflow run deploy.yml --ref <tag>`). Nothing deploys automatically.
- Test locally by serving the folder (e.g. `python3 -m http.server`) — the hero video and posters use absolute `/media/...` paths, so opening via `file://` won't load them.
- When adding colors, always add to both light and dark theme variable blocks (`:root`, `[data-theme="dark"]`, and `@media (prefers-color-scheme: dark)` block).
- When adding translatable text, add `data-i18n="keyName"` attribute to the element and add the key to all 7 language objects in the `T` translations object in the JS block. For placeholders, use `data-i18n-placeholder="keyName"`. For accessible names, use `data-i18n-aria="keyName"` (`applyLang` sets `aria-label`).

## i18n System

Client-side translation via a `T` object in the inline `<script>`. All translatable elements use `data-i18n` attributes that map to keys in `T`. Language preference persisted in `localStorage` key `skrivist-lang`.

**Supported languages:** English (en), Japanese (ja), Turkish (tr), Spanish (es), Portuguese (pt), German (de), French (fr)

**Adding a new language:**
1. Add a new key to the `T` object with all required string keys
2. Add a new `<button class="lang-option" data-lang="xx">` in the `.lang-dropdown` HTML
