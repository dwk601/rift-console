# Draft management

**Reach:** at the printed Rift Console URL, open `/#/draft` (Draft Room) to start or resume a series, `/#/plans`
(Plans & Pools) to manage series plans and team champion pool tiers, or `/#/brief` (Player Brief) to review a saved
series. `GET /api/v1/draft/series` lists saved series.

**Drive (Playwright):** pick a match context (two teams and a game number in a series), then perform bans and picks
in order. Selectors are TBD.

**End state that proves it works:**
- The board advances through the 20 steps in the order from the `draft` skill. The active side and phase match the
  step after every action.
- In game 2 or later of a series, champions picked in earlier games of that series cannot be selected by either
  side. Banned champions from earlier games can be selected.
- A skipped ban is recorded as empty and the step still advances.
- A completed draft loaded from a synthetic fixture shows the same 10 bans and 10 picks across both sides
  as `lp_draft_actions` for that `game_id`.

**Critical invariants:**
- The legal-action sequence equals the 20-step order: candidate for a property test or TLA+ model.
- Hard fearless: no champion is picked twice within one series: candidate for a property test or TLA+ model.
- No champion appears twice within one game (pick or ban): candidate for a property test or TLA+ model.

**Synthetic checks:** `go test ./internal/draft ./internal/draftapi` and
`npm --prefix web test -- draft.test.tsx plans.test.tsx brief.test.tsx`.
