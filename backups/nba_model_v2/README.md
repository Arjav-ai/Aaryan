# Backup: NBA model v2 (17 Dec 2026)

The NBA game model as published on 17 Dec 2026, commit `eae1960` on branch `claude/iphone-bet-suggester-app-8j0tjj`:
team ratings + tonight's line-up ratings + 85% lean on DraftKings' line.

Tested (walk-forward): margin miss 11.17 points on 1,522 games (team ratings alone 11.55; DraftKings' line 11.00).

To go back to it: copy these four files over `src/betsuggester/`, or run
`git checkout eae1960 -- src/betsuggester/nba_lineup.py src/betsuggester/predict.py src/betsuggester/preview.py src/betsuggester/nba_game_model.py`,
then run `./scripts/refresh.sh`. These copies are reference only: nothing imports them.
