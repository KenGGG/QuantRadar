# Frozen historical experiment protocol

- Development observations begin in 2004. Earlier daily closes only initialize causal rules. Expanding folds independently rerun the entire optimizer using data through the previous year, then score the following calendar year from 2012 to 2019.
- The final historical partition begins 2020-01-01. The development phase truncates price observations at that boundary and writes the rule choices and SHA-256 fingerprints of the development record, executable, index files and ETF files before the validation command.
- Initial hypotheses cover symmetric 20% bear and rebound with nearby thresholds, MA crossover, absolute momentum, trailing stop with trend reset, and a three-signal vote. Feedback generates separate confirmation, entry gate, consensus, and fractional exposure hypotheses from the best scored simple structures. Three-round budget with early termination after under 20 bp eligible improvement. Eligibility requires positive median annual risk-adjusted advantage and wins in at least 60% of eligible development years. The score equals excess CAGR plus 0.75 times the absolute drawdown reduction versus matched buy-and-hold.
- The index accounts value and execute at daily closes, with each decision lagged to the next US session close. This is a USD price-index proxy and omits dividends. Real ETF price-path accounts use fund-level CNY adjusted opens and closes and map completed US closes strictly earlier than the China session date. ETF market paths already embed FX and market pricing effects. No second FX conversion is applied.
- Portfolios begin with two equal, separately financed sleeves and no cross-sleeve rebalance. Partial positions trade on target changes and otherwise drift. Cash earns zero. Each reset window starts flat and pays initial acquisition fees. There is no terminal liquidation fee because ending value is marked to market.
- Fees and modeled slippage are expressed as proportional one-way costs of 0, 10, 25 and 50 bp. Standard Sharpe uses zero cash rate and 250-session arithmetic-return annualization. Annualized return is geometric, with 250 sessions per year. Buy-and-hold and half initially invested controls pay the same modeled costs.
- The final historical risk-adjusted screen uses positive base and stressed scores, positive scores in at least 60% of at least three available broad subperiods and positive results at both nearby parameter settings. Rejected development and final candidates do not get an additional holdout attempt. The final partition is a chronological historical holdout, with no claim that the public market events in it were previously unknown.
- Opening fills are modeled from daily bars and positive reported day volume. This does not establish bid/ask, auction fills, queue priority, lot-size cash residuals or price-limit availability. NAV dates lack trustworthy point-in-time publication/quote stamps, so the backtest omits a historical premium gate and ETF operational qualification remains false.

## Reproduction and recorded outcome

From the repository root, pass a new output path to each step.

```powershell
$Replay = './docs/research/qdii-timing/results/replay.ps1'
$Output = './var/qdii-timing-replay'
& $Replay development -Output $Output
& $Replay validation -Output $Output
.venv-v2/Scripts/python docs/research/qdii-timing/results/audit.py
```

The last command audits the checked-in result files. Compare a replay against the hashes in `loop-audit.json` using the same dependency versions. Code/data digests and the prior-artifact checks are enforced by the validator itself.

Each full-development run and each of the 16 expanding refits evaluated 13 seeds and eight structural children. The tied highest-median simple parents in both full-development runs were the 16% and 20% bear/rebound rules. In round two, each parent generated a five-session entry confirmation, an MA200 entry gate, an MA200 consensus, and fractional bear/MA200 exposure. No hypothesis passed the eligibility gate. Both indices and all 16 expanding folds fell back to hold. The two full loops reached the convergence stop before round three. See `development.json` for every score, annual metrics and rejection reason.

`validation.csv` contains 763 historical result rows at different assets, periods, costs and rules. These are related scenarios, with overlapping histories. `daily.csv.gz` contains 165,807 rows for 140 asset-rule combinations at 10 bp on their full holdout or matched portfolio overlap. `qualification.json` identifies the fallback and holds qualification false.

The first validation invocation assigned 159612, 513650 and 159655 to the wrong benchmark. The affected output was quarantined. The corrected run uses four SPX funds and five NDX funds, with identical development and executable hashes and unchanged selections and boundary. The correction and corrected seal/run timestamps are in `run-record.json`.
