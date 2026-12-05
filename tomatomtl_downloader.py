#!/usr/bin/env python3
import asyncio
from playwright.async_api import async_playwright

# Handle different playwright_stealth versions
try:
    from playwright_stealth import stealth_async as stealth
except ImportError:
    try:
        from playwright_stealth.stealth import stealth_async as stealth
    except ImportError:
        async def stealth(page):
            """Fallback no-op if stealth not available"""
            pass

from bs4 import BeautifulSoup
import time
import sys
import os
import re
import json

DELAY = 3.0
OUTPUT_FOLDER = "downloaded_novels"
VIDEO_FOLDER = "recordings"

# Rate limit indicators
RATE_LIMIT_PATTERNS = [
    r"rate.?limit",
    r"too.?many.?request",
    r"121.?chapters.?hour",
    r"676.?chapters.?day",
    r"exceeded",
    r"wait.?before.?continuing",
    r"please.?slow.?down",
    r"429",
    r"retry.?after",
]

def slugify(text):
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[\s_-]+", "_", text)

def normalize_url(url):
    url = url.strip().rstrip("/")
    match = re.match(r"(https?://(?:www.)?tomatomtl.com/book/[^/]+)", url, re.I)
    if match: return match.group(1)
    return url

def get_book_id(url):
    match = re.search(r"/book/(\d+)", url)
    return match.group(1) if match else None

def load_cookie_accounts():
    """Load multiple cookie accounts from env or local file.
    Returns list of cookie arrays, each representing one account.
    """
    accounts = []

    # 1. Check for local cookies.json (can be array of accounts or single account)
    if os.path.exists("cookies.json"):
        try:
            with open("cookies.json", "r") as f:
                data = json.load(f)
            # Support both single account (array of cookies) and multiple accounts (array of arrays)
            if isinstance(data, list) and len(data) > 0:
                if isinstance(data[0], dict):
                    # Single account: array of cookie objects
                    accounts.append(data)
                elif isinstance(data[0], list):
                    # Multiple accounts: array of arrays
                    accounts.extend(data)
            print(f"✅ Loaded {len(accounts)} account(s) from local cookies.json")
        except Exception as e:
            print(f"⚠️ Failed to load cookies from local file: {e}")

    # 2. Check for multiple account env vars: TOMATO_COOKIES_1, TOMATO_COOKIES_2, etc.
    if not accounts:
        idx = 1
        while True:
            env_var = f"TOMATO_COOKIES_{idx}"
            cookies_secret = os.environ.get(env_var)
            if not cookies_secret:
                break
            try:
                cookies = json.loads(cookies_secret)
                accounts.append(cookies)
                print(f"✅ Loaded account {idx} from {env_var}")
            except json.JSONDecodeError:
                print(f"⚠️ {env_var} is not valid JSON. Skipping.")
            except Exception as e:
                print(f"❌ Failed to parse {env_var}: {e}")
            idx += 1

    # 3. Fall back to single TOMATO_COOKIES env var
    if not accounts:
        cookies_secret = os.environ.get("TOMATO_COOKIES")
        if cookies_secret:
            try:
                cookies = json.loads(cookies_secret)
                accounts.append(cookies)
                print(f"✅ Loaded 1 account from TOMATO_COOKIES")
            except json.JSONDecodeError:
                print("⚠️ TOMATO_COOKIES secret is not valid JSON. Skipping.")
            except Exception as e:
                print(f"❌ Failed to parse TOMATO_COOKIES: {e}")

    if not accounts:
        print("❌ No cookie accounts found! Set TOMATO_COOKIES or TOMATO_COOKIES_1, TOMATO_COOKIES_2, etc.")

    return accounts

def clean_cookies(cookies):
    """Clean and validate cookies for Playwright."""
    valid_samesite = {"Strict", "Lax", "None"}
    cleaned = []
    for cookie in cookies:
        if "sameSite" in cookie and cookie["sameSite"] not in valid_samesite:
            cookie["sameSite"] = "Lax"
        cleaned.append(cookie)
    return cleaned

def is_rate_limited(text):
    """Check if response indicates rate limiting."""
    text_lower = text.lower()
    return any(re.search(pattern, text_lower) for pattern in RATE_LIMIT_PATTERNS)

class AccountManager:
    """Manages multiple cookie accounts with automatic rotation on rate limits."""

    def __init__(self, accounts):
        self.accounts = accounts
        self.current_index = 0
        self.failed_accounts = set()

    @property
    def current_account(self):
        if self.current_index < len(self.accounts):
            return self.accounts[self.current_index]
        return None

    @property
    def has_accounts(self):
        return self.current_index < len(self.accounts)

    def rotate(self, reason="rate limit"):
        """Switch to next available account."""
        print(f"🔄 Rotating account ({reason}) — was using account {self.current_index + 1}/{len(self.accounts)}")
        self.failed_accounts.add(self.current_index)
        self.current_index += 1

        # Skip failed accounts
        while self.current_index in self.failed_accounts and self.current_index < len(self.accounts):
            self.current_index += 1

        if self.current_index < len(self.accounts):
            print(f"✅ Switched to account {self.current_index + 1}/{len(self.accounts)}")
            return True
        else:
            print("❌ No more accounts available!")
            return False

    def get_cookies_for_context(self):
        """Get cleaned cookies for current account."""
        if not self.has_accounts:
            return None
        return clean_cookies(self.current_account)

async def setup_context(browser, cookies):
    """Create a stealthy context with given cookies."""
    context = await browser.new_context(
        record_video_dir=VIDEO_FOLDER,
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )

    if cookies:
        try:
            await context.add_cookies(cookies)
            print(f"✅ Injected cookies for current account")
        except Exception as e:
            print(f"❌ Failed to inject cookies: {e}")

    return context

