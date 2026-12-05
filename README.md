# Tomato-Novel-Downloader

Download Chinese web novels from **TomatoMTL** using GitHub Actions. Supports multiple accounts with automatic rotation on rate limits.

## Features

- 🍅 **TomatoMTL support** — Bypasses Cloudflare/Anubis with Playwright + Stealth
- 🔐 **Cookie-based auth** — Uses your session cookies (no passwords stored)
- 🔄 **Multi-account rotation** — Automatically switches accounts when rate limited (121 ch/hr, 676 ch/day)
- 📄 **Clean text output** — Extracts MTL chapters as plain `.txt` files
- 🎥 **Video recordings** — Every run records the browser session
- ☁️ **Runs on GitHub Actions** — Free for public repos, no local machine needed

## Quick Start

### 1. Get your cookies
1. Log into [TomatoMTL](https://www.tomatomtl.com) in your browser
2. Open DevTools (F12) → Application → Cookies → `https://tomatomtl.com`
3. Copy these cookies: `machine_translation`, `translator_button`, `PHPSESSID`, `remember_6TpGq1xR_F05q3tke-JkBw`
4. Format as JSON array (see `cookies.example.json`)

### 2. Add secrets to GitHub
Go to your repo → **Settings → Secrets and variables → Actions** → New repository secret:

| Secret Name | Value |
|-------------|-------|
| `TOMATO_COOKIES` | Your first account's cookies (JSON array) |
| `TOMATO_COOKIES_1` | Same as above (optional, for consistency) |
| `TOMATO_COOKIES_2` | Second account's cookies (optional) |
| `TOMATO_COOKIES_3` | Third account's cookies (optional) |
| ... | Up to 5 accounts supported |

### 3. Run the workflow
1. Go to **Actions → Download TomatoMTL Novel**
2. Click **Run workflow**
3. Enter:
   - **Novel URL**: `https://tomatomtl.com/book/7528360449612467262/`
   - **Start Chapter**: `1` (default)
   - **End Chapter**: `50` (optional, leave empty for all)
3. Click **Run workflow**

### 4. Get your novel
- Wait 2–5 minutes for completion
- Click the run → **Artifacts** → download `downloaded-novel`
- Unzip → you get a `.txt` file with chapters

## Multi-Account Rotation

When an account hits rate limits (121 chapters/hour or 676 chapters/day), the script automatically:
1. Detects the rate limit response
2. Switches to the next configured account
3. Continues downloading from where it left off

**Configure up to 5 accounts** via secrets: `TOMATO_COOKIES_1` through `TOMATO_COOKIES_5`

## Local Testing

```bash
# Install dependencies
pip install playwright beautifulsoup4 playwright-stealth
playwright install chromium

# Copy cookies.json (see cookies.example.json)
cp cookies.example.json cookies.json
# Edit cookies.json with your account(s)

# Run
python tomatomtl_downloader.py "https://tomatomtl.com/book/7528360449612467262/" 1 10
```

### Multiple accounts locally
`cookies.json` supports array of accounts:
```json
[
  [ { ...account 1 cookies... } ],
  [ { ...account 2 cookies... } ]
]
```

## Output Format

```
Novel Title
============

────────────────────────────────────────────────────────────
Chapter 1: Title
────────────────────────────────────────────────────────────

Chapter text here...

────────────────────────────────────────────────────────────
Chapter 2: Title
────────────────────────────────────────────────────────────

Chapter text here...
```

## Rate Limits (TomatoMTL)

- **121 chapters/hour**
- **676 chapters/day**

The downloader respects these with a 3-second delay between chapters. With multiple accounts, you can exceed these limits by rotating.

## Artifacts

Each run produces:
- `downloaded-novel/` — `.txt` file with chapters (7-day retention)
- `recordings/` — Browser session videos (7-day retention)

## Disclaimer

For personal use only. Respect creators, rate limits, and TomatoMTL's terms of service. This tool is not affiliated with TomatoMTL.