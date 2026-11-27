import { Button } from "@ui-sdk/solid/button";
import { Toggle } from "@ui-sdk/solid/toggle";
import { createEffect, createMemo, createSignal, For, Match, Show, Switch } from "solid-js";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import { EmptyState, ErrorState, LoadingState } from "../../components/RequestStates";
import { ChampionArt, loadChampionAssets, RoleIcon, TeamArt, type ChampionAssets } from "../draft/DraftArt";
import type { SeriesSummary } from "../draft/contracts";
import type { Cohort, Frequency } from "../reports/contracts";
import { loadBrief, type BriefData } from "./briefData";
import "./brief.css";

export interface BriefProps {
  selection: {
    series: () => SeriesSummary | undefined;
    status: () => "loading" | "ready" | "error";
    teamName: (key: string) => string;
    briefTeams: () => readonly [string, string] | undefined;
    refresh: () => void;
  };
  presentation: boolean;
  setPresentation: (active: boolean) => void;
}

const rosterSource = "Game participant records (Leaguepedia / Oracle’s Elixir)";
const resultsSource = "Complete Oracle’s Elixir games matched to game participant records";
const draftSource = "Leaguepedia draft records";

function Sample(props: { label: string; source: string; frequency: Frequency; unit: string }) {
  return <EvidenceBadge label={props.label} source={props.source} sample={{
    numerator: props.frequency.n, denominator: props.frequency.N, unit: props.unit, sampleSize: "denominator",
  }} />;
}

function cohortName(data: BriefData, cohort: Cohort) {
  const stage = cohort.resolvedStage;
  return data.catalog.stages?.find(({ key }) => key === stage)?.name ?? stage ?? "Latest domestic stage";
}

function BriefCards(props: { data: BriefData; opponent: string; prep: string; assets: ChampionAssets }) {
  const names = createMemo(() => new Map(props.data.catalog.champions?.map(({ id, name }) => [id, name])));
  const name = (id: number) => names().get(id) ?? `Champion ${id}`;
  const stage = (cohort: Cohort) => cohortName(props.data, cohort);
  const art = (id: number) => <ChampionArt name={name(id)} file={props.assets.get(id)?.file} />;
  return <>
    <div class="brief-context">
      <p class="brief-context-title">{props.data.draft.label}{props.data.draft.hasChoices ? ` · Game ${props.data.draft.game}` : ""} · Hard fearless</p>
      <p class="brief-note">Roster, draft pool and ban history: {[...new Set([stage(props.data.roster), stage(props.data.pool), stage(props.data.bans)])].join(" · ")}.</p>
      <Show when={props.data.roster.games === 0}><p class="brief-note">No games for {props.opponent} in {stage(props.data.roster)}.</p></Show>
      <Show when={props.data.pool.games === 0}><p class="brief-note">No games for {props.prep} in {stage(props.data.pool)}.</p></Show>
    </div>
    <div class="brief-grid">
      <For each={props.data.lanes}>{(lane) =>
        <article class="brief-card" data-lane={lane.role} aria-label={`${lane.name} brief`}>
          <h2><RoleIcon role={lane.role} />{lane.name}</h2>
          <div class="brief-block">
            <h3>Lane opponent</h3>
            <Show when={lane.lead} fallback={<p class="brief-note">No {lane.name.toLowerCase()} handle was observed for {props.opponent} in this sample.</p>}>
              {(lead) => <>
                <div class="brief-stat">
                  <p class="brief-handle">{lead().handle}</p>
                  <Sample label={`${lane.name} appearances for ${lead().handle}`} frequency={{ n: lead().games, N: props.data.roster.games }}
                    unit={`${props.opponent} games`} source={rosterSource} />
                </div>
                <p class="brief-note">{lane.tied ? "Tied for most observed in this role." : "Most observed in this role."}</p>
                <Show when={props.data.draft.hasChoices}>
                  <Show when={lane.opponentPicks.length > 0} fallback={<p class="brief-note">{lane.measured
                    ? "None of their measured champions are available."
                    : "No measured champion results for this handle."}</p>}>
                    <p class="brief-note">Most played and still available (results across all roles).</p>
                    <ul class="brief-list">
                      <For each={lane.opponentPicks}>{({ championId, wins }) => <li>
                        {art(championId)}
                        <div><strong>{name(championId)}</strong><small>{wins.n} {wins.n === 1 ? "win" : "wins"} in {wins.N} {wins.N === 1 ? "game" : "games"}</small></div>
                        <Sample label={`${lane.name} opponent: ${name(championId)} wins`} frequency={wins} unit="measured games on this champion" source={resultsSource} />
                      </li>}</For>
                    </ul>
                  </Show>
                </Show>
              </>}
            </Show>
          </div>
          <div class="brief-block">
            <h3>Likely bans against you</h3>
            <Switch>
              <Match when={!props.data.draft.hasChoices}><p class="brief-note">No open draft choices.</p></Match>
              <Match when={props.data.bans.games === 0}><p class="brief-note">No head-to-head games in this sample.</p></Match>
              <Match when={lane.poolSize === 0}><p class="brief-note">No role picks to match against observed bans.</p></Match>
              <Match when={lane.likelyBans.length === 0}><p class="brief-note">No bans observed against the available role pool in this sample.</p></Match>
              <Match when={true}>
                <p class="brief-note">Observed bans by {props.opponent} against {props.prep}, not a prediction.</p>
                <ul class="brief-list">
                  <For each={lane.likelyBans}>{({ championId, bans }) => <li>
                    {art(championId)}
                    <div><strong>{name(championId)}</strong><small>Banned in {bans.n} of {bans.N} recorded drafts</small></div>
                    <Sample label={`${lane.name} ban: ${name(championId)}`} frequency={bans} unit="recorded head-to-head drafts" source={draftSource} />
                  </li>}</For>
                </ul>
              </Match>
            </Switch>
          </div>
          <div class="brief-block">
            <h3>Your available pool</h3>
            <Switch>
              <Match when={!props.data.draft.hasChoices}><p class="brief-note">No open draft choices.</p></Match>
              <Match when={lane.poolSize === 0}><p class="brief-note">No recorded picks for {props.prep} in this role.</p></Match>
              <Match when={true}>
                <p class="brief-note">{lane.available.length} of {lane.poolSize} champions from this team’s recorded role picks are available.</p>
                <Show when={lane.available.length > 0}>
                  <ul class="brief-pool" aria-label={`${lane.name} pool left`}>
                    <For each={lane.available}>{({ championId }) => <li>{art(championId)}<span>{name(championId)}</span></li>}</For>
                  </ul>
                </Show>
              </Match>
            </Switch>
          </div>
        </article>
      }</For>
    </div>
  </>;
}