async def get_novel_info(browser, novel_url, account_manager):
    print(f"\n📖 Fetching novel page: {novel_url} (account {account_manager.current_index + 1})")

    while account_manager.has_accounts:
        cookies = account_manager.get_cookies_for_context()
        context = await setup_context(browser, cookies)
        page = await context.new_page()
        await stealth(page)

        try:
            await page.goto(novel_url, wait_until="domcontentloaded", timeout=120000)
            await asyncio.sleep(8)

            # Check for rate limit in page content
            page_text = await page.locator("body").text_content()
            if is_rate_limited(page_text):
                await context.close()
                if account_manager.rotate("rate limit on novel page"):
                    continue
                else:
                    return {"title": "Unknown", "chapters": []}

            title = await page.locator("h1, h2").first.text_content()
            title = (title or "Unknown Novel").strip()
            print(f"✅ Novel title: {title}")

            chapter_links = []
            base = "https://tomatomtl.com"
            seen = set()

            links = await page.locator("a[href*='/book/']").all()
            for link in links:
                href = await link.get_attribute("href")
                if href:
                    if not href.startswith("http"):
                        href = base + href
                    if re.search(r"/book/\d+/\d+", href, re.I) and href not in seen:
                        seen.add(href)
                        text = await link.text_content()
                        chapter_links.append({
                            "url": href,
                            "title": (text or f"Chapter {len(chapter_links)+1}").strip()
                        })

            print(f"📚 Found {len(chapter_links)} chapters total")
            await context.close()
            return {"title": title, "chapters": chapter_links}

        except Exception as e:
            print(f"❌ Error fetching novel info: {e}")
            await context.close()
            if account_manager.rotate(f"error: {e}"):
                continue
            else:
                return {"title": "Unknown", "chapters": []}

    return {"title": "Unknown", "chapters": []}

async def fetch_chapter(browser, url, account_manager):
    while account_manager.has_accounts:
        cookies = account_manager.get_cookies_for_context()
        context = await setup_context(browser, cookies)
        page = await context.new_page()
        await stealth(page)

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=120000)
            await asyncio.sleep(8)

            # Check for rate limit
            page_text = await page.locator("body").text_content()
            if is_rate_limited(page_text):
                await context.close()
                if account_manager.rotate("rate limit on chapter"):
                    continue
                else:
                    return "[Rate limited - no more accounts]"

            try:
                await page.wait_for_selector("#chapter_content span.kxa", timeout=20000)
            except:
                print("    ⚠️  Timeout waiting for content.")

            content = await page.evaluate("""() => {
                const article = document.querySelector('#chapter_content');
                if (!article) return '';
                const spans = article.querySelectorAll('span.kxa');
                if (spans.length === 0) return '';
                const texts = [];
                spans.forEach(span => {
                    const transtext = span.getAttribute('transtext');
                    const orgtext = span.getAttribute('orgtext');
                    const text = transtext || orgtext || span.textContent.trim();
                    if (text.trim().length > 0) { texts.push(text.trim()); }
                });
                return texts.join('\\n\\n');
            }""")

            await context.close()
            return content if content.strip() else "[Could not extract chapter content]"

        except Exception as e:
            print(f"    ❌ Error fetching chapter: {e}")
            await context.close()
            if account_manager.rotate(f"chapter error: {e}"):
                continue
            else:
                return "[Error - no more accounts]"

    return "[No accounts available]"

async def download_novel(raw_url, start_chapter=1, end_chapter=None):
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    os.makedirs(VIDEO_FOLDER, exist_ok=True)
    novel_url = normalize_url(raw_url)

    # Load all accounts
    accounts = load_cookie_accounts()
    if not accounts:
        print("❌ No accounts configured. Exiting.")
        return

    account_manager = AccountManager(accounts)
    print(f"🔐 Loaded {len(accounts)} account(s) for rotation")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        try:
            info = await get_novel_info(browser, novel_url, account_manager)
            title = info["title"] or "novel"
            chapters = info["chapters"]

            if not chapters:
                print("❌ No chapters found! Check your cookies or the URL.")
                return

            total = len(chapters)
            start = max(1, start_chapter) - 1
            end = min(end_chapter, total) if end_chapter else total
            selected = chapters[start:end]

            safe_title = slugify(title) or "novel"
            filename = os.path.join(OUTPUT_FOLDER, f"{safe_title}_ch{start+1}_to_{end}.txt")

            with open(filename, "w", encoding="utf-8") as f:
                f.write(f"{title}\n{'='*max(len(title),1)}\n\n")
                for i, ch in enumerate(selected, start+1):
                    # Check if we need to rotate before each chapter
                    if not account_manager.has_accounts:
                        print("❌ All accounts exhausted!")
                        break

                    print(f"  [{i}/{end}] {ch['title']} (account {account_manager.current_index + 1})")
                    f.write(f"\n{'─'*60}\n{ch['title']}\n{'─'*60}\n\n")
                    content = await fetch_chapter(browser, ch["url"], account_manager)
                    f.write(content + "\n\n")

                    if not account_manager.has_accounts:
                        print("❌ Ran out of accounts mid-download!")
                        break

                    await asyncio.sleep(DELAY)

            print(f"\n✅ Done! Saved to: {filename}")
        finally:
            await browser.close()

async def main():
    if len(sys.argv) < 2:
        print("Usage: python tomatomtl_downloader.py <novel_url> [start_chapter] [end_chapter]")
        sys.exit(1)
    url = sys.argv[1]
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    end = int(sys.argv[3]) if len(sys.argv) > 3 else None
    await download_novel(url, start, end)

if __name__ == "__main__":
    asyncio.run(main())