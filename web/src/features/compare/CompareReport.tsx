import type { JSX } from "@solidjs/web";
import { createMemo, For, Show } from "solid-js";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import { EmptyState } from "../../components/RequestStates";
import { ChampionArt, RoleIcon, TeamArt, type ChampionAssets } from "../draft/DraftArt";
import { Panel } from "../reports/ReportControls";
import { roleNames, roles } from "../reports/ReportPage";
import { signedDeltaFormat } from "../reports/signedDelta";
import type { Catalog, Coverage, Frequency, Mean, Role, Side } from "../reports/contracts";
import type { BanEvidence, H2HReport, H2HTeam } from "./contracts";

type Entry = { side: Side; key: string; name: string; stats: H2HTeam };
type Champion = (id: number) => { name: string; file?: string };
const minutes = [10, 15, 20, 25];
const goldDelta = signedDeltaFormat(1);
const firstObjectives = [
  ["blood", "First blood"], ["tower", "First tower"], ["dragon", "First dragon"],
  ["herald", "First herald"], ["baron", "First baron"],
] as const;
const eventNotes: Record<H2HTeam["events"]["status"], string> = {
  available: "Event coverage",
  no_games: "No event data without games.",
  outside_grid_coverage: "No event data for 2026. Map positions and objective timing cover LCK 2025 only.",
  grid_unavailable: "The event source is unavailable.",
  no_clean_grid_games: "No games with clean event data.",
};

function Rate(props: { rate: Frequency; label: string; source: string; unit: string }) {
  return <div class="compare-evidence-line">
    <Show when={props.rate.N > 0} fallback={<span class="compare-unmeasured">No observations</span>}>
      <span class="compare-frequency">{props.rate.n} of {props.rate.N}</span>
    </Show>
    <EvidenceBadge label={props.label} source={props.source} sample={{
      numerator: props.rate.n, denominator: props.rate.N, unit: props.unit, sampleSize: "denominator",
    }} />
  </div>;
}

function CoverageBadge(props: { label: string; source: string; coverage: Coverage }) {
  return <EvidenceBadge label={props.label} source={props.source} sample={{
    numerator: props.coverage.measuredGames, denominator: props.coverage.cohortGames,
    unit: "games in this window", sampleSize: "numerator",
  }} />;
}

function ChampionLabel(props: { champion: Champion; id: number }) {
  const info = () => props.champion(props.id);
  return <div class="compare-champion"><ChampionArt name={info().name} file={info().file} /><strong>{info().name}</strong></div>;
}

function RoleLabel(props: { role: Role }) {
  return <span class="compare-role"><RoleIcon role={props.role} />{roleNames[props.role]}</span>;
}

function CompareTable(props: { teams: Entry[]; label: string; axis: string; rows: JSX.Element }) {
  return <table class="compare-table" aria-label={props.label}>
    <thead><tr><th scope="col" data-side="blue">{props.teams[0].name}</th><th scope="col" class="compare-axis">{props.axis}</th>
      <th scope="col" data-side="red">{props.teams[1].name}</th></tr></thead>
    <tbody>{props.rows}</tbody>
  </table>;
}

function GoldCell(props: { entry: Entry; source: string; minute: number; mean?: Mean; scale: number }) {
  const mean = createMemo(() => {
    const observed = props.mean;
    return observed && observed.n > 0 && observed.value !== null ? { value: observed.value, n: observed.n } : undefined;
  });
  const delta = () => {
    const observed = mean();
    return observed && goldDelta(observed.value);
  };
  const width = () => 100 * Math.abs(mean()?.value ?? 0) / props.scale;
  return <td data-side={props.entry.side}>
    <div class="compare-gold">
      <Show when={delta()} fallback={<span class="compare-unmeasured">No snapshot</span>}>
        {(measured) => <strong class="compare-number mono" data-sign={measured().sign}>{measured().text}</strong>}
      </Show>
      <CoverageBadge label={`${props.entry.name} gold at ${props.minute} minutes`} source={props.source}
        coverage={{ measuredGames: mean()?.n ?? 0, cohortGames: props.entry.stats.cohort.games }} />
    </div>
    <Show when={mean()}>
      <svg class="compare-gold-track" data-side={props.entry.side} aria-hidden="true" viewBox="0 0 100 4" preserveAspectRatio="none">
        <rect x={props.entry.side === "blue" ? 100 - width() : 0} width={width()} height="4" />
      </svg>
    </Show>
  </td>;
}