function SelectedBrief(props: BriefProps & { seriesId: number }) {
  const series = () => {
    const current = props.selection.series();
    return current?.seriesId === props.seriesId ? current : undefined;
  };
  const [viewpoint, setViewpoint] = createSignal<string>();
  const [retry, setRetry] = createSignal(0);
  const [assets, setAssets] = createSignal<ChampionAssets>(new Map());
  const prep = () => {
    const [preferred, other] = props.selection.briefTeams() ?? [];
    const teams = series()?.teams;
    return viewpoint() ?? (preferred && other && teams?.includes(preferred) && teams.includes(other) ? preferred : teams?.[0]) ?? "";
  };
  const opponent = () => series()?.teams.find((key) => key !== prep()) ?? "";
  const request = createMemo(() => ({ series: series(), prep: prep(), opponent: opponent(), attempt: retry() }));
  const label = (key: string) => props.selection.teamName(key);
  const [settled, setSettled] = createSignal<{ request: ReturnType<typeof request>; data?: BriefData }>();
  createEffect(() => 0, () => {
    const controller = new AbortController();
    void loadChampionAssets(controller.signal).then((next) => { if (!controller.signal.aborted) setAssets(next); }, () => {});
    return () => controller.abort();
  });
  createEffect(request, (current) => {
    if (!current.series) return;
    const controller = new AbortController();
    const finish = (data?: BriefData) => {
      if (!controller.signal.aborted && request() === current) setSettled({ request: current, data });
    };
    void loadBrief(current.series, current.prep, current.opponent, controller.signal).then(finish, () => finish());
    return () => controller.abort();
  });
  const result = () => settled()?.request === request() ? settled() : undefined;
  const side = (key: string) => {
    const data = result()?.data;
    const game = data?.board.nextTurn || data?.board.canFinishGame ? data?.board.games.at(-1) : undefined;
    return game?.blueTeamKey === key ? "blue" : game?.redTeamKey === key ? "red" : undefined;
  };
  return <>
    <div class="brief-matchup">
      <h2>
        <span data-side={side(prep())}><TeamArt name={label(prep())} teamKey={prep()} />{label(prep())}</span>
        {" vs "}
        <span data-side={side(opponent())}><TeamArt name={label(opponent())} teamKey={opponent()} />{label(opponent())}</span>
      </h2>
      <Show when={!props.presentation}>
        <Button class="button brief-control" onClick={() => setViewpoint(opponent())}>Prep {label(opponent())} instead</Button>
      </Show>
    </div>
    <Switch>
      <Match when={!result()}><LoadingState label="Loading player brief…" /></Match>
      <Match when={result()?.data} keyed>{(data) =>
        <BriefCards data={data} prep={label(prep())} opponent={label(opponent())} assets={assets()} />
      }</Match>
      <Match when={true}>
        <ErrorState title="Could not load player brief" description="The selected series or its reports could not be loaded."
          onRetry={() => { setRetry((n) => n + 1); }} />
      </Match>
    </Switch>
  </>;
}

export function Brief(props: BriefProps) {
  const series = () => props.selection.series();
  return <div class="player-brief" data-presentation={props.presentation || undefined}>
    <header class="brief-heading">
      <h1 class="page-title">Player Brief</h1>
      <Toggle class="button brief-control" pressed={props.presentation} onPressedChange={props.setPresentation}>TV mode</Toggle>
    </header>
    <Show when={series()?.seriesId} keyed fallback={
      <Switch>
        <Match when={props.selection.status() === "loading"}><LoadingState label="Finding a saved series…" /></Match>
        <Match when={props.selection.status() === "error"}>
          <ErrorState title="Could not load saved series" onRetry={props.selection.refresh} />
        </Match>
        <Match when={true}>
          <EmptyState title="No series selected" description="Choose a saved series to see its player brief.">
            <a class="button" href="#/draft">Open Draft Room</a>
          </EmptyState>
        </Match>
      </Switch>
    }>{(id) => <SelectedBrief {...props} seriesId={id} />}</Show>
  </div>;
}

export default Brief;
