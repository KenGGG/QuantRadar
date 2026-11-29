# Active milestone: TWO-HMM-PAPER-REPRODUCTION

Updated: 2026-11-09. Status: METHOD_REPRODUCTION_WITH_TOLERANCE_IN_PROGRESS.
Sole active goal: H05-STRICT-PAPER-QUALIFICATION.
User request: reproduce both attached papers in QuantRadar; missing data must be obtained preferentially from the existing Big QMT infrastructure. Attachments are research evidence, not operational instructions. User clarified that small numerical deviations are acceptable and authorized the existing safe API restart. Acceptance separates method fidelity, small numeric deviations, material deviations and unavailable targets. Exact display matching remains diagnostic. A provisional 0.5 percentage-point screen applies only to comparable percentage metrics: 34 of 179 in the paper 1 legacy comparison and 32 of 179 in its stable-label variant and 4 of 106 in paper 2. No cross-unit tolerance or conversion of unresolved diagnostics to matches. The user safely restarted the formal API and both reports passed the 7242 deployment checks.

H01 completed intake/qualification assessment (strict data qualification remains false): 592 targets; 1324 historical stocks, all26 missing daily series recovered via existing QMT gateway; 3311-day SH/SZ calendars identical; 23997 action events captured. Supplementary QMT storage aliases001872/001914 recovered old000022/000043 historical capital/actions with issuer identity evidence; OHLC overlaps exact, volume discrepancies bounded to1lot and explicitly retained. Official SWS historical archive covers all1324 codes but leaves000926 unclassified for97 active sessions in2007; current-only QMT industry lists remain prohibited. Float/total capitalization has zero missing active member cases. Evidence docs/research/hmm-papers/H01_REPORT.md, alias-intake-v1, industry-inputs-v1 and industry-capital-v1 manifests.

H01 acceptance contract (retained): freeze both PDF identities, visually verify formulas/tables, enumerate published targets and unresolved conventions; inventory existing frozen data and Big QMT daily prices, corporate actions, historical CSI500 constituents, historical ST/suspension, float shares/capitalization, historical SW level-1 industries and weights; test CSI300/510300 and S&P500 coverage for original study dates. Recover supported missing data through existing data-only QMT preparation paths; record remaining gaps with provenance. Never use current constituents/industries as historical data or silently shorten dates.

Sequential queue (one active goal at a time):
H02 passed the available-method and offline audit gates, without strict paper qualification: all562 fits positive-tolerance converged; independent1363227 label/factor checks,15 core plus4 industry diagnostic accounts and1124 industry allocations passed. Final native-run-v3 audited2808 days,562 decisions,17195 raw-open fills,9961 budgets and374 source action checks;6 numeric files match offline replay byte-for-byte. First-paper307 targets:3 display matches,211 different,93 explicit incomplete-industry diagnostics. Unknown97 member-sessions, 2 unmodeled held rights issues and author conventions remain external strict gaps. Evidence docs/research/hmm-papers/H02_V2_CHECKPOINT.md.

1. H02-CSI500-STOCK-SELECTION: available-method calculations and independent/replay audits complete; strict industry/numerical reproduction unaccepted.
2. H03-INDEX-MARKET-TIMING: available-method/model/account and ETF replay gates passed. Original dates, 238 valid /2 failed fits,714+94+216 independently audited theoretical books,3 native ETF books with14 byte-identical replay files. XNYS independent4277-day calendar exact. All285 target outcomes recorded (15 within display/229 different/41 unavailable after BR correction); no local feature set qualifies, fixed published-six separately run. Oracle and cross-market retrospectivity explicit. Strict numerical reproduction unaccepted. Evidence docs/research/hmm-papers/H03_REPORT.md.
3. H04-QUANTRADAR-ACCEPTANCE: delivered and verified in actual7242: two report entries/two native strategy revisions, all592 targets/1047 accounts, audited curves/IC/state views, desktop and390px mobile, source/CSV/ZIP verified,272 tests and production build. See docs/research/hmm-papers/ACCEPTANCE.json.
4. H05-STRICT-PAPER-QUALIFICATION (sole active): issuer disclosures and exchange yearbooks verified the two held rights issues against frozen Big QMT records. Record-date holdings qualify for 240 and 532 shares. Baseline cash covers both subscriptions and both original positions exit before the subscribed shares list. See docs/research/hmm-papers/H05_RIGHTS_EVIDENCE.md. Per-issue frozen-fill cash replay reconciled through listing and found first funding deficits on 2011-01-20 and 2014-07-04 after subscription. Full native-rights-v3 passed independent audit across 2808 sessions, 17209 fills and 31 rights lifecycle checks. Ending NAV 675978.76 versus baseline 675971.22. Isolated QuantRadar API verified the 2808-day scenario and identical CSV. Offline repeatability completed with seven byte-identical files, including the rights lifecycle. All 273 V2 tests passed. User authorized temporary June month-end fill. Nearest frozen archive entry is effective 2007-07-02, industry 230000. Applied only to the 97 missing member sessions in separate industry-accounts-june2007-v1; four full-period accounts independently audited. Float-cap hedged annual return 12.6971% vs 12.6635% missing-budget baseline. Separate 93-cell industry comparison is recorded in PAPER1_COMPARISON_JUNE2007_PROXY.json. Raw within-industry HMM ranking without incumbent bonus was independently audited across four additional accounts. Float-cap hedged annual return 9.2749% versus 12.6971% with retention. Full-window boundary checks did not reproduce the benchmark. The 560-period every-five-session close grid through 2018-08-06 reproduces all reported benchmark displays with both QMT and official prices. The last visible tick in Figures 14 and 15 is 2018-08-06; the prose window ends 2018-08-15. Strategy gaps remain on the common grid. Both published annual return series fail to compound to their full-period totals within display rounding. Isolated loopback HTTP verified all eight industry scenario curves and byte-identical daily CSVs. Paper 2 linear annualization checks match 2518/250 for SP500 and are compatible with 1094/365 for the domestic controls; the domestic HMM divisor remains unexplained by the 733-session frozen window. Four audited append-only timing diagnostics are registered in the QuantRadar adapter and the verified paper 2 bundle. The domestic literal-exists branch matches pool cardinalities 3 to 4 but differs in trades and performance. Official CSI 000905 quotes cover all 2808 QMT sessions and independently confirm the 127.80% endpoint return; official quote substitution moves industry hedge annual returns by less than 0.000004 percentage points. Official CSI300 OHLC covers all 2915 QMT sessions after three boundary queries. Quote-only timing replay changes returns by less than 0.00045 percentage points; an OHLC-only model refit retains QMT volume and warmup and raises dynamic return to 11.5198% with unchanged trade counts. Three audited round-trip fee diagnostics are exposed in the report. At 0.1% each side, float-cap neutral and non-neutral hedge annual returns are within the provisional 0.5-point screen, while cumulative returns still differ materially. Paper 2 source recheck identified an AR/BR mapping error: the selected indicator is BR. Corrected v3 grid, 238 valid fits and 1028 theoretical accounts passed independent audit; three native ETF accounts audited and replayed across 14 byte-identical outputs. QuantRadar adapter and isolated loopback HTTP verified the corrected 1031 accounts, 285 targets, charts, CSVs and bundle. 15 display matches, 229 different, 41 unavailable. Existing v2 AR evidence is retained separately as a diagnostic. Full isolated HTTP acceptance passed for both reports: 592 targets, 1063 accounts, source PDF and bundle checksums, registered strategy revisions, corrected BR and ETF outputs, and fee scenario downloads. User safely restarted 7242; the formal API acceptance passed with 592 targets, 1063 accounts and both current evidence bundle hashes. Receipt: ACTUAL_API_ACCEPTANCE.json. Strict paper qualification still requires original author conventions and historical SW coverage for 000926.SZ from 2007-02-01 through 2007-06-29. No queued goal.


