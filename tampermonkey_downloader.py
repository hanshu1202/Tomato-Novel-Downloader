#!/usr/bin/env python3
"""
TomatoMTL Downloader - Python-driven navigation with userscript for content extraction.
Python controls the navigation loop, userscript just extracts chapter content.
"""
import asyncio
import json
import os
import sys
import re
from pathlib import Path
from playwright.async_api import async_playwright

# ─── Config ──────────────────────────────────────────────────────────────
EXTENSION_DIR = Path(__file__).parent / "tampermonkey"
OUTPUT_DIR = Path(__file__).parent / "downloaded_novels"
OUTPUT_DIR.mkdir(exist_ok=True)
RECORDING_DIR = Path(__file__).parent / "recordings"
RECORDING_DIR.mkdir(exist_ok=True)

def load_cookies():
    cookies_secret = os.environ.get("TOMATO_COOKIES")
    if cookies_secret:
        try:
            cookies = json.loads(cookies_secret)
            print("✅ Loaded cookies from TOMATO_COOKIES")
            return cookies
        except Exception as e:
            print(f"❌ Failed to parse TOMATO_COOKIES: {e}")
    print("⚠️ No cookies found in TOMATO_COOKIES")
    return None

def clean_cookies(cookies):
    valid_samesite = {"Strict", "Lax", "None"}
    cleaned = []
    for cookie in cookies:
        if "sameSite" in cookie and cookie["sameSite"] not in valid_samesite:
            cookie["sameSite"] = "Lax"
        cleaned.append(cookie)
    return cleaned

def slugify(text):
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[\s_-]+", "_", text)

def normalize_novel_url(url):
    url = url.strip().rstrip("/")
    match = re.match(r"(https?://(?:www\.)?tomatomtl\.com/book/[^/]+)", url, re.I)
    return match.group(1) if match else url

def get_book_id(url):
    match = re.search(r"/book/(\d+)", url)
    return match.group(1) if match else None

# Simple content extraction script (no navigation, just extract from current page)
EXTRACT_CONTENT_SCRIPT = r'''
(() => {
    async function waitForContent(timeoutMs = 15000) {
        const start = Date.now();
        while (Date.now() - start < timeoutMs) {
            const article = document.querySelector('#chapter_content, article[id*="chapter"]');
            if (article) {
                const spans = article.querySelectorAll('span.kxa');
                if (spans.length > 5) return true;
            }
            await new Promise(r => setTimeout(r, 500));
        }
        return false;
    }

    function getCurrentChapterNum() {
        const headings = [...document.querySelectorAll('h1,h2,h3,[class*="title"],[class*="Title"]')];
        for (const h of headings) {
            const t = h.textContent.trim();
            const m = t.match(/(?:chapter|chap\.?|ch\.?|第)\s*#?(\d+)/i) || t.match(/^(\d+)[.\s:]/);
            if (m) return parseInt(m[1]);
        }
        const titleM = document.title.match(/(?:chapter|ch\.?)\s*#?(\d+)/i) || document.title.match(/(\d+)/);
        return titleM ? parseInt(titleM[1]) : null;
    }

    function extractRenderedContent() {
        const article = document.querySelector('#chapter_content, article[id*="chapter"]');
        if (article) {
            const spans = [...article.querySelectorAll('span.kxa')];
            if (spans.length > 0) {
                return spans.map(s => s.getAttribute('transtext') || s.getAttribute('orgtext') || s.textContent.trim())
                    .filter(t => t.length > 0).join('\n\n');
            }
        }
        return '';
    }

    function getChapterTitle() {
        const sels = ['#chapter_title', '.chapter-title', '.chapterTitle', '[class*="chapter-title"]', 'h1', 'h2'];
        for (const sel of sels) {
            const el = document.querySelector(sel);
            if (el?.textContent.trim().length > 1) return el.textContent.trim();
        }
        return document.title.trim() || 'Unknown Chapter';
    }

    function findNextButton() {
        const candidates = [...document.querySelectorAll('a,button')];
        const nextPatterns = [/next\s*chapter/i, /next\s*ch/i, /下一章/, /next/i];
        for (const pat of nextPatterns) {
            for (const el of candidates) {
                const text = (el.textContent || '').trim();
                const aria = el.getAttribute('aria-label') || '';
                const title = el.getAttribute('title') || '';
                if (pat.test(text) || pat.test(aria) || pat.test(title)) return el;
            }
        }
        return null;
    }

    return {
        waitForContent,
        getCurrentChapterNum,
        extractRenderedContent,
        getChapterTitle,
        findNextButton
    };
})();
'''

