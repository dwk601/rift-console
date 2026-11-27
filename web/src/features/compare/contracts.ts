import type { ChampionBan, Cohort, Coverage, Frequency, Role, RolePick, Snapshot } from "../reports/contracts";

export interface BanEvidence {
  coverage: Coverage;
  bans: ChampionBan[];
}

export interface SharedPick {
  role: Role;
  championId: number;
  teamPicks: Frequency;
  opponentPicks: Frequency;
}

export interface H2HTeam {
  cohort: Cohort;
  rolePicks: RolePick[];
  bansByTeam: BanEvidence;
  bansAgainstTeam: BanEvidence;
  scouting: {
    coverage: Coverage;
    snapshots: Snapshot[];
    firsts: Record<"blood" | "tower" | "dragon" | "herald" | "baron", Frequency>;
  };
  events: {
    status: "available" | "no_games" | "outside_grid_coverage" | "grid_unavailable" | "no_clean_grid_games";
    coverage: Coverage;
  };
}

export interface H2HReport {
  team: H2HTeam;
  opponent: H2HTeam;
  sharedComfort: SharedPick[];
  sources: Record<"picks" | "bans" | "scouting" | "events", string>;
}