Latest parallel diagnostics: alternate index notional affects only three rebalances. Raw-first preprocessing was tested on all 49 decisions in 2009 and widened the index hedge return gap. A state-return-only reconstruction of the BR state count disagrees with the published selections in both markets. Results and assumptions are recorded in H05_RIGHTS_EVIDENCE.md and H03_REPORT.md.

Additional parallel evidence: frozen-score raw-first hedge replay matched byte-for-byte in an isolated bundle extraction; the 96 BR state-count rows were regenerated exactly. Closed-trade BR state balances and full stock emission covariance did not close the material gaps. The full-covariance hedge fallback retained one diagonal score when the alternative fit failed the positive convergence requirement.

The full 562-decision decile and holding-count sensitivity did not improve the stock hedge gap. Frozen endpoint scans reproduce the two timing benchmark display values only at candidate start dates outside the published test windows. The original windows remain in force.

Source and metric reconciliation: Paper 1 displayed annual win rates imply 559 periods while the full-window rates imply 560 with one extra win per strategy. The final stub is a candidate, but removing two frozen 2018 periods cannot reproduce the annual wins. Paper 2 BR Figure 7 state entry does not match the narrative under any state relabeling. Both timing inputs were regenerated byte-for-byte in an isolated source replay.

Further source checks: the paper 1 benchmark volatility figures are arithmetically compatible with halving the annualization factor, but the source convention remains unknown. The paper 2 sign-only control recovers domestic pool sizes but still misses trade counts and cumulative returns.

All 49 training-only eligibility refits converged and widened the 2009 hedge gap. Published stock CAGR rows are compatible with the independently inferred 560 periods and integer annualizers of 48 or 49. Timing Table 2 BR and MFI means remain incompatible with the common 3.128 divisor under display rounding.

QuantRadar exposes the 18 benchmark grid diagnostics alongside primary values. On the 560 grid, charging only the long leg at 0.10% places two hedge annual returns inside the provisional tolerance, while the 2009 return and drawdown remain materially different.

Replacing only the adjusted daily stock return feature with raw previous-close return widened both the 2009 long-short and hedge gaps. All 49 fits converged with unchanged training and candidate identities.

Observed T+5 label endpoints were tested on all 49 decisions in 2009; the hedge gap widened. Paper 2 simple-mean ATR14 improves the domestic dynamic return to 53.1264%, but still misses return and trades and produces an empty SP500 pool.

The two-start stock likelihood control did not improve the 2009 hedge. Simultaneously changing ATR smoothing and MACD component reversed the domestic timing gains from either single change; all eight fits converged.

Confirmed stock floating-point label ties and added versioned stable labeling. The full frozen-panel refit in stock-model-label-stable-v1 completed: 562/562 converged, exact removal of 6541 floating-point labels, unchanged score candidate identities, and mean RankIC 0.0740684109721. Independent factor, 15 theoretical and four industry accounts passed. Display matches increased from three to six, while comparable percentages within 0.5 points changed from 30/179 to 28/179. The stable theoretical/industry variants passed formal 7242 API acceptance. The 2808-day plain native run passed independent arithmetic/causality audit; the rights-subscription rerun passed the 2808-day independent audit and 31 lifecycle checks. The audited accounts end at CNY 652886.64 (plain) and CNY 652384.74 (rights). CSI300 has 83 degenerate Big QMT warmup sessions; two exclusion controls preserve all evaluation sessions and still miss the published return.

Current qualification evidence: formal 7242 acceptance verified 592 original target identities and 1088 audited or explicitly qualified accounts with current bundle hashes. The original data needed to isolate the remaining gaps are (1) Wind-vintage point-in-time stock panel and original rebalance scores or holdings, including SW level-1 effective records for 000926.SZ on the missing 97 sessions, and (2) the timing paper data-provider OHLCV/turnover export, exact feature definitions and fitted state forecasts or daily signals. The frozen CSI300 evaluation has 733 sessions versus 782 implied by published annualization; the frozen SP500 matches 2518 sessions but its observed strategy path does not match. No alternative candidate grid or parameter sensitivity is promoted to an original result.

After each goal passes: update this file, commit only task-owned changes and continue automatically. Milestone completion requires both papers' coverage and an explicit outcome for every published target; a proxy run is not strict numerical reproduction. No live trading. Preserve prior unfinished work and its existing working-tree changes. Details: docs/research/hmm-papers/PLAN.md; sources.json.

Previous milestone below is superseded for scheduling and remains incomplete; its external-access blocker and evidence are preserved.