# ─── Main ────────────────────────────────────────────────────────────────
async def run(start_chapter: int, end_chapter: int, novel_url: str, mode: str = "fast"):
    print(f"🚀 Starting TomatoMTL downloader (Python-driven navigation)")
    print(f"   Novel: {novel_url}")
    print(f"   Chapters: {start_chapter} → {end_chapter}")
    print(f"   Mode: {mode}")
    print(f"   Extension: {EXTENSION_DIR}")

    # Delay based on mode
    delay_ms = 2500 if mode == "fast" else 5000

    if not EXTENSION_DIR.exists():
        print(f"❌ Extension directory not found: {EXTENSION_DIR}")
        return False

    novel_url = normalize_novel_url(novel_url)
    book_id = get_book_id(novel_url)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=[
                f"--disable-extensions-except={EXTENSION_DIR}",
                f"--load-extension={EXTENSION_DIR}",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        )

        context = await browser.new_context(
            record_video_dir=str(RECORDING_DIR),
            record_video_size={"width": 1920, "height": 1080}
        )

        cookies = load_cookies()
        if cookies:
            cookies = clean_cookies(cookies)
            try:
                await context.add_cookies(cookies)
                print("✅ Injected authentication cookies")
            except Exception as e:
                print(f"❌ Failed to inject cookies: {e}")
        else:
            print("⚠️ No cookies to inject")

        page = await context.new_page()

        try:
            # 1. Navigate to novel page to find chapter links
            print(f"📖 Navigating to novel page to find chapter {start_chapter}...")
            await page.goto(novel_url, wait_until="domcontentloaded", timeout=120000)
            await page.wait_for_timeout(8000)

            # Extract novel title from the page
            novel_title = await page.evaluate("""() => {
                const h1 = document.querySelector('h1');
                return h1 ? h1.textContent.trim() : 'Unknown Novel';
            }""")
            print(f"✅ Novel title: {novel_title}")

            chapter_links = await page.evaluate("""() => {
                const links = [...document.querySelectorAll('a[href*="/book/"]')];
                return links.map(l => ({ href: l.href, text: l.textContent?.trim() })).filter(l => l.href.match(/\/book\/\d+\/\d+/));
            }""")

            seen = set()
            chapters = []
            for ch in chapter_links:
                if ch['href'] not in seen:
                    seen.add(ch['href'])
                    chapters.append(ch)

            if not chapters:
                print("❌ No chapter links found!")
                return False

            print(f"📚 Found {len(chapters)} chapters")

            # Find start chapter URL
            start_chapter_url = None
            for i, ch in enumerate(chapters):
                num_match = re.search(r'(?:chapter|chap|ch)[\s#:]*(\d+)', ch['text'], re.I)
                if num_match and int(num_match.group(1)) == start_chapter:
                    start_chapter_url = ch['href']
                    break

            if not start_chapter_url and start_chapter <= len(chapters):
                start_chapter_url = chapters[start_chapter - 1]['href']

            if not start_chapter_url:
                print(f"❌ Could not find chapter {start_chapter}")
                return False

            print(f"🎯 Starting at chapter {start_chapter}: {start_chapter_url}")

            # 2. Navigate to start chapter
            await page.goto(start_chapter_url, wait_until="domcontentloaded", timeout=120000)
            await page.wait_for_timeout(5000)

            # 3. Inject extraction helper
            print("💉 Injecting content extraction helper...")
            helpers = await page.evaluate(EXTRACT_CONTENT_SCRIPT)

            # 4. Collect chapters in a loop (Python-driven)
            collected = []
            current_url = start_chapter_url
            max_iterations = end_chapter - start_chapter + 1
            start_time = asyncio.get_event_loop().time()
            max_time = 30 * 60  # 30 minutes

            print(f"📥 Starting collection loop...")
            for iteration in range(max_iterations):
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed >= max_time:
                    print(f"⏰ 5-minute limit reached at iteration {iteration}")
                    break

                # Wait for content to load
                print(f"   [{iteration+1}/{max_iterations}] Waiting for content...")
                loaded = await page.evaluate("""async () => {
                    const start = Date.now();
                    while (Date.now() - start < 15000) {
                        const article = document.querySelector('#chapter_content, article[id*="chapter"]');
                        if (article) {
                            const spans = article.querySelectorAll('span.kxa');
                            if (spans.length > 5) return true;
                        }
                        await new Promise(r => setTimeout(r, 500));
                    }
                    return false;
                }""")

                if not loaded:
                    print(f"   ⚠️ Content didn't load, skipping...")
                    break

                # Extract chapter info
                chapter_num = await page.evaluate("""() => {
                    const headings = [...document.querySelectorAll('h1,h2,h3,[class*="title"]')];
                    for (const h of headings) {
                        const t = h.textContent.trim();
                        const m = t.match(/(?:chapter|chap\\.?|ch\\.?|第)\\s*#?(\\d+)/i) || t.match(/^(\\d+)[.\\s:]/);
                        if (m) return parseInt(m[1]);
                    }
                    return null;
                }""")

                chapter_title = await page.evaluate("""() => {
                    const sels = ['#chapter_title', '.chapter-title', '.chapterTitle', '[class*="chapter-title"]', 'h1', 'h2'];
                    for (const sel of sels) {
                        const el = document.querySelector(sel);
                        if (el?.textContent.trim().length > 1) return el.textContent.trim();
                    }
                    return document.title.trim() || 'Unknown Chapter';
                }""")

                content = await page.evaluate("""() => {
                    const article = document.querySelector('#chapter_content, article[id*="chapter"]');
                    if (article) {
                        const spans = [...article.querySelectorAll('span.kxa')];
                        if (spans.length > 0) {
                            return spans.map(s => s.getAttribute('transtext') || s.getAttribute('orgtext') || s.textContent.trim())
                                .filter(t => t.length > 0).join('\\n\\n');
                        }
                    }
                    return '';
                }""")

                if chapter_num and content and len(content) > 50:
                    collected.append({
                        'num': chapter_num,
                        'title': chapter_title,
                        'content': content
                    })
                    print(f"   ✅ Ch {chapter_num}: {chapter_title} ({len(content)} chars)")
                else:
                    print(f"   ⚠️ Failed to extract chapter (num={chapter_num}, content={len(content) if content else 0} chars)")

                # Check if we reached end chapter
                if chapter_num and chapter_num >= end_chapter:
                    print(f"✅ Reached end chapter {end_chapter}")
                    break

                # Find and click Next button
                next_btn_href = await page.evaluate("""() => {
                    const candidates = [...document.querySelectorAll('a,button')];
                    const nextPatterns = [/next\\s*chapter/i, /next\\s*ch/i, /下一章/, /next/i];
                    for (const pat of nextPatterns) {
                        for (const el of candidates) {
                            const text = (el.textContent || '').trim();
                            const aria = el.getAttribute('aria-label') || '';
                            const title = el.getAttribute('title') || '';
                            if (pat.test(text) || pat.test(aria) || pat.test(title)) {
                                return el.tagName === 'A' ? el.href : null;
                            }
                        }
                    }
                    return null;
                }""")

                if not next_btn_href:
                    print(f"   ⚠️ No Next button found, stopping")
                    break

                # Navigate to next chapter
                print(f"   → Navigating to next chapter...")
                await page.goto(next_btn_href, wait_until="domcontentloaded", timeout=120000)
                await page.wait_for_timeout(delay_ms)  # Delay between chapters based on mode

            # 5. Save collected chapters
            if collected:
                safe_title = slugify(novel_title) or "novel"
                filename = OUTPUT_DIR / f"{safe_title}_ch{start_chapter}_to_{end_chapter}.txt"
                with open(filename, "w", encoding="utf-8") as f:
                    for ch in collected:
                        # Simple format: just chapter title without separator lines
                        f.write(f"{ch['title']}\n\n{ch['content']}\n\n\n")
                print(f"✅ Saved {len(collected)} chapters to: {filename}")
                return True
            else:
                print("❌ No chapters collected")
                return False

        except Exception as e:
            print(f"❌ Error: {e}")
            import traceback
            traceback.print_exc()
            return False
        finally:
            await page.wait_for_timeout(2000)  # Let recording finish
            await browser.close()

async def main():
    if len(sys.argv) < 4:
        print("Usage: python tampermonkey_downloader.py <novel_url> <start_chapter> <end_chapter> [mode]")
        sys.exit(1)
    novel_url = sys.argv[1]
    start_chapter = int(sys.argv[2])
    end_chapter = int(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "fast"
    success = await run(start_chapter, end_chapter, novel_url, mode)
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    asyncio.run(main())
