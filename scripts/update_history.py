#!/usr/bin/env python3
"""Fetch and validate 17500 lottery history files, then atomically update JSON archives."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "history"
USER_AGENT = "Mozilla/5.0 (compatible; data17500-history-bot/1.0; +https://github.com/mi0907/data17500)"
MAX_BYTES = 20 * 1024 * 1024
MAX_ATTEMPTS = 5

GAMES: dict[str, dict[str, Any]] = {
    "k8": {"url": "http://data.17500.cn/kl8_asc.txt", "main_count": 20, "bonus_count": 0, "main_min": 1, "main_max": 80, "bonus_min": 0, "bonus_max": 0},
    "ssq": {"url": "http://data.17500.cn/ssq_asc.txt", "main_count": 6, "bonus_count": 1, "main_min": 1, "main_max": 33, "bonus_min": 1, "bonus_max": 16},
    "dlt": {"url": "http://data.17500.cn/dlt2_asc.txt", "main_count": 5, "bonus_count": 2, "main_min": 1, "main_max": 35, "bonus_min": 1, "bonus_max": 12},
    "p5": {"url": "http://data.17500.cn/pl5_asc.txt", "main_count": 5, "bonus_count": 0, "main_min": 0, "main_max": 9, "bonus_min": 0, "bonus_max": 0},
}


def fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/plain, */*;q=0.8",
        "Cache-Control": "no-cache",
    })
    last_error: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status} from {url}")
                payload = response.read(MAX_BYTES + 1)
                if len(payload) > MAX_BYTES:
                    raise RuntimeError(f"response exceeds {MAX_BYTES} bytes: {url}")
                text = payload.decode("utf-8-sig").strip()
                if not text:
                    raise RuntimeError(f"empty response from {url}")
                return text
        except urllib.error.HTTPError as exc:
            last_error = exc
            retry_after = exc.headers.get("Retry-After")
            if exc.code not in (408, 425, 429, 500, 502, 503, 504) or attempt == MAX_ATTEMPTS - 1:
                break
            delay = min(60, 2 ** attempt * 3)
            if retry_after and retry_after.isdigit():
                delay = min(90, max(delay, int(retry_after)))
            print(f"HTTP {exc.code}; retry {attempt + 1}/{MAX_ATTEMPTS - 1} in {delay}s", file=sys.stderr)
            time.sleep(delay)
        except (TimeoutError, OSError, UnicodeDecodeError, RuntimeError) as exc:
            last_error = exc
            if isinstance(exc, RuntimeError) or attempt == MAX_ATTEMPTS - 1:
                break
            delay = min(60, 2 ** attempt * 3)
            print(f"request failed; retry {attempt + 1}/{MAX_ATTEMPTS - 1} in {delay}s: {exc}", file=sys.stderr)
            time.sleep(delay)
    raise RuntimeError(f"failed to fetch {url}: {last_error}") from last_error


def parse_archive(game_id: str, text: str) -> dict[str, Any]:
    cfg = GAMES[game_id]
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    previous_date: date | None = None
    for line_number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) < 2 + cfg["main_count"] + cfg["bonus_count"]:
            raise ValueError(f"{game_id} line {line_number}: too few fields")
        period, draw_date = fields[0], fields[1]
        if not re.fullmatch(r"\d{5,7}", period):
            raise ValueError(f"{game_id} line {line_number}: invalid period {period!r}")
        try:
            parsed_date = date.fromisoformat(draw_date)
        except ValueError as exc:
            raise ValueError(f"{game_id} line {line_number}: invalid date {draw_date!r}") from exc
        if parsed_date.isoformat() != draw_date:
            raise ValueError(f"{game_id} line {line_number}: non-canonical date {draw_date!r}")
        if period in seen:
            raise ValueError(f"{game_id}: duplicate period {period}")
        if previous_date and parsed_date < previous_date:
            raise ValueError(f"{game_id}: dates are not in ascending order at period {period}")
        seen.add(period)
        previous_date = parsed_date
        try:
            main = [int(value) for value in fields[2:2 + cfg["main_count"]]]
            bonus_start = 2 + cfg["main_count"]
            bonus = [int(value) for value in fields[bonus_start:bonus_start + cfg["bonus_count"]]]
        except ValueError as exc:
            raise ValueError(f"{game_id} line {line_number}: non-integer draw number") from exc
        if any(value < cfg["main_min"] or value > cfg["main_max"] for value in main):
            raise ValueError(f"{game_id} line {line_number}: main number out of range")
        if any(value < cfg["bonus_min"] or value > cfg["bonus_max"] for value in bonus):
            raise ValueError(f"{game_id} line {line_number}: bonus number out of range")
        if game_id != "p5" and len(set(main)) != len(main):
            raise ValueError(f"{game_id} line {line_number}: duplicate main number")
        if len(set(bonus)) != len(bonus):
            raise ValueError(f"{game_id} line {line_number}: duplicate bonus number")
        records.append({"period": period, "date": draw_date, "main": main, "bonus": bonus})
    if not records:
        raise ValueError(f"{game_id}: no valid draw records")
    return {
        "gameId": game_id,
        "sourceUrl": cfg["url"],
        "sourceFile": cfg["url"].rsplit("/", 1)[-1],
        "recordCount": len(records),
        "firstDate": records[0]["date"],
        "lastDate": records[-1]["date"],
        "firstPeriod": records[0]["period"],
        "lastPeriod": records[-1]["period"],
        "records": records,
    }


def ensure_not_regressed(game_id: str, archive: dict[str, Any]) -> None:
    existing_path = DATA_DIR / f"{game_id}.json"
    if not existing_path.exists():
        return
    old = json.loads(existing_path.read_text(encoding="utf-8"))
    if old.get("gameId") != game_id or not isinstance(old.get("records"), list) or not old["records"]:
        raise ValueError(f"existing {game_id} archive is invalid; refusing to replace it")
    if archive["recordCount"] < len(old["records"]):
        raise ValueError(f"{game_id}: source has fewer records than the current archive")
    if archive["lastDate"] < old.get("lastDate", ""):
        raise ValueError(f"{game_id}: source latest date is older than the current archive")
    new_periods = {item["period"] for item in archive["records"]}
    if old["records"][-1]["period"] not in new_periods:
        raise ValueError(f"{game_id}: current latest period disappeared from source")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Fetch and validate all four datasets before writing any of them.
    archives: dict[str, dict[str, Any]] = {}
    for game_id, cfg in GAMES.items():
        print(f"Fetching {game_id}: {cfg['url']}")
        archive = parse_archive(game_id, fetch_text(cfg["url"]))
        ensure_not_regressed(game_id, archive)
        archives[game_id] = archive
        print(f"Validated {game_id}: {archive['recordCount']} draws, latest {archive['lastPeriod']} / {archive['lastDate']}")

    staged: list[tuple[Path, Path]] = []
    try:
        for game_id, archive in archives.items():
            destination = DATA_DIR / f"{game_id}.json"
            temporary = destination.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
            staged.append((temporary, destination))
        for temporary, destination in staged:
            os.replace(temporary, destination)
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