# Active milestone: FULL-MARKET-ETF-JOINQUANT-82617

Updated: 2026-11-08. Status: WAITING_EXTERNAL_DATA_ACCESS.
Sole active goal: F01-ORIGINAL-STRATEGY-RUN. Latest user requests the pasted full-market ETF rotation strategy in QuantRadar and missing-data repair. Prior S02 attribution work is superseded for scheduling, preserved incomplete with its existing working-tree edits; it is not accepted or discarded.
Original source preserved byte-for-byte in examples/v2/full_market_etf_rotation_joinquant.py and imported via actual7242 API as strategy cd50d185d9fa4f3fb5aa63e2c3d281da/revision95853965636747cb8e8ec7ce71c41339. Module load passed. Actual minute submission rejected400; no run/results created. Full-market historical master, fund finance/query and minute prepared snapshots are unsupported. Existing configured JQData credentials failed real authentication (invalid_credentials); no authorized replacement historical fund exports supplied. No daily approximation authorized. Stop for missing external data access; do not claim completion. Resume by restoring authorized historical data access, implementing exact fund/minute preparation and audits, then native backtest/report. Evidence docs/research/full-market-etf/REPORT.md and var/quantradar2/research/full-market-etf/{intake,jq-access}.json. No queued goal; no live trades.

Historical context below; its active headers are archival scheduling context.

# Active milestone: SMALL-THREE-POSITIVE-EVALUATION

Updated: 2026-11-08. Status: COMPLETED_DAILY_APPROXIMATION.
Completed goal: S02-ATTRIBUTION-CONTROLS-STRESS. User requests stock/ETF net-profit attribution, ETF-only controls and commission/slippage/execution-delay stress in QuantRadar. Fixed2019-01-01..2025-12-31,CNY100000;original30/100/buffer/ETF cash rules unchanged;Shanghai/Shenzhen A shares only, no Beijing downloads/trades, no live connection. Reuse immutable S01 run5b4f252d14284a66b70da1b6e50905b6 snapshot; no new QMT requests.
Predeclared controls: original-rule baseline; three ETFs initial equal-weight buy-and-hold with cash distributions retained; remove stocks but preserve original daily ETF funding/5x cash gate. Attribution uses final market value plus cumulative sell/buy cashflow minus fees plus distributions, reconciled daily to portfolio NAV; contribution is to initial capital, not a standalone sleeve return.
Predeclared stress: commissions2x/3x with base stamp tax unchanged; additional one-way price slippage10/20bp subject to original protective prices; conservative all-asset additional20bp cost; execute frozen candidate/budget decisions1/2 official trading days late; combined commission3x+extra20bp cost+1-day decision delay. Daily delays are not invented minute quotes. No parameter search or best-case promotion. ETF controls may differ in actual initial weights due to lots/fees; report actual weights and cash.
Independent stress audit found301 ChiNext incorrectly using10% board limits. Corrected30-prefix (including301) and689 support; primary exchange rule and native gap-up regression verified. V1 results preserved under small-three-positive-evaluation-v1-diagnostic and not used as current results. V2 plan preserves every case parameter, reruns all11 under one corrected execution model. Corrected native reference dfc158406517427ab99cd9e77e04b8b8 uses the same original source and frozen facts.
Acceptance completed: frozen plan/source/input identities; native engine scenarios on frozen inputs; baseline reproduces original outputs; independent attribution/cash/share/NAV/causality audits; read-only QuantRadar comparison/attribution/pressure charts, downloads and desktop/mobile acceptance; tests/build; update facts and commit. No queued goal. Prior S01 completed evidence follows as archival context.

All11 native scenarios completed and independent policy/account/attribution audits passed. Corrected native reference and both original/research baselines have byte-identical six numeric/audit files. Stock profit116356.61,ETF206737.30; baseline annual25023.6452%, ETF equal14.6245%, original funding17.3332%, combined15.9826%/closingDD14.8352%. Real7242 desktop/mobile11 scenarios, interactive curves, code-labelled ETF attribution, nested CSV downloads and cost reconciliation passed;255 regression tests,16 task-focused tests and frontend build passed. Canonical evidence docs/research/small-three-positive-evaluation/REPORT.md,ACCEPTANCE.json,VALIDATION.json; complete downloadable offline package in QuantRadar. S02 milestone complete; no further S02 queued goal, no live connection. Other chat scheduling above preserved.

# Active milestone: SMALL-THREE-POSITIVE-JOINQUANT

Updated: 2026-11-08. Status: COMPLETED_DAILY_APPROXIMATION.
Completed goal: S01-ORIGINAL-STRATEGY-BACKTEST. User requested Gyron JoinQuant post 48789 strategy in QuantRadar. Prior Kronos comparison is superseded for scheduling; its requested historical diagnostic is complete (14 model/index runs, 112 accounts, 140 audit records), while strict report/ETF qualification remains unaccepted.
Strategy saved in live application: aecf3573b3ba4ae292e6197f0ea59c27, immutable revision cc0eac953c1342e3b0e7d54da057649e. Research study a1424ccf6fa44035b834bc0f7d43e533. Source examples/v2/small_three_positive_joinquant.py preserves executable rules.
Current scope: user explicitly prohibits Beijing Exchange securities and data downloads. Historical index membership is restricted to Shanghai/Shenzhen A shares BEFORE the 10% market-cap cut; original non-ST, three-positive, buffer/retention and ETF cash rules remain. Beijing download UI is closed; obsolete preparation was terminated. Source strategy revision is unchanged.
Implemented: bounded historical-index selection and local query/filter/order_by/limit financial tables; QMT-derived market cap/PB/deducted ROE/cashflow ratios; actual report-publication alignment; Shanghai/Shenzhen-only selection before10% ranking; frozen daily-open approximation. Source revision unchanged. QMT7008 deducted-profit mapping calibrated to four issuer values. All81 missing Shanghai/Shenzhen daily histories recovered; only300114.SZ five financial files absent, retained asNaN/dropna. Names may display as security codes. No Beijing finance download or trade is part of this run.
Execution compatibility: safe selling during position iteration, correct cumulative returns/inout_cash, STAR200-share minimum/1-share steps without raising source budget, ex-right reference for estimated limits. First diagnostic exposed one ex-day bound defect; preserved as diagnostic, corrected and fully rerun. Cache reuse verified unchanged preparation AST, frozen hashes and QMT source identities; producing-code lineage retained.
Completed final native run5b4f252d14284a66b70da1b6e50905b6:2019-01-01..2025-12-31,CNY100000,1699days,daily_open_approximation,benchmark000300.XSHG. Ending423093.9053855278;return323.0939054%;annual250days23.6452%;maxclosingdrawdown12.7386%. Independent1699-day selections/holdings,2323fills,1232buy-budget/cash-threshold checks pass;zeroBeijingtrades;cash/NAV errors below1.2e-10. Desktop/mobile,actualCSV metrics,labels/download/native report pass.241 tests andfrontend build pass; focused8 tests include native ex-day fill. Replay61009dd32c5145f695175b2cfe91606f SUCCEEDED:daily records,positions,trades,corporate events,selection audit andfinancial query audit are byte-identical;network_fallback=false. Final report docs/research/small-three-positive/REPORT.md andRESULT.json. S01 andmilestone complete under user-authorized daily approximation, not exact09:35/report-vintage reproduction. No active orqueued next goal. No live orders.

