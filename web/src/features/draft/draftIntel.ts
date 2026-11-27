import { createMemo } from "solid-js";
import type { Frequency, LeagueReport, Role, RolePick, Side } from "../reports/contracts";
import { laneChoices } from "./DraftControls";
import type { DraftRoomState } from "./draftState";

export const draftSource = "Leaguepedia · observed drafts";
const lanes = laneChoices.map(({ value }) => value);
const allLanes = (1 << lanes.length) - 1;
const laneBit = (role: Role) => 1 << lanes.indexOf(role);

function index(report?: LeagueReport) {
  const rows = new Map<Role, RolePick[]>();
  for (const pick of report?.draft.rolePicks ?? []) {
    if (pick.picks.n <= 0 || pick.picks.N < pick.picks.n) continue;
    const list = rows.get(pick.role) ?? [];
    list.push(pick);
    rows.set(pick.role, list);
  }
  for (const list of rows.values()) list.sort((a, b) => b.picks.n - a.picks.n || a.championId - b.championId);
  return rows;
}

type RoleIndex = ReturnType<typeof index>;
const observed = (rows: RoleIndex, id: number) => lanes.filter((role) => rows.get(role)?.some((pick) => pick.championId === id));

export function evidenceSample({ n, N }: Frequency, unit: string) {
  return { numerator: n, denominator: N, unit, sampleSize: "denominator" as const };
}

export function createDraftIntel(room: DraftRoomState) {
  const league = createMemo(() => index(room.leagueRoles.data()));
  const team0 = createMemo(() => index(room.teamRoles[0].data()));
  const team1 = createMemo(() => index(room.teamRoles[1].data()));
  const teamIndex = (team: string) => room.live()?.teams[1] === team ? 1 : 0;
  const teamPicks = (team: string) => teamIndex(team) === 1 ? team1() : team0();
  const teamReport = (team: string) => room.teamRoles[teamIndex(team)];
  const teamOnSide = (side: Side) => side === "blue" ? room.game()?.blueTeamKey : room.game()?.redTeamKey;
  const comfort = createMemo(() => new Set([...team1().values()].flat().map(({ championId }) => championId)));
  const excluded = createMemo(() => {
    const reasons = new Map<number, string>();
    for (const game of room.live()?.games ?? []) {
      if (game.number >= room.viewedGame()) continue;
      for (const action of game.actions) if (action.kind === "pick") reasons.set(action.championId, "Fearless");
    }
    for (const action of room.game()?.actions ?? []) {
      if (action.championId && !reasons.has(action.championId)) reasons.set(action.championId, action.kind === "ban" ? "Banned" : "Picked");
    }
    for (const entry of room.viewingLive() ? room.board()?.ineligible ?? [] : []) {
      if (!reasons.has(entry.championId)) reasons.set(entry.championId, entry.reason === "fearless" ? "Fearless" : "Unavailable");
    }
    return reasons;
  });
  const available = (id: number) => !excluded().has(id) && (!room.turn() || room.legal().has(id));
  const observedRoles = (team: string, id: number) => lanes.filter((role) =>
    teamPicks(team).get(role)?.some((pick) => pick.championId === id) || league().get(role)?.some((pick) => pick.championId === id));
  const matchesRole = (id: number, role: Role) => league().get(role)?.some((pick) => pick.championId === id) ||
    team0().get(role)?.some((pick) => pick.championId === id) || team1().get(role)?.some((pick) => pick.championId === id);

  function coveredRoles(side: Side) {
    const team = teamOnSide(side);
    const picks = room.game()?.actions.filter((action) => action.side === side && action.kind === "pick") ?? [];
    let placements = [0];
    let assigned = 0;
    for (const { championId } of picks) {
      const role = room.assignments()[championId];
      if (role) assigned |= laneBit(role);
      const possibilities = role ? laneBit(role) : observedRoles(team ?? "", championId).reduce((mask, lane) => mask | laneBit(lane), 0) || allLanes;
      const next = new Set<number>();
      for (const placement of placements) {
        for (const lane of lanes) {
          const bit = laneBit(lane);
          if ((possibilities & bit) && !(placement & bit)) next.add(placement | bit);
        }
      }
      placements = [...next];
    }
    return placements.length ? placements.reduce((mask, placement) => mask & placement, allLanes) : assigned;
  }

  function nextPicks(side: Side) {
    const team = teamOnSide(side);
    if (!team) return [];
    const covered = coveredRoles(side);
    return lanes.filter((role) => !(covered & laneBit(role))).flatMap((role) => {
      const own = teamPicks(team).get(role)?.find(({ championId }) => available(championId));
      const pick = own ?? league().get(role)?.find(({ championId }) => available(championId));
      return pick ? [{ pick, basis: own ? "team" as const : "league" as const }] : [];
    });
  }

  function suggestedRole(team: string, id: number) {
    const own = observed(teamPicks(team), id);
    const roles = own.length ? own : observed(league(), id);
    return roles.length === 1 ? roles[0] : undefined;
  }

  return { teamPicks, teamReport, teamOnSide, comfort, excluded, available, matchesRole, nextPicks, suggestedRole };
}

export type DraftIntel = ReturnType<typeof createDraftIntel>;
