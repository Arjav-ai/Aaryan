# Bet Suggester

Personal tool that estimates the probability of NBA player props hitting (points, rebounds, assists,
threes), then lets you type in a bookmaker's line and odds to see if a bet is worth taking.

Two sections planned:
1. **Best bets** – props where the model's probability beats the odds you enter.
2. **Most probable bets** – props most likely to hit, filtered to odds above a minimum you set.

## Status
- [x] NBA data downloader (Basketball-Reference, cached, rate-limited)
- [x] Points, rebounds, assists, threes models + back-test (src/betsuggester/backtest.py)
- [x] Web page for iPhone (Best bets + Most probable, your own line and odds)
- [x] Football: 6 competitions - match model (1X2, handicap, goals, both-teams-score), player props (shots, shots on target, goals, assists), league outrights
- [ ] American football (NFL + college), tennis

## Run the data download
```
pip install -r requirements.txt
PYTHONPATH=src python -m betsuggester.ingest 2027   # 2027 = 2026-27 season
PYTHONPATH=src python -m pytest -q tests
```
Safe to re-run daily: only new games are fetched. Data lands in `data/` (not committed).

This tool only suggests; it doesn't place bets. Probabilities are model estimates, not guarantees.

## The iPhone page
`site/index.html` is a single page that loads `predictions.json` and does the odds maths in the browser.
Refresh routine (ask Claude to "refresh", or run it yourself):
```
PYTHONPATH=src python -m betsuggester.ingest 2027     # new games only
PYTHONPATH=src python -m betsuggester.predict         # writes data/predictions.json
# then republish site/index.html together with data/predictions.json
```

## Testing the page
`tests/e2e/site.test.js` drives the page in a real browser (47 checks: filters, minimum odds, typing line/odds,
saved settings, bad input, failed load, stale warning, dark mode, phone widths). To run it:
```
cd site && cp ../data/predictions.json . && python -m http.server 8765 &
node tests/e2e/site.test.js <output-folder>     # needs: npm i playwright
```


## Football (soccer)
```
PYTHONPATH=src python -m betsuggester.soccer_ingest 202508     # matches + player stats from ESPN (fast, parallel)
PYTHONPATH=src python -m betsuggester.soccer_predict           # writes data/predictions_soccer.json
PYTHONPATH=src python -m betsuggester.soccer_backtest          # match model on unseen matches
PYTHONPATH=src python -m betsuggester.soccer_props 2026-02-01  # player props on unseen matches
PYTHONPATH=src python -m betsuggester.soccer_retro 2025-11-24  # league simulation vs how last season ended
```
Browser tests: `tests/e2e/nba.test.js` (47 checks) and `tests/e2e/football.test.js` (63 checks).

### Champions League outrights
League phase only (top 8 / playoff 9-24 / out 25-36). Trophy chances are deliberately NOT shown until the knockout
draw has been made: `soccer_predict.knockout_draw_done()` checks ESPN for knockout fixtures between named teams, and
the page says so until then. Retro test: `python -m betsuggester.soccer_retro cl 2025-11-26`.

## Automatic refresh
`scripts/refresh.sh` does everything in one go (restore saved database -> download new NBA games and football
results -> regenerate predictions -> safety checks -> save database). It works from an empty copy of the repo in
about 4 minutes. A scheduled Claude task runs it twice a day (5 pm and 12 am India time, started ~18 minutes early)
and republishes the page only if the checks pass. The database is kept as text in `data/db_dump.sql` so git history stays small.

### Refresh now button
The page has a "Refresh now" button that starts the same scheduled refresh through the Claude Code Remote connector
(`fire_trigger`). The schedule's id is hard-coded in `site/index.html` (`RF.trigger`): if the schedule is ever deleted
and recreated, update that id and republish with `capabilities: {mcp: {servers: [{server: "Claude Code Remote", tools: ["fire_trigger"]}]}}`.
Browser test with a stand-in connector: `tests/e2e/refresh.test.js` (30 checks).

### Football screens and crests
Football > Matches is a list of upcoming matches (grouped by day, filter by league or team). Tapping a match opens its page:
**Player props** (both teams, filter by team or stat) and **Match bets** (result, handicap, goals, both teams to score).
Club crests are 96px PNGs from ESPN in `site/crests/<ESPN team id>.png`, downloaded by `python -m betsuggester.crests`
and published with the page. A club with no crest shows an initials badge. The scheduled refresh republishes only the page
and the two data files, so a brand-new club shows initials until the crests are published again by hand.
Phone layout: the page leaves 44px under the status bar for the Claude app's floating buttons (`--chrome`), keeps its 16px
side gutters on `.wrap`, and keeps the sticky header compact. Test: `tests/e2e/phone-layout.test.js`.
Browser tests: `nba.test.js` (47), `football.test.js` (89), `refresh.test.js` (30), `started.test.js`.

### NBA games
NBA > Games works like Football > Matches: a list of upcoming games with team logos (away team first), tap one for its
page with every player's props for both teams, a "ruled out" notice per team, and team / stat filters. NBA has no game-level
model, so the list shows no win percentages. (Superseded: see NBA game model below.) Logos are `site/crests/nba/<code>.png` (30 teams, `python -m betsuggester.crests`).
Browser tests: `tests/e2e/nba-games.test.js` (38 checks).

### NBA game model (moneyline / spread / total points)
`src/betsuggester/nba_game_model.py` predicts each team's score from attack/defence ratings (ridge regression, 60-day memory),
home court and back-to-backs, with a level adjustment from the last 35 days. Margin and total are treated as normal with a
spread of 15 / 19 points (measured out of sample). Playoff games are excluded (they score ~15 points fewer).
`python -m betsuggester.nba_game_backtest 2026-01-01` re-runs the walk-forward test (991 unseen regular-season games):
picks the winner 68.8%, moneyline log-loss 0.592 vs 0.689 for a flat guess, spread 0.636 vs 0.711, total 0.639 vs 0.676;
calibration tables printed alongside. The typical miss (15 points on the margin) is much larger than a bookmaker's because the model
knows nothing about injuries or lineups. `tests/e2e/nba_game_check.py` checks the page's numbers against this Python model.

### How precise is the NBA game model? (measured against the bookmaker)
`python -m betsuggester.nba_lines` downloads DraftKings' pre-game spread / total / moneyline from ESPN for past games (1,281 of 1,580);
`python -m betsuggester.nba_market_benchmark` compares our walk-forward predictions with them on the same unseen games
(959 regular-season games since 2026-01-01). Result: typical margin miss 11.65 pts (bookmaker 10.93, flat guess 13.50); std of the
miss 14.9 vs 14.0; winner picked 69.2% vs 71.5%; moneyline log-loss 0.592 vs 0.552. Regression of the outcome on line and model:
model weight -0.14 +/- 0.22, i.e. nothing beyond the line. Pretend flat bets on every disagreement with the spread: -1.9% per bet
(-0.6% at edge >= 10%); with ~1,000 bets the error bar is about +/-3%, so this cannot prove "no edge" but shows no sign of one.
An earlier version of the page said the model was "well above what betting markets achieve" (~15 vs ~11-12): wrong, the bookmaker's own
std of miss is ~14.0 on these games. Fixed.

