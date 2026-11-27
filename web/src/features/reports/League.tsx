import { createMemo, createSignal, createUniqueId, For, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import { EmptyState } from "../../components/RequestStates";
import { screens } from "../../routes";
import { Panel, ReportSelect, teamLabel } from "./ReportControls";
import { ReportPage, ReportRequest, RosterPanel, reportPath, roleNames, roles } from "./ReportPage";
import type { Catalog, Cohort, Frequency, LeagueReport, RateDelta, Role } from "./contracts";
import { signedDeltaFormat } from "./signedDelta";
import "./league.css";

const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const pointDelta = signedDeltaFormat(1);
const draftSource = "Leaguepedia draft actions";
const seriesSource = "Leaguepedia match records";
const draftViews = [{ value: "picks", label: "Picks by role" }, { value: "bans", label: "Bans" }];
const draftRoles = roles.map((value) => ({ value, label: roleNames[value] }));

function CohortHeader(props: { cohort: Cohort; catalog: Catalog }) {
  const filters = () => props.cohort.filters;
  const stageKey = () => props.cohort.resolvedStage ?? filters().stage;
  const stage = () => props.catalog.stages?.find(({ key }) => key === stageKey());
  const season = () => filters().season ?? stage()?.season;
  const domestic = () => filters().competition !== "international";
  const latest = () => domestic() && !filters().stage && !filters().season && !filters().patch;
  return (
    <div class="league-cohort" role="status">
      <div class="league-scope">
        <div class="league-kicker">{domestic() ? "LCK · Domestic" : "International"}</div>
        <strong class="league-stage">{stage()?.name ?? stageKey() ?? (latest() ? "No domestic stage available" : "All stages")}</strong>
        <div class="league-tags">
          <Show when={latest() && stageKey()}><span>Latest domestic stage</span></Show>
          <Show when={season()}>{(year) => <span>{year()}</span>}</Show>
          <Show when={filters().patch}>{(patch) => <span>Patch {patch()}</span>}</Show>
          <Show when={filters().teamKey}>{(key) => <span>{teamLabel(props.catalog, key())}</span>}</Show>
          <Show when={filters().opponentKey}>{(key) => <span>vs {teamLabel(props.catalog, key())}</span>}</Show>
          <Show when={filters().side}>{(side) => <span data-side={side()}>{side() === "blue" ? "Blue side" : "Red side"}</span>}</Show>
          <Show when={filters().last10}><span>Last 10 games</span></Show>
        </div>
      </div>
      <div class="league-game-count"><strong>{props.cohort.games}</strong> {props.cohort.games === 1 ? "game" : "games"} in cohort</div>
    </div>
  );
}

function Sample(props: { frequency: Frequency }) {
  return <span class="league-sample">{props.frequency.n} / {props.frequency.N}</span>;
}

function Rate(props: { frequency: Frequency }) {
  return (
    <span class="league-rate">
      <strong>{props.frequency.N > 0 ? percent.format(props.frequency.n / props.frequency.N) : "Not measured"}</strong>
      <Sample frequency={props.frequency} />
    </span>
  );
}

function Metric(props: { rate: Frequency; delta?: RateDelta }) {
  return (
    <td class="report-num league-metric">
      <Rate frequency={props.rate} />
      <Show when={props.delta}>{(delta) => {
        const change = () => delta().change;
        const shift = () => pointDelta((change() ?? 0) * 100);
        return <div class="league-prior">
          <span class="league-prior-label">Comparison</span>
          <Rate frequency={delta().previous} />
          <span data-sign={shift().sign}>{change() === null ? "No comparable rate" : `${shift().text} pp`}</span>
        </div>;
      }}</Show>
    </td>
  );
}

function DraftMeta(props: {
  report: LeagueReport; catalog: Catalog; role: Role; view: string;
  onRoleChange: (role: Role) => void; onViewChange: (view: string) => void;
}) {
  const description = createUniqueId();
  const comparison = () => props.report.comparison;
  const champions = createMemo(() => new Map(props.catalog.champions?.map((champion) => [champion.id, champion.name])));
  const championName = (id: number) => champions().get(id) ?? `Champion ${id}`;
  const picks = createMemo(() => {
    const compared = comparison();
    return (compared ? compared.rolePicks.filter((entry) => entry.role === props.role).map((entry) => ({
      id: entry.championId, picks: entry.picks.current, wins: entry.wins.current, pickDelta: entry.picks, winDelta: entry.wins,
    })) : props.report.draft.rolePicks.filter((entry) => entry.role === props.role).map((entry) => ({
      id: entry.championId, picks: entry.picks, wins: entry.wins, pickDelta: undefined, winDelta: undefined,
    }))).sort((a, b) => b.picks.n - a.picks.n || (b.pickDelta?.previous.n ?? 0) - (a.pickDelta?.previous.n ?? 0) || a.id - b.id);
  });
  const bans = createMemo(() => {
    const compared = comparison();
    return (compared ? compared.bans.map((entry) => ({ id: entry.championId, rate: entry.bans.current, delta: entry.bans }))
      : props.report.draft.bans.map((entry) => ({ id: entry.championId, rate: entry.bans, delta: undefined })))
      .sort((a, b) => b.rate.n - a.rate.n || (b.delta?.previous.n ?? 0) - (a.delta?.previous.n ?? 0) || a.id - b.id);
  });
  const isPicks = () => props.view === "picks";
  return (
    <Panel title="Meta board">
      <div class="report-map-filters league-meta-controls">
        <ReportSelect label="Draft view" value={props.view} items={draftViews} onChange={props.onViewChange} />
        <Show when={isPicks()}>
          <ReportSelect label="Draft role" value={props.role} items={draftRoles} onChange={(value) => props.onRoleChange(value as Role)} />
        </Show>
      </div>
      <div id={description} class="league-meta-notes">
        <Show when={comparison()}>{(compared) => (
          <p><strong>Patch {props.report.cohort.filters.patch} vs {compared().previous.filters.patch}</strong>{" · "}
            {props.report.cohort.games} vs {compared().previous.games} cohort games. Changes are in percentage points.</p>
        )}</Show>
        <p><strong>Source: {draftSource}.</strong>{" "}
          {isPicks() ? "Pick rate uses all recorded picks in the role. Win rate uses only that champion’s picks in the role."
            : "Ban rate: games with the champion banned / games with recorded ban actions."}</p>
      </div>
      <Show when={isPicks()} fallback={
        <Show when={bans().length} fallback={<p class="league-empty">No champion bans observed.</p>}>
          <table class="report-table league-table" aria-label="Champion bans" aria-describedby={description}>
            <thead><tr><th scope="col">Champion</th><th scope="col" class="report-num">Ban rate</th></tr></thead>
            <tbody><For each={bans()} keyed={(ban) => ban.id}>{(ban) => (
              <tr><th scope="row">{championName(ban().id)}</th><Metric rate={ban().rate} delta={ban().delta} /></tr>
            )}</For></tbody>
          </table>
        </Show>
      }>
        <Show when={picks().length} fallback={<p class="league-empty">No {roleNames[props.role].toLowerCase()} picks observed.</p>}>
          <table class="report-table league-table league-pick-table" aria-label={`${roleNames[props.role]} champion picks`} aria-describedby={description}>
            <thead><tr><th scope="col">Champion</th><th scope="col" class="report-num">Pick rate</th><th scope="col" class="report-num">Win rate</th></tr></thead>
            <tbody><For each={picks()} keyed={(pick) => pick.id}>{(pick) => (
              <tr><th scope="row">{championName(pick().id)}</th><Metric rate={pick().picks} delta={pick().pickDelta} /><Metric rate={pick().wins} delta={pick().winDelta} /></tr>
            )}</For></tbody>
          </table>
        </Show>
      </Show>
    </Panel>
  );
}

function SeriesPanels(props: { catalog: Catalog; report: LeagueReport }) {
  const name = (key: string) => teamLabel(props.catalog, key);
  const records = createMemo(() => [...props.report.seriesRecords].sort((a, b) => b.wins - a.wins || a.losses - b.losses || name(a.teamKey).localeCompare(name(b.teamKey))));
  const series = createMemo(() => {
    const matches = new Set<string>();
    return (props.report.series ?? []).filter(({ matchId }) => {
      if (matches.has(matchId)) return false;
      matches.add(matchId);
      return true;
    });
  });
  const covered = () => series().reduce((total, { gamesWon, gamesLost }) => total + gamesWon + gamesLost, 0);
  return (
    <div class="league-series-grid">
      <Panel title="Series records" note={`Source: ${seriesSource}`}>
        <p class="league-panel-note">Only complete, decided series count toward these records.</p>
        <Show when={records().length} fallback={<p class="league-empty">No complete series match these filters.</p>}>
          <table class="report-table league-table" aria-label="Records from complete series">
            <thead><tr><th scope="col">Team</th><th scope="col" class="report-num">Series wins</th><th scope="col" class="report-num">Series losses</th></tr></thead>
            <tbody><For each={records()} keyed={(record) => record.teamKey}>{(record) => (
              <tr><th scope="row">{name(record().teamKey)}</th><td class="report-num mono">{record().wins}</td><td class="report-num mono">{record().losses}</td></tr>
            )}</For></tbody>
          </table>
        </Show>
      </Panel>
      <Panel title="Series results" note={`${series().length} complete`}>
        <div class="league-series-coverage">
          <div><Sample frequency={{ n: covered(), N: props.report.cohort.games }} /> <span>cohort games in complete series</span></div>
          <span>Source: {seriesSource}</span>
        </div>
        <Show when={series().length} fallback={<p class="league-empty">A result appears only when all games in a decided series are in the cohort.</p>}>
          <div class="league-series-scroll" role="region" aria-label="Complete series results" tabindex="0">
            <ol class="league-series-list">
              <For each={series()} keyed={(match) => match.matchId}>{(match) => {
                const teamWon = () => match().gamesWon > match().gamesLost;
                return <li>
                  <div><strong>{name(teamWon() ? match().teamKey : match().opponentKey)}</strong>
                    <span class="report-muted"> defeated </span>{name(teamWon() ? match().opponentKey : match().teamKey)}</div>
                  <div class="league-series-score"><strong>{Math.max(match().gamesWon, match().gamesLost)}–{Math.min(match().gamesWon, match().gamesLost)}</strong>
                    <small>Best of {match().bestOf}</small></div>
                </li>;
              }}</For>
            </ol>
          </div>
        </Show>
      </Panel>
    </div>
  );
}

export function League(props: { search?: string; evidence?: (report: LeagueReport, catalog: Catalog) => JSX.Element }) {
  const [role, setRole] = createSignal<Role>("top");
  const [view, setView] = createSignal("picks");
  return (
    <div class="league-overview">
      <ReportPage title={screens["/league"].title} subtitle="Series records, draft trends and observed rosters for the selected competition." search={props.search}>
        {(catalog, state) => <>
          <ReportRequest<LeagueReport> path={reportPath("league", state.filters(), state.comparePatch())} label="league report">
            {(report) => <>
              <CohortHeader cohort={report.cohort} catalog={catalog} />
              {props.evidence?.(report, catalog)}
              <Show when={report.cohort.games} fallback={
                <EmptyState title="No games match these filters." description="Try a different stage, patch, team or side." />
              }>
                <SeriesPanels report={report} catalog={catalog} />
              </Show>
              <Show when={report.cohort.games || report.comparison}>
                <DraftMeta report={report} catalog={catalog} role={role()} view={view()} onRoleChange={setRole} onViewChange={setView} />
              </Show>
            </>}
          </ReportRequest>
          <RosterPanel filters={state.filters()} catalog={catalog} />
        </>}
      </ReportPage>
    </div>
  );
}
