import httpx
from bs4 import BeautifulSoup

MAX_ARTICLE_CHARS = 12000


import httpx
from bs4 import BeautifulSoup

MAX_ARTICLE_CHARS = 12000


async def fetch_article_content(client, url):
    """Download an article and extract readable text."""

    try:
        response = await client.get(
            url,
            follow_redirects=True,
            timeout=15.0
        )
        response.raise_for_status()

        content_type = response.headers.get(
            "content-type", ""
        ).lower()

        if "text/html" not in content_type:
            return None

        soup = BeautifulSoup(response.text, "html.parser")

        # Remove page elements unrelated to the article.
        for element in soup([
            "script", "style", "nav",
            "footer", "header", "aside"
        ]):
            element.decompose()

        # Prefer the main article area.
        article = (
            soup.find("article")
            or soup.find("main")
            or soup.body
        )

        if article is None:
            return None

        paragraphs = article.find_all("p")

        text = "\n".join(
            paragraph.get_text(" ", strip=True)
            for paragraph in paragraphs
        )

        if not text.strip():
            return None

        return text[:MAX_ARTICLE_CHARS]

    except httpx.HTTPError as error:
        print(f"Article fetch error for {url}: {error}")
        return None