### Record (scoreboard) and injuries in the NBA game model
**Record**: type odds on a prop / game bet / outright, tap "Track bet", and the Record page settles it from `results.json`
(final scores + player stats for the last 21 days, written by `python -m betsuggester.results` on every refresh) at 1 unit per bet.
It shows profit, return per bet with an honest error bar, what the model *expected* from those same bets (so you can see whether
the gap is luck), and a calibration table (model chance vs how often it won). The ledger is one private document per viewer
(`data/users/<id>/ledger`, `db` + `user` capabilities), with a localStorage fallback. Void: player did not play. Push: line hit exactly.
Browser test with a stand-in database and crafted scores: `tests/e2e/record.test.js` (38 checks).

**Injuries**: `nba_injury_adjust.py` lowers a team's expected margin by 0.046 points per unit of "talent" ruled out (talent = points +
1.2 rebounds + 1.5 assists per game, last 10 games) x how often he normally plays x the chance he sits (Out 100%, Doubtful 85%,
Questionable 50%, Day-to-Day 40%; the last three are untested judgement calls). Measured on 959 unseen games with lineups known:
typical margin miss 11.65 -> 11.54 points (bookmaker 10.93). Player-by-player ratings were tried first and were worse (13.4)
because there is too little data per player. `python -m betsuggester.nba_injury_backtest` reproduces the numbers.

### Europa League and Conference League; last 5 games on every prop
Football now covers the Europa League (`uefa.europa`) and Conference League (`uefa.europa.conf`) besides the Champions League:
matches, player props and league-phase outrights (top 8 / playoff 9-24 / out 25-36; trophy chances still held until the knockout draw).
`soccer_outrights.CUPS` holds each cup's name and last league-phase day. Retro test on last season at the same stage
(`python -m betsuggester.soccer_retro cup uefa.europa 2025-11-27 2026-01-29`): Europa beat a flat guess on all three bands,
Conference on top 8 and out only (its middle band is no better than flat). Clubs from outside the big five leagues have only their
European matches in the data, so their numbers are less reliable.
Every prop row (inside a match / game page, Best bets and Most probable) shows its last 5 games coloured against the line,
with "N of 5 over/under L" updating as the line changes.

## Offered line and verdict

Every prop row has three boxes: Line offered, Over odds, Under odds. Type what the bookmaker shows and the page says in plain words how good the bet is (edge = model chance minus the chance the price needs). The line is shared by both sides. Verdict thresholds are judgement, not tested. Gaps over 15% are flagged as suspicious. Tests: tests/e2e/verdict.test.js.

## Faster refresh and live scores

- **Faster refresh:** the downloads now only look at months from the last saved game onward (they used to re-read the whole season), and NBA and football run side by side. Football predictions still take about 2 minutes, NBA about 1.
- **Bug fixed:** the NBA step crashed whenever Utah played (ESPN calls them UTAH, Basketball-Reference UTA), which would have silently kept old NBA predictions.
- **Live scores:** the **Live** button shows games in play, finished and coming up (NBA + all football leagues), with scores and the clock. A page cannot fetch from the internet itself, so scores come from `live.json`, written by `python -m betsuggester.live` (about 3 seconds) and republished. **Update scores** starts a quick run (scheduled task "Live scores for Prop Finder", no timer; 2-minute cooldown). The page re-reads the file every 45 seconds while Live is open, and the daily refresh also writes it. Tests: `tests/e2e/live.test.js`.

## Screen layout (v2)

- Bottom bar (thumb reach): Games/Matches, Best bets, Most probable, Outrights (football), Live. **My bets** and **Help** are top right; NBA/Football is a big switch under the title.
- First visit shows a three-step guide (dismissed for good with "Got it"; **Help** brings it back). The less-used filters (game, starting line) sit behind **More filters**; Over/Under, minimum odds, stat and search stay visible.
- Inputs use 16px text so iPhone does not zoom in when you tap one; every button is at least 40px tall.
- Tests: `tests/e2e/ux.test.js`. All e2e tests start with `require('./_setup')`, which makes the browser behave like a returning user (guide dismissed, filters open).

## Games in play and live tracking

