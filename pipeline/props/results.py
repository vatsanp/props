"""The track record: every card as it stood at kickoff, and what happened.

Ratings are built from hand-set weights, so they are only as good as their
record. This keeps one: each build that makes props.json also

1. **snapshots** the cards for games that have not kicked off, replacing the
   previous snapshot, together with every book's quote for that player and
   market from the Worker's odds.json. The last build before kickoff wins;
   once a game starts its cards are never touched again, except to grade them.
2. **attaches closing lines**: the Worker keeps each game's last lines
   fetched before kickoff (odds-closed.json, 4 days). Every frozen card of a
   kicked-off game gets them as `close_quotes`, and as its `quotes` too when
   no build caught the game's lines before kickoff -- scheduled builds run
   at random delays, so most did not. With both, the record can measure
   closing-line value: whether the price a card was shown at beat the close.
3. **grades** cards whose game is final once nflverse has published that
   game's player rows: `actual` is the market's stat, summed over its columns.
   A player with no row did not dress (nflverse writes zero-stat rows for
   players who played), and the books void those bets too.

The line-aware score is deliberately not computed here. The app recomputes it
from the frozen card and quotes with its own code (app/src/domain/record.ts),
so the record always measures the scoring model as it is now, and a what-if
run can re-score the whole season with different tuning.

results.json is the one payload that cannot be rebuilt from its sources --
historical lines are not on the free Odds API tier -- so a new season archives
the old file rather than replacing it.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import pathlib
import re
import unicodedata
from typing import Dict, Iterable, List, Optional

from . import teams as registry
from .markets import MARKETS
from .sources import nflverse

RESULTS_FILE = "results.json"
ARCHIVE_DIR = "archive"

DEFAULT_ODDS_URL = "https://props-data.vatsanp.workers.dev/v1/odds.json"
DEFAULT_CLOSED_URL = "https://props-data.vatsanp.workers.dev/v1/odds-closed.json"
ODDS_TIMEOUT = 10

#: Same tolerance as the app's findEvent: a flexed kickoff, not next week's rematch.
KICKOFF_TOLERANCE = _dt.timedelta(days=2)

STATUSES = {"pending", "final", "void"}

Quote = List[Optional[float]]


# --------------------------------------------------------------------------
# Loading, archiving


def load(out: pathlib.Path, season: int) -> dict:
    """This season's record, archiving last season's if the season turned."""
    path = out / RESULTS_FILE
    existing = None
    if path.exists():
        try:
            existing = json.loads(path.read_text())
        except json.JSONDecodeError:
            existing = None
    if existing and existing.get("season") == season:
        return {"season": season, "weeks": existing.get("weeks", {})}
    if existing and existing.get("weeks"):
        archive = out.parent / ARCHIVE_DIR / f"results-{existing.get('season')}.json"
        archive.parent.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            archive.write_text(json.dumps(existing, indent=1, sort_keys=True))
    return {"season": season, "weeks": {}}


def fetch_odds(sess, env: str = "PROPS_ODDS_URL", default: str = DEFAULT_ODDS_URL) -> Optional[dict]:
    """The Worker's current odds, or None. A failure only costs this run's quotes."""
    url = os.environ.get(env, default)
    try:
        response = sess.get(url, timeout=ODDS_TIMEOUT)
        if response.status_code != 200:
            return None
        payload = response.json()
        return payload if isinstance(payload.get("events"), dict) else None
    except Exception:  # noqa: BLE001 - optional input
        return None


# --------------------------------------------------------------------------
# Snapshot


def snapshot(results: dict, picks: dict, odds: Optional[dict], now: _dt.datetime) -> dict:
    """Freeze the cards of every game that has not kicked off yet."""
    stamp = _iso(now)
    weeks = results.setdefault("weeks", {})
    by_game: Dict[str, List[dict]] = {}
    for card in picks.get("recommendations", []):
        kickoff = _parse(card.get("kickoff"))
        if kickoff is None or kickoff <= now:
            continue
        by_game.setdefault(card["game_id"], []).append(card)

    for game_id, cards in by_game.items():
        week_key = str(cards[0]["week"])
        week = weeks.setdefault(week_key, {"cards": {}})
        week["weights"] = picks.get("weights")
        week["line_weight"] = picks.get("line_weight")
        week["line_model"] = picks.get("line_model")
        held = week["cards"]
        previous = {cid: e for cid, e in held.items() if e["card"]["game_id"] == game_id}
        # The fresh build is the whole truth for an upcoming game: a card that
        # dropped out (ruled out, lost his role) goes.
        for cid in previous:
            del held[cid]
        event = _find_event(odds, cards[0]) if odds else None
        for card in cards:
            old = previous.get(card["id"])
            quotes = _quotes(event, card) if event else {}
            # The first price each book posted, when the Worker has seen two
            # (line movement; only with an early or repeated fetch).
            opens = _quotes(event, card, "open") if event else {}
            entry = {
                "card": {k: v for k, v in card.items() if k != "rationale"},
                "quotes": quotes,
                "quotes_at": event.get("fetched_at") if quotes else None,
                **({"open_quotes": opens} if opens else {}),
                "snapshot_at": stamp,
                "result": {"status": "pending", "actual": None},
            }
            if not quotes and old and old.get("quotes"):
                # The Worker had nothing this run (fetch failed, or it dropped
                # the event): keep what it had last time.
                entry["quotes"] = old["quotes"]
                entry["quotes_at"] = old.get("quotes_at")
                if old.get("open_quotes"):
                    entry["open_quotes"] = old["open_quotes"]
            if (
                old
                and old["card"] == entry["card"]
                and old["quotes"] == entry["quotes"]
                and old.get("open_quotes") == entry.get("open_quotes")
            ):
                entry = old  # unchanged: keep its timestamp, so the file does too
            held[card["id"]] = entry
    return results


def fetch_closed(sess) -> Optional[dict]:
    """Kicked-off games' last pre-kickoff lines from the Worker, or None."""
    return fetch_odds(sess, "PROPS_CLOSED_URL", DEFAULT_CLOSED_URL)


