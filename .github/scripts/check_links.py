"""Check every link on every page of a running docs preview.

Usage: check_links.py [preview URL]

It reads the rendered pages because links in page descriptions and in the OpenAPI spec are missing from `mint broken-links`.
"""

import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

PREVIEW = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000").rstrip("/")
LIVE = "https://docs.joinmassive.com"
# Mintlify adds these to every page, and serves llms.txt only on the live site.
GENERATED = (
    "https://github.com/joinmassive/docs/edit/",
    "https://github.com/joinmassive/docs/issues/new",
    f"{PREVIEW}/llms.txt",
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0 Safari/537.36",
    "Accept": "text/html,*/*",
}


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links, self.ids = set(), set()
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href"):
            self.links.add(attrs["href"].strip())
        if tag in ("img", "video", "source", "iframe") and attrs.get("src"):
            self.links.add(attrs["src"].strip())


def fetch(url, timeout):
    """Return (status, body), with status 0 when there was no answer."""
    status = 0
    for attempt in range(3):
        if attempt:
            time.sleep(2 * attempt)
        try:
            request = urllib.request.Request(quote(url, safe=":/?&=%#@+,;~!$'()*[]"), headers=HEADERS)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                is_html = "text/html" in response.headers.get("Content-Type", "")
                return response.status, response.read().decode("utf-8", "replace") if is_html else ""
        except urllib.error.HTTPError as error:
            status = error.code
            if status in (404, 410):
                break
        except (OSError, ValueError):
            status = 0
    return status, ""


def fetch_all(urls, workers, timeout):
    urls = sorted(urls)
    with ThreadPoolExecutor(workers) as pool:
        return dict(zip(urls, pool.map(lambda url: fetch(url, timeout), urls)))


def main():
    root = Path(__file__).resolve().parents[2]
    files = [f.relative_to(root).with_suffix("").as_posix() for f in root.rglob("*.mdx")]
    urls = {f"{PREVIEW}/{f}" for f in files if not f.startswith(("snippets/", ".", "node_modules/"))}
    pages = {url: (status, Page(body)) for url, (status, body) in fetch_all(urls, 6, 60).items()}

    broken, unverified = set(), set()
    internal, external = {}, {}
    for url, (status, page) in pages.items():
        name = url[len(PREVIEW):]
        if status != 200:
            broken.add((name, "(the page itself)", f"status {status}"))
        for href in page.links:
            target = urljoin(url, href)
            if target == LIVE or target.startswith(LIVE + "/"):
                target = PREVIEW + target[len(LIVE):]
            scheme = urlsplit(target).scheme
            if scheme in ("mailto", "tel", "data", "blob") or target.startswith(GENERATED):
                continue
            if scheme not in ("http", "https"):
                broken.add((name, href, f"unknown link type {scheme}:"))
            elif target == PREVIEW or target.startswith(PREVIEW + "/"):
                internal.setdefault(urldefrag(target)[0].rstrip("/"), []).append((name, href, urldefrag(target)[1]))
            else:
                external.setdefault(urldefrag(target)[0], []).append((name, href))

    others = {url: (status, Page(body)) for url, (status, body) in fetch_all(internal.keys() - pages.keys(), 6, 60).items()}
    for url, uses in internal.items():
        status, page = {**others, **pages}[url]
        for name, href, anchor in uses:
            if status != 200:
                broken.add((name, href, f"status {status}"))
            elif anchor and unquote(anchor) not in page.ids:
                broken.add((name, href, "no such section"))

    # Other sites may refuse or throttle a CI runner, so only a clear "page does not exist" fails the check.
    for url, (status, _) in fetch_all(external.keys(), 16, 15).items():
        if status in (404, 410):
            broken.update((name, href, f"status {status}") for name, href in external[url])
        elif status != 200:
            unverified.add((url, status))

    print(f"Checked {len(pages)} pages, {len(internal)} internal and {len(external)} external addresses.")
    if unverified:
        print("\nCould not verify, please open by hand if you added one of these:")
        for url, status in sorted(unverified):
            print(f"  {url} ({f'status {status}' if status else 'no answer'})")
    if broken:
        print(f"\n{len(broken)} broken links:")
        for name, href, reason in sorted(broken):
            print(f"  {name}: {href} ({reason})")
        sys.exit(1)
    print("\nNo broken links.")


if __name__ == "__main__":
    main()
