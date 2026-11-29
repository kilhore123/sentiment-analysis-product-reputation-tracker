"""Web Scraping Module (ScrapingEngine). Depends on target HTML structure; edit SELECTORS per site."""
import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ReputationTracker/1.0)"}
SELECTORS = [  # tried in order; add site-specific selectors here
    "[data-hook='review-body']", "[itemprop='reviewBody']", ".review-text", ".review-content",
    ".review__body", ".comment-text", ".review p",
]

class ScrapingEngine:
    def __init__(self, timeout=15):
        self.timeout = timeout

    def scrape(self, url, limit=100):
        resp = requests.get(url, headers=HEADERS, timeout=self.timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for sel in SELECTORS:
            nodes = soup.select(sel)
            texts = [n.get_text(" ", strip=True) for n in nodes]
            texts = [t for t in texts if len(t) > 15]
            if texts:
                return texts[:limit]
        return []
