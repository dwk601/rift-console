import { createMemo, createSignal, For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { SegmentedControl, SegmentedControlItem } from "@ui-sdk/solid/segmented-control";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import { Panel, ReportSelect, teamLabel } from "./ReportControls";
import type { Catalog, Kill, MacroReport, Objective, Position } from "./contracts";

const eventKinds = [
  { value: "all", label: "All events" }, { value: "kill", label: "Kills" },
  { value: "slay", label: "Objective slays" }, { value: "plate", label: "Turret plates" },
];

function words(value: string) {
  return value.replace(/([a-z])([A-Z])/g, "$1 $2");
}

function objectiveLabel(event: Objective) {
  if (event.category === "plate") {
    const lane = words(event.type.replace(/^destroyTurretPlate/, "")).toLowerCase();
    return lane ? `Turret plate · ${lane}` : "Turret plate";
  }
  return words(event.type.replace(/^slay/, "")) || "Objective slay";
}

interface Marker {
  position: Position;
  kind: "killer" | "victim" | "objective";
}

interface MapEvent {
  gameId: string;
  clock: number | null;
  label: string;
  attribution: string;
  kind: string;
  markers: Marker[];
}

function killEvent(catalog: Catalog, kill: Kill): MapEvent {
  const markers: Marker[] = [];
  if (kill.killer) markers.push({ position: kill.killer, kind: "killer" });
  if (kill.victim) markers.push({ position: kill.victim, kind: "victim" });
  return { gameId: kill.gameId, clock: kill.clockSeconds, kind: "kill", label: "Kill",
    attribution: `${teamLabel(catalog, kill.killerTeamKey)} → ${teamLabel(catalog, kill.victimTeamKey)}`, markers };
}

function objectiveEvent(catalog: Catalog, event: Objective): MapEvent {
  return { gameId: event.gameId, clock: event.clockSeconds, kind: event.category, label: objectiveLabel(event),
    attribution: teamLabel(catalog, event.teamKey), markers: event.position ? [{ position: event.position, kind: "objective" }] : [] };
}

export function clockLabel(seconds: number | null) {
  if (seconds === null) return "Not measured";
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

function EventPlot(props: { markers: Marker[] }) {
  const bounds = createMemo(() => props.markers.reduce(({ min, max }, { position }) => ({
    min: Math.min(min, position.x, position.y), max: Math.max(max, position.x, position.y),
  }), { min: 0, max: 15_000 }));
  const scale = (value: number) => 12 + 216 * ((value - bounds().min) / (bounds().max - bounds().min));
  return (
    <figure class="report-map">
      <svg viewBox="0 0 240 240" role="img" aria-label="Measured game coordinates, with exact positions in the events table">
        <rect x="12" y="12" width="216" height="216" rx="3" class="report-map-frame" />
        <path class="report-map-grid" d="M66 12v216m54-216v216m54-216v216M12 66h216m-216 54h216m-216 54h216" />
        <For each={props.markers}>{({ position, kind }) => {
          const x = () => scale(position.x), y = () => 240 - scale(position.y);
          return kind === "objective"
            ? <path class="report-marker" data-kind={kind} d={`M${x()} ${y() - 4}l4 4-4 4-4-4z`} />
            : <circle class="report-marker" data-kind={kind} cx={x()} cy={y()} r={kind === "killer" ? 3 : 4} />;
        }}</For>
      </svg>
      <figcaption>
        <span>X → · Y ↑</span>
        <span>{bounds().min.toLocaleString("en")}–{bounds().max.toLocaleString("en")} game units</span>
      </figcaption>
      <ul class="report-map-legend" aria-label="Map legend">
        <li data-kind="killer">Killer</li><li data-kind="victim">Victim</li><li data-kind="objective">Objective or plate</li>
      </ul>
    </figure>
  );
}

function GameEvents(props: { report: MacroReport; catalog: Catalog }) {
  const [game, setGame] = createSignal("");
  const [kind, setKind] = createSignal("all");
  const eventsByGame = createMemo(() => {
    const events = [...props.report.kills.map((event) => killEvent(props.catalog, event)),
      ...props.report.objectives.map((event) => objectiveEvent(props.catalog, event))];
    const grouped = new Map<string, MapEvent[]>();
    for (const event of events) {
      const entries = grouped.get(event.gameId) ?? [];
      entries.push(event);
      grouped.set(event.gameId, entries);
    }
    return grouped;
  });
  const games = createMemo(() => [...eventsByGame().keys()].sort().map((value, i) => ({ value, label: `Sample ${i + 1}` })));
  const selectedGame = () => eventsByGame().has(game()) ? game() : games()[0]?.value ?? "";
  const events = createMemo(() => (eventsByGame().get(selectedGame()) ?? [])
    .filter((event) => kind() === "all" || event.kind === kind())
    .sort((a, b) => (a.clock ?? Infinity) - (b.clock ?? Infinity)));
  const markers = createMemo(() => events().flatMap((event) => event.markers));

  return (
    <>
      <dl class="report-event-metrics">
        <div><dt>Kill events with positions</dt><dd class="mono">{props.report.kills.length}</dd></div>
        <div><dt>Objective slays recorded</dt><dd class="mono">{props.report.objectives.filter((event) => event.category === "slay").length}</dd></div>
        <div><dt>Turret plates recorded</dt><dd class="mono">{props.report.objectives.filter((event) => event.category === "plate").length}</dd></div>
      </dl>
      <Show when={games().length} fallback={<p class="report-note">No kill, objective or plate events were returned for the measured games.</p>}>
        <div class="report-map-filters">
          <ReportSelect label="Game sample" value={selectedGame()} items={games()} onChange={setGame} />
          <ReportSelect label="Map events" value={kind()} items={eventKinds} onChange={setKind} />
        </div>
        <Show when={events().length} fallback={<p class="report-note">No events of this type for the selected game.</p>}>
          <div class="report-map-body">
            <Show when={markers().length} fallback={<p class="report-note">No coordinates measured for these events.</p>}>
              <EventPlot markers={markers()} />
            </Show>
            <div class="report-event-scroll" role="region" aria-label="Measured event details" tabindex="0">
              <table class="report-table">
                <thead><tr><th scope="col">Clock</th><th scope="col">Event and position</th></tr></thead>
                <tbody><For each={events()}>{(event) => (
                  <tr>
                    <td class="mono">{clockLabel(event.clock)}</td>
                    <th scope="row">
                      {event.label}<span class="report-event-detail">{event.attribution}</span>
                      <Show when={event.markers.length} fallback={<small class="report-event-detail">Position not measured</small>}>
                        <For each={event.markers}>{({ kind, position }) => (
                          <small class="report-event-detail">{kind === "killer" ? "Killer: " : kind === "victim" ? "Victim: " : "Position: "}({position.x}, {position.y})</small>
                        )}</For>
                      </Show>
                    </th>
                  </tr>
                )}</For></tbody>
              </table>
            </div>
          </div>
        </Show>
      </Show>
    </>
  );
}

const timeBins = [
  { value: "0", label: "0–5 min", from: 0, until: 300 },
  { value: "5", label: "5–10 min", from: 300, until: 600 },
  { value: "10", label: "10–15 min", from: 600, until: 900 },
];
const mapExtent = 15_000;
const mapSize = 300;

function fightDots(report: MacroReport, from: number, until: number) {
  const teamKey = report.cohort.filters.teamKey;
  return report.kills.flatMap((event) => {
    if (event.clockSeconds === null || event.clockSeconds < from || event.clockSeconds >= until) return [];
    const kill = event.killerTeamKey === teamKey;
    const death = event.victimTeamKey === teamKey;
    const position = event.victim ?? event.killer;
    if (kill === death || !position) return [];
    return [{ gameId: event.gameId, result: kill ? "kill" : "death", position }];
  });
}

function EarlyFights(props: { report: MacroReport; team: string }) {
  const [bin, setBin] = createSignal("0");
  const active = () => timeBins.find(({ value }) => value === bin()) ?? timeBins[0];
  const dots = createMemo(() => fightDots(props.report, active().from, active().until));
  const games = createMemo(() => new Set(dots().map(({ gameId }) => gameId)).size);
  const kills = createMemo(() => dots().filter(({ result }) => result === "kill").length);
  return <Panel title="Where do early fights happen?" note="Clean GRID · Summoner’s Rift">
    <div class="scout-fights">
      <SegmentedControl class="scout-bins" aria-label="Early fight time window" value={bin()}
        onValueChange={(value) => { if (value !== null) setBin(value); }}>
        <For each={timeBins}>{({ value, label }) => <SegmentedControlItem value={value}>{label}</SegmentedControlItem>}</For>
      </SegmentedControl>
      <p class="scout-context">One dot per recorded {props.team} kill or death, at the victim’s position when available. Positions use a fixed map scale.</p>
      <Show when={dots().length} fallback={<p class="scout-context" role="status">No recorded fight positions in {active().label}.</p>}>
        <figure class="scout-fight-figure">
          <svg viewBox={`0 0 ${mapSize} ${mapSize}`} role="img" aria-label={`Early fight map, ${active().label}`}>
            <image href={`${import.meta.env.BASE_URL}assets/map/summoners-rift.png`} width={mapSize} height={mapSize} />
            <For each={dots()}>{({ result, position }) => <circle class="scout-fight-dot" data-result={result}
              cx={position.x * mapSize / mapExtent} cy={mapSize - position.y * mapSize / mapExtent} r="3.6" />}</For>
          </svg>
          <figcaption role="status">
            <span class="scout-map-key" data-result="kill">{kills()} kills</span>
            <span class="scout-map-key" data-result="death">{dots().length - kills()} deaths</span>
            <EvidenceBadge label={`games with plotted fights in ${active().label}`} source="Clean GRID"
              sample={{ numerator: games(), denominator: props.report.gridCoverage.measuredGames, unit: "GRID-covered games", sampleSize: "numerator" }} />
          </figcaption>
        </figure>
      </Show>
    </div>
  </Panel>;
}

interface ObjectiveSide {
  takes: number;
  clocks: number[];
}

export function objectiveSummary(report: MacroReport) {
  const groups = new Map<string, { label: string; team: ObjectiveSide; opponents: ObjectiveSide }>();
  for (const event of report.objectives) {
    if (event.category !== "slay") continue;
    let group = groups.get(event.type);
    if (!group) {
      group = { label: objectiveLabel(event), team: { takes: 0, clocks: [] }, opponents: { takes: 0, clocks: [] } };
      groups.set(event.type, group);
    }
    const side = event.teamKey === report.cohort.filters.teamKey ? group.team : group.opponents;
    side.takes++;
    if (event.clockSeconds !== null) side.clocks.push(event.clockSeconds);
  }
  return Array.from(groups.values()).sort((a, b) => a.label.localeCompare(b.label));
}

const axisEnd = 35 * 60;
const axisTicks = [0, 5, 10, 15, 20, 25, 30, 35];

function Median(props: { side: ObjectiveSide; attribution: string; label: string; result: "kill" | "death" }) {
  const median = createMemo(() => {
    const sorted = [...props.side.clocks].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return !sorted.length ? null : sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  });
  const marker = () => Math.max(0, Math.min(1, (median() ?? 0) / axisEnd)) * 100;
  return <div class="scout-median" data-result={props.result}>
    <div class="scout-axis" aria-hidden="true">
      <Show when={median() !== null}><span class="scout-median-dot" style={{ "--scout-point": `${marker()}%` }} /></Show>
    </div>
    <div class="scout-median-label">
      <span>{props.attribution}: <strong class="mono">{clockLabel(median())}</strong></span>
      <Show when={median() !== null}>
        <EvidenceBadge label={`${props.label} median time for ${props.attribution}`} source="Clean GRID"
          sample={{ numerator: props.side.clocks.length, denominator: props.side.takes, unit: "takes with a measured clock", sampleSize: "numerator" }} />
      </Show>
    </div>
  </div>;
}

export function ObjectivePanel(props: { summary: ReturnType<typeof objectiveSummary>; team: string }) {
  return <Panel title="Who takes each objective, and when?" note="Clean GRID · recorded slays">
    <Show when={props.summary.length} fallback={<p class="report-note">No objective slays were returned for the measured games.</p>}>
      <p class="report-note">Blue is {props.team}; red is its opponents, regardless of in-game side. Medians use only takes with a game clock; times past 35:00 sit at the end of the scale.</p>
      <div class="scout-objectives">
        <div class="scout-objective-head"><span>Objective takes</span>
          <div><span>Median game time</span><div class="scout-ticks mono" aria-label="Time scale from 0 to 35 minutes">
            <For each={axisTicks}>{(minute) => <span>{minute}′</span>}</For>
          </div></div>
        </div>
        <ul class="scout-objective-list">
          <For each={props.summary}>{(group) => {
            const total = group.team.takes + group.opponents.takes;
            return <li class="scout-objective-row">
              <div>
                <h3>{group.label} takes</h3>
                <div class="scout-split" aria-hidden="true" style={{ "--scout-share": `${100 * group.team.takes / total}%` }} />
                <div class="scout-objective-counts">
                  <span><strong class="mono">{group.team.takes}</strong> {props.team} · <strong class="mono">{group.opponents.takes}</strong> opponents</span>
                  <EvidenceBadge label={`${group.label} share of recorded takes`} source="Clean GRID"
                    sample={{ numerator: group.team.takes, denominator: total, unit: "recorded takes", sampleSize: "denominator" }} />
                </div>
              </div>
              <div class="scout-median-pair">
                <Median side={group.team} attribution={props.team} label={group.label} result="kill" />
                <Median side={group.opponents} attribution="Opponents" label={group.label} result="death" />
              </div>
            </li>;
          }}</For>
        </ul>
      </div>
    </Show>
  </Panel>;
}

export function EventMapPanel(props: { report: MacroReport; team: string; unavailable?: string; onArchive?: () => void }) {
  return <Show when={!props.unavailable && props.report.gridCoverage.measuredGames > 0} fallback={
    <Panel title="Map and objectives" note="Clean GRID">
      <p class="report-note"><strong>Event-level data is unavailable.</strong> {props.unavailable ?? "No clean GRID games were measured for these filters. Map and objective timing cover LCK 2025 only."}</p>
      <Show when={props.onArchive}>
        <div class="scout-archive"><Button class="button" onClick={() => props.onArchive?.()}>Switch to LCK 2025</Button></div>
      </Show>
    </Panel>
  }>
    <EarlyFights report={props.report} team={props.team} />
  </Show>;
}

export function EventDetailsPanel(props: { report: MacroReport; catalog: Catalog }) {
  const coverage = () => props.report.gridCoverage;
  return <Panel title="Explore individual events" note="Clean GRID · game details">
    <p class="report-note"><strong>{coverage().measuredGames} / {coverage().cohortGames} games measured.</strong>{" "}
      Counts cover measured games only. Kills involve the selected team; objectives include both teams.
    </p>
    <GameEvents report={props.report} catalog={props.catalog} />
  </Panel>;
}