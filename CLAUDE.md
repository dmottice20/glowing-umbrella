# FSU → Kalshi Latency Study

**Phase 1 objective:** Test whether injury news creates a measurable, exploitable time delta before Kalshi prediction-market prices reprice. Offline research only — no live trading, no capital at risk.

## Project structure

```
config/games.yaml          # game/event config — edit here to add new games
config/reporters.yaml      # beat reporter roster (Phase 2 stub)
data/raw/kalshi/           # immutable API response files
data/raw/espn/             # cached ESPN play-by-play
data/events/               # manually curated injury event data + tweet CSVs
data/processed/            # cleaned, analysis-ready outputs
src/config_loader.py       # shared config + path helpers
src/kalshi_client.py       # Kalshi REST API client (RSA auth)
src/fee_model.py           # Kalshi taker fee calculator
src/fetch_kalshi.py        # Step 1+2: ticker verify + candlestick/trade pull
src/fetch_espn_playbyplay.py  # Step 4a: ESPN play-by-play (confound source)
src/confound_check.py      # Step 4b: flag scoring plays in event window
src/event_study.py         # Step 5: H0-1 and H0-2 analysis
notebooks/phase1_fsu_stanford.ipynb  # exploratory analysis
docs/research_log.md       # confirmed events + data-availability findings
docs/decision_criteria.md  # what counts as "large enough" (TBD after results)
```

## Running the Phase 1 pipeline

```bash
# 0. Set up environment
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # fill in Kalshi API credentials

# 1. Verify Kalshi ticker + pull data
python src/fetch_kalshi.py --game_id fsu_stanford_2025_10_18

# 2. Pull ESPN play-by-play (for confound check)
python src/fetch_espn_playbyplay.py --game_id fsu_stanford_2025_10_18

# 3. Run confound check
python src/confound_check.py --game_id fsu_stanford_2025_10_18

# 4. Run event study
python src/event_study.py --game_id fsu_stanford_2025_10_18
# -> outputs data/processed/fsu_stanford_2025_10_18_event_study_report.txt
```

## Adding a new game

Edit `config/games.yaml` only — no code changes needed. The scalability contract:
one YAML entry per game, all scripts consume it via `config_loader.get_game(game_id)`.

## Key constraints

- **Raw data is immutable.** Never overwrite `data/raw/`. Re-fetch to a new file if needed.
- **Credentials stay in `.env`.** Never hardcode API keys. `.env.example` is the template.
- **Log data gaps loudly.** Missing Kalshi data is a valid outcome; surface it, don't swallow it.
- **No live trading.** This project is pure offline research through Phase 2.

## Hypotheses

- **H0-1 (no latency):** No detectable time delta between injury event and Kalshi price reaction.
- **H0-2 (no net edge):** Any observed swing does not produce positive EV after Kalshi taker fees.

A "fail to reject" is a valid, useful outcome. See `docs/decision_criteria.md` for thresholds.

## Known Phase 1 event

- **Game:** Florida State @ Stanford, Oct 18 2025
- **Event:** Tommy Castellanos (QB, FSU) removed via concussion protocol after targeting hit
- **Wallclock (est.):** `2025-10-19T05:49:35Z` (derived from first tweet at 05:50:09Z)
- **Confidence:** HIGH (targeting call + postgame confirmation)
- **Tweet data:** `data/events/fsu_stanford_2025_10_18_injury_tweets.csv`

## Out of scope for Phase 1

- X/Grok tweet scraping pipeline
- Multi-reporter confidence-tier system
- Full FSU season loop
- Live trading / order placement
- Kelly sizing
