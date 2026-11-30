"""Check published market feeds and atomically publish a validated local update."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
import logging
import tempfile
import threading
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from daily import DAILY_SOURCES, DailyForecasts, read_daily
from market import Markets
from prepare_adapter import VAR
from fetch_data import SOURCES
from market_series import load_series, read_series

BANK_CATALOG = "https://www.worldbank.org/en/research/commodity-markets"
BANK = "world_bank_pink_sheet.xlsx"
FEEDS = ("eia_petroleum_spot.xls", "eia_diesel_retail.xls", "eia_gasoline_retail.xls",
         "eia_henry_hub.xls", BANK, *DAILY_SOURCES)
URLS = SOURCES | DAILY_SOURCES
INTERVAL = timedelta(hours=1)
COOLDOWN = timedelta(minutes=1)


def utc_now():
    return datetime.now(timezone.utc)


def resolve_url(name):
    if name != BANK:
        return URLS[name]
    response = requests.get(BANK_CATALOG, timeout=(8, 20))
    response.raise_for_status()
    for anchor in BeautifulSoup(response.content, "html.parser").find_all("a", href=True):
        url = urlsplit(anchor["href"])
        if (url.scheme == "https" and url.hostname == "thedocs.worldbank.org"
                and url.path.lower().endswith("/cmo-historical-data-monthly.xlsx")
                and "monthly prices" in anchor.get_text(" ", strip=True).lower()):
            return url.geturl()
    raise ValueError("World Bank monthly workbook link was not found")


def fetch_book(name, previous, prior_series):
    url = resolve_url(name)
    headers = {}
    if previous.get("url") == url:
        if previous.get("etag"):
            headers["If-None-Match"] = previous["etag"]
        if previous.get("modified"):
            headers["If-Modified-Since"] = previous["modified"]
    with requests.get(url, headers=headers, timeout=(8, 25), stream=True) as response:
        if response.status_code == 304:
            return {}, previous
        response.raise_for_status()
        metadata = {"url": url, "etag": response.headers.get("ETag"),
                    "modified": response.headers.get("Last-Modified")}
        with tempfile.TemporaryDirectory(dir=VAR) as folder:
            raw = Path(folder)
            count = 0
            with (raw / name).open("wb") as output:
                for chunk in response.iter_content(128 * 1024):
                    count += len(chunk)
                    if count > 24 * 1024 * 1024:
                        raise ValueError("Published workbook exceeds the supported size")
                    output.write(chunk)
            (raw / "sources.json").write_text(
                json.dumps({"files": {name: {"url": url}}}), encoding="utf-8")
            parsed = load_series(raw, {name}, daily=name in DAILY_SOURCES)
    if prior_series.keys() - parsed.keys():
        raise ValueError("Published workbook is missing an existing market series")
    updates = {}
    for key, before in prior_series.items():
        after = parsed[key]
        if (before.unit != after.unit or before.frequency != after.frequency
                or max(after.values) < max(before.values)
                or max(after.values) > date.today() + timedelta(days=1)):
            raise ValueError(f"Unexpected units, frequency or dates for {key}")
        if after.values != before.values or url != before.source:
            # Keep the published workbook as the authoritative series, including any missing values.
            if len(after.values) < len(before.values) * 0.9:
                raise ValueError(f"Published history unexpectedly shortened for {key}")
            updates[key] = after
    return updates, metadata


def decode_series(original, saved):
    return {key: replace(original[key], source=row["source"],
                         values={date.fromisoformat(d): p for d, p in row["values"].items()})
            for key, row in saved.items() if key in original}


def encode_series(series):
    return {key: {"source": s.source, "values": {str(d): p for d, p in s.values.items()}}
            for key, s in series.items()}


class MarketUpdates:
    def __init__(self):
        original = read_series()
        daily = read_daily()
        self.file = VAR / "market-updates.json"
        VAR.mkdir(parents=True, exist_ok=True)
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            overrides = decode_series(original, saved.get("series", {}))
            daily_overrides = decode_series(daily, saved.get("daily_series", {}))
        except (OSError, KeyError, TypeError, ValueError):
            saved, overrides, daily_overrides = {}, {}, {}
        self.overrides, self.daily_overrides = overrides, daily_overrides
        self.markets = Markets(original | overrides, revision=saved.get("revision", 0),
                               daily=daily | daily_overrides)
        self.ledger = DailyForecasts()
        self.sources = {name: [k for k, s in (daily if name in DAILY_SOURCES else original).items()
                                if s.source == URLS[name]] for name in FEEDS}
        self.sources = {name: keys for name, keys in self.sources.items() if keys}
        self.info = saved.get("feeds", {})
        self.last_attempt = None
        self.running = True
        self.wake = threading.Event()
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True, name="market-feed-refresh").start()

    def status(self, request=False):
        with self.lock:
            cooling = self.last_attempt is not None and utc_now() - self.last_attempt < COOLDOWN
            if request and not self.running and not cooling:
                self.running = True
                self.wake.set()
            return {"running": self.running, "cooling_down": cooling, "revision": self.markets.revision,
                    "interval_minutes": int(INTERVAL.total_seconds() / 60),
                    "feeds": {name: {"series": keys, "daily": name in DAILY_SOURCES, **{k: self.info.get(name, {}).get(k)
                               for k in ("checked_at", "successful_at", "outcome")}}
                              for name, keys in self.sources.items()}}

    def _loop(self):
        while True:
            try:
                self._refresh()
                for series in self.markets.daily.values():
                    try:
                        self.ledger.record(series)
                    except (ValueError, OSError) as error:
                        logging.warning("Could not record daily forecasts for %s: %s", series.key, error)
            except Exception:
                logging.exception("Could not publish the market data update")
                with self.lock:
                    self.info = {name: {**self.info.get(name, {}), "outcome": "failed",
                                       "checked_at": utc_now().isoformat()} for name in self.sources}
            with self.lock:
                self.last_attempt = utc_now()
                self.running = False
            self.wake.wait(INTERVAL.total_seconds())
            with self.lock:
                self.wake.clear()
                self.running = True

    def _refresh(self):
        current = self.markets.series

        def fetch(name):
            before = self.info.get(name, {})
            try:
                data = self.markets.daily if name in DAILY_SOURCES else current
                changes, metadata = fetch_book(name, before, {key: data[key] for key in self.sources[name]})
                stamp = utc_now().isoformat()
                return name, changes, {**metadata, "checked_at": stamp, "successful_at": stamp,
                                       "outcome": "updated" if changes else "unchanged"}
            except Exception as error:
                logging.warning("Market feed %s: %s", name, error)
                return name, {}, {**before, "checked_at": utc_now().isoformat(), "outcome": "failed"}

        changes, daily_changes, info = {}, {}, {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            for name, updates, result in pool.map(fetch, self.sources):
                (daily_changes if name in DAILY_SOURCES else changes).update(updates)
                info[name] = result
        published = self.markets
        if changes or daily_changes:
            published = Markets(current | changes, previous=published, revision=published.revision + 1,
                                daily=published.daily | daily_changes)
        overrides = self.overrides | changes
        daily_overrides = self.daily_overrides | daily_changes
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps({
            "revision": published.revision, "feeds": info,
            "series": encode_series(overrides), "daily_series": encode_series(daily_overrides),
        }, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        temp.replace(self.file)
        with self.lock:
            self.markets, self.overrides, self.daily_overrides, self.info = published, overrides, daily_overrides, info
