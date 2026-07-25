# ordercare

**C4 Session 1 Reference Agent**

Instructor demo code, not a student template. Domain: e-commerce order support,
fixed for the whole cohort (see `CLAUDE.md` for why). Read `CLAUDE.md` first if
you're picking this repo up to build Session 2 or later.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY
export $(cat .env | xargs)
```

## Files, mapped to the Session 1 run of show

Block numbers match `session-1-flow-guide.md`.

| File | Block | What it's for |
|---|---|---|
| `mock_data.py` | - | Shared in-memory state, used by everything below |
| `tools_schema.py` | - | Tool definitions, identical in both agent variants |
| `naive_agent.py` | 5, 7 | Aha #1 Part A (the break) and the naive side of Aha #2 |
| `harnessed_agent.py` | 7, 11 | The harnessed side of Aha #2, and the Block 11 Break It Live close |
| `demo_cli.py` | 5, 7, 11 | What's actually on screen during all three live demos |
| `loop_patterns.py` | 8 | Vocabulary callout, scroll through, don't run live |
| `spot_the_fluff_contrast.py` | 9 | The "for-loop myth" made literal, show, don't run as a break |
| `reliability_gap_stats.py` | prep only | Quantify the reliability gap during Wednesday rehearsal, never live |

## Rehearsal checklist (Wednesday, per the master outline's operational timeline)

- [ ] `python demo_cli.py --mode naive`, run the Block 5 break prompt 3-4 times,
      confirm it reliably triggers the unsafe call
- [ ] `python demo_cli.py --mode harnessed`, same prompt, confirm it's reliably
      blocked
- [ ] Try the Aha #2 phrasing pair on the naive agent 3-4 times, find a pair that
      reliably shows *some* divergence (`reliability_gap_stats.py` can search faster
      than doing it by hand)
- [ ] Confirm the harnessed agent gives the *same* outcome for both Aha #2 phrasings
- [ ] Time the full break-to-fix sequence once, out loud
- [ ] `git tag session-1-fixed` on the harnessed state once everything above passes,
      this is what Session 2 checks out from