function GoldComparison(props: { teams: Entry[]; source: string }) {
  const scale = () => Math.max(1, ...props.teams.flatMap(({ stats }) => stats.scouting.snapshots
    .filter(({ minute, goldDiff }) => minutes.includes(minute) && goldDiff.n > 0)
    .map(({ goldDiff }) => Math.abs(goldDiff.value ?? 0))));
  const cell = (entry: Entry, minute: number) => <GoldCell entry={entry} minute={minute} source={props.source} scale={scale()}
    mean={entry.stats.scouting.snapshots.find((snapshot) => snapshot.minute === minute)?.goldDiff} />;
  return <Panel title="Who is ahead early?" note={props.source}>
    <p class="report-note">Average gold ahead of or behind each team’s own opponents. Bar length shows the size of the gap; the number shows the direction.</p>
    <CompareTable teams={props.teams} label="Average gold difference" axis="Minute" rows={<For each={minutes}>{(minute) => <tr>
      {cell(props.teams[0], minute)}<th scope="row" class="compare-axis">{minute} min</th>{cell(props.teams[1], minute)}
    </tr>}</For>} />
  </Panel>;
}

function topThree<T extends { championId: number }>(entries: readonly T[], count: (entry: T) => number) {
  return [...entries].sort((a, b) => count(b) - count(a) || a.championId - b.championId).slice(0, 3);
}

function PickComparison(props: { teams: Entry[]; source: string; champion: Champion }) {
  const cell = (entry: Entry, role: Role) => {
    const leaders = topThree(entry.stats.rolePicks.filter((pick) => pick.role === role && pick.picks.n > 0), (pick) => pick.picks.n);
    return <td data-side={entry.side}>
      <Show when={leaders.length} fallback={<span class="compare-unmeasured">No recorded picks</span>}>
        <ul class="compare-list"><For each={leaders}>{(pick) => <li>
          <ChampionLabel champion={props.champion} id={pick.championId} />
          <Rate rate={pick.picks} label={`${entry.name} ${roleNames[role]} ${props.champion(pick.championId).name} picks`}
            unit="recorded picks in this role" source={props.source} />
        </li>}</For></ul>
      </Show>
    </td>;
  };
  return <Panel title="What do they pick in each role?" note={props.source}>
    <p class="report-note">Up to three most-played champions per role for each team.</p>
    <CompareTable teams={props.teams} label="Most-played champions" axis="Role" rows={<For each={roles}>{(role) => <tr>
      {cell(props.teams[0], role)}<th scope="row" class="compare-axis"><RoleLabel role={role} /></th>{cell(props.teams[1], role)}
    </tr>}</For>} />
  </Panel>;
}

function BanList(props: { entry: Entry; evidence: BanEvidence; against: boolean; source: string; champion: Champion }) {
  const direction = () => props.against ? `against ${props.entry.name}` : `by ${props.entry.name}`;
  return <section class="compare-ban-list" data-side={props.entry.side}>
    <h3>Bans {direction()}</h3>
    <p class="compare-evidence-line">
      <span>{props.evidence.coverage.measuredGames} of {props.evidence.coverage.cohortGames} games with recorded bans</span>
      <CoverageBadge label={`Ban coverage ${direction()}`} source={props.source} coverage={props.evidence.coverage} />
    </p>
    <Show when={props.evidence.bans.length} fallback={<p class="compare-unmeasured">No recorded champion bans.</p>}>
      <ul class="compare-list"><For each={topThree(props.evidence.bans, (ban) => ban.bans.n)}>{(ban) => <li>
        <ChampionLabel champion={props.champion} id={ban.championId} />
        <Rate rate={ban.bans} label={`${props.champion(ban.championId).name} bans ${direction()}`}
          unit="games with recorded bans" source={props.source} />
      </li>}</For></ul>
    </Show>
  </section>;
}

function BanComparison(props: { teams: Entry[]; source: string; champion: Champion }) {
  return <Panel title="What gets banned?" note={props.source}>
    <p class="report-note">Up to three most-banned champions against each team and by each team.</p>
    <div class="compare-duo"><For each={props.teams}>{(entry) => <div>
      <BanList entry={entry} evidence={entry.stats.bansAgainstTeam} against={true} source={props.source} champion={props.champion} />
      <BanList entry={entry} evidence={entry.stats.bansByTeam} against={false} source={props.source} champion={props.champion} />
    </div>}</For></div>
  </Panel>;
}