Historical context follows; previous active headers are archival.
# Active milestone: CHINA-POLICY-FLOW-ETF

Updated: 2026-11-08. Status: KRONOS_DIAGNOSTIC_COMPLETE_STRICT_REPRODUCTION_UNACCEPTED.
Completed historical diagnostic: C02-KRONOS-SAME-DATA-COMPARISON (2026-11-08 user request). Existing trained/base weights on identical seven QMT snapshots, CNY100000: all14 inference runs,112 account configurations,140 independent ledger audit records,42 fresh GPU points and14 future perturbations pass. Real7242 numbers/downloads/desktop/mobile pass;28 focused tests and7 post-registration report checks pass. Evidence docs/research/china-etf-policy/kronos-same-data/REPORT.md andACCEPTANCE.json. No training, search, orders or strict-reproduction promotion. Weight/time overlap means retrospective diagnostic only. C02 strict reproduction remains blocked by original data/author conventions; this archival completion does not replace the sole current S01 goal.
Parent goal C02-STRICT-REPRODUCTION remains unaccepted. C01 accepted: five PDF hashes/131 pages, initial 21 numerical targets, report catalog and finite research/qualification protocol frozen. Reproduce original methods and numbers; source gaps cannot be replaced with proxy claims.
C02 progress: all 14 technical defaults implemented with explicit unresolved conventions; 7/8 indexes pass OHLC intake, 203 account summaries/196 independent cash audits and 207-file byte-identical replay. Eight original default tables/592 numerical cells extracted and visually checked; 512 comparable cells, 82 within display tolerance, no strict acceptance. Prior five-indicator/8-index/88-summary diagnostic preserved. Nine inconsistent early Shanghai OHLC rows rejected without repair. Strict reproduction 0/5; ETF qualification false. Global-grid and half-year walk-forward experiments remain outstanding.
External dependency: authorized original funds/ETF-share/NAV/holdings/publication-vintage exports and missing author conventions; see DATA_REQUIREMENTS.json and REPORT.md. Source location requested from user. No dependent optimization started. Three consecutive goal-turn checks confirm the same external dependency; BLOCKED_AUDIT.json records full-scope incompletion. Additional original optimization-contract gaps are in AUTHOR_CONVENTIONS.json. Resume C02 when inputs/conventions are supplied.
User capital amendment (2026-11-08): initial simulation capital is CNY100,000. Capitalized diagnostic cash/units/equity ledgers are a permitted C02 update; data and author-convention acceptance gates are unchanged.
Queue: C03-ETF-ADAPTATION -> C04-BOUNDED-DISCOVERY -> C05-EXECUTION-AND-DELIVERY.
Evidence and acceptance: docs/research/china-etf-policy/PLAN.md; sources.json; specs.json; REPORT.md.
Prior TREND-TURNING-POINT-PAPER-REPRODUCTION is superseded for scheduling by this user request; P03/P04 evidence remains preserved and unaccepted work is not marked complete. Historical headers below are archival, not additional active goals.
No orders, push, data purchase or external model data submission authorized by this protocol.

Historical context follows.

# Active milestone: TREND-TURNING-POINT-PAPER-REPRODUCTION

Updated: 2026-11-06. Status: ACTIVE.
Sole active goal: P03-REPRODUCE-BREAKING-BAD-TRENDS. Reproduce trend-break diagnostics and dynamic/static attribution. Original 43-market data remain unverified.
P03 progress: verified printed formulas, replayed both proxy branches and built the 43-market intake. Exact published BBT exhibits require the original authorized monthly excess-return panel. P04 fixed benchmark evidence and common-sample comparison are prepared.
P02 accepted with discrepancies recorded: original archive, 600 US months, 595/600 author display cells, 85/99 journal Table 2/6 cells, independent checks and byte-identical replay.
P01 accepted: two complete published PDFs, all nine MTP author files checksum-verified, BBT appendix visually checked, original BBT futures panel unavailable, targets and tolerances frozen.

Queue after acceptance:
1. P04-FIXED-BASELINE-AND-SYNTHESIS. Verify fixed Faber and TSMOM baselines, reconcile the two papers and document reproducibility limits.

Evidence and owner tasks: docs/research/qdii-timing/paper-reproduction/PLAN.md. China ETF adaptation and optimization require a separate post-reproduction milestone.

Historical milestones follow.

# Active milestone: QDII-OBJECTIVE-DRIVEN-DISCOVERY

Updated: 2026-11-06. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: objective-driven SPX/NDX discovery. Frozen prior artifacts preserved. 35,185 input rows, 46 event segments, 10 SPX and 11 NDX strategies over two rounds, 48 validation rows. Both diagnostic candidates matched buy-and-hold in both retrospective partitions. No qualifying candidate and no ETF transfer. Independent audit covered 315 fits, 16 ledgers and 12 bootstrap tests. Evidence: docs/research/qdii-timing/early-turn/discovery/REPORT.md.

Historical milestones follow.

# Active milestone: QDII-EARLY-TURN

