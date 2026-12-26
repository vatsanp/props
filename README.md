# Props

NFL matchup edges and player prop leads, as a phone app.

Two questions, answered from public data:

1. **Where is this week's game lopsided?** For each of 20 team stats, one side's
   unit is compared against the other side's mirror unit, and the matchup is
   surfaced only when one is top-10 and the other bottom-12.
2. **Which player should I be looking at?** When a defense is among the league's
   most generous against a position, the app names the offense's primary player
   at that position and shows the evidence.

> Cincinnati allows 84.9 receiving yards per game to tight ends (32nd of 32).
> Trey McBride: 72.9 yds per game, 28% target share.

When the books have posted, each card also shows pregame player-prop lines
from FanDuel, DraftKings, theScore Bet and BetMGM (via The Odds API). Each line
is judged as a bet:
- **His chance of clearing it:** a distribution around the matchup projection,
  with each market's spread fitted on the 2025 season and checked on 2026,
  lightly blended with how often he actually has cleared it, then leaned
  halfway toward the book's own number. The projection is his average, leaned
  toward something steadier where a backtest showed it helps: what his targets
  and air yards are usually worth (receiving yards), his recent carries
  (backs), or what his touches are worth given where on the field they
  happened (anytime TD). Big averages are pulled back toward the typical one
  and, in most markets, toward his own last season (a player picked for a
  good average tends to come back down). Then it is
  stretched, at half strength, by the matchup, and for touchdowns and passing
  by Vegas's implied team total against the team's usual one. A back's
  carries and rushing yards follow his recent snap share, outdoor passing
  props are trimmed for the kickoff wind forecast (Open-Meteo), and a
  receiver's catches and yards are trimmed when a fresh backup starts at
  quarterback. Each past game is also weighted by who played in it. Games
  with a different starting QB than this week's count 75%. For backs, games
  where a key backfield teammate's status differs from now count less (about
  half), so an RB2's big games while the RB1 was hurt count less once the
  RB1 is back. When one big game props up his average (say a 150-yard game
  for a 50-yard back), the card says so and gives his average without it.
  That game is flagged, not removed: capping such games tested no better,
  because the pull toward the typical average already absorbs them.
  A back or receiver listed Questionable is trimmed (backs' carries and
  catches 14%, other markets 4-10%): listed players who played came in under
  their projections in both 2025 and 2026.
- **What that chance is worth at the price:** expected value. A -150 over has to
  win 60% of the time just to break even; a +100 over only 50%.

When a line has moved since it opened (only with an early fetch, see
worker/README.md), the prop screen says which way; the score ignores it.

