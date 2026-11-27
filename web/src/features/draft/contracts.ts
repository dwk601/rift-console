import type { Cohort, Competition, Frequency, Role, Side } from "../reports/contracts";

export type DraftFormat = 3 | 5;
export type DraftKind = "pick" | "ban";
export type DraftPhase = "ban1" | "pick1" | "ban2" | "pick2";
export type Tier = "S" | "A" | "B" | "Practice";

export interface DraftProblem {
  code: string;
  message: string;
}

export interface SeriesSummary {
  seriesId: number;
  format: DraftFormat;
  teams: [string, string];
  revision: number;
}

export interface SeriesList {
  series: SeriesSummary[];
}

export interface CreateSeriesRequest {
  format: DraftFormat;
  teams: [string, string];
}

export interface DraftAction {
  side: Side;
  kind: DraftKind;
  championId: number;
}

export type DraftCommand = { revision: number } & (
  | { kind: "start_game" | "record_winner"; teamKey: string }
  | { kind: "apply"; action: DraftAction }
  | { kind: "undo" }
);

export interface DraftTurn {
  step: number;
  side: Side;
  kind: DraftKind;
  phase: DraftPhase;
  teamKey: string;
}

export interface DraftGame {
  number: number;
  blueTeamKey: string;
  redTeamKey: string;
  actions: DraftAction[];
  winnerTeamKey?: string;
}

export interface DraftBoard extends SeriesSummary {
  score: [number, number];
  winnerTeamKey?: string;
  games: DraftGame[];
  nextTurn: DraftTurn | null;
  legalChampionIds: number[];
  ineligible: { championId: number; reason: string }[];
  canSkipBan: boolean;
  canUndo: boolean;
  canStartGame: boolean;
  canFinishGame: boolean;
}

export interface SimulationRequest {
  revision: number;
  actions: DraftAction[];
}

export interface SimulationResult {
  baseRevision: number;
  board: DraftBoard;
}

export interface MatchupQuery {
  revision: number;
  side?: Side | "all";
  competition?: Competition;
  season?: number;
  stage?: string;
  patch?: string;
  last10?: boolean;
  boardId?: number;
  assign?: string;
}

export interface RecommendationQuery extends MatchupQuery {
  role?: Role | "all";
}

export type RankingBasis =
  | "team_role_picks" | "team_all_role_picks" | "cohort_role_picks" | "cohort_all_role_picks"
  | "opponent_picks" | "cohort_bans" | "counter_matchup";

export interface CounterEvidence {
  anchorChampionId: number;
  role: Role;
  side: Side;
  wins: Frequency;
}

export interface LaneMatchup {
  role: Role;
  blueChampionId: number;
  redChampionId: number;
  blueWins: Frequency;
  redWins: Frequency;
}

export interface Recommendation {
  championId: number;
  championName: string;
  primary: Frequency;
  cohort: Frequency;
  why: RankingBasis;
  counter?: CounterEvidence;
  openRoleFlex?: { role: Role; games: number }[];
  synergy?: {
    anchorChampionId: number;
    anchorRole: Role;
    partnerRole: Role;
    coPicks: Frequency;
    basis: "team" | "cohort";
  };
}

export interface PhaseSuggestions {
  phase: DraftPhase;
  side: Side;
  picks: (Recommendation & { role: Role })[];
  bans: Recommendation[];
  remainingBans?: number;
}

export interface MatchupsResult {
  revision: number;
  cohort: Cohort;
  matchups: LaneMatchup[];
}

export interface RecommendationsResult extends MatchupsResult {
  action: DraftKind;
  teamKey: string;
  opponentKey: string;
  side: Side | "all";
  role: Role | "all";
  recommendations: Recommendation[];
  phaseSuggestions: PhaseSuggestions;
  roleFit?: { definitelyFilled: Role[]; basis: "observed" | "coach_and_observed" };
}

export interface CreatePlanRequest {
  choices: DraftAction[];
}

export interface CoachPlan {
  planId: number;
  seriesId: number;
  choices: DraftAction[];
}

export interface PlanList {
  plans: CoachPlan[];
}

export interface PutTierRequest {
  championId: number;
  tier: Tier;
}

export interface ChampionTier extends PutTierRequest {
  teamKey: string;
  role: Role;
}

export interface TierList {
  tiers: ChampionTier[];
}
