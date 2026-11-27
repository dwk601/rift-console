import { Button } from "@ui-sdk/solid/button";
import { Field, FieldDescription, FieldLabel } from "@ui-sdk/solid/field";
import { Textarea } from "@ui-sdk/solid/textarea";
import { createEffect, createMemo, createSignal, For, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import { EvidenceBadge, type EvidenceSample } from "../../components/EvidenceBadge";
import { screens } from "../../routes";
import { ChampionArt, loadChampionAssets, RoleIcon, TeamArt, type ChampionAssets } from "../draft/DraftArt";
import { CohortSummary, Panel, teamLabel } from "./ReportControls";
import { ReportPage, ReportRequest, RosterTable, reportPath, roleNames } from "./ReportPage";
import { EventDetailsPanel, EventMapPanel, ObjectivePanel, objectiveSummary } from "./EventMapPanel";
import { StructuresPanel } from "./StructuresPanel";
import { signedDeltaFormat } from "./signedDelta";
import type { Catalog, Filters, MacroReport, Mean, RosterReport, Snapshot } from "./contracts";
import "./scouting.css";

const oe = "Oracle’s Elixir";
const grid = "Clean GRID";
const signed = signedDeltaFormat(2);
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const rate = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const minutes = [10, 15, 20, 25];
const metrics = [
  { key: "goldDiff", label: "Gold" },
  { key: "xpDiff", label: "XP" },
  { key: "csDiff", label: "CS" },
] as const;
const missing: Mean = { value: null, n: 0 };
const gameSample = (n: number, N: number): EvidenceSample => ({ numerator: n, denominator: N, unit: "cohort games measured", sampleSize: "numerator" });

function SnapshotValue(props: { mean: Mean; label: string; games: number }) {
  const delta = () => props.mean.value === null ? undefined : signed(props.mean.value);
  return <td class="report-num">
    <Show when={delta()} fallback={<span class="report-muted">Not measured</span>}>
      {(measured) => <strong class="mono" data-sign={measured().sign}>{measured().text}</strong>}
    </Show>
    <small class="report-muted">n = {props.mean.n}</small>
    <Show when={props.mean.value !== null}>
      <EvidenceBadge label={props.label} source={oe} sample={gameSample(props.mean.n, props.games)} />
    </Show>
  </td>;
}

function Curve(props: { rows: Snapshot[]; metric: typeof metrics[number] }) {
  const x = (minute: number) => 42 + (minute - minutes[0]) * 15.2;
  const domain = createMemo(() => Math.max(1, ...props.rows.map((row) => Math.abs(row[props.metric.key].value ?? 0))));
  const y = (value: number) => 60 - value * 40 / domain();
  const path = createMemo(() => {
    let previous = false;
    return props.rows.map((row) => {
      const value = row[props.metric.key].value;
      const segment = value === null ? "" : `${previous ? "L" : "M"}${x(row.minute)},${y(value)}`;
      previous = value !== null;
      return segment;
    }).join(" ");
  });
  return <figure class="scout-curve" data-metric={props.metric.key}>
    <figcaption>{props.metric.label} difference</figcaption>
    <Show when={props.rows.some((row) => row[props.metric.key].value !== null)}
      fallback={<p class="scout-context">No {props.metric.label} snapshots measured.</p>}>
      <svg viewBox="0 0 312 134" role="img" aria-label={`${props.metric.label} difference curve; values and sample sizes in Mean game snapshots`}>
        <path class="scout-zero" d="M42 60H270" />
        <path class="scout-curve-line" d={path()} />
        <For each={props.rows}>{(row) => {
          const value = () => row[props.metric.key].value;
          return <g>
            <text class="scout-minute" x={x(row.minute)} y="127">{row.minute}′</text>
            <Show when={value() !== null}>
              <circle cx={x(row.minute)} cy={y(value()!)} r="3.5" />
              <text x={x(row.minute)} y={y(value()!) - 8}>{signed(value()!).text}</text>
            </Show>
          </g>;
        }}</For>
      </svg>
    </Show>
  </figure>;
}

function Snapshots(props: { report: MacroReport; team: string }) {
  const coverage = () => props.report.oeCoverage;
  const rows = createMemo(() => {
    const byMinute = new Map(props.report.snapshots.map((snapshot) => [snapshot.minute, snapshot]));
    return minutes.map((minute) => byMinute.get(minute) ?? { minute, goldDiff: missing, xpDiff: missing, csDiff: missing });
  });
  return <Panel title="How does their lead change?" note={oe}>
    <p class="report-note"><strong>{coverage().measuredGames} / {coverage().cohortGames} games measured.</strong> Average difference for {props.team} versus its opponents. Each metric has its own scale and sample; gaps mean not measured.</p>
    <Show when={coverage().measuredGames && props.report.snapshots.length}
      fallback={<p class="report-note">No complete Oracle’s Elixir snapshots for this cohort.</p>}>
      <div class="scout-curves"><For each={metrics}>{(metric) => <Curve rows={rows()} metric={metric} />}</For></div>
      <table class="report-table report-snapshot" aria-label="Mean game snapshots">
        <thead><tr><th scope="col">Time</th><For each={metrics}>{(metric) => <th scope="col" class="report-num">{metric.label} Δ</th>}</For></tr></thead>
        <tbody><For each={rows().filter((row) => props.report.snapshots.includes(row))}>{(row) => <tr>
          <th scope="row" class="mono">{row.minute}:00</th>
          <For each={metrics}>{(metric) => <SnapshotValue mean={row[metric.key]} label={`${metric.label} at ${row.minute} minutes`} games={coverage().cohortGames} />}</For>
        </tr>}</For></tbody>
      </table>
    </Show>
  </Panel>;
}

interface IdentityFact { text: string; source: string; sample: EvidenceSample }

function identityFacts(report: MacroReport, objectives: ReturnType<typeof objectiveSummary>, team: string, eventsAvailable: boolean): IdentityFact[] {
  const facts: IdentityFact[] = [];
  const snapshots = [15, 10, 20, 25].map((minute) => report.snapshots.find((row) => row.minute === minute));
  const frame = snapshots.find((row) => row && row.goldDiff.n > 0 && row.goldDiff.value !== null);
  if (frame?.goldDiff.value != null) {
    const { value, n } = frame.goldDiff;
    const direction = signed(value).sign;
    const position = direction > 0 ? `were ahead by ${number.format(value)} gold` : direction < 0 ? `were behind by ${number.format(-value)} gold` : "were even in gold";
    facts.push({ text: `${team} ${position} at ${frame.minute} minutes on average.`, source: oe, sample: gameSample(n, report.oeCoverage.cohortGames) });
  }
  if (!eventsAvailable) return facts;
  const objective = objectives.find(({ label }) => label === "Void Grub") ?? objectives[0];
  if (objective) {
    const n = objective.team.takes;
    const N = n + objective.opponents.takes;
    facts.push({ text: `${team} took ${n} of ${N} recorded ${objective.label} objectives.`, source: grid,
      sample: { numerator: n, denominator: N, unit: "recorded takes", sampleSize: "denominator" } });
  }
  const towers = report.structures.control.find(({ type }) => type === "tower")?.credit;
  if (towers?.N && report.structures.coverage.measuredGames) facts.push({
    text: `${team} were credited with ${towers.n} of ${towers.N} tower destructions credited to either team.`, source: grid,
    sample: { numerator: towers.n, denominator: towers.N, unit: "credited tower destructions", sampleSize: "denominator" },
  });
  return facts;
}

function Proposal(props: { team: string; scope: string; facts: IdentityFact[] }) {
  const [value, setValue] = createSignal("");
  const [open, setOpen] = createSignal(false);
  const [message, setMessage] = createSignal("");
  let editor: HTMLTextAreaElement | undefined;
  function start() {
    if (!open()) {
      const evidence = props.facts.map(({ text, source, sample }) => `${text} (${source}: ${sample.numerator} of ${sample.denominator} ${sample.unit}.)`);
      setValue([`Prep vs ${props.team} — ${props.scope}`, "", ...evidence, "", "Win condition to discuss:"].join("\n"));
      setOpen(true);
    }
    queueMicrotask(() => editor?.focus());
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(value());
      setMessage("Proposal copied. Continue in Plans & Pools when ready.");
    } catch {
      editor?.focus();
      editor?.select();
      setMessage("Clipboard unavailable. Copy the selected text manually.");
    }
  }
  return <div class="scout-proposal">
    <Button class="button button-primary" onClick={start}>Send to plan</Button>
    <Show when={open()}>
      <Field class="scout-proposal-field">
        <FieldLabel>Plan proposal</FieldLabel>
        <Textarea ref={(element) => { editor = element; }} rows={6} value={value()} onValueChange={setValue} />
        <FieldDescription>Edit the proposal before copying it. It isn’t saved to a series or applied to a draft.</FieldDescription>
      </Field>
      <div class="scout-proposal-actions"><Button class="button" disabled={!value().trim()} onClick={copy}>Copy proposal</Button>
        <a href="#/plans">Open Plans &amp; Pools</a></div>
      <Show when={message()}><p class="scout-context" role="status">{message()}</p></Show>
    </Show>
  </div>;
}

