"""Checks a built website: its links, and that it keeps to the server's content security policy.

    python3 scripts/check_website.py FOLDER

Needs nothing installed. The policy is in deploy/nginx.conf.
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

SITE = "https://ropaca.rohitjg.com"
CODE = "https://github.com/rohitjg13/ropaca/blob/main/"
ROOT = Path(__file__).parents[1]
LOST = f"{SITE}/404.html"  # the server shows it at any address, so it has none of its own
ONCE = ("title", "h1", "description", "canonical", "og:title", "og:description", "og:image")


class Page(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.links: list[str] = []
        self.loads: list[str] = []
        self.ids: list[str] = []
        self.found: list[str] = []  # which of ONCE it has
        self.canonical = ""
        self.problems: list[str] = []
        self.inside = ""
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        self.inside = tag
        if tag == "style" or "style" in given:
            self.problems.append(f"an inline style in <{tag}>")
        self.problems += [f"an inline script in {name}" for name in given if name.startswith("on")]
        if "id" in given:
            self.ids.append(given["id"])
        if tag in ("title", "h1"):
            self.found.append(tag)

        if tag == "a" and "href" in given:
            self.links.append(given["href"])
        elif tag == "meta":
            name = given.get("name") or given.get("property", "")
            if given.get("content"):
                self.found.append(name)
            if name == "og:image":
                self.links.append(given["content"])
        elif tag == "link" and given.get("rel") == "canonical":
            self.found.append("canonical")
            self.canonical = given["href"]
        else:
            self.loads += [given[name] for name in ("src", "srcset", "href") if name in given]

    def handle_data(self, data: str) -> None:
        if self.inside == "script" and data.strip():
            self.problems.append("an inline script")

    def handle_endtag(self, tag: str) -> None:
        self.inside = ""


def problems(site: Path) -> list[str]:
    pages = {
        f"{SITE}/{file.relative_to(site).as_posix().removesuffix('index.html')}": Page(
            file.read_text()
        )
        for file in sorted(site.rglob("*.html"))
    }
    found = [f"{file} is a symbolic link" for file in site.rglob("*") if file.is_symlink()]

    def goes_wrong(link: str) -> str | None:
        url = urlsplit(link)
        if link.startswith(CODE):
            exists = (ROOT / unquote(url.path.split("/blob/main/", 1)[1])).exists()
            return None if exists else "isn't in the repository"
        if url.scheme in ("http", "https", "mailto") and not link.startswith(f"{SITE}/"):
            return None
        if not link.startswith(f"{SITE}/"):
            return "isn't a link to the web"
        page = pages.get(link.split("#")[0])
        if page is None:
            return None if (site / unquote(url.path[1:])).is_file() else "leads nowhere"
        return None if not url.fragment or url.fragment in page.ids else "has no such heading"

    for address, page in pages.items():
        found += [f"{address} has {problem}" for problem in page.problems]
        if address == LOST:
            near = [link for link in page.links + page.loads if not re.match("/|https:|#", link)]
            found += [f"{address} needs a whole address instead of {link}" for link in near]
        else:
            found += [
                f"{address} needs exactly one {name}"
                for name in ONCE
                if page.found.count(name) != 1
            ]
            if page.canonical != address:
                found.append(f"{address} calls itself {page.canonical}")
        found += [
            f"{address} uses the id {each} twice"
            for each in {*page.ids}
            if page.ids.count(each) > 1
        ]
        for link in page.links + page.loads:
            if wrong := goes_wrong(urljoin(address, link)):
                found.append(f"{address} links to {link}, which {wrong}")
        for file in page.loads:
            if not urljoin(address, file).startswith(f"{SITE}/"):
                found.append(f"{address} loads {file} from outside")

    listed = {*re.findall("<loc>(.*?)</loc>", (site / "sitemap.xml").read_text())}
    if LOST not in pages:
        found.append("404.html is missing")
    if differ := listed ^ (set(pages) - {LOST}):
        found.append(f"sitemap.xml and the pages differ in {sorted(differ)}")
    print(f"{len(pages)} pages, {sum(len(page.links) for page in pages.values())} links")
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if wrong := problems(Path(sys.argv[1])):
        sys.exit("\n".join(wrong))
