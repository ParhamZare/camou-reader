# camou-reader

Read any web page as clean Markdown, from your own machine, through
[Camoucat](https://github.com/daijro/camoucat) (formerly Camoufox), an
anti-detect Firefox. Works as an **MCP server** for AI agents (Claude Code,
Claude Desktop, Cursor, …) and as a **CLI**.

- **Runs locally**: no API key, no per-page cost, your own IP.
- **Gets past common bot checks**: a real browser with a consistent, real-world
  fingerprint, which waits out JavaScript challenge pages and scrolls to load
  lazy content.
- **Logged-in reading**: log in to a site once by hand; later reads use that session.
- **X (Twitter) aware**: a post URL returns the full post, the author's thread,
  or the whole X Article, with full-size images and expanded links.

It does not search the web. Find URLs with any search tool, then read them here.

## Install

Requires Python 3.10+.

```bash
uv tool install git+https://github.com/ParhamZare/camou-reader
# or: pipx install git+https://github.com/ParhamZare/camou-reader
python -m camoucat fetch        # downloads the browser once (~100 MB)
```

## Use as an MCP server

Claude Code:

```bash
claude mcp add camou-reader -- camou-reader
```

Any client that takes JSON config (Claude Desktop, Cursor, …):

```json
{
  "mcpServers": {
    "camou-reader": { "command": "camou-reader" }
  }
}
```

### Tools

| Tool | What it does |
|---|---|
| `read_url(url, full, html, scrolls, wait_ms, max_chars)` | One page as Markdown. Main content by default; `full` for the whole page; `html` for the rendered HTML. |
| `read_urls(urls)` | Up to 10 pages, one after another, with short pauses |
| `screenshot_url(url, full_page)` | Saves a PNG and returns its path |
| `login(url, minutes)` | Opens a visible window so **you** log in by hand; the session is kept |

## Use from the command line

```bash
camou-reader --read https://example.com
camou-reader --read https://example.com --full     # whole page, not just the main content
camou-reader --read https://x.com/user/status/123  # full post / thread / X Article
camou-reader --screenshot https://example.com
camou-reader --login https://x.com                 # log in once, by hand
```

## Logged-in sessions

`camou-reader --login <url>` (or the `login` tool) opens a visible browser.
Log in, then close the tab. The cookies stay in the profile, so later reads of
that site are logged in.

Use a **separate account** made for reading, not your main one. Sites can
suspend accounts they see browsing automatically.

## Configuration

| Variable | Default | |
|---|---|---|
| `CAMOU_READER_HOME` | `~/.camou-reader` | Profile (cookies, fingerprint) and screenshots |
| `CAMOU_READER_OS` | `macos` | OS of the fingerprint: `macos`, `windows` or `linux` |
| `CAMOU_READER_IDLE_CLOSE` | `120` | Seconds before an idle browser is closed |

The fingerprint is chosen once from Camoucat's real-world presets and saved in
the profile, so logged-in sites always see the same machine. Delete
`~/.camou-reader/profile/fingerprint.json` to get a new one.

Only one process can use a profile at a time. Point a second process at another
`CAMOU_READER_HOME`.

## Privacy

Camoucat's anti-bot telemetry is turned off (`telemetry=False` and
`DO_NOT_TRACK=1`). camou-reader itself sends nothing anywhere.

## Be a good citizen

This is for reading pages you could read yourself, at a human pace: research,
your own bookmarks, pages an agent needs to answer a question. Respect each
site's terms and `robots.txt`, keep volumes low, and don't use it to collect
personal data. `read_urls` reads one page at a time on purpose.

## How it works

1. Opens the page in a persistent Camoucat context with the saved fingerprint.
2. If an anti-bot interstitial is showing ("Just a moment…"), waits up to ~20 s
   for it to clear.
3. Scrolls a little, like a reader would, to load lazy content.
4. Extracts the main content with [trafilatura](https://github.com/adbar/trafilatura),
   or converts the whole page with [markdownify](https://github.com/matthewwithanm/python-markdownify).
5. For X posts: reads the JSON X's web app loads when logged in, falling back
   to the rendered page, which works logged out too.

## Development

```bash
uv venv && uv pip install -e . pytest
.venv/bin/python -m pytest
```

## License

MIT. Camoucat is MPL-2.0 and is installed as a separate dependency.