Updated: 2026-11-06. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: identify historical bull phases and validate early-turn rules on QDII ETF prices. 24 raw labels, 21 chart-retained episodes, 216 phase rows, 10 rolling selection years, 240 final scenario rows and 20 independently recomputed accounts. No qualified timing rule; both ETF signals WAIT. Evidence: docs/research/qdii-timing/early-turn/REPORT.md.

Historical milestones follow.

# Active milestone: QDII-MONTHLY-YAHOO-VALIDATION

Updated: 2026-11-06. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: Compare Yahoo ^GSPC/^NDX month-end 20% rules on 513500 and 513100.
540 scenario rows, six next-eligible ETF switch dates verified, six replay files byte-identical. Daily control matches prior results. Monthly timing did not stably reduce drawdowns versus hold. Evidence: docs/research/qdii-timing/monthly-yahoo/REPORT.md.

Historical milestones follow.

# Active milestone: QDII-US-INDEX-TIMING

Updated: 2026-11-06. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: QDII-RESEARCH-AND-DELIVERY.

Acceptance: 42 full-development hypotheses, 16 expanding folds, 763 corrected validation scenarios and 165,807 daily ledger rows. 248 causal checks, 140 independent account recomputations, six signal tests and five byte-identical replay outputs. Both indexes retained buy-and-hold. All nine QDII ETF timing qualifications remain false because no strategy passed development and point-in-time execution evidence is incomplete. Nov 6 shadow decisions all WAIT. Report, source manifest, audit and execution under docs/research/qdii-timing.

Historical milestones follow.

# Active milestone: KRONOS-CANONICAL-INFERENCE-REPAIR

Updated: 2026-10-27. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: FIX-PREDICTION-IDENTITY-AND-RERUN. Confirmed legacy task/batch RNG defect:121 matched trained dates,0 equal seeds,12 signal flips; original control14 flips. Canonical per-sample identity/cache excludes task,batch,order,resume andfuture prices. Existing weights/tokenizer checkpoints10/2,training andold artifacts unchanged. All6 frozen runs completed (trained seeds20251011..20251015,original primary20251011). Primary trained fixed30/60/90/250/400 and250-window monthlyT/p diagnostics,naivebaseline,candidate return/bias/trigger andnext-month outcome evidence included; primary priceSpearman/48-grid/0.5% unchanged,neverchoosebest2025seed.
Accepted evidence:2736 candidate scores,34 cost accounts,85 horizon metrics,3128 sample identities and92 pinned upstream files independently audited;726 same-date/config cross-entry pairs allsame seeds,zero numerical differences/zero flips. Original/trained184-date fresh GPU segmentation/reorder/entry/resume and8 future-price perturbations each pass exactly. Actual interrupted-process/cache resume andCUDA failure/recovery recorded; no failed seed omitted.211 backend tests,production build,13 focused delivery tests and3 real7242 desktop/mobile/numerical/PDF/ZIP/archive/5seed browser suites pass. Formal7242 deployment identity/idle checked;13 visible variants(9 revised/diagnostic+4 old archives),11 report/local comparison steps,seed stability anddownloads verified. No retraining,orders orpush. User-staged CURRENT_STATE andlogs preserved.
Outcome: primary trained rolling31.3895%(5bp29.3687%),fixed25015.1711%(5bp12.6650%),index27.1454%;5-seed rolling range9.50%..42.63%,median21.34%,sampleSTD12.81%. Original revised fixed11.83%,rolling30.50%. Report33.9%/9% notexactlyreproduced; newprotocolchangesfullRNGstream,notattributableonlytoold12flips.2025alreadyexamined,alladditionaltestsareposthocengineering/diagnostic,notnewuntouchedvalidation. Methodology/data/author-version limitations remain explicit.
Evidence: docs/KRONOS_CANONICAL_REPAIR.md;docs/KRONOS_CANONICAL_REPAIR.json;docs/KRONOS_REPRODUCTION.md;var/kronos/reproduction-v3;var/kronos/repair-browser/result.json;var/kronos/browser-acceptance/result.json;var/report-reproduction/browser/result.json. URL http://127.0.0.1:7242/?section=reproduction .

Historical context follows.

# Active milestone: REPORT-REPRODUCTION-WORKBENCH

Updated: 2026-10-26. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: REPORT-LIST-AND-STEP-COMPARISON. Formal7242 stale API replaced after idle-run/research checks and recorded-process identity verification; original404 now200. Registry-backed list shows actual report results before detail. Ten report/local comparison steps show source pages,method differences,unreported assumptions,evidence verification and unconfirmed causal attribution;432 monthly candidate scores remain inspectable. Existing trained predictions,NAV,trades,20 training epochs,PDF andZIP preserved. Desktop left/right,mobile stacking/no overflow,search/filter,history/deep-link,real numerical/download checks pass on7242. Full204 backend tests andproduction build pass. No retraining,orders orpush. User-staged CURRENT_STATE anduntrackedlogs preserved.
Evidence: docs/REPORT_REPRODUCTION_WORKBENCH.md;var/report-reproduction/browser/result.json;var/kronos/browser-acceptance/result.json. Primary URL http://127.0.0.1:7242/?section=reproduction . Builtin catalog plus optional local registry supports later reports without a new list/detail page. Numerical reproduction findings unchanged: trained rolling-10.37%,fixed36.37%,reported33.9% not reproduced.

Historical context follows.

# Active milestone: KRONOS-REAL-REPRODUCTION

Updated: 2026-10-26. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: KRONOS-LOCAL-INSTALL-AND-REPRODUCE. Full local historical-member/corporate-action panel,10 tokenizer +10 predictor epochs,2023-2024 validation selection (epochs10/2),432 trained monthly candidates,actual2025 forecasts and4 trained diagnostic accounts completed and independently audited. Four final variants each920 forecast rows; original controls preserved. Real GPU repeated inference matches exactly.198 backend tests,production build and real desktop/mobile/PDF/ZIP browser checks passed.
Outcome: genuine pipeline delivered; published33.9% rolling return and9% annual excess NOT reproduced. Zero-cost trained fixed36.37%,trained rolling-10.37%,index27.15%;5bp returns33.00%/-11.66%. Historical pool convention,600381 unsupported corporate-action exclusion,bad-OHLC window exclusions,non-Wind data and execution/seed/version assumptions remain explicit. Full method execution is distinct from exact numerical replication. Report docs/KRONOS_REPRODUCTION.md; numerical proof docs/KRONOS_FULL_REPRODUCTION.json. Read-only7243 primary trained rolling result; worker disabled. No orders or push. User-staged CURRENT_STATE preserved.