function PlayerTables(props: { catalog: Catalog; report: RosterReport }) {
  const [assets, setAssets] = createSignal<ChampionAssets>(new Map());
  createEffect(() => props.report.players.some((player) => player.champions.length), (needed) => {
    if (!needed) return;
    const controller = new AbortController();
    void loadChampionAssets(controller.signal).then((next) => { if (!controller.signal.aborted) setAssets(next); }, () => {});
    return () => controller.abort();
  });
  const champions = createMemo(() => new Map(props.catalog.champions?.map(({ id, name }) => [id, name])));
  return <>
    <p class="report-note">Results use complete Oracle’s Elixir games from the selected report window. Shown by player across all roles: kills, deaths and assists are totals; the ratio is (kills + assists) ÷ deaths.</p>
    <Show when={props.report.roles.length}>
      <RosterTable roles={props.report.roles} catalog={props.catalog} renderRole={(role) => (
        <span class="scout-role"><RoleIcon role={role} />{roleNames[role]}</span>
      )} />
    </Show>
    <Show when={props.report.players.length} fallback={<p class="report-note">No player appearances recorded for this cohort.</p>}>
      <div class="scout-player-scroll" role="region" aria-label="Player performance details" tabindex="0">
        <table class="report-table report-player-results">
          <caption>Player results for {teamLabel(props.catalog, props.report.cohort.filters.teamKey)}</caption>
          <thead><tr><th scope="col">Handle</th><th scope="col">Measured games</th><th scope="col">Kills / deaths / assists</th><th scope="col">Played champions</th></tr></thead>
          <tbody><For each={props.report.players}>{(player) => <tr>
            <th scope="row">{player.handle}</th>
            <td>{player.measuredGames} of {player.games} observed</td>
            <td><Show when={player.kda} keyed fallback="Not measured">{(kda) => <>
              <span class="mono">{kda.kills} / {kda.deaths} / {kda.assists}</span>
              <small class="report-muted">{kda.ratio === null ? "No ratio (0 deaths)" : `Ratio: ${number.format(kda.ratio)}`}</small>
              <EvidenceBadge label={`KDA for ${player.handle}`} source={oe}
                sample={gameSample(player.measuredGames, player.games)} />
            </>}</Show></td>
            <td><Show when={player.champions.length} fallback="No measured games">
              <ul class="scout-champion-list"><For each={player.champions}>{({ championId, wins }) => {
                const name = () => champions().get(championId) ?? `Champion ${championId}`;
                return <li>
                  <Show when={assets().get(championId)?.file}>{(file) => <ChampionArt file={file()} name={name()} />}</Show>
                  <span>{name()} — {wins.N} {wins.N === 1 ? "game" : "games"}, {wins.N ? `${rate.format(wins.n / wins.N)} win rate (${wins.n} of ${wins.N})` : "win rate not measured"}</span>
                </li>;
              }}</For></ul>
            </Show></td>
          </tr>}</For></tbody>
        </table>
      </div>
    </Show>
  </>;
}

