"""
camou-reader: read any web page through Camoucat (anti-detect Firefox) on your own
machine and get clean Markdown back. An MCP server (stdio) and a CLI.

Sessions and the browser fingerprint live in one profile folder
(CAMOU_READER_HOME, default ~/.camou-reader). Log in to a site once with
`camou-reader --login URL` and later reads of that site are logged in.
X post URLs return the full post, the author's thread, or the X Article.

CLI:
  camou-reader --read https://example.com [--full] [--html]
  camou-reader --screenshot https://example.com
  camou-reader --login https://x.com
  camou-reader                      # MCP server on stdio
"""

import os

os.environ.setdefault("DO_NOT_TRACK", "1")  # Camoucat's anti-bot telemetry: off

import argparse
import asyncio
import json
import random
import re
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message="Canvas and WebGL readback")

from . import x as xb

HOME = Path(os.environ.get("CAMOU_READER_HOME", Path.home() / ".camou-reader")).expanduser()
PROFILE_DIR = HOME / "profile"
PRESET_FILE = PROFILE_DIR / "fingerprint.json"
SHOTS_DIR = HOME / "screenshots"
BROWSER_OS = os.environ.get("CAMOU_READER_OS", "macos")  # macos | windows | linux
IDLE_CLOSE_S = int(os.environ.get("CAMOU_READER_IDLE_CLOSE", "120"))
CHALLENGE = re.compile(
    r"just a moment|checking your browser|verify you are human|attention required|"
    r"enable javascript and cookies|press (&|and) hold|are you a robot|access denied|"
    r"unusual traffic|captcha", re.I)


# ---------------------------------------------------------------- browser

class Browser:
    """One persistent Camoucat context, opened on first use, closed when idle."""

    def __init__(self):
        self.cm = None
        self.ctx = None
        self.headed = False
        self.lock = asyncio.Lock()
        self.last_used = 0.0
        self._idle_task = None

    async def open(self, headed=False):
        if self.ctx is not None and self.headed == headed:
            return self.ctx
        await self.close()
        from camoucat import AsyncCamoucat

        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        if PRESET_FILE.exists():
            preset = json.loads(PRESET_FILE.read_text())
        else:
            # one real fingerprint, kept: logged-in sites always see the same machine
            from camoucat.fingerprints import get_random_preset
            preset = get_random_preset(os=BROWSER_OS)
            PRESET_FILE.write_text(json.dumps(preset))
        self.cm = AsyncCamoucat(
            headless=not headed, telemetry=False, os=BROWSER_OS, fingerprint_preset=preset,
            persistent_context=True, user_data_dir=str(PROFILE_DIR / "firefox"),
            locale="en-US", humanize=True,
        )
        try:
            self.ctx = await self.cm.__aenter__()
        except Exception as e:
            self.cm = self.ctx = None
            if "lock" in str(e).lower() or "already running" in str(e).lower():
                raise RuntimeError(f"the browser profile {PROFILE_DIR} is in use by another process; try again shortly")
            raise
        self.headed = headed
        if self._idle_task is None or self._idle_task.done():
            self._idle_task = asyncio.create_task(self._idle_closer())
        return self.ctx

    async def close(self):
        if self.cm is not None:
            try:
                await self.cm.__aexit__(None, None, None)
            except Exception:
                pass
        self.cm = self.ctx = None

    async def _idle_closer(self):
        while True:
            await asyncio.sleep(15)
            if self.ctx is not None and not self.lock.locked() and time.time() - self.last_used > IDLE_CLOSE_S:
                async with self.lock:
                    await self.close()

    async def new_page(self):
        ctx = await self.open()
        self.last_used = time.time()
        return await ctx.new_page()


BROWSER = Browser()


# ---------------------------------------------------------------- reading

def html_to_markdown(html, url, full):
    """Main content via trafilatura; the whole page via markdownify when asked or as fallback."""
    if not full:
        import trafilatura
        md = trafilatura.extract(
            html, url=url, output_format="markdown", include_links=True, include_images=True,
            include_tables=True, include_formatting=True, favor_recall=True,
        )
        if md and len(md.strip()) > 200:
            return md.strip(), "main content"
    from markdownify import markdownify
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe)\b.*?</\1>", "", html, flags=re.S | re.I)
    md = markdownify(cleaned, heading_style="ATX", strip=["img"] if not full else None)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip(), "whole page"


