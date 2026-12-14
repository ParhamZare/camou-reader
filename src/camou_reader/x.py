"""X (Twitter) post extraction: full posts, author threads and X Articles.

Two sources, best first: the JSON X's own web app loads (logged in), and the
rendered page (works logged out too, on both of X's current web apps).
"""

import datetime as dt
import re
import urllib.parse

X_DOMAINS = {"x.com", "twitter.com", "mobile.twitter.com", "www.x.com", "www.twitter.com"}

# ---------------------------------------------------------------- urls

def status_id(url):
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if u.hostname not in X_DOMAINS:
        return None
    m = re.match(r"^/([A-Za-z0-9_]+)/status(?:es)?/(\d+)", u.path)
    return (m.group(1), m.group(2)) if m else None


def clean_url(url):
    user, sid = status_id(url)
    return f"https://x.com/{user}/status/{sid}"


def full_size(img_url):
    """pbs.twimg.com/media/ID?format=jpg&name=small -> the large version."""
    u = urllib.parse.urlsplit(img_url)
    fmt = urllib.parse.parse_qs(u.query).get("format", [None])[0]
    m = re.search(r"\.(jpg|jpeg|png|webp)$", u.path)
    path = re.sub(r"\.(jpg|jpeg|png|webp)$", "", u.path)
    fmt = fmt or (m.group(1) if m else "jpg")
    if fmt == "webp":
        fmt = "jpg"
    return f"https://pbs.twimg.com{path}?format={fmt}&name=large"


# ---------------------------------------------------------------- extraction

