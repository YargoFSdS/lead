"""Contrato público da trilha T4 no crawling (spec 04 §3)."""

from app.services.crawling.crawler import CrawledPage, CrawlResult, CrawlStatus, DomainCrawler
from app.services.crawling.links import select_relevant_links

__all__ = [
    "CrawlResult",
    "CrawlStatus",
    "CrawledPage",
    "DomainCrawler",
    "select_relevant_links",
]