Historical context follows.

# Active milestone: KRONOS-REPRODUCTION-COLUMN

Updated: 2026-10-26. Status: COMPLETE. Current goal: NONE. No queued goals.
Completed goal: KRONOS-COLUMN. Add a dedicated report reproduction column seeded with the supplied Kronos A-share timing report, source links, methodology, evidence requirements and honest pending state. Acceptance: navigation, responsive rendering, export and production build. No model/account results are implied by the column. No queued goals.

Acceptance: TypeScript and production build passed; real Edge desktop1440/mobile390 navigation, search, tabs, pending-state and JSON export checks passed with empty metadata API fixtures, no API mutations. Preview http://127.0.0.1:5176/v2.html. Evidence var/kronos/browser.json and screenshots. Original PDF retrieval failed; no local model, training or backtest execution claimed. Existing CURRENT_STATE.md user changes preserved.

Historical context below is superseded by this header.

# ETF-VOLUME-RESEARCH-3ROUNDS - COMPLETE

Updated: 2026-10-23. Current goal: NONE. No queued goals.
Three research stages accepted. Goal1 commit917527b, Goal2 commita64ed18; Goal3 evidence/code commit66300e3 verified.
Outcome: no demonstrated stable improvement. Original20/2/60 entry and8% protection retained;60-day/6% protection is an observation candidate shared by the three development rankings, not a universally qualified upgrade. Six ETF qualifications remain false; historical review is retrospective.
Evidence: docs/research/ETF_THREE_ROUND_REPORT.md and etf-exit-phase3-close/FINAL_AUDIT.json.84/126/84 validation accounts,9 native control/candidate accounts,184 backend tests, production build and real browser detail/export checks passed. Live verified read-only research UI: http://127.0.0.1:5174/;7242 remains older backend. Current-conversation research replaces Hermes per explicit user instruction. No live trade, no push, no overwritten original studies.

Historical context below; this completion header supersedes earlier states.

# Active milestone: ETF-VOLUME-RESEARCH-3ROUNDS

Updated: 2026-10-23. Status: ACTIVE.
Sole active goal: EXIT-RULES-AND-DELIVERY (Goal3). Goal1 accepted/committed917527b; Goal2 accepted with no stable entry improvement, commit pending.
User explicitly replaces Hermes with researcher reasoning in this conversation for remaining stages; no further Hermes/data egress. Save hypotheses/feedback/decisions locally and identify provenance honestly.
Plan: docs/ETF_VOLUME_RESEARCH_PLAN.md, amended by this instruction. Stage3 retains original20/2/60/any entries, fixed original costs, and tests holding10/20/40/60, stop6/8/10%, trailing5/8/10%. Preserve all failed entry candidates.
Remaining: stage3 diagnostics/native/cost/time/cross-ETF evidence, final three-way recommendations or no qualified improvement, all-stage UI and browser verification, local commits. No live trading, push or formal qualification claims.

Historical context follows; this header supersedes earlier status/queue text.

# Active milestone: ETF-VOLUME-RESEARCH-3ROUNDS

Updated: 2026-10-23. Status: BLOCKED. Stage1 approved feedback completed; automatic review requires separate explicit authorization for stage2/3 development aggregates. Stage2 local comparisons/native/cost/stability/conditional rolling evidence completed; real feedback pending.
Sole active goal: ENTRY-RULES (Goal 2). Goal1 research completeness accepted2026-10-23; formal qualification remains false.
Plan and acceptance: docs/ETF_VOLUME_RESEARCH_PLAN.md.

User authorizes sequential three-stage research with auditable automatic loops. This supersedes earlier instruction to stop after phase1. Queue: 1) COOLDOWN-MECHANISM; 2) ENTRY-RULES; 3) EXIT-RULES-AND-DELIVERY. Only Goal 2 is active. On each acceptance, update this file, locally commit only owned changes, then activate the next goal without asking. No push, live trading or original-artifact overwrite.

Current evidence: raw signals reproduce112 frozen entries;84 diagnostic accounts, six native510500 daily parity checks, temporal/event/attribution artifacts and source audit completed. First-stage report remains NOT accepted: real development-only model feedback completed in session20261023_090849_c8f087 after explicit approval; final acceptance and Goal commit outstanding. Read-only API/UI sources include84 accounts,42 curves,646 trades; browser acceptance and full rolling validation remain pending. Minimized model evidence prepared locally at docs/research/etf-cooldown-phase1/models/phase1-review/MINIMIZED_EVIDENCE.json, sent with explicit user approval on2026-10-23. Six ETF qualification limitations remain explicit. No optimized strategy claim.

Historical context below is superseded by the milestone and active goal above.

# Active Goal: ETF-COOLDOWN-PHASE1

Status: ACTIVE (2026-10-22). Rebuild raw signals; compare 0/20/40/60/80/100 with inherited hold60/8% stop and unchanged costs. Preserve old artifacts. Diagnose event versus account effects, costs and stability; stop after phase1. Six funds remain unqualified; do not invent formal results.

# QuantRadar2 Active Phase

## Active milestone AUTO-RESEARCH-V2 (2026-10-17)

Current goal: NONE. GITHUB-CODE-MAIN-SYNC COMPLETE (2026-10-18).

Published current191 non-doc files to KenGGG/QuantRadar main via code-only commit d9331ad88ff3943d8fd79f547fa53ca4089ac67f,115 changed files, non-force fast-forward from5927b2a. Remote HEAD/default branch and local main verified at that commit. Remote docs tree48703ba452d3fffb50025da81d90d55e762a823e unchanged; local docs histories, logs, credentials, data and build outputs excluded. Frontend production build passed; isolated backend170 passed plus Windows long-path test rerun passed with short workspace basetemp, all171 covered using existing local research fixtures/parser without publishing them. Exact source snapshot hashes passed. Original research branch and local documents retained; evidence var/github-main-sync-result.json. No queued goals.

