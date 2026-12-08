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

def load_cookies():
    """Load cookies from env or local file. Returns single cookie array."""
    # 1. Check local cookies.json first (single account format)
    if os.path.exists("cookies.json"):
        try:
            with open("cookies.json", "r") as f:
                cookies = json.load(f)
            if isinstance(cookies, list) and len(cookies) > 0 and isinstance(cookies[0], dict):
                print("✅ Loaded cookies from local cookies.json")
                return cookies
            else:
                print("⚠️ cookies.json format invalid - expected array of cookie objects")
        except Exception as e:
            print(f"⚠️ Failed to load cookies from local file: {e}")

    # 2. Check TOMATO_COOKIES env var (single account)
    cookies_secret = os.environ.get("TOMATO_COOKIES")
    if cookies_secret:
        try:
            cookies = json.loads(cookies_secret)
            print("✅ Loaded cookies from TOMATO_COOKIES")
            return cookies
        except json.JSONDecodeError:
            print("⚠️ TOMATO_COOKIES secret is not valid JSON. Skipping.")
        except Exception as e:
            print(f"❌ Failed to parse TOMATO_COOKIES: {e}")

    print("❌ No cookies found! Set TOMATO_COOKIES secret or create cookies.json")
    return None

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

async def setup_context(browser, cookies):
    """Create a stealthy context with given cookies."""
    context = await browser.new_context(
        record_video_dir=VIDEO_FOLDER,
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )

    if cookies:
        try:
            await context.add_cookies(cookies)
            print("✅ Injected cookies")
        except Exception as e:
            print(f"❌ Failed to inject cookies: {e}")

    return context

async def get_novel_info(browser, novel_url, cookies):
    print(f"\n📖 Fetching novel page: {novel_url}")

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
            return {"title": "Unknown", "chapters": [], "rate_limited": True}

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
        return {"title": title, "chapters": chapter_links, "rate_limited": False}

    except Exception as e:
        print(f"❌ Error fetching novel info: {e}")
        await context.close()
        return {"title": "Unknown", "chapters": [], "rate_limited": False}

async def fetch_chapter(browser, url, cookies):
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
            return "[Rate limited]"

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
        return "[Error fetching chapter]"

async def download_novel(raw_url, start_chapter=1, end_chapter=None):
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    os.makedirs(VIDEO_FOLDER, exist_ok=True)
    novel_url = normalize_url(raw_url)

    # Load single account cookies
    cookies = load_cookies()
    if not cookies:
        print("❌ No cookies configured. Exiting.")
        return

    cookies = clean_cookies(cookies)
    print("🔐 Using single account for download")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        try:
            info = await get_novel_info(browser, novel_url, cookies)
            if info.get("rate_limited"):
                print("❌ Rate limited on novel page!")
                return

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
                    print(f"  [{i}/{end}] {ch['title']}")
                    f.write(f"\n{'─'*60}\n{ch['title']}\n{'─'*60}\n\n")
                    content = await fetch_chapter(browser, ch["url"], cookies)
                    f.write(content + "\n\n")

                    if "[Rate limited]" in content:
                        print("❌ Rate limited - stopping download")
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