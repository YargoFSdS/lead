"""Fetcher seguro de páginas (spec 04, marco 1)."""

from app.providers.http.ip_policy import IpPolicy
from app.providers.http.robots import RobotsPolicy
from app.providers.http.safe_fetcher import SafeHttpFetcher

__all__ = ["IpPolicy", "RobotsPolicy", "SafeHttpFetcher"]
