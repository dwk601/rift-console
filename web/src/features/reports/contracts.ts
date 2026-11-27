export type Competition = "domestic" | "international";
export type Side = "blue" | "red";
export type Role = "top" | "jungle" | "mid" | "bot" | "support";

export interface Filters {
  competition?: Competition;
  season?: number;
  stage?: string;
  patch?: string;
  teamKey?: string;
  opponentKey?: string;
  side?: Side;
  last10?: boolean;
}

export interface Cohort {
  filters: Filters;
  resolvedStage?: string;
  games: number;
}

export interface Team {
  key: string;
  name: string;
  hasLck: boolean;
}

export interface Stage {
  key: string;
  name: string;
  season: number;
  domestic: boolean;
  lastGameAt: string;
}

export interface Catalog {
  teams: Team[] | null;
  stages: Stage[] | null;
  patches: string[];
  champions: { id: number; name: string }[] | null;
  latestDomesticStage?: string;
}

export interface Coverage {
  measuredGames: number;
  cohortGames: number;
}

export interface Mean {
  value: number | null;
  n: number;
}

export interface Snapshot {
  minute: number;
  goldDiff: Mean;
  xpDiff: Mean;
  csDiff: Mean;
}

export interface Position {
  x: number;
  y: number;
}

export interface Kill {
  gameId: string;
  clockSeconds: number | null;
  killerTeamKey: string | null;
  victimTeamKey: string | null;
  killer: Position | null;
  victim: Position | null;
}

export interface Objective {
  gameId: string;
  teamKey: string;
  category: string;
  type: string;
  clockSeconds: number | null;
  position: Position | null;
}

export type StructureType = "tower" | "fortifier" | "base";

export interface StructureEvent {
  gameId: string;
  clockSeconds: number | null;
  type: StructureType;
  structureSide: Side | null;
  creditedTeamKey: string | null;
}

export interface StructureReport {
  coverage: Coverage;
  events: StructureEvent[];
  control: { type: StructureType; credit: Frequency; uncredited: number }[];
}

export interface MacroReport {
  cohort: Cohort;
  gridCoverage: Coverage;
  oeCoverage: Coverage;
  snapshots: Snapshot[];
  kills: Kill[];
  objectives: Objective[];
  structures: StructureReport;
}

export interface Frequency {
  n: number;
  N: number;
}

export interface RolePick {
  role: Role;
  championId: number;
  picks: Frequency;
  wins: Frequency;
}

export interface ChampionBan {
  championId: number;
  bans: Frequency;
}

export interface Series {
  matchId: string;
  teamKey: string;
  opponentKey: string;
  bestOf: number;
  gamesWon: number;
  gamesLost: number;
}

export interface SeriesRecord {
  teamKey: string;
  wins: number;
  losses: number;
}

export interface RateDelta {
  current: Frequency;
  previous: Frequency;
  change: number | null;
}

export interface PatchComparison {
  previous: Cohort;
  rolePicks: { role: Role; championId: number; picks: RateDelta; wins: RateDelta }[];
  bans: { championId: number; bans: RateDelta }[];
}

export interface LeagueReport {
  cohort: Cohort;
  draft: { rolePicks: RolePick[]; bans: ChampionBan[] };
  series: Series[] | null;
  seriesRecords: SeriesRecord[];
  comparison?: PatchComparison;
}

export interface RoleRoster {
  teamKey: string;
  role: Role;
  handle: string;
  games: number;
}

export interface PlayerRoster {
  teamKey: string;
  handle: string;
  games: number;
  measuredGames: number;
  kda: { kills: number; deaths: number; assists: number; ratio: number | null } | null;
  champions: { championId: number; wins: Frequency }[];
}

export interface RosterReport {
  cohort: Cohort;
  roles: RoleRoster[];
  players: PlayerRoster[];
}