# --------------------------------------------------------------------------
# Closing lines


def attach_closing(results: dict, closed: Optional[dict]) -> dict:
    """Give every frozen card of a kicked-off game its closing quotes, and its
    quotes too where it has none."""
    if not closed or not closed.get("events"):
        return results
    for week in results.get("weeks", {}).values():
        for entry in week.get("cards", {}).values():
            card = entry["card"]
            event = _find_event(closed, card)
            fetched = _parse(event.get("fetched_at")) if event else None
            kickoff = _parse(card.get("kickoff"))
            if not event or not fetched or not kickoff or fetched >= kickoff:
                continue
            quotes = _quotes(event, card)
            if not quotes:
                continue
            entry["close_quotes"] = quotes
            entry["close_at"] = event["fetched_at"]
            if not entry.get("quotes"):
                entry["quotes"] = quotes
                entry["quotes_at"] = event["fetched_at"]
                opens = _quotes(event, card, "open")
                if opens and not entry.get("open_quotes"):
                    entry["open_quotes"] = opens
    return results


# --------------------------------------------------------------------------
# Grade


def grade(results: dict, player_rows: Iterable[dict], games: Iterable[dict]) -> dict:
    """Settle pending cards whose game is final and published."""
    final = {g["game_id"] for g in nflverse.completed(games)}
    rows_by_game: Dict[str, List[dict]] = {}
    for row in player_rows:
        game_id = row.get("game_id")
        if game_id:
            rows_by_game.setdefault(game_id, []).append(row)

    for week in results.get("weeks", {}).values():
        for entry in week.get("cards", {}).values():
            if entry["result"]["status"] != "pending":
                continue
            card = entry["card"]
            game_id = card["game_id"]
            if game_id not in final or game_id not in rows_by_game:
                continue  # not played, or nflverse has not published it yet
            row = _player_row(rows_by_game[game_id], card["player"])
            market = MARKETS.get(card["market"])
            if row is None or market is None:
                entry["result"] = {"status": "void", "actual": None}
                continue
            actual = sum(nflverse.num(row.get(column, "")) for column in market.columns)
            entry["result"] = {"status": "final", "actual": round(actual, 1)}
    return results


