#!/usr/bin/env python3
"""
TomatoMTL Downloader using Playwright with userscript injected directly.
No Tampermonkey UI automation needed - inject the userscript logic into the page.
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
    """Load cookies from TOMATO_COOKIES env var."""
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
    """Clean and validate cookies for Playwright."""
    valid_samesite = {"Strict", "Lax", "None"}
    cleaned = []
    for cookie in cookies:
        if "sameSite" in cookie and cookie["sameSite"] not in valid_samesite:
            cookie["sameSite"] = "Lax"
        cleaned.append(cookie)
    return cleaned

# ─── Userscript Logic (injected directly into page) ──────────────────────
USERSCRIPT_CODE = r'''
(() => {
    'use strict';
    const STORE_KEY = 'tmtl_collected';
    const CONFIG_KEY = 'tmtl_config';
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    // Polyfill GM_* functions using localStorage
    window.GM_getValue = (key, defaultValue) => {
        try { return JSON.parse(localStorage.getItem(key) || JSON.stringify(defaultValue)); }
        catch { return defaultValue; }
    };
    window.GM_setValue = (key, value) => {
        localStorage.setItem(key, JSON.stringify(value));
    };
    window.GM_deleteValue = (key) => {
        localStorage.removeItem(key);
    };

    function loadCollected() { return GM_getValue(STORE_KEY, []); }
    function saveCollected(arr) { GM_setValue(STORE_KEY, arr); }
    function loadConfig() { return GM_getValue(CONFIG_KEY, {}); }
    function saveConfig(obj) { GM_setValue(CONFIG_KEY, obj); }

    async function waitForContent(timeoutMs = 15000) {
        const start = Date.now();
        while (Date.now() - start < timeoutMs) {
            const article = document.querySelector('#chapter_content, article[id*="chapter"]');
            if (article) {
                const spans = article.querySelectorAll('span.kxa');
                if (spans.length > 5) return true;
            }
            await sleep(500);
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
            const clone = article.cloneNode(true);
            clone.querySelectorAll('script,style,noscript,button,nav').forEach(n => n.remove());
            clone.querySelectorAll('p').forEach(p => p.insertAdjacentText('afterend', '\n\n'));
            const text = (clone.innerText ?? clone.textContent ?? '').trim();
            if (text.length > 150) return text;
        }
        const fallbacks = ['.chapter-content', '.chapterContent', '.read-content', '[class*="chapter-content"]', 'main', '#content'];
        for (const sel of fallbacks) {
            const el = document.querySelector(sel);
            if (!el) continue;
            const clone = el.cloneNode(true);
            clone.querySelectorAll('script,style,noscript,button,nav,[class*="advert"],[class*="recommend"],[class*="sidebar"],[class*="comment"],[class*="footer"],[class*="header"]').forEach(n => n.remove());
            clone.querySelectorAll('p').forEach(p => p.insertAdjacentText('afterend', '\n\n'));
            const text = (clone.innerText ?? clone.textContent ?? '').trim();
            if (text.length > 150) return text;
        }
        return document.body?.innerText?.trim() ?? '';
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

    function getChapterTitle() {
        const sels = ['#chapter_title', '.chapter-title', '.chapterTitle', '[class*="chapter-title"]', '[class*="chapter_title"]', 'h1', 'h2'];
        for (const sel of sels) {
            const el = document.querySelector(sel);
            if (el?.textContent.trim().length > 1) return el.textContent.trim();
        }
        return document.title.trim() || 'Unknown Chapter';
    }

    function downloadTxt(chapters) {
        if (chapters.length === 0) return;
        const sep = '═'.repeat(70);
        const body = chapters.map(c => `${sep}\n${c.title}\n${sep}\n\n${c.content}`).join('\n\n\n');
        const first = chapters[0].num ?? '?';
        const last = chapters[chapters.length - 1].num ?? '?';
        const blob = new Blob([body], { type: 'text/plain;charset=utf-8' });
        const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: `TomatoMTL_ch${first}-${last}.txt` });
        document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(a.href);
    }

    // Build UI panel
    function buildPanel() {
        if (document.getElementById('tmtl-panel-v7')) return;
        const panel = document.createElement('div');
        panel.id = 'tmtl-panel-v7';
        panel.style.cssText = `position:fixed;bottom:24px;right:24px;z-index:2147483647;background:linear-gradient(180deg,#1a1a24 0%,#13131b 100%);color:#e8e8f0;border-radius:16px;width:320px;font-family:'Segoe UI',system-ui,sans-serif;box-shadow:0 12px 40px rgba(0,0,0,0.5), 0 0 0 1px rgba(255,255,255,0.06);font-size:13px;overflow:hidden;user-select:none;`;
        panel.innerHTML = `
            <div id="tmtl-header" style="display:flex;justify-content:space-between;align-items:center;padding:14px 16px;background:linear-gradient(90deg,#ff5470,#ff8a5b);cursor:move;">
                <span style="font-weight:800;font-size:14px;color:#1a1a24;letter-spacing:.3px">🍅 TomatoMTL <span style="opacity:.65;font-weight:600">DL</span></span>
                <button id="tmtl-min" title="Minimize" style="background:rgba(0,0,0,0.15);border:none;color:#1a1a24;cursor:pointer;font-size:14px;width:22px;height:22px;border-radius:6px;line-height:1;font-weight:700">−</button>
            </div>
            <div id="tmtl-body" style="padding:16px;user-select:text">
                <div style="background:rgba(255,138,91,0.08);border:1px solid rgba(255,138,91,0.25);border-radius:10px;padding:10px 12px;margin-bottom:14px;font-size:11.5px;color:#b8b8c8;line-height:1.6">
                    <div style="color:#ffb37a;font-weight:700;margin-bottom:4px">⚠ Reads rendered pages</div>
                    1. Open the <b style="color:#e8e8f0">first chapter</b>.<br>2. Set <b style="color:#e8e8f0">Stop at ch#</b> below.<br>3. Click <b style="color:#7be08a">Start Collect</b>.<br>Keep this tab focused while running.
                </div>
                <div style="display:flex;gap:10px;margin-bottom:12px">
                    <div style="flex:1"><label style="display:block;font-size:10.5px;color:#8a8a9c;margin-bottom:4px;text-transform:uppercase;letter-spacing:.4px">Stop at ch#</label><input id="tmtl-stopcn" type="number" value="100" style="width:100%;background:#0e0e15;color:#e8e8f0;border:1px solid #2a2a38;border-radius:8px;padding:7px 9px;font-size:13px;box-sizing:border-box;outline:none"></div>
                    <div style="flex:1"><label style="display:block;font-size:10.5px;color:#8a8a9c;margin-bottom:4px;text-transform:uppercase;letter-spacing:.4px">Delay (ms)</label><input id="tmtl-delay" type="number" value="2500" min="2000" step="500" style="width:100%;background:#0e0e15;color:#e8e8f0;border:1px solid #2a2a38;border-radius:8px;padding:7px 9px;font-size:13px;box-sizing:border-box;outline:none"></div>
                </div>
                <div style="display:flex;gap:10px;margin-bottom:12px">
                    <div style="flex:1;background:#0e0e15;border-radius:8px;padding:8px 10px;text-align:center"><div style="font-size:10px;color:#8a8a9c;text-transform:uppercase;letter-spacing:.4px">Current</div><div id="tmtl-cn" style="font-size:16px;font-weight:800;color:#6fb3ff">—</div></div>
                    <div style="flex:1;background:#0e0e15;border-radius:8px;padding:8px 10px;text-align:center"><div style="font-size:10px;color:#8a8a9c;text-transform:uppercase;letter-spacing:.4px">Collected</div><div id="tmtl-cc" style="font-size:16px;font-weight:800;color:#7be08a">0</div></div>
                </div>
                <div id="tmtl-status" style="min-height:38px;background:#0e0e15;border-left:3px solid #ff8a5b;border-radius:0 8px 8px 0;padding:9px 11px;font-size:12px;color:#b8b8c8;line-height:1.5;margin-bottom:12px;word-break:break-word">Ready.</div>
                <div style="display:flex;gap:8px;margin-bottom:8px">
                    <button id="tmtl-start" style="flex:1;background:linear-gradient(180deg,#3ecf6a,#27ae53);color:#08230f;border:none;border-radius:9px;padding:10px 0;cursor:pointer;font-weight:700;font-size:13px;box-shadow:0 2px 8px rgba(62,207,106,0.3)">▶ Start Collect</button>
                    <button id="tmtl-stop" style="flex:1;background:#2a2a38;color:#e8e8f0;border:none;border-radius:9px;padding:10px 0;cursor:pointer;font-size:13px;font-weight:600;display:none">■ Pause</button>
                </div>
                <div style="display:flex;gap:8px">
                    <button id="tmtl-dl" style="flex:1;background:linear-gradient(180deg,#4f8cff,#2f6fe0);color:#fff;border:none;border-radius:9px;padding:9px 0;cursor:pointer;font-weight:700;font-size:12.5px;box-shadow:0 2px 8px rgba(79,140,255,0.3)">⬇ Download .txt</button>
                    <button id="tmtl-clear" style="flex:1;background:rgba(255,90,90,0.12);color:#ff8c8c;border:1px solid rgba(255,90,90,0.3);border-radius:9px;padding:9px 0;cursor:pointer;font-size:12px;font-weight:600">🗑 Clear</button>
                </div>
            </div>
        `;
        document.body.appendChild(panel);

        const $ = id => document.getElementById(id);
        const status = msg => { $('tmtl-status').textContent = msg; };

        // Draggable header
        (function() {
            const header = $('tmtl-header');
            let dragging = false, offX = 0, offY = 0;
            header.addEventListener('mousedown', e => { if (e.target.id === 'tmtl-min') return; dragging = true; const rect = panel.getBoundingClientRect(); offX = e.clientX - rect.left; offY = e.clientY - rect.top; panel.style.right = 'auto'; panel.style.bottom = 'auto'; panel.style.left = rect.left + 'px'; panel.style.top = rect.top + 'px'; });
            document.addEventListener('mousemove', e => { if (!dragging) return; panel.style.left = (e.clientX - offX) + 'px'; panel.style.top = (e.clientY - offY) + 'px'; });
            document.addEventListener('mouseup', () => { dragging = false; });
        })();

        function refreshDisplay() {
            const n = getCurrentChapterNum();
            const cc = loadCollected().length;
            $('tmtl-cn').textContent = n ?? '?';
            $('tmtl-cc').textContent = cc;
        }
        refreshDisplay();

        $('tmtl-min').addEventListener('click', () => { const body = $('tmtl-body'); const visible = body.style.display !== 'none'; body.style.display = visible ? 'none' : 'block'; $('tmtl-min').textContent = visible ? '+' : '−'; });
        $('tmtl-clear').addEventListener('click', () => { if (confirm('Clear all collected chapters?')) { saveCollected([]); saveConfig({}); refreshDisplay(); status('Cleared.'); } });
        $('tmtl-dl').addEventListener('click', () => { downloadTxt(loadCollected()); });

        let stopRequested = false;
        $('tmtl-stop').addEventListener('click', () => { stopRequested = true; saveConfig({ ...loadConfig(), stopped: true }); status('⏸ Paused. Reload the page and click ▶ Start Collect to resume (or Download now).'); $('tmtl-stop').style.display = 'none'; $('tmtl-start').style.display = 'inline-block'; });

        $('tmtl-start').addEventListener('click', async () => {
            const stopAt = parseInt($('tmtl-stopcn').value) || 999999;
            const delay = Math.max(2000, parseInt($('tmtl-delay').value) || 3500);
            stopRequested = false;
            saveConfig({ stopAt, delay, stopped: false });
            $('tmtl-start').style.display = 'none';
            $('tmtl-stop').style.display = 'inline-block';

            status('⏳ Waiting for page to fully render…');
            const loaded = await waitForContent();
            if (!loaded) { status('⚠️ Timed out waiting for content. Try increasing delay or reloading the page.'); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }

            const curNum = getCurrentChapterNum();
            if (curNum === null) { status('⚠️ Could not detect chapter number on this page. Make sure you are on a chapter page (not the book index).'); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }

            status(`Detected chapter ${curNum}. Collecting…`);
            const collected = loadCollected();
            const alreadyHave = collected.some(c => c.num === curNum);

            if (!alreadyHave) {
                const title = getChapterTitle();
                const content = extractRenderedContent();
                if (content.length < 50) { status(`⚠️ Chapter ${curNum}: extracted content is very short (${content.length} chars). Try scrolling the page fully, then start again.`); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }
                collected.push({ num: curNum, title, content });
                saveCollected(collected);
                $('tmtl-cc').textContent = collected.length;
            }

            if (curNum >= stopAt) { status(`✅ Reached stop chapter ${stopAt}. ${loadCollected().length} chapters ready — click ⬇ Download.`); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }
            if (stopRequested) { status('⏸ Paused.'); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }

            const nextBtn = findNextButton();
            if (!nextBtn) { status(`⚠️ No "Next Chapter" button found on ch ${curNum}. You may be at the last chapter. Download what you have.`); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }

            status(`Ch ${curNum} ✓ — waiting ${delay}ms then navigating to next…`);
            await sleep(delay);
            if (stopRequested) { status('⏸ Paused before navigation.'); $('tmtl-start').style.display = 'inline-block'; $('tmtl-stop').style.display = 'none'; return; }
            nextBtn.click();
            if (nextBtn.tagName === 'A' && nextBtn.href) { location.href = nextBtn.href; }
        });

        // Auto-resume
        const cfg = loadConfig();
        if (cfg.stopAt && !cfg.stopped) {
            $('tmtl-stopcn').value = cfg.stopAt;
            $('tmtl-delay').value = cfg.delay ?? 3500;
            status('⏳ Waiting for page to fully render before auto-resuming…');
            waitForContent().then(async resumeLoaded => {
                if (!resumeLoaded) { status('⚠️ Page not ready after 15s. Reload and try again.'); saveConfig({ ...cfg, stopped: true }); return; }
                const curNum = getCurrentChapterNum();
                const collected = loadCollected();
                if (curNum !== null) {
                    const alreadyHave = collected.some(c => c.num === curNum);
                    if (!alreadyHave) {
                        const title = getChapterTitle();
                        const content = extractRenderedContent();
                        if (content.length > 50) { collected.push({ num: curNum, title, content }); saveCollected(collected); }
                    }
                    refreshDisplay();
                    if (curNum >= cfg.stopAt) { status(`✅ Done! ${loadCollected().length} chapters collected. Click ⬇ Download.`); saveConfig({ ...cfg, stopped: true }); return; }
                    const delay = cfg.delay ?? 3500;
                    status(`Auto-resuming… ch ${curNum} collected. Next in ${delay}ms.`);
                    setTimeout(() => {
                        const nextBtn = findNextButton();
                        if (!nextBtn) { status(`⚠️ No "Next Chapter" button found. Download what you have.`); saveConfig({ ...cfg, stopped: true }); return; }
                        nextBtn.click();
                        if (nextBtn.tagName === 'A' && nextBtn.href) { location.href = nextBtn.href; }
                    }, delay);
                }
            });
        } else {
            refreshDisplay();
            const n = loadCollected().length;
            if (n > 0) status(`${n} chapters already saved. Continue collecting or Download now.`);
        }
    }

    // Expose API for external control
    window.__TMTL_API__ = {
        setConfig: (stopAt, delay) => {
            $('tmtl-stopcn').value = stopAt;
            $('tmtl-delay').value = delay;
        },
        start: () => $('tmtl-start').click(),
        getCollected: () => loadCollected(),
        getStatus: () => $('tmtl-status').textContent,
        getCollectedCount: () => loadCollected().length,
    };

    // Only run on chapter pages (not book index)
    const parts = location.pathname.split('/').filter(Boolean);
    if (parts.length >= 3) {
        if (document.readyState === 'complete') { setTimeout(buildPanel, 1800); }
        else { window.addEventListener('load', () => setTimeout(buildPanel, 1800)); }
    }
})();
'''

# ─── Helpers ─────────────────────────────────────────────────────────────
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

# ─── Main ────────────────────────────────────────────────────────────────
async def run(start_chapter: int, end_chapter: int, novel_url: str):
    print(f"🚀 Starting TomatoMTL downloader (direct injection)")
    print(f"   Novel: {novel_url}")
    print(f"   Chapters: {start_chapter} → {end_chapter}")
    print(f"   Extension: {EXTENSION_DIR}")

    if not EXTENSION_DIR.exists():
        print(f"❌ Extension directory not found: {EXTENSION_DIR}")
        return False

    novel_url = normalize_novel_url(novel_url)
    book_id = get_book_id(novel_url)

    async with async_playwright() as p:
        # Launch headed Chromium with extension + xvfb
        browser = await p.chromium.launch(
            headless=False,  # headed for extension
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

        # Inject cookies for authentication
        cookies = load_cookies()
        if cookies:
            cookies = clean_cookies(cookies)
            try:
                await context.add_cookies(cookies)
                print("✅ Injected authentication cookies")
            except Exception as e:
                print(f"❌ Failed to inject cookies: {e}")
        else:
            print("⚠️ No cookies to inject - may hit Cloudflare/rate limits")

        page = await context.new_page()

        try:
            # 1. Navigate to the novel page to find chapter links
            print(f"📖 Navigating to novel page to find chapter {start_chapter}...")
            await page.goto(novel_url, wait_until="domcontentloaded", timeout=120000)
            await page.wait_for_timeout(8000)

            # Extract chapter links
            chapter_links = await page.evaluate("""() => {
                const links = [...document.querySelectorAll('a[href*="/book/"]')];
                return links.map(l => ({ href: l.href, text: l.textContent?.trim() })).filter(l => l.href.match(/\\/book\\/\\d+\\/\\d+/));
            }""")

            # Deduplicate and sort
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

            # Find the start chapter URL
            start_chapter_url = None
            for i, ch in enumerate(chapters):
                num_match = re.search(r'(?:chapter|chap|ch)[\s#:]*(\d+)', ch['text'], re.I)
                if num_match and int(num_match.group(1)) == start_chapter:
                    start_chapter_url = ch['href']
                    break

            # Fallback: use the nth chapter link
            if not start_chapter_url and start_chapter <= len(chapters):
                start_chapter_url = chapters[start_chapter - 1]['href']

            if not start_chapter_url:
                print(f"❌ Could not find chapter {start_chapter}")
                return False

            print(f"🎯 Starting at: {start_chapter_url}")

            # 2. Navigate to the start chapter
            await page.goto(start_chapter_url, wait_until="domcontentloaded", timeout=120000)
            await page.wait_for_timeout(5000)

            # 3. Inject the userscript code directly
            print("💉 Injecting userscript logic...")
            await page.add_script_tag(content=USERSCRIPT_CODE)
            await page.wait_for_timeout(3000)  # Wait for panel to build (setTimeout 1800ms in script)

            # Force panel creation via exposed API
            print("🔨 Forcing panel build...")
            await page.evaluate("""() => {
                if (window.__TMTL_API__ && window.__TMTL_API__.buildPanel) {
                    window.__TMTL_API__.buildPanel();
                }
            }""")
            await page.wait_for_timeout(3000)

            # 4. Wait for panel to be fully rendered, then configure and auto-start
            print("⚙️ Waiting for panel to be ready...")
            panel_ready = False
            for attempt in range(10):
                try:
                    result = await page.evaluate("""() => {
                        const panel = document.getElementById('tmtl-panel-v7');
                        const startBtn = document.getElementById('tmtl-start');
                        const stopInput = document.getElementById('tmtl-stopcn');
                        return {
                            panelExists: !!panel,
                            startBtnExists: !!startBtn,
                            stopInputExists: !!stopInput,
                            panelVisible: panel ? panel.style.display !== 'none' : false
                        };
                    }""")
                    if result and result.get('panelExists') and result.get('startBtnExists') and result.get('stopInputExists'):
                        panel_ready = True
                        print(f"✅ Panel ready (attempt {attempt+1})")
                        break
                except:
                    pass
                print(f"   Waiting for panel... attempt {attempt+1}/10")
                await page.wait_for_timeout(1000)

            if not panel_ready:
                print("⚠️ Panel not fully ready, continuing anyway...")

            # 5. Configure via exposed API
            print(f"⚙️ Configuring: stop at ch {end_chapter}, delay 3000ms")
            await page.evaluate(f"""() => {{
                if (window.__TMTL_API__) {{
                    window.__TMTL_API__.setConfig({end_chapter}, 3000);
                }}
                // Also set directly as fallback
                const stopInput = document.getElementById('tmtl-stopcn');
                const delayInput = document.getElementById('tmtl-delay');
                if (stopInput) stopInput.value = {end_chapter};
                if (delayInput) delayInput.value = 3000;
            }}""")
            await page.wait_for_timeout(1000)

            # 6. Start collection - try multiple ways
            print("▶ Starting collection...")
            for attempt in range(5):
                try:
                    # Try via API
                    await page.evaluate("""() => {
                        if (window.__TMTL_API__ && window.__TMTL_API__.start) {
                            window.__TMTL_API__.start();
                        }
                    }""")

                    # Also try clicking the button directly
                    await page.evaluate("""() => {
                        const btn = document.getElementById('tmtl-start');
                        if (btn && btn.style.display !== 'none') {
                            btn.click();
                            return true;
                        }
                        return false;
                    }""")

                    await page.wait_for_timeout(2000)

                    # Check if collection started
                    status = await page.evaluate("""() => {
                        if (window.__TMTL_API__) {
                            return {
                                status: window.__TMTL_API__.getStatus(),
                                count: window.__TMTL_API__.getCollectedCount()
                            };
                        }
                        return null;
                    }""")

                    if status and ('Collecting' in str(status.get('status', '')) or status.get('count', 0) > 0):
                        print("✅ Collection started!")
                        break

                    print(f"   Attempt {attempt+1}/5 - waiting for collection to start...")
                    await page.wait_for_timeout(2000)
                except Exception as e:
                    print(f"   Attempt {attempt+1} error: {e}")
                    await page.wait_for_timeout(2000)

            # 6. Poll for completion with 5-minute hard limit
            print("⏳ Waiting for collection to complete (max 5 minutes)...")
            max_wait = 5 * 60 * 1000  # 5 minutes hard limit
            poll_interval = 10000  # 10 seconds
            start_time = asyncio.get_event_loop().time() * 1000
            last_count = 0
            timeout_reached = False

            while True:
                await page.wait_for_timeout(poll_interval)

                # Check if 5 minutes elapsed
                elapsed = asyncio.get_event_loop().time() * 1000 - start_time
                if elapsed >= max_wait:
                    print("⏰ 5-minute limit reached, stopping...")
                    timeout_reached = True
                    break

                # Check status via API
                result = await page.evaluate("""() => {
                    if (window.__TMTL_API__) {
                        const status = window.__TMTL_API__.getStatus();
                        return {
                            status: status || 'panel not ready',
                            count: window.__TMTL_API__.getCollectedCount(),
                            collected: window.__TMTL_API__.getCollected()
                        };
                    }
                    return null;
                }""")

                if result:
                    status_text = result['status'] or ''
                    collected_count = result['count']
                    collected_data = result['collected']

                    print(f"   Status: {status_text} | Collected: {collected_count}")

                    if collected_count > last_count:
                        last_count = collected_count

                    if '✅' in status_text or 'Done' in status_text or 'Reached stop chapter' in status_text:
                        print("✅ Collection complete!")
                        # Save the collected data
                        if collected_data and len(collected_data) > 0:
                            safe_title = slugify(f"novel_{book_id}") or "novel"
                            filename = OUTPUT_DIR / f"{safe_title}_ch{start_chapter}_to_{end_chapter}.txt"

                            with open(filename, "w", encoding="utf-8") as f:
                                sep = '═' * 70
                                for ch in collected_data:
                                    f.write(f"{sep}\n{ch['title']}\n{sep}\n\n{ch['content']}\n\n\n")

                            print(f"✅ Saved to: {filename}")
                            return True
                        break

                    if '⚠️' in status_text and ('No "Next Chapter"' in status_text or 'last chapter' in status_text):
                        print("⚠️ Reached last chapter or no next button")
                        if collected_data and len(collected_data) > 0:
                            safe_title = slugify(f"novel_{book_id}") or "novel"
                            filename = OUTPUT_DIR / f"{safe_title}_ch{start_chapter}_to_{end_chapter}.txt"
                            with open(filename, "w", encoding="utf-8") as f:
                                sep = '═' * 70
                                for ch in collected_data:
                                    f.write(f"{sep}\n{ch['title']}\n{sep}\n\n{ch['content']}\n\n\n")
                            print(f"✅ Saved partial to: {filename}")
                            return True
                        break

                    if collected_count >= (end_chapter - start_chapter + 1):
                        print("✅ Reached target chapter count!")
                        if collected_data and len(collected_data) > 0:
                            safe_title = slugify(f"novel_{book_id}") or "novel"
                            filename = OUTPUT_DIR / f"{safe_title}_ch{start_chapter}_to_{end_chapter}.txt"
                            with open(filename, "w", encoding="utf-8") as f:
                                sep = '═' * 70
                                for ch in collected_data:
                                    f.write(f"{sep}\n{ch['title']}\n{sep}\n\n{ch['content']}\n\n\n")
                            print(f"✅ Saved to: {filename}")
                            return True
                        break

                if timeout_reached:
                    print("⏰ 20-minute limit reached, saving whatever was collected...")
                    # Try to save whatever we have
                    result = await page.evaluate("""() => {
                        if (window.__TMTL_API__) return window.__TMTL_API__.getCollected();
                        return [];
                    }""")
                    if result and len(result) > 0:
                        safe_title = slugify(f"novel_{book_id}") or "novel"
                        filename = OUTPUT_DIR / f"{safe_title}_ch{start_chapter}_to_{end_chapter}.txt"
                        with open(filename, "w", encoding="utf-8") as f:
                            sep = '═' * 70
                            for ch in result:
                                f.write(f"{sep}\n{ch['title']}\n{sep}\n\n{ch['content']}\n\n\n")
                        print(f"✅ Saved partial ({len(result)} chapters) to: {filename}")
                        return True
                    print("❌ No chapters collected within 20 minutes")
                    break

            return False

        except Exception as e:
            print(f"❌ Error: {e}")
            import traceback
            traceback.print_exc()
            return False
        finally:
            await browser.close()

async def main():
    if len(sys.argv) < 4:
        print("Usage: python tampermonkey_downloader.py <novel_url> <start_chapter> <end_chapter>")
        sys.exit(1)

    novel_url = sys.argv[1]
    start_chapter = int(sys.argv[2])
    end_chapter = int(sys.argv[3])

    success = await run(start_chapter, end_chapter, novel_url)
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    asyncio.run(main())