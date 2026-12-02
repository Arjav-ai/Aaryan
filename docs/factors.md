# Factors: what bookmakers use, what Prop Finder uses, what was tested

Every factor below was either used, tested on games the model had not seen (and kept only if it helped), or is not
available for free. "Helped" means a better score on unseen games, not just on the games used to build the model.
Most factors that sound important turn out to be already inside something the model has (for example, rest is mostly
already in a player's recent minutes), or too small to see in the data we have.

## Used today

| Sport | Factor | How |
|---|---|---|
| All | Recent form | weighted recent games (player props), team ratings (games) |
| All | Opponent strength | what the opponent allows (props), opponent rating (games) |
| All | Home advantage | built into every game model (NBA court, NFL/college field, football pitch) |
| NBA | Back-to-backs | game model |
| NBA | Injuries (Out/Doubtful) | game model adjusts for missing players; cards flag teammates out |
| NFL / college | Role (attempts, carries, targets) | a player only gets a projection while he has the role |
| NFL / college | Game script | anytime touchdown scaled by the team's implied points from the bookmaker's own line |
| Tennis | Elo ratings, 4 seasons | ATP and WTA |
| Tennis | Court surface | men only (+0.003 log-loss); did not help for women, so off |
| Tennis | Best of 3 / best of 5 | game-by-game simulation |
| Football | Attack/defence ratings, league level | Dixon-Coles style model incl. European cups |
| NBA props | Self-correction from last game, by cause (minutes / per minute) | re-learned every refresh, on only if it helps on unseen games (`selfcorrect.py`) |
| All | Recalibration | prop types that lean one way over 300+ predictions and 5+ days get shifted |

## Tested and NOT used (no out-of-sample gain)

| Sport | Factor | Result |
|---|---|---|
| NBA | Rest days, 3 games in 4 nights, back-to-back (beyond the game model), road-trip length, altitude (Denver/Utah), time-zone change | 1,201 unseen games, all p > 0.28 for margin and total |
| NBA | Bookmaker spread/total as prop inputs | log-loss change between -0.002 and +0.001 |
| NBA | Teammates out as prop inputs (1 season) | no gain over 13,943 player-games (re-tested with more seasons, see below) |
| NFL / college | Home field on player props, short week, own bye, opponent bye | directions flip between the two halves of the data; the few z > 2 results are what chance gives in 36 tests |
| NFL / college | Bookmaker lines as prop inputs | only anytime TD helped (kept, see above) |
| Football | Fixture congestion (days since last match, both teams) | 2,480 unseen matches, no coefficient significant, directions contradict |
| Football, NBA teams | Recent prediction errors (form beyond the daily refit) | no carry-over: correlation -0.01 to +0.01 |
| Football | Referee (Premier League only; no free referee data for other leagues) | cards: no gain (z = 0.0), fouls: z = 1.2, 1,260 unseen matches |

## Not available for free

- Confirmed starting lineups before the official release, and late scratches (bookmakers react within seconds).
- Player tracking data (speed, shot quality, defender distance), coaching/rotation plans.
- Betting volumes and sharp-money moves; other bookmakers' prop prices (only DraftKings game prices, via ESPN).
- Referee assignments for most football leagues; NBA referee crews are published but not in any free history we have.
- Tennis: injuries/withdrawals, fatigue from previous matches' length, ball/altitude conditions per tournament.

## The only honest scoreboard

None of the above proves the page beats a bookmaker. Record > *Vs bookmaker* saves every price typed before kick-off
and compares the model with the bookmaker's margin-free chance once results are in. Judge the model there, after 300+
compared bets, and per market type.