def publishable(results: dict) -> dict:
    """Weeks in order, cards in order, so unchanged runs hash the same."""
    weeks = results.get("weeks", {})
    return {
        "season": results["season"],
        "weeks": {
            key: {**weeks[key], "cards": dict(sorted(weeks[key]["cards"].items()))}
            for key in sorted(weeks, key=int)
        },
    }


def _player_row(rows: List[dict], player: dict) -> Optional[dict]:
    if player.get("id"):
        # The id is authoritative: no row under it means he did not play.
        return next((row for row in rows if row.get("player_id") == player["id"]), None)
    wanted = normalize_name(player["name"])
    team = player.get("team")
    for row in rows:
        name = row.get("player_display_name") or row.get("player_name") or ""
        if normalize_name(name) == wanted and registry.from_nflverse(row.get("team", "")) == team:
            return row
    return None


# --------------------------------------------------------------------------
# Matching quotes -- a port of app/src/domain/odds.ts (findEvent, findQuote)

_SUFFIX = re.compile(r"\s+(jr|sr|ii|iii|iv|v)$")


def normalize_name(name: str) -> str:
    """"A.J. Brown" and "AJ Brown"; "Kenneth Walker III" and "Kenneth Walker"."""
    text = unicodedata.normalize("NFD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[.'’`]", "", text)
    text = re.sub(r"[-_,]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return _SUFFIX.sub("", text)


def find_quote(market: Optional[Dict[str, Quote]], player: str) -> Optional[Quote]:
    """Exact (normalized) first; then surname and first initial, if only one fits."""
    if not market:
        return None
    wanted = normalize_name(player)
    entries = [(normalize_name(name), quote) for name, quote in market.items()]
    for name, quote in entries:
        if name == wanted:
            return quote
    parts = wanted.split(" ")
    last = " ".join(parts[1:])
    initial = parts[0][:1]
    if not last or not initial:
        return None
    loose = [
        quote for name, quote in entries
        if " ".join(name.split(" ")[1:]) == last and name[:1] == initial
    ]
    return loose[0] if len(loose) == 1 else None


def _team_by_name() -> Dict[str, str]:
    return {registry.get(tid).full_name.lower(): tid for tid in registry.TEAM_IDS}


def _find_event(odds: dict, card: dict) -> Optional[dict]:
    teams = {card["player"]["team"], card["defense"]["team"]}
    kickoff = _parse(card.get("kickoff"))
    names = _team_by_name()
    for event in odds.get("events", {}).values():
        home = names.get((event.get("home") or "").lower())
        away = names.get((event.get("away") or "").lower())
        if not home or not away or home == away or home not in teams or away not in teams:
            continue
        commence = _parse(event.get("commence"))
        if kickoff and commence and abs(commence - kickoff) > KICKOFF_TOLERANCE:
            continue
        return event
    return None


def _quotes(event: dict, card: dict, key: str = "books") -> Dict[str, Quote]:
    """Each book's quote for this card: current ("books") or opening ("open")."""
    market = MARKETS.get(card["market"])
    if market is None:
        return {}
    out: Dict[str, Quote] = {}
    for book, markets in sorted((event.get(key) or {}).items()):
        quote = find_quote(markets.get(market.odds_market), card["player"]["name"])
        if quote and len(quote) == 3 and quote[1] is not None:
            out[book] = list(quote)
    return out


# --------------------------------------------------------------------------


def _parse(value: Optional[str]) -> Optional[_dt.datetime]:
    if not value:
        return None
    try:
        return _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(moment: _dt.datetime) -> str:
    return moment.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)
