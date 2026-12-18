# 🏀 Bracket Playbook

**Live app:** https://bracket-playbook.streamlit.app

A March Madness tool that builds a smart set of brackets for you or your whole group. Each person gets 25 brackets. They're picked together so they cover different outcomes instead of all betting on the same thing.

## How to use it

1. **Start a group.** Give it a name and say how many people are in it.
2. **Share the link or group code.** Everyone opens the app and joins with the code.
3. **Claim your set.** Each person puts their name on one set of 25 brackets.
4. **Enter your picks.** Go round by round and copy each bracket into ESPN. Tap **Done, next bracket** to track your progress.

Every group is kept separate, so a group of 3 and a group of 7 each see only their own brackets and who has filled out what.

## How it works

- **The model.** Win chances come from Barttorvik's adjusted efficiency margin (offense minus defense). Each point of difference is worth about 0.105 in log-odds. It was trained on the 2013–2025 tournaments and picked over other options because it had the best walk-forward log loss (0.535 vs 0.569 for seed alone).
- **Public picks.** The app estimates what everyone else is picking, using ESPN's "Who Picked Whom" / People's Bracket numbers when they're available. That way it can find value where the public is wrong.
- **The portfolio.** It simulates thousands of tournaments and picks the set of brackets that gives the best chance of at least one finishing in ESPN's top 1%, or of winning a private pool of the size you enter.
- **Results.** In backtests from 2015 to 2025, 25 optimized brackets reached the top 1% in 6 of 10 years. Spreading 25 brackets across champions did that in 2 of 10.

## Files

| File | What it is |
|---|---|
| `bracket-playbook/app.py` | The Streamlit app (main file) |
| `bracket-playbook/mm_engine.py` | Simulation, public-pick model and bracket optimizer |
| `bracket-playbook/group_store.py` | Saves groups and claims (Google Sheet online, local files otherwise) |
| `bracket-playbook/app_config.json` | Model settings |
| `bracket-playbook/fields/` | Tournament fields by year, plus a TEMPLATE for new years |
| `bracket-playbook/team_colors.csv`, `team_logos.csv` | Team colors and logos |
| `bracket-playbook/8_get_logos.py` | Rebuilds `team_logos.csv` |
| `.streamlit/config.toml` | Dark theme |

## Updating for a new year

1. Copy `fields/TEMPLATE.csv` to `fields/2027.csv` and fill in all 64 teams with their seeds and BADJ EM.
2. After Selection Sunday, add the public picks as `fields/2027_public.csv`.
3. Run `python3 8_get_logos.py` and upload the changed files. The app updates on its own.

## Notes

- Personal project, with no affiliation with ESPN, the NCAA or any school. Team logos belong to their schools.
- Never upload `secrets.toml`. Secrets go in the Streamlit Cloud app settings.
- The app goes to sleep after 12 hours with no visitors. It wakes back up when someone opens it.

Built by Owen Williams.