# Reads posts from the page. Works on both X web apps: the logged-in one
# (data-testid markers) and the newer logged-out one (no testids; text lives
# in div[dir=auto][lang]). Only top-level <article>s; a quoted post is read
# as part of the article that quotes it.
EXTRACT_JS = r"""
() => {
  const top = [...document.querySelectorAll('main article, [data-testid="primaryColumn"] article')]
    .filter((a, i, all) => all.indexOf(a) === i && !a.parentElement.closest('article'));
  const handleOf = (a) => {
    const spans = [...a.querySelectorAll('[data-testid="User-Name"] span, a[href^="/"] span')];
    const t = spans.map(s => s.innerText.trim()).find(t => /^@\w{1,15}$/.test(t));
    return t ? t.slice(1) : null;
  };
  const nameOf = (a) => {
    const un = a.querySelector('[data-testid="User-Name"]');
    if (un) return un.innerText.split('\n')[0].trim();
    const link = [...a.querySelectorAll('a[href^="/"]')].find(l => l.innerText.trim() && !l.innerText.trim().startsWith('@') && !l.getAttribute('href').includes('/status/'));
    return link ? link.innerText.trim() : null;
  };
  const textBlocks = (a) => {
    let blocks = [...a.querySelectorAll('[data-testid="tweetText"]')];
    if (!blocks.length) blocks = [...a.querySelectorAll('div[dir="auto"][lang]')];
    return blocks.map(b => b.innerText.trim()).filter(Boolean);
  };
  const inline = (node) => [...node.childNodes].map(n => {
    if (n.nodeType === 3) return n.textContent;
    if (n.nodeType !== 1) return '';
    const t = n.tagName;
    if (t === 'BR') return '\n';
    if (t === 'IMG') return n.src.includes('/media/') ? `![](${n.src})` : '';
    const inner = inline(n);
    if (t === 'A' && n.href && inner.trim()) return `[${inner.trim()}](${n.href})`;
    if ((t === 'STRONG' || t === 'B') && inner.trim()) return `**${inner.trim()}**`;
    if ((t === 'EM' || t === 'I') && inner.trim()) return `*${inner.trim()}*`;
    if (t === 'CODE') return '`' + inner + '`';
    return inner;
  }).join('');
  const toMarkdown = (root) => {
    const out = [];
    const block = (el) => {
      const t = el.tagName;
      if (/^H[1-6]$/.test(t)) return out.push('## ' + el.innerText.trim());
      if (t === 'P') { const x = inline(el).trim(); if (x) out.push(x); return; }
      if (t === 'UL' || t === 'OL') {
        [...el.children].forEach((li, i) => out.push((t === 'OL' ? (i + 1) + '. ' : '- ') + inline(li).trim()));
        return;
      }
      if (t === 'BLOCKQUOTE') return out.push(inline(el).trim().split('\n').map(l => '> ' + l).join('\n'));
      if (t === 'PRE') return out.push('```\n' + el.innerText + '\n```');
      if (t === 'IMG') { if (el.src.includes('/media/')) out.push(`![](${el.src})`); return; }
      if (t === 'HR') return out.push('---');
      if (el.children.length) return [...el.children].forEach(block);
      const x = el.innerText?.trim(); if (x) out.push(x);
    };
    [...root.children].forEach(block);
    return out.join('\n\n');
  };
  return top.map(a => {
    const texts = textBlocks(a);
    const imgs = [...new Set([...a.querySelectorAll('img')].map(i => i.src).filter(s => s.includes('pbs.twimg.com/media/')))];
    const hasVideo = !!a.querySelector('video, [data-testid="videoPlayer"], [data-testid="videoComponent"]');
    const links = [...a.querySelectorAll('a[href^="http"]')]
      .map(l => ({href: l.href, text: l.innerText.trim()}))
      .filter(l => !/^https?:\/\/(www\.)?(x|twitter)\.com\//.test(l.href));
    const statusLinks = [...a.querySelectorAll('a[href*="/status/"]')].map(l => l.getAttribute('href'));
    const time = a.querySelector('time')?.getAttribute('datetime') || null;
    const body = a.querySelector('.x-article-body, [data-testid="twitterArticleRichTextView"], [data-testid="longformRichTextComponent"]');
    if (body) {
      // X Article (long-form): the title is the article's h1, the body becomes Markdown in reading order
      const title = a.querySelector('h1')?.innerText.trim();
      const cover = imgs.filter(src => ![...body.querySelectorAll('img')].some(i => i.src === src));
      return {
        handle: handleOf(a), name: nameOf(a), time,
        text: (title ? '# ' + title + '\n\n' : '') + toMarkdown(body),
        quoted: [], images: cover.slice(0, 1), video: false, links: [], statusLinks,
      };
    }
    return {
      handle: handleOf(a), name: nameOf(a), time,
      text: texts[0] || '',
      quoted: texts.slice(1),
      images: imgs, video: hasVideo, links, statusLinks,
    };
  });
}
"""


