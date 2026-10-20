# Changelog

## 1.0.0 — 2026-10-21 — D-TECT

First release under the name **D-TECT** (Dulaj's Transformer Evaluation & Check Tool):
a complete rebuild of the After-Assembling Test Bench application, developed as "ATB v5" (v4 archived in
`03_Build/_archive/AA_atb_v4_2026-10-21`).

### New
- Single React/TypeScript touch UI (Run · Transformers · Results · Service · Settings) replacing the 2,500-line vanilla JS app and the unused second frontend.
- Form-based recipe editor with a live, auto-drawn transformer diagram; automatic relay numbering and test-step generation that keeps on/off and tolerance edits.
- Input-voltage selection per recipe (115/230/300/400/500/600 V) for the new 8-channel supply module; manual mode until the module is wired.
- Expected voltages scale from the **measured V1** (no typed-in applied voltage); a test only starts when V1 is within ±10 % of the selected level.
- New controller firmware protocol (`PING/ROUTE/OPEN/SUPPLY/PHASE/STATUS`) with firmware-side safety: one route at a time, break-before-make, 3 s watchdog.
- Hardware simulator for training, demos and development.
- Service screen: manual routes, supply, live meters, controller console. PIN-protected.
- Results as JSON + CSV per day (no database); CSV export and print.

### Fixed compared with v4
- UT61B+ reads now time out after 1 s (v4 could hang forever if a meter stopped answering).
- v4 recipes without an input level defaulted to 230 V; the importer now uses the energized winding's own voltage (a 115 V primary gets 115 V).
- Taps with no voltage set used the full-winding voltage as the expected value; they are now reported as an error.
- Measurements no longer list the energized winding's relays (they never switched on the old firmware).

### Removed
- SQLite database, Konva canvas editor, serial (Arduino) voltmeter driver, old `SELECT`-only relay protocol.
