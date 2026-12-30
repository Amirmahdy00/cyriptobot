**Current state:** Phase 0 (0.1–0.5) and Stage 1.1 are complete. 1.2 is next. Mode is PAPER only. Trades: 0 in both bots.

**Open 0.2 wrap-up (completed)**
- [x] Verify the 0.1 backups open and pass integrity check
- [x] Wire risk, model, proxy and market-data settings to config
- [x] Remove duplicate hardcoded constants
- [x] Close the isolation gaps (N17)
- [x] Load configuration once per process
- [x] Label unenforced settings
- [x] Update `PROJECT_STATE.md`
- [x] Record decisions D1–D6

**Stages**
- [x] 0.1 Audit and backup
- [x] 0.2 Configuration wiring completion
- [x] 0.3 Offline test harness
- [x] 0.4 Safety hotfixes
- [x] 0.5 Shared core extraction
- [x] 1.1 Domain contracts
- [ ] 1.2 Schema and repository (**next**)
- [ ] 1.3 Market data validation
- [ ] 1.4 Indicators and snapshot
- [ ] 2.1 Cost model
- [ ] 2.2 Risk engine
- [ ] 2.3 Candle replay
- [ ] 2.4 Entry execution
- [ ] 2.5 Position manager
- [ ] 3.1 Integration tests
- [ ] 3.2 Resilience tests
- [ ] 3.3 Paper cut-over (**Gate A**)
- [ ] 4.1 Model registry and router
- [ ] 4.2 Retry and circuit breaker
- [ ] 4.3 Xray supervision
- [ ] 4.4 Scheduling
- [ ] 5.1 Agent contracts
- [ ] 5.2 MacroRisk and Fear/Greed
- [ ] 5.3 News and AI cache
- [ ] 5.4 Gatekeeper
- [ ] 5.5 Journal and shadow tracking (**Gate B**)
- [ ] 6.1 Memory store
- [ ] 6.2 Retrieval
- [ ] 6.3 Reflection queue
- [ ] 7.1 Historical data
- [ ] 7.2 Backtest engine
- [ ] 7.3 Performance reports
- [ ] 8.1 Health and operations
- [ ] 8.2 Forward paper campaign
- [ ] 8.3 Live readiness audit (**Gate C**; LIVE remains disabled)

**Totals:** 9 phases (0–8), 35 stages, 6 completed, 29 remaining.

**Until 2.3 is done:** treat paper results as unreliable, because exits between runs are missed and costs are incomplete.