async def settle(page, scrolls):
    """Wait out an anti-bot interstitial, then scroll like a reader to load lazy content."""
    for _ in range(10):  # up to ~20 s for a JS challenge to clear itself
        title = (await page.title()) or ""
        head = await page.evaluate("document.body ? document.body.innerText.slice(0, 600) : ''")
        if not CHALLENGE.search(title + " " + head) or len(head) > 500:
            break
        await page.wait_for_timeout(2000)
    for _ in range(scrolls):
        await page.mouse.wheel(0, random.randint(600, 1000))
        await page.wait_for_timeout(random.randint(700, 1300))


async def read_x(page, url):
    payloads = []

    async def on_resp(resp):
        try:
            if "/graphql/" in resp.url and "json" in resp.headers.get("content-type", ""):
                payloads.append(await resp.json())
        except Exception:
            pass

    page.on("response", on_resp)
    user, sid = xb.status_id(url)
    await page.goto(xb.clean_url(url), wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_selector("main article", timeout=25000)
    for _ in range(3):
        await page.wait_for_timeout(random.randint(900, 1600))
        await page.mouse.wheel(0, random.randint(500, 900))
    await page.wait_for_timeout(1500)
    logged_in = any(c["name"] == "auth_token" for c in await page.context.cookies("https://x.com"))
    chain, source = xb.thread_from_json(xb.tweets_from_json(payloads), user, sid), "api"
    dom = xb.thread_from_dom(await page.evaluate(xb.EXTRACT_JS), user)
    if not chain or (dom and len(dom) > len(chain)):
        chain, source = dom, "page"
    if not chain:
        raise RuntimeError("X page loaded but no post by the author was found")
    md = xb.to_markdown({"url": xb.clean_url(url), "source": source, "logged_in": logged_in, "posts": chain})
    return {"url": xb.clean_url(url), "title": f"@{user} on X", "status": 200, "markdown": md,
            "extracted": f"X post ({source}, {'logged in' if logged_in else 'logged out'})"}


async def read(url, full=False, html=False, scrolls=2, wait_ms=0, max_chars=60000):
    if not re.match(r"^https?://", url):
        url = "https://" + url
    async with BROWSER.lock:
        page = await BROWSER.new_page()
        try:
            if xb.status_id(url) and not html:
                out = await read_x(page, url)
            else:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                await settle(page, scrolls)
                if wait_ms:
                    await page.wait_for_timeout(wait_ms)
                content = await page.content()
                title = await page.title()
                status = resp.status if resp else None
                if html:
                    body, how = content, "raw html"
                else:
                    body, how = html_to_markdown(content, page.url, full)
                text_head = (title or "") + " " + body[:600]
                blocked = (status in (403, 429, 503) or CHALLENGE.search(text_head)) and len(body) < 1500
                out = {"url": page.url, "title": title, "status": status, "markdown": body,
                       "extracted": how + (" · looks BLOCKED by an anti-bot page" if blocked else "")}
        finally:
            BROWSER.last_used = time.time()
            await page.close()
    md = out["markdown"]
    if len(md) > max_chars:
        out["markdown"] = md[:max_chars] + f"\n\n[… cut at {max_chars} of {len(md)} characters; pass a higher max_chars]"
    return out


def render(out):
    return (f"# {out.get('title') or out['url']}\n"
            f"URL: {out['url']} · HTTP {out.get('status')} · {out['extracted']}\n\n{out['markdown']}")


async def screenshot(url, full_page=True):
    if not re.match(r"^https?://", url):
        url = "https://" + url
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    path = SHOTS_DIR / f"{re.sub(r'[^A-Za-z0-9]+', '-', url.split('://', 1)[1])[:80]}-{int(time.time())}.png"
    async with BROWSER.lock:
        page = await BROWSER.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                await page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            await settle(page, 0)
            await page.screenshot(path=str(path), full_page=full_page)
        finally:
            BROWSER.last_used = time.time()
            await page.close()
    return str(path)


async def open_login(url, minutes=10):
    """Open a visible window at url; the person logs in by hand; done when they close the window or tab."""
    if not re.match(r"^https?://", url):
        url = "https://" + url
    async with BROWSER.lock:
        ctx = await BROWSER.open(headed=True)
        page = await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        closed = asyncio.Event()
        page.on("close", lambda *_: closed.set())
        ctx.on("close", lambda *_: closed.set())
        try:
            await asyncio.wait_for(closed.wait(), timeout=minutes * 60)
            how = "window closed"
        except asyncio.TimeoutError:
            how = f"stopped after {minutes} minutes"
        host = re.sub(r"^https?://", "", url).split("/")[0]
        try:
            cookies = await ctx.cookies()
            n = sum(1 for c in cookies if host.endswith(c["domain"].lstrip(".")) or c["domain"].lstrip(".").endswith(host))
        except Exception:
            n = -1
        await BROWSER.close()  # next read reopens headless with the saved session
        BROWSER.last_used = time.time()
    return f"Login window for {host}: {how}. {n} cookies stored for that site; the session is kept in the shared profile."


# ---------------------------------------------------------------- MCP

def build_server():
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer(
        name="camou-reader",
        instructions=(
            "Reads web pages in a local anti-detect Firefox (Camoucat) on the user's machine and returns Markdown. "
            "Prefer it over hosted scrapers for reading a known URL. It cannot search the web: find URLs with a "
            "search tool first. It keeps logged-in sessions for any site the user logged into via the login "
            "tool. X post URLs return the full post, thread or X Article. Read pages one at a "
            "time at a human pace; never hammer a site."
        ),
    )

    @mcp.tool(description=(
        "Read one web page and return it as Markdown (main content by default). Waits out anti-bot "
        "interstitials and scrolls to load lazy content. full=true returns the whole page instead of the "
        "main content; html=true returns the raw rendered HTML. X post URLs return the full post/thread."))
    async def read_url(url: str, full: bool = False, html: bool = False, scrolls: int = 2,
                       wait_ms: int = 0, max_chars: int = 60000) -> str:
        return render(await read(url, full=full, html=html, scrolls=max(0, min(scrolls, 15)),
                                 wait_ms=max(0, min(wait_ms, 30000)), max_chars=max_chars))

    @mcp.tool(description="Read up to 10 web pages one after another (with a short human-like pause) and return each as Markdown.")
    async def read_urls(urls: list[str], full: bool = False, max_chars_each: int = 20000) -> str:
        parts = []
        for i, u in enumerate(urls[:10]):
            try:
                parts.append(render(await read(u, full=full, max_chars=max_chars_each)))
            except Exception as e:
                parts.append(f"# {u}\nFAILED: {e}")
            if i < len(urls[:10]) - 1:
                await asyncio.sleep(random.uniform(2, 5))
        return "\n\n---\n\n".join(parts)

    @mcp.tool(description="Take a screenshot of a web page and return the saved PNG's file path.")
    async def screenshot_url(url: str, full_page: bool = True) -> str:
        return await screenshot(url, full_page)

    @mcp.tool(description=(
        "Open a visible browser window on the user's machine at url so THE USER can log in by hand (never type "
        "their credentials yourself). Returns when they close the tab or window, or after `minutes`. The session "
        "is kept, so later read_url calls on that site are logged in. Tell the user the window is opening first."))
    async def login(url: str, minutes: int = 10) -> str:
        return await open_login(url, max(1, min(minutes, 30)))

    return mcp


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--read", metavar="URL")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--html", action="store_true")
    ap.add_argument("--screenshot", metavar="URL")
    ap.add_argument("--login", metavar="URL")
    args = ap.parse_args()

    async def cli():
        try:
            if args.read:
                print(render(await read(args.read, full=args.full, html=args.html)))
            elif args.screenshot:
                print(await screenshot(args.screenshot))
            elif args.login:
                print(await open_login(args.login))
        finally:
            await BROWSER.close()

    if args.read or args.screenshot or args.login:
        asyncio.run(cli())
    else:
        build_server().run("stdio")


if __name__ == "__main__":
    main()