function ComfortComparison(props: { teams: Entry[]; report: H2HReport; champion: Champion }) {
  const picks = () => [...props.report.sharedComfort].sort((a, b) =>
    Math.min(b.teamPicks.n, b.opponentPicks.n) - Math.min(a.teamPicks.n, a.opponentPicks.n)).slice(0, 5);
  return <Panel title="Which comfort picks do they share?" note={props.report.sources.picks}>
    <Show when={picks().length} fallback={<p class="report-note">No champion was recorded in the same role for both teams in this window.</p>}>
      <p class="report-note">Up to five possible ban targets, ordered by the smaller of the two pick counts.</p>
      <CompareTable teams={props.teams} label="Shared comfort picks" axis="Shared pick" rows={<For each={picks()}>{(pick) => <tr>
        <td data-side="blue"><Rate rate={pick.teamPicks} label={`${props.teams[0].name} shared ${roleNames[pick.role]} ${props.champion(pick.championId).name}`}
          unit="recorded picks in this role" source={props.report.sources.picks} /></td>
        <th scope="row" class="compare-axis"><ChampionLabel champion={props.champion} id={pick.championId} /><RoleLabel role={pick.role} /></th>
        <td data-side="red"><Rate rate={pick.opponentPicks} label={`${props.teams[1].name} shared ${roleNames[pick.role]} ${props.champion(pick.championId).name}`}
          unit="recorded picks in this role" source={props.report.sources.picks} /></td>
      </tr>}</For>} />
    </Show>
  </Panel>;
}

function ObjectiveComparison(props: { teams: Entry[]; source: string }) {
  const cell = (entry: Entry, key: keyof H2HTeam["scouting"]["firsts"], label: string) => <td data-side={entry.side}>
    <Rate rate={entry.stats.scouting.firsts[key]} label={`${entry.name} ${label.toLowerCase()}`} unit="games measured for this first" source={props.source} />
  </td>;
  return <Panel title="Who gets the first objectives?" note={props.source}>
    <p class="report-note">Games where the team secured the first objective, out of games that measured it.</p>
    <CompareTable teams={props.teams} label="First objectives" axis="Objective" rows={<For each={firstObjectives}>{([key, label]) => <tr>
      {cell(props.teams[0], key, label)}<th scope="row" class="compare-axis">{label}</th>{cell(props.teams[1], key, label)}
    </tr>}</For>} />
  </Panel>;
}

export function CompareReport(props: {
  report: H2HReport; catalog: Catalog; assets: ChampionAssets; windowLabel: string;
  seriesRecord: (key: string, name: string) => JSX.Element;
}) {
  const teams = createMemo(() => {
    const entry = (stats: H2HTeam, side: Side): Entry => {
      const key = stats.cohort.filters.teamKey!;
      return { side, stats, key, name: props.catalog.teams?.find((team) => team.key === key)?.name ?? key };
    };
    return [entry(props.report.team, "blue"), entry(props.report.opponent, "red")];
  });
  const names = createMemo(() => new Map(props.catalog.champions?.map(({ id, name }) => [id, name])));
  const champion: Champion = (id) => ({ name: names().get(id) ?? `Champion ${id}`, file: props.assets.get(id)?.file });
  return <>
    <section class="report-panel compare-summary" aria-label="Comparison samples">
      <p class="compare-scope">{props.windowLabel} · All opponents · Both game sides</p>
      <div class="compare-duo"><For each={teams()}>{(entry) => <div class="compare-team" data-side={entry.side}>
        <h2><TeamArt teamKey={entry.key} name={entry.name} />{entry.name}</h2>
        <p><strong>{entry.stats.cohort.games} {entry.stats.cohort.games === 1 ? "game" : "games"}</strong> in this window</p>
        <Show when={entry.stats.cohort.games > 0} fallback={<p class="compare-unmeasured">No games for {entry.name} in this window.</p>}>
          {props.seriesRecord(entry.key, entry.name)}
        </Show>
        <p class="compare-evidence-line"><span>Snapshot coverage</span><CoverageBadge label={`${entry.name} snapshot coverage`}
          coverage={entry.stats.scouting.coverage} source={props.report.sources.scouting} /></p>
        <p class="compare-evidence-line"><span>{eventNotes[entry.stats.events.status]}</span><CoverageBadge label={`${entry.name} event coverage`}
          coverage={entry.stats.events.coverage} source={props.report.sources.events} /></p>
      </div>}</For></div>
    </section>
    <Show when={teams().some((entry) => entry.stats.cohort.games > 0)} fallback={
      <EmptyState title="No games to compare in this window" description="Choose another window or team." />
    }>
      <GoldComparison teams={teams()} source={props.report.sources.scouting} />
      <PickComparison teams={teams()} source={props.report.sources.picks} champion={champion} />
      <BanComparison teams={teams()} source={props.report.sources.bans} champion={champion} />
      <ComfortComparison teams={teams()} report={props.report} champion={champion} />
      <ObjectiveComparison teams={teams()} source={props.report.sources.scouting} />
    </Show>
  </>;
}
