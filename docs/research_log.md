# Research Log

Running log of confirmed injury events, ticker verifications, and data-availability findings.

---

## Game: Florida State @ Stanford — October 18, 2025

### Injury Event: Tommy Castellanos

**Status:** CONFIRMED (HIGH confidence)

**Player:** Tommy Castellanos, Starting QB, Florida State Seminoles

**Injury type:** Concussion protocol (removed from game after targeting hit)

**Targeting call:** Stanford safety Mitch Leigber ejected for targeting.

**Backup QB:** True freshman Kevin Sperry entered at QB.

**Scoreline at injury:** FSU trailing Stanford 20–13, ~1:55–2:00 remaining in 4th quarter.

#### Wallclock Timestamp Derivation

The physical play occurred before any public tweet. First social media reports appeared at
`2025-10-19T05:50:09Z` (UTC). The hit itself is estimated at **`2025-10-19T05:49:35Z`**
(~30 seconds before the first tweet, consistent with broadcast delay + typing time).

`games.yaml` uses `wallclock_ts_confidence: "estimated_-30s_from_first_tweet"`.

Full tweet dataset: `data/events/fsu_stanford_2025_10_18_injury_tweets.csv`

#### Tweet Timeline (UTC)

| Timestamp (UTC)      | Author                  | Signal                              |
|----------------------|-------------------------|-------------------------------------|
| 05:49:35Z (est.)     | —                       | **Estimated play time (T₀)**        |
| 05:50:09Z            | @ByJayClemons           | First "nasty hit on Castellanos"    |
| 05:50:21Z            | @StewieG_18             | Confirms hit                        |
| 05:51:04Z            | @__liamrooney           | **Beat reporter** (Tallahassee Dem) |
| 05:53:10Z            | @BSonnone (247Sports)   | Kevin Sperry in for FSU             |
| 05:54:54Z            | @RedditCFB              | Targeting + 2-min mark confirmed    |
| 05:56:19Z            | @YahooSports            | Major outlet confirms out           |
| 05:58:19Z            | @espn                   | ESPN confirms targeting + Castellanos out (video) |

The ~8-minute lag from T₀ to ESPN coverage is the Phase 1 "information cascade" window
we are testing against Kalshi price movement.

#### Sources

- Targeting call: live broadcast / official game record
- Postgame: FSU team confirmation of concussion protocol
- Social media: `data/events/fsu_stanford_2025_10_18_injury_tweets.csv`

---

### Kalshi Ticker Verification

**Status:** UNVERIFIED (as of repo creation — see Step 1 task)

**Candidate ticker:** `KXNCAAFGAME-25OCT18FSUSTAN`
**Derived from:** Kalshi web URL slug (not API-confirmed)
**Pattern assumption:** `{SERIES}-{YY}{MON}{DD}{AWAY}{HOME}` — home/away ordering in suffix not confirmed

**Next action:** Run `python src/fetch_kalshi.py --game_id fsu_stanford_2025_10_18`
to verify ticker and update `games.yaml` `kalshi_ticker_source` field.

If ticker returns 404 or wrong market: fall back to series search via `search_markets(series_ticker="KXNCAAFGAME")` — see `src/kalshi_client.py::search_markets`.

---

### ESPN Event ID

**Status:** UNKNOWN — `espn_event_id: null` in `games.yaml`

**Next action:** Run `python src/fetch_espn_playbyplay.py --game_id fsu_stanford_2025_10_18`
which will auto-discover via ESPN scoreboard API and update `games.yaml`.

---

### Data Availability Notes

*(To be filled in after running fetch scripts)*

- **Kalshi candlestick retention:** Unknown — Kalshi does not publicly document how far back historical data is available. If Oct 2025 data is unavailable, event study cannot proceed and this is a terminal finding for Phase 1.
- **ESPN play-by-play:** Cached locally in `data/raw/espn/` after first fetch.

---

## Phase 1 Checklist

- [x] Identify game and injury event (FSU @ Stanford, Oct 18 2025)
- [x] Pin wallclock timestamp from tweet data (~05:49:35Z)
- [x] Confirm targeting call + postgame concussion protocol
- [x] Save tweet dataset to `data/events/`
- [ ] Step 1: Verify Kalshi market ticker via API
- [ ] Step 2: Pull Kalshi 1-minute candlesticks
- [ ] Step 3: Pull Kalshi trade history (±10 min around event)
- [ ] Step 4: Pull ESPN play-by-play and run confound check
- [ ] Step 5: Run event study (`event_study.py`)
- [ ] Step 6: Write `docs/decision_criteria.md` based on results
- [ ] Step 6: Interpret H0-1 and H0-2 verdicts
