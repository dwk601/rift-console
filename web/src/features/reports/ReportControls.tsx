import { createMemo, createSignal, For, Show, type ParentProps } from "solid-js";
import { Select, SelectContent, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@ui-sdk/solid/select";
import { Switch, SwitchThumb } from "@ui-sdk/solid/switch";
import type { Catalog, Cohort, Competition, Filters, Side } from "./contracts";

export interface Choice {
  value: string;
  label: string;
}

const any = "";
const competitions: Choice[] = [{ value: "domestic", label: "LCK · Domestic" }, { value: "international", label: "International" }];
const sides: Choice[] = [{ value: any, label: "Either side" }, { value: "blue", label: "Blue" }, { value: "red", label: "Red" }];

function options(label: string, items: Choice[]): Choice[] {
  return [{ value: any, label }, ...items];
}

export function ReportSelect(props: { label: string; value: string; items: Choice[]; onChange: (value: string) => void }) {
  return (
    <div class="report-select">
      <Select items={props.items} value={props.value}
        onValueChange={(value) => { if (value !== null) props.onChange(value); }}>
        <SelectLabel class="report-label">{props.label}</SelectLabel>
        <SelectTrigger class="report-select-trigger">
          <SelectValue />
          <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m4 6 4 4 4-4" /></svg>
        </SelectTrigger>
        <SelectContent class="report-select-popup">
          <For each={props.items}>{(item) => <SelectItem class="report-select-item" value={item.value}>{item.label}</SelectItem>}</For>
        </SelectContent>
      </Select>
    </div>
  );
}

export function createReportFilters(catalog: Catalog, scouting: boolean, search?: string) {
  const target = new URLSearchParams(search);
  const stage = catalog.stages?.find(({ key }) => key === target.get("stage"));
  const team = catalog.teams?.find(({ key }) => key === target.get("teamKey"));
  const competition = stage ? (stage.domestic ? "domestic" : "international") :
    team && !team.hasLck ? "international" : "domestic";
  const [filters, setFilters] = createSignal<Filters>({
    competition,
    stage: stage?.key,
    season: stage?.season,
    patch: catalog.patches.find((value) => value === target.get("patch")),
    teamKey: team && (competition === "international" || team.hasLck) ? team.key :
      scouting && !target.has("teamKey") ? catalog.teams?.find((entry) => competition === "international" || entry.hasLck)?.key : undefined,
    last10: scouting,
  });
  const [comparison, setComparison] = createSignal("");
  const patch = createMemo(() => filters().patch);
  const comparePatch = () => patch() && comparison() !== patch() ? comparison() : "";
  const update = (changes: Partial<Filters>) => setFilters((previous) => ({ ...previous, ...changes }));
  return { filters, comparePatch, setComparison, update };
}

export function ReportControls(props: { catalog: Catalog; scouting?: boolean; state: ReturnType<typeof createReportFilters> }) {
  const filters = props.state.filters;
  const update = props.state.update;
  const competitionsStages = createMemo(() => (props.catalog.stages ?? []).filter((stage) => stage.domestic === (filters().competition === "domestic")));
  const seasons = createMemo(() => options("Any season", [...new Set(competitionsStages().map((stage) => stage.season))]
    .sort((a, b) => b - a).map((year) => ({ value: String(year), label: String(year) }))));
  const stages = createMemo(() => {
    const latest = !filters().season && !filters().patch && filters().competition === "domestic";
    const latestName = props.catalog.stages?.find((stage) => stage.key === props.catalog.latestDomesticStage)?.name;
    return options(latest ? (latestName ? `Latest · ${latestName}` : "Latest domestic stage") : "All stages",
      competitionsStages().filter((stage) => !filters().season || stage.season === filters().season)
        .map((stage) => ({ value: stage.key, label: stage.name })));
  });
  const teams = createMemo(() => (props.catalog.teams ?? []).filter((team) => filters().competition === "international" || team.hasLck)
    .map((team) => ({ value: team.key, label: team.name })));
  const patches = createMemo(() => props.catalog.patches.map((patch) => ({ value: patch, label: patch })));

  return (
    <fieldset class="report-filters">
      <legend>Report filters</legend>
      <ReportSelect label="Competition" value={filters().competition ?? "domestic"} items={competitions} onChange={(value) => {
        const competition = value as Competition;
        const validTeam = (key?: string) => !key || competition === "international" || props.catalog.teams?.some((team) => team.key === key && team.hasLck);
        update({ competition, season: undefined, stage: undefined,
          teamKey: validTeam(filters().teamKey) ? filters().teamKey : undefined,
          opponentKey: validTeam(filters().opponentKey) ? filters().opponentKey : undefined });
      }} />
      <ReportSelect label="Season" value={String(filters().season ?? "")} items={seasons()} onChange={(value) => update({ season: value ? Number(value) : undefined, stage: undefined })} />
      <ReportSelect label="Stage" value={filters().stage ?? any} items={stages()} onChange={(value) => update({ stage: value || undefined })} />
      <ReportSelect label="Cohort patch" value={filters().patch ?? any} items={options("Any patch", patches())} onChange={(value) => {
        if (!value || value === props.state.comparePatch()) props.state.setComparison("");
        update({ patch: value || undefined });
      }} />
      <ReportSelect label="Team" value={filters().teamKey ?? any} items={options(props.scouting ? "Select a team" : "All teams", teams())} onChange={(value) => {
        update({ teamKey: value || undefined, opponentKey: value === filters().opponentKey ? undefined : filters().opponentKey });
      }} />
      <ReportSelect label="Opponent" value={filters().opponentKey ?? any}
        items={options("Any opponent", teams().filter((team) => team.value !== filters().teamKey))}
        onChange={(value) => update({ opponentKey: value || undefined })} />
      <ReportSelect label="Side" value={filters().side ?? any} items={sides} onChange={(value) => update({ side: (value || undefined) as Side | undefined })} />
      <Show when={!props.scouting && filters().patch}>
        <ReportSelect label="Compare with patch" value={props.state.comparePatch()}
          items={options("No comparison", patches().filter((item) => item.value !== filters().patch))} onChange={props.state.setComparison} />
      </Show>
      <label class="report-switch-label">
        <Switch class="report-switch" checked={!!filters().last10} onCheckedChange={(last10) => update({ last10 })}><SwitchThumb /></Switch>
        Last 10 games
      </label>
    </fieldset>
  );
}

export function CohortSummary(props: { cohort: Cohort; catalog: Catalog }) {
  const stage = () => props.catalog.stages?.find((entry) => entry.key === props.cohort.resolvedStage)?.name ?? props.cohort.resolvedStage;
  const filters = () => props.cohort.filters;
  return (
    <p class="report-cohort" role="status">
      <span>{filters().competition === "international" ? "International" : "LCK · Domestic"}</span>
      <Show when={stage()}>{(name) => <span>{name()}</span>}</Show>
      <Show when={filters().season}>{(season) => <span>{season()}</span>}</Show>
      <Show when={filters().patch}>{(patch) => <span>Patch {patch()}</span>}</Show>
      <Show when={filters().last10}><span>Last 10</span></Show>
      <strong>{props.cohort.games} {props.cohort.games === 1 ? "game" : "games"} in cohort</strong>
    </p>
  );
}

export function Panel(props: ParentProps<{ title: string; note?: string }>) {
  return (
    <section class="report-panel">
      <header class="report-panel-head"><h2>{props.title}</h2><Show when={props.note}><span>{props.note}</span></Show></header>
      {props.children}
    </section>
  );
}

export function teamLabel(catalog: Catalog, key: string | null | undefined) {
  return key ? (catalog.teams?.find((team) => team.key === key)?.name ?? key) : "Unknown team";
}