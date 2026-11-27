import { SegmentedControl, SegmentedControlItem } from "@ui-sdk/solid/segmented-control";
import { createEffect, createMemo, createSignal, For, Show } from "solid-js";
import { apiJson } from "../../api";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import { EmptyState, ErrorState, LoadingState } from "../../components/RequestStates";
import { loadChampionAssets, type ChampionAssets } from "../draft/DraftArt";
import { ReportSelect } from "../reports/ReportControls";
import { reportPath, ReportRequest } from "../reports/ReportPage";
import type { Catalog, Cohort, LeagueReport } from "../reports/contracts";
import { CompareReport } from "./CompareReport";
import type { H2HReport } from "./contracts";
import "./compare.css";

export interface CompareProps { search: string }

const windows = [
  { id: "2025", label: "LCK 2025", season: 2025, last10: false },
  { id: "last10", label: "Last 10 (2026)", season: 2026, last10: true },
] as const;
type Window = typeof windows[number];
type Scope = { window: Window; teamKey: string; opponentKey: string };

function commonFilters(window: Window) {
  return { competition: "domestic" as const, season: window.season, last10: window.last10 };
}

function h2hPath(scope: Scope): `/api/v1/h2h?${string}` {
  const { competition, season, last10 } = commonFilters(scope.window);
  const query = new URLSearchParams({ competition, season: String(season), teamKey: scope.teamKey, opponentKey: scope.opponentKey });
  if (last10) query.set("last10", "true");
  return `/api/v1/h2h?${query}`;
}

function matchesScope(cohort: Cohort, window: Window, teamKey: string) {
  const f = cohort.filters;
  return f.competition === "domestic" && f.season === window.season && !!f.last10 === window.last10 &&
    f.teamKey === teamKey && !f.opponentKey && !f.patch && !f.stage && !f.side && !cohort.resolvedStage;
}

function RecordSummary(props: { window: Window; teamKey: string; name: string }) {
  return <div class="compare-record">
    <ReportRequest<LeagueReport> path={reportPath("league", { ...commonFilters(props.window), teamKey: props.teamKey })}
      label={`series record for ${props.name}`}>
      {(league) => {
        if (!matchesScope(league.cohort, props.window, props.teamKey)) return <span>Series record unavailable.</span>;
        const record = league.seriesRecords.find((entry) => entry.teamKey === props.teamKey);
        return <Show when={record} fallback={<span>No complete series in this window.</span>}>
          {(result) => <>
            <strong class="mono">{result().wins}–{result().losses}</strong> in complete series (W–L){" "}
            <EvidenceBadge label={`${props.name} series wins`} source="Leaguepedia" sample={{
              numerator: result().wins, denominator: result().wins + result().losses,
              unit: "complete series", sampleSize: "denominator",
            }} />
          </>}
        </Show>;
      }}
    </ReportRequest>
  </div>;
}

function Comparison(props: { scope: Scope; catalog: Catalog; assets: ChampionAssets }) {
  const [attempt, retry] = createSignal(0);
  const [result, setResult] = createSignal<H2HReport | "error" | undefined>(undefined);
  createEffect(() => ({ attempt: attempt(), scope: props.scope }), ({ scope }) => {
    const controller = new AbortController();
    setResult(undefined);
    void apiJson<H2HReport>(h2hPath(scope), { method: "GET", signal: controller.signal }).then((report) => {
      if (!matchesScope(report.team.cohort, scope.window, scope.teamKey) ||
          !matchesScope(report.opponent.cohort, scope.window, scope.opponentKey)) throw new Error("Unexpected comparison scope");
      if (!controller.signal.aborted) setResult(report);
    }).catch(() => { if (!controller.signal.aborted) setResult("error"); });
    return () => controller.abort();
  });
  const data = () => {
    const value = result();
    return value !== "error" ? value : undefined;
  };
  return <Show when={data()} keyed fallback={result() === "error"
    ? <ErrorState title="Unable to load the comparison" onRetry={() => { retry((current) => current + 1); }} />
    : <LoadingState label="Loading team comparison…" />}>
    {(report) => <CompareReport report={report} catalog={props.catalog} assets={props.assets} windowLabel={props.scope.window.label}
      seriesRecord={(teamKey, name) => <RecordSummary window={props.scope.window} teamKey={teamKey} name={name} />} />}
  </Show>;
}

