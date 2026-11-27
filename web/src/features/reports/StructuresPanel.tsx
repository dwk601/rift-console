import { createMemo, createSignal, For, Show } from "solid-js";
import { Panel, ReportSelect, teamLabel } from "./ReportControls";
import type { Catalog, StructureEvent, StructureReport, StructureType } from "./contracts";
import { clockLabel } from "./EventMapPanel";

const labels: Record<StructureType, string> = { tower: "Tower", fortifier: "Fortifier", base: "Base" };
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

function StructureTimeline(props: { events: StructureEvent[]; catalog: Catalog }) {
  const [game, setGame] = createSignal("");
  const byGame = createMemo(() => {
    const grouped = new Map<string, StructureEvent[]>();
    for (const event of props.events) {
      const entries = grouped.get(event.gameId) ?? [];
      entries.push(event);
      grouped.set(event.gameId, entries);
    }
    return grouped;
  });
  const games = createMemo(() => Array.from(byGame().keys(), (id) => ({ value: id, label: id })));
  const selected = () => byGame().has(game()) ? game() : games()[0]?.value ?? "";
  const events = createMemo(() => byGame().get(selected()) ?? []);
  return (
    <>
      <div class="report-structure-filters">
        <ReportSelect label="Structure game" items={games()} value={selected()} onChange={setGame} />
      </div>
      <div class="report-event-scroll report-structure-scroll" role="region" aria-label="Structure event details" tabindex="0">
        <table class="report-table" aria-label="Structure timeline">
          <thead><tr><th scope="col">Clock</th><th scope="col">Structure</th><th scope="col">Destroyed side</th><th scope="col">Credited team</th></tr></thead>
          <tbody><For each={events()}>{(event) => (
            <tr>
              <td class="mono">{clockLabel(event.clockSeconds)}</td>
              <th scope="row">{labels[event.type]}</th>
              <td class="scout-destroyed-side" data-side={event.structureSide ?? undefined}>{event.structureSide === "blue" ? "Blue" : event.structureSide === "red" ? "Red" : "Unknown side"}</td>
              <td>{event.creditedTeamKey ? teamLabel(props.catalog, event.creditedTeamKey) : "Uncredited"}</td>
            </tr>
          )}</For></tbody>
        </table>
      </div>
    </>
  );
}

export function StructuresPanel(props: { report: StructureReport; catalog: Catalog; team: string; unavailable?: boolean }) {
  const coverage = () => props.report.coverage;
  return (
    <Panel title="Who takes structures?" note="Clean GRID · destruction events">
      <Show when={!props.unavailable && coverage().measuredGames > 0} fallback={<p class="report-note">Structure-event coverage is unavailable for this cohort. Control rates are not measured.</p>}>
        <p class="report-note"><strong>{coverage().measuredGames} / {coverage().cohortGames} games with recorded structure events.</strong></p>
        <p class="report-note">For each structure type: events credited to {props.team} / all events of that type credited to either team. Uncredited events are excluded from the rates.</p>
        <table class="report-table" aria-label="Structure control rates">
          <thead><tr><th scope="col">Structure</th><th scope="col">Credit share (n / N)</th><th scope="col">Uncredited events</th></tr></thead>
          <tbody><For each={props.report.control}>{({ type, credit, uncredited }) => (
            <tr>
              <th scope="row">{labels[type]}</th>
              <td class="report-rate mono">
                <strong>{credit.N ? percent.format(credit.n / credit.N) : "Not measured"}</strong>{" "}
                <small class="report-muted">{credit.n} / {credit.N}</small>
              </td>
              <td class="mono">{uncredited}</td>
            </tr>
          )}</For></tbody>
        </table>
        <StructureTimeline events={props.report.events} catalog={props.catalog} />
      </Show>
    </Panel>
  );
}
