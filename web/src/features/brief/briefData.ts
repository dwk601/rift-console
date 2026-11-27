import { apiJson } from "../../api";
import type { DraftBoard, SeriesSummary } from "../draft/contracts";
import type { Catalog, Cohort, Filters, Frequency, LeagueReport, Role, RosterReport } from "../reports/contracts";

const lanes = [
  { role: "top", name: "Top" },
  { role: "jungle", name: "Jungle" },
  { role: "mid", name: "Mid" },
  { role: "bot", name: "Bot" },
  { role: "support", name: "Support" },
] as const;

function reportPath(endpoint: "league" | "rosters", filters: Record<string, string>) {
  return `/api/v1/${endpoint}?${new URLSearchParams(filters)}` as const;
}

function validSample({ n, N }: Frequency) {
  return Number.isSafeInteger(n) && Number.isSafeInteger(N) && N > 0 && n >= 0 && n <= N;
}

type Availability = { label: string; game: number; hasChoices: true; eligible: (id: number) => boolean } |
  { label: string; hasChoices: false; eligible: (id: number) => false };

function availability(board: DraftBoard, catalog: Catalog): Availability {
  if (board.winnerTeamKey) return { label: "Series complete", hasChoices: false, eligible: () => false };
  const last = board.games.at(-1);
  if (board.canStartGame) {
    const picked = new Set(board.games.flatMap((game) => game.actions.filter((action) => action.kind === "pick")
      .map((action) => action.championId)));
    const known = new Set(catalog.champions?.map(({ id }) => id));
    return { label: "Next draft", game: (last?.number ?? 0) + 1, hasChoices: true,
      eligible: (id) => known.has(id) && !picked.has(id) };
  }
  if (last && board.nextTurn) {
    const legal = new Set(board.legalChampionIds);
    return { label: "Current draft", game: last.number, hasChoices: true, eligible: (id) => legal.has(id) };
  }
  return { label: "Draft locked for this game", hasChoices: false, eligible: () => false };
}

function laneBrief(role: Role, opponent: string, roster: RosterReport, pool: LeagueReport,
  bans: LeagueReport, draft: Availability) {
  const observed = roster.roles.filter((row) => row.teamKey === opponent && row.role === role &&
    row.handle.trim() && row.games > 0 && row.games <= roster.cohort.games)
    .sort((a, b) => b.games - a.games || a.handle.localeCompare(b.handle));
  const lead = observed[0];
  // Rosters count roles and champion results separately; results are for the handle, across all roles.
  const player = lead && roster.players.find((row) => row.teamKey === opponent && row.handle === lead.handle);
  const measured = player?.champions.filter(({ wins }) => validSample(wins)) ?? [];
  const rolePicks = pool.draft.rolePicks.filter((row) => row.role === role && validSample(row.picks) && row.picks.n > 0);
  const available = rolePicks.filter(({ championId }) => draft.eligible(championId))
    .sort((a, b) => b.picks.n - a.picks.n || a.championId - b.championId);
  const targets = new Set(available.map(({ championId }) => championId));
  return {
    lead, tied: !!lead && observed[1]?.games === lead.games,
    measured: measured.length > 0,
    opponentPicks: measured.filter(({ championId }) => draft.eligible(championId))
      .sort((a, b) => b.wins.N - a.wins.N || a.championId - b.championId).slice(0, 3),
    available, poolSize: rolePicks.length,
    likelyBans: bans.draft.bans.filter((row) => targets.has(row.championId) && validSample(row.bans) && row.bans.n > 0)
      .sort((a, b) => b.bans.n / b.bans.N - a.bans.n / a.bans.N || b.bans.n - a.bans.n || a.championId - b.championId)
      .slice(0, 3),
  };
}

function scoped(cohort: Cohort, filters: Filters) {
  return cohort && Number.isSafeInteger(cohort.games) && cohort.games >= 0 && cohort.filters &&
    cohort.filters.teamKey === filters.teamKey && cohort.filters.opponentKey === filters.opponentKey;
}

export async function loadBrief(series: SeriesSummary, prep: string, opponent: string, signal: AbortSignal) {
  const get = { method: "GET", signal };
  const [board, catalog, roster, pool, bans] = await Promise.all([
    apiJson<DraftBoard>(`/api/v1/draft/series/${series.seriesId}`, get),
    apiJson<Catalog>("/api/v1/catalog", get),
    apiJson<RosterReport>(reportPath("rosters", { teamKey: opponent }), get),
    apiJson<LeagueReport>(reportPath("league", { teamKey: prep }), get),
    apiJson<LeagueReport>(reportPath("league", { teamKey: opponent, opponentKey: prep }), get),
  ]);
  if (board?.seriesId !== series.seriesId || !Array.isArray(board.teams) || board.teams.length !== 2 ||
      !board.teams.includes(prep) || !board.teams.includes(opponent) || !Array.isArray(board.games) ||
      !Array.isArray(board.legalChampionIds) || !Array.isArray(catalog?.champions) ||
      !scoped(roster?.cohort, { teamKey: opponent }) || !scoped(pool?.cohort, { teamKey: prep }) ||
      !scoped(bans?.cohort, { teamKey: opponent, opponentKey: prep }) ||
      !Array.isArray(roster.roles) || !Array.isArray(roster.players) || !Array.isArray(pool.draft?.rolePicks) ||
      !Array.isArray(bans.draft?.bans)) throw new Error("Invalid brief response.");
  const draft = availability(board, catalog);
  return {
    board, draft, catalog, roster: roster.cohort, pool: pool.cohort, bans: bans.cohort,
    lanes: lanes.map((lane) => ({ ...lane, ...laneBrief(lane.role, opponent, roster, pool, bans, draft) })),
  };
}

export type BriefData = Awaited<ReturnType<typeof loadBrief>>;
