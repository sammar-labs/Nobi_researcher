import re
import time
import requests
from urllib.parse import quote
from bs4 import BeautifulSoup
from ddgs import DDGS
from ddgs.exceptions import DDGSException
from langchain_core.tools import tool

HEADERS = {
    "User-Agent": (
        "NobiResearcher/1.0 (https://github.com; contact@example.com) "
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}

# FIXED: Sahi Wikipedia API endpoint aur page URL format
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_PAGE = "https://en.wikipedia.org/wiki/"


def get_wikipedia_urls(topic: str, max_results: int = 3) -> list[str]:
    """Wikipedia API se guaranteed URLs nikalta hai."""
    params = {
        "action": "query",
        "list": "search",
        "srsearch": topic,
        "srlimit": max_results,
        "format": "json",
    }
    urls = []
    try:
        response = requests.get(WIKI_API, params=params, headers=HEADERS, timeout=10)
        response.raise_for_status()
        hits = response.json().get("query", {}).get("search", [])
        for hit in hits:
            urls.append(WIKI_PAGE + quote(hit["title"].replace(" ", "_")))
    except requests.RequestException as e:
        print(f"[Wiki API Error]: {e}")
    return urls


def get_ddgs_urls(topic: str, max_results: int = 4) -> list[str]:
    """DDGS ke alag-alag backends try karke maximum web URLs nikalta hai."""
    urls = []
    backends = ["bing", "brave", "yahoo", "duckduckgo"]

    for backend in backends:
        try:
            with DDGS() as ddgs:
                results = ddgs.text(
                    topic,
                    region="us-en",
                    max_results=max_results,
                    backend=backend,
                )
                for item in results:
                    href = item.get("href")
                    if href and href not in urls:
                        urls.append(href)
                time.sleep(0.8)
        except DDGSException:
            continue
        except Exception:
            continue

    return urls


def scrape_with_bs4(url: str) -> dict | None:
    """Har URL se headings, paragraphs aur lists ka clean text nikalta hai."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
            tag.decompose()

        title = soup.title.string.strip() if soup.title and soup.title.string else "No Title"
        container = soup.find("div", id="mw-content-text") or soup.body or soup

        blocks = []
        for elem in container.find_all(["h1", "h2", "h3", "p", "li"]):
            text = elem.get_text(" ", strip=True)
            text = re.sub(r"\[\d+\]", "", text)  # Wikipedia, [2] hatayein
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) > 35:
                blocks.append(text)

        full_text = "\n".join(blocks)
        return {
            "url": url,
            "title": title,
            "word_count": len(full_text.split()),
            # Har page se max 2500 chars rakhein taake LLM context full na ho
            "content": full_text[:2500],
        }
    except Exception as e:
        print(f"[Scrape Failed] {url} -> {e}")
        return None


@tool
def collect_maximum_data(topic: str) -> str:
    """Wikipedia aur DDGS search engines se kisi bhi topic par maximum raw data scrape aur pre-clean karta hai."""
    print(f"\n=== Topic: '{topic}' par data collect ho raha hai ===")

    wiki_urls = get_wikipedia_urls(topic, max_results=3)
    ddgs_urls = get_ddgs_urls(topic, max_results=4)

    # Top 7 unique URLs rakhein taake speed aur token limit balanced rahe
    all_urls = list(dict.fromkeys(wiki_urls + ddgs_urls))[:7]
    print(f"Total Unique URLs to scrape: {len(all_urls)}")

    formatted_results = []
    for idx, url in enumerate(all_urls, 1):
        print(f"[{idx}/{len(all_urls)}] Scraping: {url}")
        data = scrape_with_bs4(url)
        if data and data["word_count"] > 40:
            formatted_results.append(
                f"SOURCE {idx}: {data['title']} ({data['url']})\n{data['content']}"
            )

    if not formatted_results:
        return "Is topic par koi readable data nahi mila."

    return "\n\n" + ("=" * 40) + "\n\n".join(formatted_results)