function Players(props: { catalog: Catalog; filters: Filters }) {
  return <Panel title="Who plays what?" note="Player appearances · Leaguepedia and Oracle’s Elixir">
    <ReportRequest<RosterReport> path={reportPath("rosters", props.filters)} label="observed rosters">
      {(report) => <PlayerTables catalog={props.catalog} report={report} />}
    </ReportRequest>
  </Panel>;
}

function ScoutingReport(props: { report: MacroReport; catalog: Catalog; update: (change: Partial<Filters>) => void }) {
  const filters = () => props.report.cohort.filters;
  const team = () => teamLabel(props.catalog, filters().teamKey);
  const stage = () => props.catalog.stages?.find(({ key }) => key === (props.report.cohort.resolvedStage ?? filters().stage));
  const season = () => filters().season ?? stage()?.season;
  const unavailable = () => filters().competition === "international" || stage()?.domestic === false
    ? "No event data for international games. Map and objective timing cover LCK 2025 only."
    : season() === 2026 ? "No event data for 2026 games. Map and objective timing cover LCK 2025 only." : undefined;
  const eventsAvailable = () => !unavailable() && props.report.gridCoverage.measuredGames > 0;
  const canArchive = () => !eventsAvailable() && !!props.catalog.stages?.some(({ season, domestic }) => season === 2025 && domestic)
    && !!props.catalog.teams?.some(({ key, hasLck }) => key === filters().teamKey && hasLck)
    && (filters().competition === "international" || season() !== 2025 || !!filters().stage || !!filters().patch || !!filters().last10);
  const scope = () => [stage()?.name ?? (filters().competition === "international" ? "International" : "LCK"), season(),
    filters().patch && `patch ${filters().patch}`, filters().last10 && "last 10", filters().side && `${filters().side} side`,
    filters().opponentKey && `vs ${teamLabel(props.catalog, filters().opponentKey)}`].filter(Boolean).join(" · ");
  const objectives = createMemo(() => eventsAvailable() ? objectiveSummary(props.report) : []);
  const facts = createMemo(() => identityFacts(props.report, objectives(), team(), eventsAvailable()));
  function archive() {
    const opponentKey = props.catalog.teams?.find(({ key, hasLck }) => key === filters().opponentKey && hasLck)?.key;
    props.update({ competition: "domestic", season: 2025, stage: undefined, patch: undefined, opponentKey, last10: false });
  }
  return <div class="scout-report">
    <section class="report-panel scout-identity" aria-label={`Scouting identity for ${team()}`}>
      <header>
        <TeamArt teamKey={filters().teamKey ?? ""} name={team()} />
        <div><p class="scout-kicker">Team scouting</p><h2>{team()}</h2><p class="scout-context">{scope()}</p></div>
      </header>
      <Show when={facts().length} fallback={<p class="scout-context">No measured tendencies to summarize for this window.</p>}>
        <ul><For each={facts()}>{(fact) => <li>
          <span>{fact.text}</span><EvidenceBadge label={fact.text} source={fact.source} sample={fact.sample} />
        </li>}</For></ul>
      </Show>
      <Proposal team={team()} scope={scope()} facts={facts()} />
    </section>
    <Snapshots report={props.report} team={team()} />
    <div class="scout-event-panels" data-covered={eventsAvailable() || undefined}>
      <EventMapPanel report={props.report} team={team()} unavailable={unavailable()} onArchive={canArchive() ? archive : undefined} />
      <Show when={eventsAvailable()}><ObjectivePanel summary={objectives()} team={team()} /></Show>
    </div>
    <StructuresPanel report={props.report.structures} catalog={props.catalog} team={team()} unavailable={!!unavailable()} />
    <Show when={eventsAvailable()}><EventDetailsPanel report={props.report} catalog={props.catalog} /></Show>
  </div>;
}

export function Scouting(props: { search?: string; evidence?: (report: MacroReport, catalog: Catalog) => JSX.Element }) {
  return <ReportPage title={screens["/scouting"].title} subtitle="Scout a team’s leads, objective timing, early fights and player pools." scouting search={props.search}>
    {(catalog, state) => <>
      <ReportRequest<MacroReport> path={reportPath("macro", state.filters())} label="scouting report">
        {(report) => <>
          <CohortSummary cohort={report.cohort} catalog={catalog} />
          {props.evidence?.(report, catalog)}
          <Show when={report.cohort.games} fallback={<p class="report-note report-panel">No games match these filters. Try a different team, stage or patch.</p>}>
            <ScoutingReport report={report} catalog={catalog} update={state.update} />
            <Players filters={state.filters()} catalog={catalog} />
          </Show>
        </>}
      </ReportRequest>
    </>}
  </ReportPage>;
}