def tweets_from_json(payloads):
    """Posts found in X's own API responses (logged-in GraphQL), by id."""
    found = {}

    def user_of(result):
        u = (((result.get("core") or {}).get("user_results") or {}).get("result") or {})
        core, legacy = u.get("core") or {}, u.get("legacy") or {}
        return core.get("screen_name") or legacy.get("screen_name"), core.get("name") or legacy.get("name")

    def walk(node):
        if isinstance(node, dict):
            res = node
            if res.get("__typename") == "TweetWithVisibilityResults" and "tweet" in res:
                res = res["tweet"]
            legacy = res.get("legacy")
            if isinstance(legacy, dict) and "full_text" in legacy and res.get("rest_id"):
                note = (((res.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}).get("text")
                article = ((res.get("article") or {}).get("article_results") or {}).get("result") or {}
                handle, name = user_of(res)
                media = (legacy.get("extended_entities") or legacy.get("entities") or {}).get("media") or []
                text = note or legacy["full_text"]
                text = re.sub(r"\s*https://t\.co/\w+$", "", text) if media else text
                for u in (legacy.get("entities") or {}).get("urls") or []:
                    if u.get("url") and u.get("expanded_url"):
                        text = text.replace(u["url"], u["expanded_url"])
                found[res["rest_id"]] = {
                    "id": res["rest_id"], "handle": handle, "name": name,
                    "time": legacy.get("created_at"),
                    "reply_to": legacy.get("in_reply_to_status_id_str"),
                    "text": text,
                    "article_title": article.get("title"),
                    "article_text": article.get("plain_text") or article.get("preview_text"),
                    "images": [m["media_url_https"] for m in media if m.get("type") == "photo"],
                    "video": any(m.get("type") in ("video", "animated_gif") for m in media),
                    "quoted_id": legacy.get("quoted_status_id_str"),
                    "links": [{"href": u["expanded_url"], "text": u.get("display_url", "")}
                              for u in (legacy.get("entities") or {}).get("urls") or [] if u.get("expanded_url")],
                }
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for p in payloads:
        walk(p)
    return found


def thread_from_json(found, user, sid):
    """The focal post plus the author's chain of self-replies under it."""
    focal = found.get(sid)
    if not focal:
        return None
    chain = [focal]
    while True:
        nxt = [t for t in found.values()
               if t["reply_to"] == chain[-1]["id"] and (t["handle"] or "").lower() == (focal["handle"] or "").lower()]
        if not nxt:
            break
        chain.append(sorted(nxt, key=lambda t: int(t["id"]))[0])
    for t in chain:
        q = found.get(t.get("quoted_id") or "")
        t["quoted"] = [f"@{q['handle']}: {q['text']}"] if q else []
        if t.get("article_text"):
            t["text"] = (f"# {t['article_title']}\n\n" if t.get("article_title") else "") + t["article_text"]
    return chain


def thread_from_dom(articles, user):
    """The first article by the author, plus the same author's articles right after it."""
    start = next((i for i, a in enumerate(articles) if (a["handle"] or "").lower() == user.lower()), None)
    if start is None:
        return None
    chain = [articles[start]]
    for a in articles[start + 1:]:
        if (a["handle"] or "").lower() != user.lower():
            break
        if a["text"] == chain[0]["text"] and a["images"] == chain[0]["images"]:
            continue  # the focal post shown again, e.g. as a quote
        chain.append(a)
    return chain

# ---------------------------------------------------------------- markdown

def to_markdown(result):
    posts = result["posts"]
    first = posts[0]
    who = f"{first.get('name') or first['handle']} (@{first['handle']})"
    lines = []
    meta = f"> [!quote] {who}"
    if first.get("time"):
        meta += f" · {first['time']}"
    lines += [meta, f"> {len(posts)} post{'s' if len(posts) > 1 else ''} · fetched {dt.date.today()} · "
              f"{'logged in' if result['logged_in'] else 'logged out'} · from {result['source']}", ""]
    for i, p in enumerate(posts, 1):
        if len(posts) > 1:
            lines += [f"### {i}/{len(posts)}", ""]
        if p.get("text"):
            text = re.sub(r"https://pbs\.twimg\.com/media/[^)\s]+", lambda m: full_size(m.group(0)), p["text"])
            lines += [text, ""]
        for q in p.get("quoted") or []:
            lines += ["> [!note] Quoted", *[f"> {ln}" for ln in q.splitlines()], ""]
        for img in p.get("images") or []:
            media_id = urllib.parse.urlsplit(img).path.rsplit("/", 1)[-1].split(".")[0]
            if media_id not in (p.get("text") or ""):  # an X Article already shows it inline
                lines += [f"![]({full_size(img)})", ""]
        if p.get("video"):
            lines += [f"*Video: [watch on X]({result['url']})*", ""]
        links = [l for l in (p.get("links") or []) if "t.co/" not in l["href"] or l.get("text")]
        if links:
            seen = set()
            for l in links:
                if l["href"] in seen:
                    continue
                seen.add(l["href"])
                label = " · ".join(x.strip() for x in (l.get("text") or l["href"]).splitlines() if x.strip())
                lines.append(f"- [{label.replace('[', '(').replace(']', ')')}]({l['href']})")
            lines.append("")
    if not result["logged_in"] and len(posts) == 1 and not (first.get("text") or "").startswith("# "):
        lines += ["*Read logged out: a longer thread may be cut short.*", ""]
    return "\n".join(lines).strip()