function ComparePicker(props: { catalog: Catalog; search: string }) {
  const teams = (props.catalog.teams ?? []).filter((team) => team.hasLck);
  const teamChoice = (key: string | null) => teams.find((team) => team.key === key)?.key ?? "";
  const query = new URLSearchParams(props.search);
  const initialTeam = teamChoice(query.get("teamKey"));
  const initialOpponent = teamChoice(query.get("opponentKey"));
  const [team, setTeam] = createSignal(initialTeam);
  const [opponent, setOpponent] = createSignal(initialOpponent !== initialTeam ? initialOpponent : "");
  const [window, setWindow] = createSignal<Window>(query.get("season") === "2026" && query.get("last10") === "true" ? windows[1] : windows[0]);
  const [assets, setAssets] = createSignal<ChampionAssets>(new Map());
  const scope = createMemo<Scope | undefined>(() => {
    const teamKey = team(), opponentKey = opponent();
    return teamKey && opponentKey && teamKey !== opponentKey ? { teamKey, opponentKey, window: window() } : undefined;
  });
  const items = (exclude: string) => [{ value: "", label: "Select a team" }, ...teams
    .filter(({ key }) => key !== exclude).map(({ key, name }) => ({ value: key, label: name }))];
  createEffect(() => !!scope(), (selected) => {
    if (!selected) return;
    const controller = new AbortController();
    void loadChampionAssets(controller.signal).then((next) => { if (!controller.signal.aborted) setAssets(next); }, () => {});
    return () => controller.abort();
  });

  return <Show when={teams.length >= 2} fallback={
    <EmptyState title="Not enough LCK teams to compare" description="Two distinct LCK teams are needed." />
  }>
    <div class="compare-controls">
      <div data-side="blue"><ReportSelect label="Blue team" value={team()} items={items(opponent())}
        onChange={(key) => { if (key !== opponent() || !key) setTeam(teamChoice(key)); }} /></div>
      <div data-side="red"><ReportSelect label="Red team" value={opponent()} items={items(team())}
        onChange={(key) => { if (key !== team() || !key) setOpponent(teamChoice(key)); }} /></div>
      <div class="compare-window-field">
        <span class="report-label" aria-hidden="true">Shared window</span>
        <SegmentedControl class="compare-window" aria-label="Shared window" value={window().id} onValueChange={(value) => {
          const next = windows.find(({ id }) => id === value);
          if (next) setWindow(next);
        }}>
          <For each={windows}>{(entry) => <SegmentedControlItem value={entry.id}>{entry.label}</SegmentedControlItem>}</For>
        </SegmentedControl>
      </div>
    </div>
    <Show when={scope()} keyed fallback={
      <EmptyState title="Choose two teams" description="Pick any two LCK teams to compare their form in the same window." />
    }>{(selected) => <Comparison scope={selected} catalog={props.catalog} assets={assets()} />}</Show>
  </Show>;
}

export function Compare(props: CompareProps) {
  return <div class="report-page compare-page">
    <header class="report-heading">
      <h1 class="page-title">Head to Head</h1>
      <p class="page-subtitle">Compare each team’s games against all opponents in one LCK window.</p>
    </header>
    <ReportRequest<Catalog> path="/api/v1/catalog" label="LCK team catalog">
      {(catalog) => <Show when={props.search || "?"} keyed>{(search) => <ComparePicker catalog={catalog} search={search} />}</Show>}
    </ReportRequest>
  </div>;
}

export default Compare;
