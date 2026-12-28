"""The check of the built website finds what the server's policy would block, and broken links."""

import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parents[1] / "scripts"))
from check_website import SITE, problems

GOOD = f"""<!doctype html><title>ropaca</title>
<meta name="description" content="x"><meta property="og:title" content="x">
<meta property="og:description" content="x"><meta property="og:image" content="{SITE}/a.png">
<link rel="canonical" href="{SITE}/"><script src="/a.js"></script>
<h1>ropaca</h1><h2 id="here">x</h2><a href="#here">x</a><img src="a.png">"""


@pytest.mark.parametrize(
    ("more", "problem"),
    [
        ("", None),
        ("<script>1</script>", "an inline script"),
        ("<style>p {}</style>", "an inline style"),
        ('<p style="color: red">', "an inline style"),
        ('<img src="a.png" onerror="x()">', "an inline script in onerror"),
        ('<img src="https://example.com/a.png">', "from outside"),
        ('<a href="javascript:x()">', "isn't a link to the web"),
        ('<a href="/docs/">', "leads nowhere"),
        ('<a href="/#there">', "has no such heading"),
        ('<a href="https://github.com/rohitjg13/ropaca/blob/main/no.md">', "in the repository"),
        ("<h1>again</h1>", "exactly one h1"),
    ],
)
def test_it_finds(tmp_path: Path, more: str, problem: str | None) -> None:
    (tmp_path / "index.html").write_text(GOOD + more)
    for name in ("a.js", "a.png", "404.html"):
        (tmp_path / name).touch()
    (tmp_path / "sitemap.xml").write_text(f"<urlset><loc>{SITE}/</loc></urlset>")
    found = problems(tmp_path)
    assert [problem in each for each in found if problem] == ([True] if problem else [])
    assert bool(found) == bool(problem)


def test_the_page_for_lost_visitors_works_at_any_address(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(GOOD)
    for name in ("a.js", "a.png"):
        (tmp_path / name).touch()
    (tmp_path / "sitemap.xml").write_text(f"<urlset><loc>{SITE}/</loc></urlset>")
    assert problems(tmp_path) == ["404.html is missing"]
    (tmp_path / "404.html").write_text('<a href="/">x</a><img src="/a.png">')
    assert problems(tmp_path) == []
    (tmp_path / "404.html").write_text('<img src="a.png">')
    assert "needs a whole address" in problems(tmp_path)[0]