The **Explore** tab searches every QB, RB, WR and TE who has played this
season (and still lists the teams). A player's profile shows his share of the
team's targets, carries and snaps, his season stats, an over/under chart for
any prop at any line (starting at the book's line when he has one this week,
else his average), and every game: opponent, result, stats, snap share, and
the games he missed. A prop's **Player profile** button opens it with that
prop and line picked. The data is players.json, written compact (about 70 KB
gzipped) and rebuilt on game days, so a game shows up once it is scored.
Explore also holds **Compare**: any two teams' stat edges, as `python main.py
KC DAL` used to print.

The **Lines** tab covers moneylines, spreads, totals and team totals
(gamelines.json, from nflverse's lines). A backtest over 2,989 games
(`pipeline/tools/backtest_games.py`: fit 2016–23, chosen on 2024–25, confirmed
on 2026) found nothing that beat the closing line. Team ratings from
play-by-play EPA, starting QBs, injured starters, rest and weather all lost to
it. So the tab shows what holds up: each team's chance to win from the
moneyline with the vig removed (favorites won about as often as priced),
spreads and totals as the coin flips they are, and 6-point teaser legs that
cross 3 and 7 (76% over 747 legs; worth it at −120 or better). The model's own
line and what moves it appear as context only, never as a pick.

The row shows the book with the best EV. EV moves the score by up to 20 points
and also caps it: a bet with no edge at its price tops out at 80, however good
the matchup. With no line posted, the score is matchup and usage alone.

Every card is graded. The last data run before each kickoff freezes that
game's cards with the lines then, and the next day's box scores settle them
(`data/v1/results.json`). The app's Track record screen (in Settings) re-scores
them with the current scoring and shows hit rate and profit by score band and
market, and, once there are enough bets, how often the bets we gave a 60%
chance actually won. `npm run record -- --fair-ceiling 0.75` (in `app/`) does the same in
the terminal and compares tuning.

## How it fits together

```
nflverse team stats ─┐
nflverse games.csv  ├─► Python pipeline ─► data/v1/*.json ─► git ─┐
nflverse players    ┘     (GitHub Actions)                        │
                                                                 ▼
                              Expo app ◄── KV ◄── Cloudflare Worker
                                                   (sync every 15 min,
                     The Odds API ──────────────►   odds every 5 min)
```

Sportsbook lines are the one thing that does not go through git: they move
too fast. The Worker polls The Odds API itself and serves `/v1/odds.json`;
see [worker/README.md](worker/README.md#sportsbook-lines). The line-aware score
is computed on the phone (`app/src/domain/chance.ts` and `score.ts`), like
matchup edges.

There is no database, and nothing is computed at request time. The pipeline
commits static JSON; a Worker mirrors it into KV and serves it from the edge;
the app reads it and caches it for offline use. Matchup edges are calculated
on the phone, not on a server, because the thresholds are user settings.

| Path | What it is |
|---|---|
| `pipeline/props/` | the pipeline: sources, transforms, the recommender, the CLI |
| `pipeline/tests/` | 1348 tests, including golden parity against the original script |
| `data/v1/` | generated payloads, committed and served to the app |
| `worker/` | the Cloudflare Worker that serves those payloads from KV |
| `app/` | the Expo app: Props, This Week, Lines, Explore (players, teams, compare), plus matchup and team screens |
| `archive/csv/` | the original CSV archives, 2024-2026 |

## Using it from the terminal

```sh
python -m props show KC DAL        # the matchup table this project started as
python -m props picks --limit 10   # this week's prop leads
python -m props week               # the schedule
python -m props h2h LV KC          # all-time record, era-aware
python -m props build --out data/v1
python -m props validate data/v1
```

## Running the app

Install **Expo Go** on the phone (App Store / Play Store), put the phone on the
same wifi as the laptop, then:

```sh
make phone
```

That serves `data/` and starts Metro with the app pointed at this machine.
Scan the QR code with the iPhone Camera app, or from inside Expo Go on Android.

That is the development loop, and it needs the phone on the same wifi.

Once the Worker is deployed, the data no longer comes from this machine, and
the wifi requirement goes with it:

```sh
make worker-deploy   # once: see worker/README.md
make anywhere        # Metro over a tunnel, data from Cloudflare
```

`make anywhere` works on cellular, in another building. The laptop still has to
be awake, because **Expo Go loads the JavaScript from Metro** and there is no
free way around that on an iPhone:

- EAS Update cannot help. `expo-updates` requires a `runtimeVersion`, and
  ["updates published with the `runtimeVersion` field can't be loaded in Expo
  Go"](https://docs.expo.dev/build/updates/).
- A development build drops Metro, but free Apple provisioning expires after
  seven days.
- TestFlight is permanent and needs the $99/yr Apple Developer Program.

Every dependency here is Expo Go compatible, so keep it that way. On Android
none of this applies: `eas build --profile preview` produces a free APK that
installs permanently and needs nothing running.

### First time: publish the data

Everything downstream reads from GitHub, so the repo has to be pushed and
public before the Worker has anything to mirror:

```sh
git remote add origin https://github.com/<github-user>/props.git
git push -u origin main
```

Then the workflows in `.github/workflows/` start running on their schedules and
commit fresh payloads to `data/v1/`. Replace `<github-user>` in
`worker/wrangler.jsonc` (`ORIGIN_BASE`) and in `app/src/api/client.ts`
(`FALLBACK_BASE`) with the same account.

### Where the app looks for data

In order: `EXPO_PUBLIC_DATA_BASE` (what `make phone` sets), then
`extra.dataBase` in `app.json` (the Worker), then the GitHub raw URL compiled
into `src/api/client.ts`. A URL still containing an unreplaced `<placeholder>`
is skipped, so a half-finished setup falls through to the next source instead
of failing every request.

`make anywhere` sets none of them, so it uses `extra.dataBase` — which is why
that has to hold the real Worker URL before the phone will see live data.

## Development

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e "./pipeline[dev]"

cd pipeline && python -m pytest -q        # pipeline tests
cd app && npm run typecheck && npm test   # app typecheck and rule parity
cd app && npm run test:payloads           # data/v1 parses against the app schemas
cd app && npm run test:detail             # every prop's detail screen resolves its data
cd app && npm run test:gamelog            # profile, chart and search helpers; every card has a profile

make worker                               # the worker against local data, on :8787
make worker-check                         # and what it serves parses too
```

`test:payloads` proves the pipeline writes what the app expects; `worker-check`
proves the thing *serving* those payloads hands them over intact, with the CORS
and cache headers the app relies on.

The team list, stat definitions and market list live in Python and are
generated into TypeScript:

```sh
python -m props codegen --ts app/src/domain
```

`pipeline/tools/gen_teams.py` regenerates `teams.json` from ESPN and
TeamRankings when a team relocates or rebrands (TeamRankings' pages are behind
a bot challenge since December 2026, so expect to fill that part in by hand).

## Things worth knowing before changing anything

- **`softness_rank` 1 means a defense allows the *most*.** A team stat's rank 1
  means the opposite — best. Mixing them up inverts every recommendation, so the
  two are deliberately never called the same thing.
- **The mismatch rule iterates all 20 stats and keeps all 20.** "Passing Yards
  Per Game" compares team 1's offense to team 2's defense; the mirror compares
  team 1's defense to team 2's offense. Those are different matchups. Do not
  deduplicate them.
- **Team stats reproduce TeamRankings' definitions exactly.** They were scraped
  from TeamRankings until it went behind a bot challenge in December 2026, and
  are computed from nflverse now (`pipeline/props/transform/teamstats.py`).
  Checked against TeamRankings' last snapshot, every value and rank matched.
  Four definitions are easy to get wrong: passing yards are net of sack yards;
  a defense's sacks are its opponents' sacks suffered (not `def_sacks`);
  defensive TDs include fumble-return TDs; and a neutral-site game counts as
  away for both teams. A season includes its playoff games. Ranks use last
  season until every team has played this one.
- **Defense-vs-position is blended with last season** by games played, because
  one September game moves a defense twenty ranks. Player usage is *not*
  blended: a player may have changed teams or lost his job, and last year's
  target share would point at the wrong man.
- **An injured teammate's work goes to the men left.** When a player with a
  real share is out (injury report, or off the active roster: IR, released),
  his teammates' usage comes from the games the team has played without him,
  if there are at least two; for a fresh injury his share is handed out in
  proportion, capped at double, and the card trusts it less. Depth is ranked
  among available players, so the backup moves up. The card says which.
- **Head-to-head applies franchise continuity.** Oakland-era Raiders games count
  toward LV, with the era split reported separately. History starts in 1999,
  which is where nflverse starts, and the UI says so.

## Data sources

- [nflverse](https://github.com/nflverse) — game results and schedule
  (`nfldata/games.csv`), weekly player and team stats (the 20 team stat
  tables), play-by-play (first-quarter scores, team EPA ratings and QB value),
  betting lines (in games.csv), injury reports, snap counts, and weekly
  rosters (for injured reserve). CC-BY 4.0.
- [ESPN](https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard) —
  team metadata, and live scores if that gets wired up.

Personal project, a handful of requests a day, identifying User-Agent, no ads,
no claim of ownership over any of this data.

## Prior art

The original scraper was a vendored copy of
[TeamRankingsWebScraper](https://github.com/tymiguel/TeamRankingsWebScraper) by
Tyler Miguel (MIT). It was replaced by a stricter TeamRankings scraper, and
that, in December 2026, by team stats computed from nflverse; the 20 stats and
their definitions are still TeamRankings'.
