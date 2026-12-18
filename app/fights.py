"""Curated title schedule and optional BoxingAPI results."""
import asyncio
import datetime
import json
import logging
import re
import unicodedata
from pathlib import Path

import requests

SCHEDULE = Path(__file__).with_name("fights.json")
RESULTS = Path(__file__).with_name("fight-results.json")
REFRESH_SECONDS = 3 * 3600


def utc_today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def fight_groups(fights: list[dict], today: datetime.date) -> dict:
    recent, upcoming, pending = [], [], []
    for fight in fights:
        day = datetime.date.fromisoformat(fight["date"])
        offset = (day - today).days
        row = {**fight, "day": day}
        if fight.get("result"):
            if offset <= 0:
                recent.append(row)
        elif offset >= 0:
            upcoming.append(row)
        elif offset >= -2:
            pending.append(row)

    def select(rows, reverse=False):
        rows.sort(key=lambda f: f["day"], reverse=reverse)
        return [row for i, row in enumerate(rows)
                if i < 5 or abs((row["day"] - today).days) <= 30]

    groups = {"Recent results": select(recent, reverse=True),
              "Upcoming": select(upcoming), "Awaiting result": pending}
    return {name: rows for name, rows in groups.items() if rows}


def _key(fight):
    return f"{fight['date']} {fight['matchup']}"


def _results():
    if RESULTS.exists():
        try:
            cache = json.loads(RESULTS.read_text(encoding="utf-8"))
            if isinstance(cache, dict):
                return cache
        except (OSError, ValueError):
            logging.exception("Cannot read cached fight results")
    return {}


def _schedule():
    return json.loads(SCHEDULE.read_text(encoding="utf-8"))


def load_fights() -> dict:
    try:
        fights = _schedule()
        cache = _results()
        for fight in fights:
            if not fight.get("result") and _key(fight) in cache:
                fight.update(cache[_key(fight)])
        return fight_groups(fights, utc_today())
    except (OSError, ValueError, KeyError, TypeError):
        logging.exception("Could not load title fights")
        return {}


def _norm_name(s: str) -> str:
    """Lowercase, strip accents, collapse to alphanumerics — for fuzzy name matching."""
    if not s:
        return ""
    decomposed = unicodedata.normalize("NFKD", s)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", stripped.lower())


def _match(fight, bout):
    if bout.get("status") != "completed" or bout.get("disputed"):
        return None
    # The advertised local date can differ from the API's UTC date.
    delta = datetime.date.fromisoformat(bout["date"]) - datetime.date.fromisoformat(fight["date"])
    if abs(delta.days) > 1:
        return None
    names = {_norm_name(n): n for n in fight["matchup"].split(" vs. ")}
    sides = {_norm_name(bout[s]["name"]) for s in ("a", "b")}
    if len(names) != 2 or names.keys() != sides:
        return None

    outcome = bout.get("outcome")
    if outcome in ("draw", "nc"):
        return {"result": "Draw" if outcome == "draw" else "No contest"}
    winner = _norm_name((bout.get("winner") or {}).get("name"))
    if outcome != "win" or winner not in names:
        return None
    loser, = names.keys() - {winner}
    method = bout.get("method") or "Win"
    if method in ("KO", "TKO", "RTD", "DQ") and bout.get("round"):
        method += f" {bout['round']}"
    return {"matchup": f"{names[winner]} def. {names[loser]}", "result": method}


def refresh_results(api_key):
    today = utc_today()
    cache = _results()
    scheduled = [(f, (today - datetime.date.fromisoformat(f["date"])).days)
                 for f in _schedule() if not f.get("result")]
    for endpoint, age in (("today", 0), ("yesterday", 1)):
        targets = [f for f, days_ago in scheduled if _key(f) not in cache
                   and 0 <= days_ago <= 2 and abs(days_ago - age) <= 1]
        if not targets:
            continue
        # At most 2 endpoints x 3 pages x 8 checks per day on one worker.
        for page in range(1, 4):
            response = requests.get(
                f"https://api.boxingapi.net/v1/results/{endpoint}",
                headers={"Authorization": f"Bearer {api_key}"},
                params={"kind": "professional", "per_page": 50, "page": page},
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
            changes = {}
            for bout in payload["data"]:
                for fight in targets:
                    result = _match(fight, bout)
                    if result:
                        changes[_key(fight)] = result
            if changes:
                cache.update(changes)
                tmp = RESULTS.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(RESULTS)
                targets = [f for f in targets if _key(f) not in cache]
            if not targets or not payload["meta"].get("next_page"):
                break


async def results_loop(api_key):
    while True:
        try:
            await asyncio.to_thread(refresh_results, api_key)
        except Exception:
            logging.exception("Failed to refresh fight results")
        await asyncio.sleep(REFRESH_SECONDS)
