import { For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import type { Catalog, Cohort, Side } from "../reports/contracts";
import type { MatchupsResult } from "./contracts";
import { laneNames } from "./DraftControls";
import type { DraftRoomState } from "./draftState";

export const sideName = (side: Side) => side === "blue" ? "Blue" : "Red";
export const gameCount = (count: number) => `${count} ${count === 1 ? "game" : "games"}`;

export function windowLabel(cohort: Cohort, catalog?: Catalog) {
  const { filters, resolvedStage } = cohort;
  const stage = resolvedStage ?? filters.stage;
  return [
    filters.competition === "international" ? "International" : "Domestic",
    stage ? (catalog?.stages?.find((item) => item.key === stage)?.name ?? stage) : filters.season ?? "All stages",
    filters.patch && `Patch ${filters.patch}`,
    filters.last10 && "Last 10",
  ].filter(Boolean).join(" · ");
}

interface MatchupProps {
  room: DraftRoomState;
  championName: (id: number) => string;
}

function MatchupRecords(props: MatchupProps & { report?: MatchupsResult }) {
  return <Show when={props.report?.matchups.length ? props.report : undefined}>
    {(report) => <section class="draft-card draft-matchups" aria-label="Locked lane matchups">
      <header class="draft-panel-header">
        <h2>Locked lane matchups</h2>
        <p class="draft-rec-context">{windowLabel(report().cohort, props.room.catalog.data())} · {gameCount(report().cohort.games)} in cohort</p>
        <p class="draft-rec-context">Historical game wins / games, for the exact opponents, roles and sides shown.</p>
      </header>
      <ul class="draft-matchup-list">
        <For each={report().matchups}>{(match) => <li>
          <h3>{laneNames[match.role]}</h3>
          <div data-side="blue"><small>Blue</small> <strong>{props.championName(match.blueChampionId)}</strong>
            <span class="mono">{match.blueWins.n}/{match.blueWins.N}</span></div>
          <div data-side="red"><small>Red</small> <strong>{props.championName(match.redChampionId)}</strong>
            <span class="mono">{match.redWins.n}/{match.redWins.N}</span></div>
        </li>}</For>
      </ul>
    </section>}
  </Show>;
}

export function DraftMatchups(props: MatchupProps) {
  const room = props.room;
  return <Show when={room.showFinalMatchups()} fallback={<MatchupRecords {...props} report={room.recommendations.data()} />}>
    <Show when={room.finalMatchups.data()} fallback={<div class="draft-card draft-panel-note draft-matchups">
      <Show when={room.finalMatchups.state().status === "error"} fallback={<p role="status">Loading lane matchups…</p>}>
        <p role="status">Lane matchups unavailable.</p>
        <Button class="button" onClick={room.finalMatchups.retry}>Retry matchups</Button>
      </Show>
    </div>}>
      {(report) => <MatchupRecords {...props} report={report()} />}
    </Show>
  </Show>;
}