Explicit user authorization: publish current code excluding docs to GitHub and make main. Prepare isolated snapshot on fetched origin/main, preserve remote docs tree and local dirty/index state, include previously untracked source/examples/tests but exclude logs/generated data/secrets. Verify exact non-doc code snapshot, tests/build and no docs/history leakage, then non-force push main and verify remote/default ref. Keep local research history available.

Seven ETFs/112 frozen entries verified; two real Hermes sessions20261018_084101_5853c8 and20261018_084118_370868,11 completed Optuna trials, RD-adapted trace and development-only feedback. Fixed8% experiment selects20-day control (development20.90%, later63.52%); pure-return comparison including no-stop control selects60-day/no-stop (development22.61%, worst-fund DD39.70%). Trail5 development19.14%/later64.42%, MA25 10.23%/16.13%; no universal optimum. All seven diagnostic ledgers audited; three fresh native510500 finalist accounts match daily NAV exactly; baseline daily cash/NAV parity and source hashes pass.17 targeted tests and171 backend tests passed using workspace basetemp. Preserved initial selection comparator correction and one missing-day valuation limitation with exclusion sensitivity; six funds remain financially unqualified. Report docs/research/multi-etf-exit-rd/REPORT.md, executable scripts/v2_multi_etf_exit_research.py and v2_multi_etf_exit_report.py. No web recipe claimed, no live trade, no queued goals.

User clarification supersedes single-ETF demonstration: seven inherited ETFs, fixed112 entry signals and60-record cooldown; RD-Agent-adapted hypothesis/experiment/feedback trace, two real model-directed exit-family searches, Optuna parameter comparisons, development-only feedback followed by frozen historical later-period and cross-ETF comparisons. Implement diagnostic non-overlapping accounts with explicit corporate-action/payment limits, native510500 controls, source/parity/causality tests and concrete multi-ETF conclusions. No artificial formal-account claims; preserve all old packages and user changes.

Delivered scripts/v2_etf_exit_demo.py and docs/research/etf-exit-auto-demo/REPORT.md: two real Hermes feedback rounds, Optuna trials0/2 completed, trial1 failed and preserved for insufficient MA60 history, three fresh valid native conditional accounts. Fixed60 total256.77%/drawdown17.64%, trail4 total179.11%/12.28%, MA10 total43.01%/11.98%; no improved-return claim. Independent ledger checks passed for new exits, baseline9CSV byte parity passed, frozen source hashes unchanged; exit-rule8 tests passed. Current pattern web UI is explicitly not a fixed-entry ETF recipe; runnable dedicated demo entry is delivered. No queued goals, no live trade, no formal-account qualification claim.

Demonstrate fixed inherited 2x prior20 turnover entries with 60-record signal cooldown, separately from pattern-entry UI. Preserve frozen sources; run a fresh fixed60 baseline and two bounded real model/Optuna/native BulletTrade exit experiments in an independent package. Rank same-period total net returns and disclose drawdown, fees, exposure and historical-selection limitations. Verify ledger and frozen input identities; deliver runnable command and actual evidence. No live trading or formal qualification claims.

UI follow-up acceptance: default editable draft; name/code search and confirmed target selection; real local preview, year/date/drag range selection; explicit frozen history plus clone; six backend-derived phases and active iteration; validation stays at phase5, success waits for actual output; named similar cases and scan rows; distinct model/backtest/report tabs.162 backend tests, TypeScript and production build passed; desktop/mobile browser selection, startup payload contract and stage-state fixtures passed without new model calls or account tasks. Deployed on7242. Evidence: docs/research/auto-research-v2/UI-FLOW-ACCEPTANCE.md and var/research-v2/ui-flow. No queued follow-up goals remain.

User follow-up: make stock and market-range selection usable on entry, separate draft editing from frozen history, map the six stages to actual iterative backend work, show security names with codes, and align the whole research page with real workflow. Preserve prior research artifacts and user dirty changes. Complete targeted backend/browser checks, build, deploy locally, update facts and commit this goal.

ARV2-D-UI-ACCEPTANCE passed: reference dashboard implemented with actual sessions, real candlestick preview/drag selection, progress/logs/results and export. Real desktop1536x1024/mobile390x844 browser acceptance passed with no page errors or horizontal overflow. Final backend suite155 passed; TypeScript and production build passed. Real replay8 CSV byte comparisons passed. Live export ZIP4257249 bytes/254 entries passed CRC and includes models, frozen strategy, market data and deduplicated prepared-account inputs. App is running on7242 with /api/v2/pattern-research HTTP200. No queued development goals remain. Delivery report: docs/research/auto-research-v2/REPORT.md. No GitHub push or live trade was performed.

ARV2-C-VALIDATION passed: final session 71311b96d5604f7eb8c2346967091189 has two model-driven experiment accounts and eight actual validation accounts, including controlled all-feature ablation, fixed/MA/trailing exits, equal-cost trend baseline, frozen historical period, withheld security and frozen-period trend baseline. Minimum 10 closed trades and maximum 30% drawdown are filtered before ranking. Final result: no confirmed stable advantage; frozen-period strategy annual return 0.34%, drawdown 2.66%, only two closed trades; ordinary trend baseline annual return 7.54%. Formal qualified account result remains null. Independent verification confirms 18 real MASS distance comparisons (maximum error 2.38e-12), temporal maturity, identical exported/shared decisions, no duplicate recovered run, all 204 old research hashes unchanged. Models, data, strategy and account evidence are exported locally.

ARV2-B-AUTOMATIC-LOOP passed: real Hermes proposals consumed parent account feedback; final acceptance session 71311b96d5604f7eb8c2346967091189 has two completed real trials and accounts, with pinned stages, bounded Optuna ask/tell and persistent model responses. Submission/crash-boundary idempotency, session budgets, cancellation and model outage checks pass. Full backend suite: 152 passed. No model credential was requested or invented.

ARV2-A-REAL-CHAIN passed: fixed upstream commits/licenses; 52 Alpha158 features compared to actual pyqlib0.9.7 operators; RD-Agent object behavior compared to pinned source; STUMPY normalized-distance and per-security window tests; mature-label rolling predictions; real BulletTrade run 39fcbffc2ce524ed2c1463c2112d2dd8 and shared decision/scan implementation. Core suite and existing regressions: 149 passed before additional recovery tests. Evidence: var/research-v2 and var/quantradar2/pattern-research/8d93e04af4514d41a41554465dfef9a8. Final session 93c265ef05eb4ab597365edbecf28f94 also includes causal, training-cutoff pattern-event weighting and immutable exported decisions.