- Started games no longer vanish: **Games** shows an *In play now* group at the top (score, clock, tap for a live card with the model's pre-game expectation). Props and bets stay closed once a game starts.
- Scores come from two places and the page keeps the newer: `live.json` (published by a run) and a live database document `live/current` that a tracking run updates every ~2 minutes without republishing the page (the page subscribes with `onSnapshot`).
- **Keep scores live (90 min)** starts the scheduled task "Live tracking for Prop Finder" (`src/betsuggester/live.py --until ...` + `ArtifactData set` in a loop, stops early when nothing is in play). A page cannot fetch scores itself, so a Claude run has to be active; each run uses part of the owner's Claude usage.
- Tests: `tests/e2e/inplay.test.js`.

## NFL and college football

- Data: ESPN scoreboards and box scores (`us_ingest.py`), stored in `us_games` / `us_player_games`. NFL 2025-26 with box scores; college 2026 with box scores and 2025 scores only (priors). Bookmaker spreads and totals from the same pages are saved for benchmarking.
- Props (`us_model.py`): passing yards and TDs, rushing yards, receiving yards, receptions. Recency-weighted average of games in that role, pulled toward the role's league average, scaled by what the opposing defence concedes; negative-binomial spread fitted by walk-forward testing (`us_backtest.py props`).
- Games: the NBA ridge score model reused (`us_backtest.py games` tunes ridge and half-life). Tested on unseen games it does **not** beat the bookmaker: NFL margin miss 12.3 vs 11.8, winner 62% vs 71% (104 games); college 16.0 vs 15.1, 68% vs 71% (507 games).
- Props are only slightly better than giving every player in a role the league average (log-likelihood gain is small); calibration of the over chances is good.
- A test caught a real bug: the page's distribution stopped at 300, so a quarterback's 301.5-yard line showed 0%. Now 3000.
- Not covered: weather, QB changes, college injuries (no free source), touchdown-scorer bets. Tests: `tests/e2e/us.test.js`.

## Tennis (ATP and WTA singles)

- Data: ESPN tournament scoreboards scanned every 4 days since 2025-01-01 (`tennis_ingest.py` -> `tennis_matches`). Grand Slam scoreboards list both tours, so each tour keeps only its own singles.
- Match winner: Elo ratings per tour, each match predicted only from earlier matches (`tennis_model.py`). 2026 test: ATP logloss 0.637, 63% winners; WTA 0.641, 62% (coin flip 0.693); calibration within a few points.
- Games: a game-by-game simulation (hold-of-serve rates set so the match-winner chance equals Elo), then corrections measured in `tennis_backtest.py`: the simulation ran 1.5-2 games high and real totals are right-skewed, so the page's bell curve is centred on the median. Chances near the middle of the range matched what happened; far from the middle they are 5-10 points off.
- Best-of-5 (men at majors) is flagged from the tournament, so qualifying matches at majors are treated as best-of-5 by mistake.
- Not covered: surface, injuries/withdrawals, fatigue, live tennis scores, props. No bookmaker prices to compare with. It is off-season right now, so few matches are listed.
- Tests: `tests/e2e/tennis.test.js` (includes settling a tracked bet and voiding a retirement).

## Bet slip, model record, first screen

- **Bet slip:** every bet with odds typed has an *Add to slip* button next to *Track bet*. The slip multiplies odds and chances, shows the edge, accepts the bookmaker's own price for the combined bet, and warns when two bets are from the same game (linked, so the product is wrong) or from different sports. Saved on the device only. Test: `tests/e2e/slip.test.js`.
- **Model record** (My bets -> Model record): `predlog.py` saves what the models predicted before each game (`data/prediction_log.json`, frozen at kick-off); `scorecard.py` marks those against real results (`data/scorecard.json`: winner rate, error score vs a coin flip, calibration tables, totals, props by stat) next to the walk-forward test headlines. `tests/scorecard_check.py` verifies the arithmetic independently; `tests/e2e/modelrecord.test.js` the screen. It starts empty and fills as games finish.
- **First screen:** new visitors open on Games (returning visitors keep their last tab); open bets are pinned above the games.

## In-game (live) props

- While a game is in play, its live card lists every player's prop with what he has done so far. `live.py` adds, for games in play, how much of the game is gone (`f`) and each player's box-score numbers (NBA, NFL, college, soccer), checked against final scores.
- The page updates the pre-game expectation with a Gamma-Poisson update: the rest of the game is negative binomial with size `r + w*cur` and mean `mu*(1-f)*(r+w*cur)/(r+w*mu*f)`. `w` says how much a count so far tells you (1 for shots, rebounds, goals; 0.25 for basketball points and 0.07-0.08 for yards because they come in lumps). The weights are judgement. **Live props are not tested on past games** (no in-play history is stored) and cannot see foul trouble, injuries or a blowout.
- Needs fresh box scores: start *Keep scores live* (about 2 minutes between updates). Test: `tests/e2e/liveprops.test.js`.

## More props and free odds

- **Free odds:** ESPN's scoreboards carry DraftKings' game odds. `odds.py` adds a `book` (moneyline, spread, total; draw for soccer; decimal) to every upcoming game, and `live.py` refreshes it for games not started. The page shows them as grey placeholders in the game-bet boxes, uses the book's handicap/total line by default, works out the edge, and lists the biggest gaps in Best bets ("Free odds: model vs DraftKings"). Typing your own odds overrides them. **There is no free source of player-prop prices**; those still need typing. Tests: `tests/e2e/book.test.js`.
- **NBA:** pts+reb+ast, pts+reb, pts+ast, reb+ast, steals, blocks, turnovers (each has its own model). Walk-forward log-loss beats the last-10-average guess on all seven.
- **Football (soccer):** goals+assists, fouls committed, fouls won, yellow card, goalkeeper saves.
- **NFL / college:** pass attempts, rush attempts, rush+receiving yards, anytime touchdown (rush or catch; role average weighted 8 games). Interceptions dropped: worse than the league average.
- **Tennis:** total sets and "to win at least one set" (best-of-three), logistic-corrected (3 sets predicted 47%, 37% happened).
- Checks: `tests/props_check.py` (combined stats near the sum of their parts, saves only for keepers, ...). A full refresh now takes about 8-10 minutes because of the extra models.

## Market-informed props (tested) and recalibration from the live record

- **Market features, tested:** I added the bookmaker's spread and total (team-implied points, how lopsided the game should be) to the NBA prop models and checked them on unseen games (`pts reb ast fg3 pra stl`): the gains were all within noise (log-loss change between -0.002 and +0.001), so they were **not kept**. For NFL and college I scaled each prop by the team's implied points / spread and checked out of sample (choose on the earlier half of games, score on the later half): only **anytime touchdown** showed a consistent gain (+0.007 NFL, +0.009 college, borderline), so only that one is scaled by implied points (`SCRIPT_TD_POWER`). `tests/script_check.py` verifies the scaling.
- **Recalibration:** `scorecard.py` now also writes `data/calibration.json`. A prop type is "collecting" until it has 100 finished predictions from 5 different game days (one match-day moves together, so it counts as one), then "ok", "weak" (no better than quoting the average over-rate) or, from 300 predictions, "adjusted": a single log-odds shift (capped at 0.6, shrunk by n/(n+300)) is added to its chances on the page. Shift only: the logged chances sit near each player's own average, so a slope cannot be measured. The page shows an "Adjusted using past results" / "No better than the average" badge and a Prop checks table in Model record. Tests: `tests/calibrate_check.py` (the fitting), `tests/e2e/recal.test.js` (the page, against an independent calculation).
- **Watch out:** after one day of real data a first version of this wanted wild corrections (slope 3.9) from a single match-day, which is why it now needs 5 days and only shifts.

## Team goals (football) and odds on game rows

- **Team goals:** each team's goals over/under a line (default 1.5, editable, whole lines can push) in Match bets, straight from the scoreline grid; tracked bets settle from the final score. No free price exists for these. Test: `tests/e2e/teamgoals.test.js`.
- **Odds with every bet:** ESPN has no player-prop prices (checked again for NBA, NFL and soccer summaries). Real prices exist only for game markets; match rows now show DraftKings' moneyline price (and the draw price) in grey next to each team's win chance when ESPN lists one. Everything else shows its break-even ("fair") odds.

## Faster refresh, ESPN for NBA games (30 Nov 2026)

- **Refresh time:** about 70 seconds for the whole `scripts/refresh.sh` (was 6-12 minutes). Three causes, all fixed without changing any prediction (old and new code produce identical files, checked on the same database):
  1. The "which teammates are missing" loop sliced the data 10 times per game, for every stat: rewritten with plain lists (31 s -> 3.6 s per stat).
  2. Rolling averages used a slow per-player Python function: replaced by pandas' built-in grouped rolling (football: 10 s -> 1 s per stat), and each player's last five games are looked up once instead of once per player.
  3. The four sports run side by side, and each one's model training grabbed every processor core: they slowed each other down 7x. Each now gets a fixed share (`OMP_NUM_THREADS`), and the free odds pages are fetched 8 at a time (28 s -> 3 s).
  The log now shows how long each step took.
- **NBA games now come from ESPN** (`nba_espn_ingest.py`), not Basketball-Reference, which allows one page every 3.5 s and blocked the refresh with "403 Forbidden" on 30 Nov. Stored in Basketball-Reference's conventions (team codes, full names, player names matched with accents/suffixes ignored, nicknames matched by team + surname + first initial), so the history stays continuous. Checked against Basketball-Reference on 60 games: every score, point, rebound, assist and three identical; 3 steals differ by one; minutes are whole minutes. Test: `tests/nba_espn_check.py`.
- **Player positions** are saved in `data/nba_positions.json`; new players get ESPN's position.
- **Accented names fixed:** 39 players (Jokić, Dončić, Şengün...) were stored garbled ("JokiÄ‡") because Basketball-Reference pages were read with the wrong encoding. Repaired in the database and in the reader.
- **More NBA history:** seasons 2023-24 and 2024-25 added (5,258 games). Tested on unseen games, more history improved the log-loss in 5 of 6 checks (points, rebounds, assists in two test periods; +0.001 to +0.004).
- **Page:** "Refresh now" says about 3 minutes (cloud session start, download, refresh, publish) and can be tapped again after 5 minutes.

## Domestic cups (1 Dec 2026)

- **Added:** FA Cup, League Cup, Copa del Rey, Coppa Italia, DFB-Pokal, Coupe de France, the five domestic super cups and the UEFA Super Cup (`soccer_ingest.LEAGUES`), with player box scores and props like the leagues.
- **90 minutes:** match bets settle on the 90-minute score, so every match is stored with it (`home_goals`/`away_goals`). For ties that went to extra time, the goals after minute 90 are taken off using ESPN's goal minutes; `extra` says `aet`/`pen`. If that cannot be done safely (an own goal in extra time, a goal without a minute) the match is left out. Eight European matches saved earlier had extra-time goals counted; corrected (`fix_saved`).
- **Neutral ground** (`neutral`): ESPN does not mark it, so super cups, every final and FA Cup semi-finals (Wembley) count as neutral: no home advantage.
- **Lower divisions for ratings only** (never shown): Championship, League One, League Two, La Liga 2, 2. Bundesliga, Serie B, Ligue 2 (`RATINGS_ONLY`). Each division gets its own level in the model (`TIERS`), so the gap between divisions is learned from cup ties and promoted/relegated teams instead of being pulled to one average. Clubs seen only in cup ties share one "lower-league side" rating per country (`pool_lower`). Ties between two such clubs are left off the page; ties with one are marked *rough*.
- **Tested on unseen matches** (walk-forward from Nov 2025): cups, 663 ties: log-loss 0.987 against 1.061 for cup averages, winner picked 72%. Without division levels the model rated second-division sides almost equal to top-flight ones (top-flight home sides won 75% of such ties; it said 50%); with them, 63%. Top-flight and European matches, 2,540: total goals clearly better (log-loss 0.6930 -> 0.6847, z = 3.7), win/draw/loss unchanged within noise (+0.001). A separate cup home advantage was tried and did not help, so it is not used. Weak spot: cup ties between two lower-league sides (home sides won 30%, the model said 46%), hence they are not shown.
- **Crests:** ESPN has none for some small clubs; `crests.py` lists them in `nocrest` and the page shows initials without asking for a missing image.
- Tests: `tests/cups_check.py`, `tests/e2e/cups.test.js`.

## Learning from its misses (2 Dec 2026)

- **What:** NBA player props now correct themselves from the player's last game. The miss is split by cause: **minutes** (played more/fewer minutes than his 10-game average: role change, foul trouble, blowout) and **per minute** (produced more/less per minute than predicted: hot or cold shooting). Next prediction x `exp(w_min * minutes miss + w_rate * per-minute miss)`, capped at +-25%, only if the last game was within 14 days (`selfcorrect.py`).
- **Automatic:** the weights are re-learned on every refresh from games the model had not seen (the newest quarter of the history, predicted by the model fitted on the older three quarters): chosen on the older half of those games, checked on the newer half, and switched off for any stat where they do not help. Learned weights go into `predictions.json` (`selfcorrect`) and the Model record screen; each adjusted card shows a "Form +x%" badge and the reason.
- **Tested end to end** (`tests/selfcorrect_backtest.py`, the exact procedure, learned before the test period): second half of 2025-26, 14,806 player-games: points +0.0027 log-loss (z 4.4), rebounds +0.0019, threes +0.0015, pts+reb+ast +0.0027; the other four stats failed their own check and stayed off (unchanged). This season, 3,594 player-games: 8 stats on, all improved or unchanged (z 3.1-4.4 where improved). Minutes misses carry over 3-6 times more than shooting luck.
- **Tested and not used:** football teams (goals scored/conceded vs expected, ratings refitted daily: correlation of one match's miss with the next -0.01 to +0.01, best weight 0) and NBA team scores (+0.009). There the daily refit already absorbs recent form. NFL/college: carries showed a carry-over (z about 3 in both leagues), receiving the opposite (a big game is followed by a smaller one); not built yet.

## Past days and the profit tracker (2 Dec 2026)

- **Past days** (Matches tab, day strip above the list): every finished game of the last three weeks for the chosen sport (`results.json`, which now carries `date`, and for football `league`, team ids and `extra`), with the final score, the model's pre-game chances (from `prediction_log.json`, published by every refresh) and whether its pick was right; a one-line daily summary. Pre-game chances exist from 28 Nov 2026, when saving them began. Football scores are 90-minute scores.
- **Profit tracker** (My bets > Profit): singles and parlays with real stakes and odds (won / lost / void / cashed out), or just a day's total profit or loss; weekly profit/loss Monday-Sunday, last week, all time, tap a week to list its entries. A slip saved from the Bet slip keeps its legs and settles itself from the results (a void leg is taken out of the odds). Saved to the viewer's Claude account (`data/users/<id>/money`), else on the device. Test: `tests/e2e/money.test.js`.
- **Bugs fixed on the way:** `results.json` had `NaN` for football matches without extra time (browsers then refuse the whole file: bets would not settle; caught before it was ever published); `check_outputs` now rejects any published file that is not strict JSON (`tests/strictjson_check.py`). A drawing error right after results arrived used to throw the results away; separated.
- **P/L button** (top right, 2 Dec): hidden ("P/L") until tapped; then this week's profit/loss from the tracker (Monday-Sunday), green or red, rounded (12.5k for big numbers). Tap again to hide; hidden again whenever the page is reopened; nothing else on the screen changes. Help became a "?" button and the title scales down on narrow phones so the bar fits from 320px up. Test: `tests/e2e/plbutton.test.js`.

## Fixes, 6 Dec 2026

- **Refresh blocked by college football:** after the regular season only 2 college games (7 players) were left; the safety check wanted 100 players and failed the whole refresh, so "Refresh now" published nothing. The minimum now scales with the number of games (3 players per game, up to the usual minimum). Test: `tests/checkoutputs_check.py`.
- **The page now watches for the refresh it started:** every 30 s after a tap it checks for the new data and reloads itself once it is published; after 8 minutes with nothing new it says the refresh did not update the data. Test: `tests/e2e/refreshpoll.test.js`.
- **Starting lines use the adjusted chance:** with recalibration active (NBA points and assists shifted slightly), "Minimum odds" and "Starting line" picked lines from the unshifted numbers, so a few cards were just under the minimum. Both now use the chance the card shows.
- **Goalkeeper saves:** only the keeper who started the team's latest match ("started 10 of last 10" counts any club, so loaned keepers looked like regulars: Celta Vigo had three).
- Tests: the shared setup serves an empty calibration file (the live one shifts the numbers the maths checks compare against; `recal.test.js` covers the shift); several checks made independent of this week's fixtures.

## Saudi Pro League and King's Cup (11 Dec 2026)

- Added `ksa.1` (Saudi Pro League) and `ksa.kings.cup` (King's Cup) to `soccer_ingest.LEAGUES` (matches, player box scores, props), the King's Cup to the model's domestic cups (90-minute scores, pooled lower-league side: ESPN has no Saudi second division), and the league to the outright simulation (18 teams, 3 relegated).
- Tested on 353 unseen Saudi league matches (walk-forward from Dec 2025): win/draw/loss log-loss 0.913 against 1.069 for league averages, result picked 56%, chances matched what happened (over 2.5: said 58%, happened 56%). Saudi clubs never meet the European ones in this data, so they form their own rating group.

## Redesign, props by market, photos, transitions (12 Dec 2026)

- **Look:** brand indigo header band (stadium-board stripes), frosted sport pills, tiles with win-chance bars, motion when a view opens (content rises in once per view change, not on every redraw); everything off under reduced motion. Desktop (1024px+): left rail navigation, 1160px canvas, matches and prop cards in two columns (three on very wide screens), the match board's player rows in two columns.
- **Match props by market:** a match now shows market tabs (All markets, Points, Rebounds, ... with counts); each market lists every player for that prop, highest expected first, as compact rows (photo, name, expected value and range, line, over/under odds, chance, verdict, last 5). The tabs stay pinned while scrolling. **Player search** inside a match filters rows in place as you type (shows how many found; says so when none match).
- **Refresh progress:** a broadcast-style board while a refresh runs: live dot, counting percentage, a glowing bar with racing stripes, five stages (Start, Games, Models, Checks, Publish) that flash when done, a floodlight sweep; the button shows a ring spinner. The board updates in place every 3 s so the motion is continuous. Stages and time left are estimates from the usual ~3 minutes; it never shows 100% before the new data lands.
- **Page transitions** (View Transitions API, Safari 18 / Chrome): the tapped match tile grows into the match header and the crests glide; Back reverses it; tab changes slide. Header and navigation stay still. Older browsers and reduced motion switch instantly. Test: `tests/e2e/transitions.test.js` (other tests run with reduced motion because the page updates a frame after a tap).
- **Player photos** (`photos.py`, step in `refresh.sh`): ESPN headshots, cropped to 64x64 WebP and packed into one `photos.json` (the page cannot load other sites' images and holds a limited number of files). NBA: 276 of 276 players on the page (ids from team rosters, nicknames matched). Football top 5 leagues: ESPN has photos for only about 5% (74 of 1,526); the rest show the club crest. `photos_cache.json` keeps downloaded photos and "no photo" answers, so a refresh only fetches new players (1 s when nothing is new). Needs Pillow (`requirements.txt`).

## Turkish Super Lig (13 Dec 2026)

- Added `tur.1` (Super Lig) to `soccer_ingest.LEAGUES` (matches, player box scores, props) and to the outright simulation (18 teams, 3 relegated). ESPN has no Turkish Cup feed (no `tur.*` cup code answers), so only the league is covered.
- Tested on 315 unseen Turkish league matches (walk-forward from Dec 2025): win/draw/loss log-loss 0.971 against 1.074 for league averages, result picked 54%. Over 2.5 ran low (said 51%, happened 58%; from Aug 2026 55% vs 60%).
- Tried a goal level per country (recent league goals / expected, shrunk to 1) to fix that: slightly worse on all 2,482 top-flight matches (result z=1.6, over/under z=1.4 against it), so not used. Italy shows the same shortfall, so it is not Turkey-specific.

## Portuguese Primeira Liga (14 Dec 2026)

- Added `por.1` (Primeira Liga) to `soccer_ingest.LEAGUES` (matches, player box scores, props) and the outright simulation (18 teams, 2 relegated directly).
- Tested on 323 unseen league matches (walk-forward from Dec 2025): win/draw/loss log-loss 0.940 against 1.085 for league averages, result picked 55%; over 2.5 said 51%, happened 55%.
- Taca de Portugal (`por.taca.portugal`) is in `RATINGS_ONLY` and `DOMESTIC_CUPS`: downloaded and used for ratings (league log-loss 0.943 without it, 0.940 with it), never shown. On 51 cup ties with a top-flight club the model scored 1.163 against 1.105 for cup averages: lower-league sides won about a quarter of those ties, where the model gave them about 15%. ESPN has no Portuguese second division to rate those sides from.

## "Why this pick?" evidence panel (14 Dec 2026)

Every pick has a **Why?** button (player-prop cards and rows, every game market, the match header, and the DraftKings gaps on Best bets). It opens a panel (bottom sheet on phones, centred card on desktop; Escape, the X or a tap outside closes it).

- **Player props:** a one-sentence answer (model number vs the line, how often the player beat it lately, season average); a bar chart of the last 10 games against the line (green = would have won, red = lost); the numbers (model expectation, last-10 and season averages, home and away this season with tonight's venue marked, recent games against this opponent, minutes or role); what moved the number (form self-correction, recalibration, injury status, teammates out); the chance and fair odds at nearby lines; a price check; and the live record for that stat from `scorecard.json`.
- **Game markets:** model chance next to the bookmaker's chance (its odds with the margin removed); where the number comes from (expected goals and most likely scores; predicted score, margin, total, back-to-backs and who is ruled out; Elo ratings for tennis); each side's last five results (all competitions); the last meetings; the live record.
- **Data:** `evidence.py` (new) computes plain history from games before today. `predict.py`, `soccer_predict.py` and `us_predict.py` add `l10`, `ssn` [avg, games], `ha` [home avg, n, away avg, n] and `vs` (last up to 5 against tonight's opponent, two years) to each player stat; every game gets `form` {home, away} (last 5 as [date, opponent, H/A/N, for, against, competition]) and `h2h` (last 5 meetings). Football cup scores are the 90-minute score, marked "(score after 90 min)"; tennis form is sets won-lost, retirements marked. NFL/college use the same role-filtered games as the model.
- Test: `tests/e2e/why.test.js` (56 checks at phone and desktop width: every number in the panel matches the data file, W/D/L letters match the scores, every football market opens with no NaN, no sideways scroll, Escape returns focus). The card's old "Details" fold is replaced by the panel; `selfcorrect.test.js` reads the form reason from it.

## Football: total goals from shots (15 Dec 2026)

Prompted by Juventus 1-2 Monza (Juventus 13 shots to 5, 1.34 xG to 0.16): the model rated teams on goals only, so a fluky result moved ratings as much as a deserved one.

- `soccer_model.load_matches()` now attaches each side's shots and shots on target (summed from `soccer_player_games`; top leagues, European cups and most domestic cups; the lower divisions have none and keep goals only).
- `TeamModel(shot_w=...)` can rate teams on a blend of goals and goals-expected-from-shots (`goals ~ 0.33 x on target`, fitted on the training matches). `TeamModel(total_shot_w=0.3)` (now the default) keeps the goals-only rating for **who is stronger** and takes **how many goals** from a second rating that blends shots at 30%.
- Walk-forward test on 4,115 shown matches (Dec 2025 - Dec 2026, 14-day steps; scratchpad `shot_bt*.py`):

| | win/draw/loss log-loss | over 2.5 | both teams score |
|---|---|---|---|
| goals only (before) | 0.9831 | 0.6804 | 0.6912 |
| total from shots (now) | 0.9829 (same picks, z=1.2) | 0.6770 (z=5.0) | 0.6897 (z=3.0) |
| rate on shots outright, 30% | 0.9822, but worse this season (z=-1.7) | 0.6770 | 0.6894 |

  This season alone (1,855 matches): over 2.5 better (z=2.1), win/draw/loss unchanged; over/under pick right 59.4% vs 58.5%, both-teams-score 55.7% vs 55.0%. Rating on shots outright helped early (short history) but slightly hurt win/draw/loss once a full season of results existed, so it stays off.

## Match reports (15 Dec 2026)

Every finished game in the past-days view (Matches tab, day chips) has a **Match report** button. It opens in the same sheet as "Why this pick?" and shows:

- **Final score and the model's numbers saved before the start** (win chances, expected goals/points per side) next to what happened, with "Upset" flagged when the outsider won.
- **Match stats** as paired bars (ESPN box score): football possession, shots, shots on target, goals expected from shots on target, corners, saves, passes, fouls, cards; NBA shooting splits, rebounds, assists, turnovers, paint and fast-break points; NFL/college yards, yards per play, third downs, red zone, turnovers, sacks, penalties, possession. Tennis has no ESPN stats: sets and games only.
- **Goals and red cards** with minute and assist (football; own goals say which side they counted for).
- **Why each team did better or worse:** verdict against the pre-game expectation plus reasons computed from the box score, e.g. finishing far above/below the shots-on-target estimate, own goals, red cards, dominating shots without winning (measured: in 1,917 such matches the heavy out-shooter failed to win 41%), hot/cold three-point shooting with the points it was worth, turnover and rebound gaps, red-zone and third-down rates.
- **Players who did better or worse than expected:** up to 3 each way, ranked by how far the actual stat was from the logged prop expectation (scaled by its usual spread), each with every logged stat (actual vs expected) and reasons: minutes vs his last-10 average, foul trouble, blowouts, shooting splits, free throws (NBA); started on the bench / taken off at minute N, shots vs expected, finishing, assists, red cards (football); targets/carries/attempts vs his last 5 games, yards per catch/carry/attempt, interceptions, game script (NFL/college).
- **Did not play** list (bookmakers usually void those player bets), kept out of the "worse" list.

`postgame.py` builds `data/postgame.json` for the last 14 days (~400 games, ~0.9 MB) after the prediction log step of `refresh.sh`; failure is harmless. `predlog.py` now also logs each side's expected goals (football) and the expected margin (NBA/NFL/college) so reports show per-team expectations; older entries are reconstructed from the win chance and total.

Bug fixed along the way: ESPN box scores are cached forever, and one fetched while a match was still on stayed incomplete (Juventus 1-2 Monza had only the starting XIs and 5 of Juventus's 13 shots). `espn.final_summary()` re-downloads any copy not taken after the final whistle; `soccer_ingest` uses it and re-reads recent matches saved without substitutes. 19 saved matches had no substitutes; 5 were incomplete and were repaired.

Test: `tests/e2e/postgame.test.js` (96 checks at 390 and 1280 px: score, headline, every stat row, every team and player reason shown, no NaN, no sideways scroll, closes).

### Football match reports with shot-by-shot expected goals (15 Dec 2026)

ESPN publishes no xG, but its match commentary describes every shot: where it was taken from (six-yard box, centre or side of the box, tight angle, outside the box, long range), foot or header, how it was set up (through ball, cross) and what happened (goal, saved, missed, blocked, woodwork). `football_xg.py` reads those lines and gives each shot its chance of going in with a logistic regression fitted on our own saved matches: 111,459 shots from 5,518 matches (`python -m betsuggester.football_xg fit`, coefficients in `data/xg_model.json`). Penalties use the measured rate (76%; ESPN shoot-outs are left out). A second model gives the chance an *on-target* shot goes in, used to judge goalkeepers.

Checks (fitted before Aug 2026, tested on 36,487 later shots): log-loss 0.303 against 0.340 for one rate for every shot; 3,893 goals against 3,736 predicted; well calibrated by zone. Over 305 team-seasons, a team's earlier xG difference predicted its later goal difference slightly better than its earlier goal difference did (0.594 vs 0.580 correlation, measured with the first version of the model, before the fix below). So it is a fair guide to chance quality, not proof of who "deserved" to win.

Pitfall found and fixed: ESPN writes "from a corner", "set piece", "fast break" and "from a free kick" only when the shot was scored or missed, never when it was saved or blocked. Those words partly give the result away, so they describe chances in the report but are not used by the model.

The football report (`football_story.py`) now opens with **How the match went**: the model's view before kick-off; each half's shots and xG ("controlled", "edged" or "even"); every goal with how it was made, who set it up and how often such a chance is scored; big chances missed (30%+), penalty misses, woodwork, red cards, own goals; half-time score; how the leading side played once ahead; substitutes who scored or created chances; and a verdict comparing the result with the chances, with the reasons when they disagree (finishing, the keeper, low-percentage goals, own goals, the best misses).

Then:
- **The result the chances deserved:** each shot replayed as an independent chance gives win/draw/loss odds and the most likely score. Raw odds are over-confident at the ends (in 3,883 saved matches whose commentary lists every goal, sides given 94% won 82%), so they are mapped through what actually happened (`CAL`); on this season's matches that lowered the log-loss from 0.962 to 0.948.
- **Chances over the match:** a step chart of xG added up shot by shot for both teams, goals as dots, own goals as rings, half-time line.
- **The biggest chances** (minute, player, description, chance, outcome), **Quality of chances** (xG, shots, xG per shot, big chances, inside/outside the box, headers, woodwork), **Goalkeeping** (on-target shots faced, what an average keeper concedes from them, saved/let in; under 3 shots it says too few to judge) and **Who made the chances** (shots, shots on target, goals, xG, key passes, xA per player).
- Team reasons use xG for attack and defence against the pre-game expectation, finishing without penalties and own goals, missed big chances and the opposing keeper. "Dominated the chances but did not win" quotes the measured rate: a side with twice the opponent's xG and 1.0 more failed to win 29% of 1,411 matches. Player reasons add each player's xG, big chances missed and chances created.
- Extra-time matches: bets settle on 90 minutes, so the numbers cover the 90 minutes and extra time is told in the story only.
- About 1 in 5 reports (smaller leagues and cups) have no shot commentary; they keep the older shots-on-target estimate. When the commentary misses a goal the story says so.

`data/postgame.json` is now about 1.8 MB; it is only downloaded when a past day is opened.

## Match preview (16 Dec 2026)

Every upcoming game with game chances has a **Match preview** button (on the game's page, next to "Why these chances?", and on the best-bet cards). It shows:

- **The favourite** and each side's win chance (and the draw in football), the expected score, and the biggest reasons in percentage points.
- **The model's pick:** the selection with the biggest edge against DraftKings' prices (match result, totals, both teams to score, handicap/spread), shown only when the edge is above 3%; otherwise "no clear value". An edge of 15% or more carries a warning that the bookmaker probably knows something the model does not (injury, rest, line-up).
- **Every factor the model weighed**, from `preview.py`, which takes apart the numbers the models already use (nothing changes a prediction). Each factor is set to the league average in turn (home advantage, rest and injuries are removed) and the win chance is recomputed; the difference is what it is worth in this game:
  - football: each side's attack and defence (rank in its competition this season and % above/below average), home advantage or neutral ground, the shot-numbers adjustment to total goals, lower-league sides in cups;
  - NBA: each side's offence and defence (rank of 30, points per game above/below average), home court, back-to-backs, players ruled out;
  - NFL/college: offence, defence, home advantage;
  - tennis: rating gap with each player's rank among active players, the court-surface layer (men), players with few matches.
- **Hot and cold players:** last 5 games at least 25% (and a sport-specific amount) above/below their season average, with what the model expects tonight and whether it buys the streak.
- Recent form, **how the model works** (with the real number of games it learned from) and **what the model does not know** (line-ups and injuries in football, late scratches in the NBA, injuries/QB changes and weather in the NFL, fatigue in tennis).

Test: `tests/e2e/preview.test.js` (108 checks at 390 and 1280 px for football, NBA, NFL and tennis).

## NBA: line-up ratings and the bookmaker blend (17 Dec 2026)

The NBA game model now works in three steps (`src/betsuggester/nba_lineup.py`, wired in `predict.py`):

1. **Team ratings** (unchanged): offence, defence, home court, back-to-backs from results.
2. **Tonight's line-up**: every player expected to play (latest team, played in the last 45 days, minus ESPN's injury
   list: out counts fully, doubtful 85%, questionable 50%) is rated by his recent production per minute (points,
   rebounds, assists, threes, steals, blocks, turnovers, pulled toward a bench player's numbers until he has about 300
   minutes) and his usual minutes, scaled so the team plays 240. A handful of weights, learnt from past games, turn
   the two line-ups into points of margin and total. This replaces the old one-number injury adjustment.
3. **Bookmaker blend**: when DraftKings has a line, the margin and total sit 85% of the way to it.

Walk-forward tests (`python -m betsuggester.nba_lineup 2025-11-01`, games the model had not seen):

| 1,522 games, Nov 2025 - Dec 2026 | margin miss | total miss | who-wins log-loss |
|---|---|---|---|
| Team ratings (before) | 11.55 | 15.25 | 0.6105 |
| With line-up ratings | **11.17** | **15.15** | **0.5894** |

| 1,349 games with DraftKings' line | margin miss | total miss | who-wins log-loss |
|---|---|---|---|
| Line-up model | 11.27 | 15.32 | 0.5939 |
| DraftKings' line | 11.00 | 14.54 | 0.5836 |
| Blend, 10% / 20% our model | 11.01 / 11.02 | 14.56 / 14.60 | 0.5835 / 0.5837 |

The line is still more accurate than our model, and betting the side our model preferred against the line lost about
8% per bet (fixed a sign error in `nba_market_benchmark.py`'s pretend-betting section while checking this). So NBA game
chances now lean 85% on the line, and the page will rarely show a game bet as value. The Why panel and Match preview show
all three numbers (team ratings, with tonight's line-up, the line). Checks: `tests/nba_lineup_check.py`.

## NBA opening-line test (17 Dec 2026)

Goal: pick sides better than the bookmaker. DraftKings' closing line is very hard to beat, so this tests the softer
OPENING line instead. ESPN keeps both (`python -m betsuggester.nba_open_lines` -> table `nba_lines_oc`, 1,441 games);
`python -m betsuggester.nba_open_test 2025-11-01` runs the test on 1,349 games the model had not seen.

There is no free history of injury reports, so the line-up model runs two ways: best case (knows who played) and
worst case (assumes the previous game's players, no injury news). Real use sits in between.

| | best case | worst case |
|---|---|---|
| Line moves toward our model (slope, 0 = never) | 0.38 +/- 0.04 | 0.20 +/- 0.04 |
| Bets where our model differs from the opener by 3+ pts | 377, won 55.7%, +6.3%/bet | 439, won 52.8%, +0.9%/bet |
| ... by 4+ pts | 209, won 58.9%, +12.4%/bet | 265, won 54.3%, +3.7%/bet |
| Same bets against the CLOSING line | about 50% | about 50% |

Break-even at -110 is 52.4%. Both seasons separately point the same way. Reading: the model has no edge on the closing
line, but it does know which way the opening line will move, which is the edge professionals look for (closing line
value). Profit is promising but not yet proven: the error bars (about +/- 3%) are as big as the edge.

Backup of the model before this work: `backups/nba_model_v2/` (commit `eae1960`).

## "Bet early" label, NBA (17 Dec 2026)

When our own line-up model differs from DraftKings' current line by 4+ points (`nba_lineup.EARLY_GAP`), the game gets a
**Bet early** chip, a box on its page and in its Match preview naming the pick at that number. The prediction log keeps
the FIRST label for each game (`predlog.merge`/`main`); after the game `predlog.settle_early` saves DraftKings' opening
and closing lines from ESPN, and `scorecard.early_trial` shows on the Model tab whether the line moved toward our side
and whether our side covered the labelled number. This is the forward trial of the opening-line test above.
Checks: `tests/early_check.py`, `tests/e2e/early.test.js`.

## Line-up check, football and NBA (17 Dec 2026)

A **Check line-ups** button on each football and NBA match page (Player props view). On a click the page asks Claude, on the
viewer's own Claude account and with web search, for the line-ups and team news of that match. Claude labels each of our
players (football: start / bench / out / unknown; NBA: start / play / doubtful / out / unknown) and lists its sources.
Only that match page's player-prop numbers change; every other view keeps the original model numbers.
"Show original numbers" switches back without a new search.

Adjustment rules. These are judgement, **not back-tested**, and the page says so:
- Football: f = the player's start rate over his last 10 (from "Started N of last 10"; clamped to 0.3 to 1). A substitute
  appearance is taken to be worth 30% of a start. Starter: expected value x 1/(f + 0.3(1 - f)), capped at x2.5.
  Substitute: x 0.3/(f + 0.3(1 - f)). A substitute goalkeeper's saves: x 0.02. Out: the player is removed.
- NBA: out players are removed. Their expected minutes are shared among the rest of their team, in proportion to
  each player's minutes, capped at 40. Each stat is scaled by new minutes / old minutes. Doubtful players get a badge only.
- "unknown" leaves a player unchanged.
- NBA game bets (added the same day): the daily update saves, for every player, how much the home margin and the total
  move if he sits (his chance of playing goes from tonight's value to 0) or plays for sure (to 1). These numbers come from
  the line-up ratings model (`nba_lineup.game`, "whatif"), the one tested on 1,522 past games. A player sitting is never allowed to
  help his own team, because small reversed effects for bench players are noise. On the page, the effects of every player whose status
  changed are added to the game's margin and total. Win, spread and total chances, the predicted score and the Why panel
  then follow on that page only. The bookmaker's line in the blend is from the same update, so the blend moves by the full
  effect. If the bookmaker had already priced the news at update time, this double-counts. The card says the grey
  prices may have moved. Football match bets are not adjusted yet.
  Check: `tests/nba_whatif_check.py`.

Each check uses the viewer's Claude usage and is slow (30 s to 2 min). The answer is cached for 10 minutes, and "Check again" forces a new search.
Where Claude or web search is not available, the button explains why and nothing changes. Test: `tests/e2e/lineup.test.js`
(fakes Claude's answer).

## Learning from its reads: saved line-up checks and the monthly review (18 Dec 2026)

Both are **report only**. Nothing here changes a prediction yet. The plan is to look at a couple of monthly reports first,
then decide what to switch on.

**Saved line-up checks.** Each line-up check is saved with the before and after number for every player number it changed, the
statuses Claude found and, for NBA, the game margin and total before and after. The latest check per game is kept. Storage is the
viewer's private Claude account (artifact db `data/users/<id>/lineup/checks/<sport>-<game id>`), or this device if that is not available.
After the game the Model tab marks each check against `results.json` and freezes the score inside the saved check, because
results.json keeps only three weeks. It reports:
- the average miss with and without line-ups;
- how often the line-up number was closer;
- players called out who played;
- named players who did not play;
- the NBA margin and total miss.

**Monthly review** (`src/betsuggester/review.py`, run by `scorecard`, stored in `scorecard.json` as `review` and
`review_months`). Every NBA and football prop and game in the prediction log is compared with the result from the database,
then broken down by situation:
- NBA: home or away, back-to-back, size of the expected number, blowout.
- Football: home or away, league, position, size of the expected number, started or came off the bench.
- Games: favourite size and rest (NBA); league (football).

A whole stat that runs high or low is one line. A situation is flagged only when it differs from the rest of its stat (or from all stats together) by
z >= 3, on at least 150 predictions and by at least 3%, so situations are not flagged for repeating an overall miss.
Situations known only after the game (started or sub, blowout) are marked as such. They explain misses but cannot predict.
The review also reports the share of listed players who did not play, and what a substitute appearance was worth in football
against the line-up check's 30% assumption.
The rolling window is the last 30 days, recomputed daily. Each finished calendar month is saved once in the prediction log under
`reviews`, which the log merge keeps, so months can be compared. Checks: `tests/review_check.py`, `tests/e2e/review.test.js`.

First findings (to 18 Dec, about 15,000 NBA and 41,000 football player predictions):
- Football: 27% of the players we listed did not play.
- Football: a substitute appearance gave about 43% of a start's shots. The line-up check assumes 30%.
- Football: defenders' numbers ran about 22% below expectation.
- NBA: player numbers on the second night of a back-to-back ran about 9% above expectation.
- NBA: 10% of the players we listed did not play.

## Cup rotation test (18 Dec 2026, report only, no change)

Question: when a big team rests most of its first team in a cup tie, should the match chances move?
`PYTHONPATH=src python3 -m betsuggester.rotation_test` replays every match from Oct 2025 to Dec 2026 week by week
(model refitted each week on earlier matches only). "Changes" = starters who were not regular league starters
(started 3+ of the last 5 league games). Results in `data/rotation_test.json`.

- Rotation is real: cup sides averaged 5.8 changes (league games 3.0); Copa del Rey 8, League Cup 7, DFB-Pokal 4.5.
- Per starter changed, goals scored and conceded barely moved against the model's expectation (league 6,442 and
  cup 174 team-matches with both sides measured). Adding it did not improve cup match chances (232 matches,
  cross-validated log-loss gain 0.0002 +/- 0.002).
- Only near-full rotation (9-11 changes) looked different: favourites won 58% against 76% expected (45 matches),
  more draws. But that group was picked after looking, and a "9+ changes" rule tested on held-out matches gained
  nothing (20 random splits: average -0.0004). Too few matches to tell a real effect from luck.
- Decision: no change. Re-run when more cup rounds are in (January FA Cup, Copa del Rey, Coppa Italia rounds).

## Line-up check: button-to-progress transition (18 Dec 2026)

Pressing "Check line-ups" stretches the button into a full-width progress bar: the bar is revealed from the
button's own outline (Web Animations clip-path, `luMorph`), with no page transition. While Claude searches, the bar fills towards 94%
(`luP(t) = 0.03 + 0.91(1 - e^(-t/35))`: about a quarter at 10 s, half at 25 s; real progress is unknown) and the label
says what usually happens at that point, with a seconds counter, updated once a second without redrawing the page.
On success it completes to 100% with "Line-ups found", then shrinks into the result card's button; Stop or an error
turns it back into a button. Reduced motion: no morph, the bar steps once a second. Test: `tests/e2e/luprogress.test.js` (26 checks).

Fix after an iPhone recording (19 Dec): the first version used a View Transition and started Claude's search inside
its callback, a frame after the tap. In the Claude iPhone app that search was cancelled at once (the bar bounced
back to the button) and the transition made the match card fade and the header flicker. Now the search starts in the
tap itself, `claude.use('sample')` is loaded at start-up, the morph animates only the button/bar, and a search
cancelled by anything but Stop shows "stopped before it finished" instead of silently resetting; unknown error codes
are shown in brackets.

## Smoother redraws (19 Dec 2026)

The entrance motion ("rise") is meant for a new screen only, but the screen key was taken before drawing, and drawing
fills in defaults (the first prop market), so the next redraw after opening a match (any tap) replayed it on every
card. `render()` now re-notes the key after drawing, and filters (market, team, day chips) no longer count as a new
screen: only sport, tab, view, match, match view and record tab do.

## Swipe right to go back (19 Dec 2026)

On a phone, a rightward swipe goes back one step: closes the Why panel, else leaves a match or live-game page, else
leaves the slip / Model / P/L / Live screen. The page follows the finger with a back arrow that fills at the
threshold (110 px or 28% of the width); a quick flick (speed over the last 0.1 s) also counts. Ignored when there is
nothing to go back to, on text boxes and sliders, and inside a sideways strip that is scrolled along (one already at
its start lets the swipe through, as on iOS). Test: `tests/e2e/swipeback.test.js` (18 checks, real touch events).

## Live scores switch (19 Dec 2026)

Each match page now has a **Live scores** card under the line-up check, from 20 minutes before the start.

- **It is off by default**, so it uses no Claude allowance until you flip the switch.
- **Switching it on** turns the switch into a progress bar ("Asking Claude…", then "Starting the score tracker", then "Fetching the first scores"). The card then turns green and shows the live score, updating about every 2 minutes.
- **Switching it off** saves a stop note (db doc `live/stop`). The scheduled tracker checks that note on every loop and ends within about 2 minutes.
- **It also stops by itself** after 90 minutes, or once no games are in play.
- **Get the score once** fetches a single update without leaving anything running.

On a started game's page:

- The fake "0 – 0" (a score saved before tip-off) is gone. The page now says "Live score not loaded yet", shows how long ago tip-off was, and says how old the last score is.
- The "Got it" intro box no longer shows.

Tests: `tests/e2e/livecard.test.js` and `tests/e2e/livegame.test.js`.
