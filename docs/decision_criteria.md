# Decision Criteria for Phase 1

**STATUS: PLACEHOLDER — to be completed after Phase 1 results are in hand.**

This document defines what counts as a "large enough" swing to consider the
edge exploitable. It is intentionally left incomplete until we have real numbers —
setting thresholds before seeing data risks p-hacking.

---

## H0-1 (No Latency) — Criteria for Rejection

*To be filled in after reviewing event study output.*

Candidate criteria (not finalized):
- Observed price move > 2× baseline 1-minute standard deviation
- p-value < 0.05 vs. baseline distribution
- Time-to-50%-reprice > 1 minute (i.e., information is not instantly priced)
- Time-to-90%-reprice > 3 minutes (i.e., a window exists to trade into)

**Key question:** Is the reprice fast enough that it's realistically tradeable
(i.e., can a human or script detect the event and submit a taker order before
the move is complete)? A 90%-reprice in <30 seconds is probably untradeable
even if statistically significant.

---

## H0-2 (No Net Edge) — Criteria for Rejection

*To be filled in after reviewing event study output.*

Candidate criteria (not finalized):
- Net P&L per contract > $0.02 (2 cents) above fees at 1-contract scale
- The edge must survive realistic taker spread (not just mid-price to mid-price)
- Edge must be consistent with the confound-CLEAN event (not driven by a
  confounded window where a scoring play explains the price move)

**Key note:** A single game is not sufficient to establish a repeatable edge
even if we reject both H0-1 and H0-2. Phase 1 is proof-of-concept:
does the mechanism exist at all? Phase 3 (full season) tests repeatability.

---

## Go/No-Go Framework

| H0-1 | H0-2 | Interpretation | Next step |
|------|------|----------------|-----------|
| Reject | Reject | Latency exists and is exploitable after fees | Proceed to Phase 2 (tweet pipeline) |
| Reject | Fail to reject | Latency exists but fees eat the edge | Investigate fee optimization or larger moves |
| Fail to reject | — | No measurable latency; market prices instantly | Phase 1 dead end; document finding |
| — | — | Data unavailable (Kalshi retention gap) | Document; try alternate data source |