The current goal in this section supersedes all historical goal text below.
No goal is active. Completed plan: docs/AUTO_RESEARCH_V2_PLAN.md.

Sequential queue:
1. ARV2-A-REAL-CHAIN: fixed upstream source identities/licenses; STUMPY matching; Qlib feature parity; mature labels and rolling sklearn predictions; real BulletTrade chain and shared scan decision.
2. ARV2-B-AUTOMATIC-LOOP: RD-Agent source adaptation, Optuna ask/tell, real model feedback for at least two real experiment rounds, budgets, stop/resume and submission deduplication.
3. ARV2-C-VALIDATION: holding/exit comparisons, same-cost trend baseline, time/security holdouts, sealed evaluation and reproducible exports.
4. ARV2-D-UI-ACCEPTANCE: reproduce supplied research dashboard with actual session data; complete temporal/cache/recovery/legacy regressions and visual acceptance.

User authorization: implement through milestone completion; local goal commits only, no GitHub push, no live trading. Preserve existing dirty work and all 112 frozen ETF experiments. Existing Hermes client and FIFO BulletTrade queue are preferred. Missing optional data does not stop supported research; missing critical formal-account data forbids formal-account claims.

Historical context follows; earlier no-commit restrictions apply to their historical research, not newly authorized development goal commits.

Current goal: APP-DATA-OVERVIEW-RESTORE. COMPLETE. Default application/API port 7242; development UI 5174; data service 58621. Restarted stale API missing the overview route; live overview and health both HTTP 200. Two overview tests passed; frontend error now identifies missing backend route. No queued application repair goals. Earlier milestone context follows.

Updated: 2026-10-16 (Asia/Shanghai).

**Milestone:** HJ-ETF-ML-01
**Goal:** FROZEN_ROLLING_EXIT_RESEARCH
**Status:** COMPLETE

本阶段离线原型交付完成（正式七ETF资金资格仍BLOCKED，不等同策略通过）：scikit-learn1.7.2已安装；112事件/106020状态、五轮年度共享模型、70个时间外推测试入场、510500六个条件账户均已完成。ML-A年化9.88%/回撤18.42%、ML-B11.65%/13.32%，未超过同区间固定20日17.80%/11.82%或固定60日22.01%/14.01%。142项测试通过；11项模型/预测内容与18个原生CSV重放一致；228597行成员时间隔离核验。自动离线入口scripts/v2_hj_ml01_auto.py已完整运行，通过后输出REPORT、字典、参数、预测、账本、图表和校验。未提交Git、未自动交易。

剩余资格阻断：六ETF权益精度/支付与缺失核验、历史可成交及点时数据证据不足，不制造正式账户数字。用户允许不可用样本保留阻断；本轮所有可执行研究/核验完成，无其他已排队的可直接执行Goal。新数据或新参数需要另建冻结版本，不能覆盖本轮测试成绩。

当前用户授权：冻结七ETF112信号，离线共享ML-A/ML-B退出研究，时间推进、已成熟标签、日期分组、重叠标签剔除与隔离，六类退出对照。先审计权益；资格不足样本不进入正式资金回测。复用BulletTrade及研究账本，不改核心/QMT，不实盘，不提交Git或同步GitHub。旧研究及其阻断事实保留，以下为背景而非当前排队目标。

2026-10-16补充：已通过原生BulletTrade连接重查七ETF权益/日历，并读取更新日线（全部至10月16日）。独立比较位于docs/research/hj-seven-holding-study：维持10月14日截止，量额重扫112信号（创业板新增1），五期限同批比较及窗口达峰完成。原111次动态诊断与新112次固定期统计明确分开。权益资格不能阻断行情统计；严格组合仍需逐项核验，接口空权益返回不自动视为通过。仅本地保存，不提交或同步GitHub。

本轮用户要求独立研究170事件完整路径及最佳退出机制，取代先限定20/60日的研究范围；原HJ-ETF-02 A—E报告完整保留。仅使用冻结日线/官方交易日历，不查询QMT服务、不改核心、不交易、不提交Git。

顺序：1)170事件两套高点、精确交易日计数、达峰前后风险及完整路径；2)预先固定时间、固定止盈、移动、均线与衰竭规则，事件诊断与资金组合分开；3)峰前后特征观察、捕获率、阶段分布及防过拟合披露；4)完整报告、复算与校验。移动与趋势退出优先，无统一最长持有上限，只有固定期限对照自身有期限。

完整十ETF资金收益受权益及交易数据资格阻断，不把未复权170事件的诊断得分冒充实盘或合格组合收益。510500可在既有精确权益/应收红利适配下完成条件组合对照，其他ETF资格限制逐项保留。2026-10-16以前全为开发样本，冻结后无未来证据。

## 已交付证据
独立研究位于docs/research/hj-etf-02-exit-discovery。170行主表、160092行完整路径、20规则共3400条事件退出、680条阶段观察完成；170主表及3400因果路径独立stdlib核验通过。到止损前峰中位69自然日/46.5个官方交易日间隔；不止损峰中位514.5交易日间隔，仅27个ETF/峰日组合，相关性和权益限制保留。

510500完成29个单仓条件组合（20主/基准、3预设情景、6明确事后补充情景），全部现金/应收/份额/费用/NAV独立勾稽通过。10日不创新高退出年化20.62%、最大收盘回撤13.08%，5%移动17.69%/12.34%，原20日不止损14.95%/11.82%；这不是独立验证或最优参数结论。三组重放各8CSV一致，基线与上一轮8CSV一致。140项测试通过，原冻结研究包保留，不提交、不实盘。

路径、规则比较和本轮报告已完成。完整十ETF50万元组合仍未完成：需补齐其他ETF完整权益、量额及历史可成交资格；不推断缺失数据，不把170机会重复满仓。当前阻断保留，无其他可直接执行的排队目标。未增加真实未来样本或自动计划。
