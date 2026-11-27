import { ApiError, apiJson } from "../../api";
import type { CoachPlan, PlanList } from "../draft/contracts";
import type { Side } from "../reports/contracts";

export const seriesPath = "/api/v1/draft/series";

export interface GamePlan {
  side: Side;
  priorityBans: number[];
  firstPickTarget?: number;
  flexPicks: number[];
  winCondition: string;
  status: "draft" | "ready";
}

export interface GamePlanRevision extends GamePlan {
  revision: number;
}

export interface GamePlanScope {
  seriesId: number;
  planId?: number;
  gameNumber: number;
}

export const emptyGamePlan: GamePlan = { side: "blue", priorityBans: [], flexPicks: [], winCondition: "", status: "draft" };
export const championLimit = 5;
export const conditionLimit = 500;

function positiveInt(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isChampionList(ids: unknown): ids is number[] {
  return Array.isArray(ids) && ids.length <= championLimit && ids.every(positiveInt) && new Set(ids).size === ids.length;
}

function isRevision(value: unknown): value is GamePlanRevision {
  const row = value as Partial<GamePlanRevision> | null;
  return !!row && positiveInt(row.revision) && (row.side === "blue" || row.side === "red") &&
    (row.status === "draft" || row.status === "ready") && typeof row.winCondition === "string" &&
    isChampionList(row.priorityBans) && isChampionList(row.flexPicks) &&
    (row.firstPickTarget === undefined || positiveInt(row.firstPickTarget));
}

function isPlan(value: unknown, seriesId: number): value is CoachPlan {
  const row = value as Partial<CoachPlan> | null;
  return !!row && positiveInt(row.planId) && row.seriesId === seriesId && Array.isArray(row.choices) &&
    row.choices.every((choice) => choice && positiveInt(choice.championId) &&
      (choice.side === "blue" || choice.side === "red") && (choice.kind === "pick" || choice.kind === "ban"));
}

export function decodePlans(value: unknown, seriesId: number): PlanList & { gameRevisionsAvailable: boolean } {
  const list = value as (Partial<PlanList> & { gameRevisionsAvailable?: boolean }) | null;
  if (!Array.isArray(list?.plans) || !list.plans.every((plan) => isPlan(plan, seriesId))) throw new ApiError("invalid-response");
  return { plans: list.plans, gameRevisionsAvailable: list.gameRevisionsAvailable === true };
}

export function revisionPath(scope: GamePlanScope & { planId: number }) {
  return `${seriesPath}/${scope.seriesId}/plans/${scope.planId}/games/${scope.gameNumber}/revisions` as const;
}

export function decodeRevisions(value: unknown, scope: GamePlanScope & { planId: number }): GamePlanRevision[] {
  const list = value as { planId?: unknown; gameNumber?: unknown; revisions?: unknown } | null;
  if (list?.planId !== scope.planId || list.gameNumber !== scope.gameNumber || !Array.isArray(list.revisions) ||
    !list.revisions.every(isRevision) || list.revisions.some((row, index, rows) => index > 0 && row.revision >= rows[index - 1].revision)) {
    throw new ApiError("invalid-response");
  }
  return list.revisions;
}

function sameIds(a: number[], b: number[]) {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}

export async function appendRevision(scope: GamePlanScope & { planId: number }, expectedRevision: number, details: GamePlan, signal: AbortSignal) {
  const saved = await apiJson<unknown>(revisionPath(scope), { method: "POST", json: { ...details, expectedRevision }, signal });
  if (!isRevision(saved) || saved.revision !== expectedRevision + 1 || saved.side !== details.side || saved.status !== details.status ||
    saved.winCondition !== details.winCondition || saved.firstPickTarget !== details.firstPickTarget ||
    !sameIds(saved.priorityBans, details.priorityBans) || !sameIds(saved.flexPicks, details.flexPicks)) throw new ApiError("invalid-response");
  return saved;
}

export async function createPlan(scope: GamePlanScope, details: GamePlan, signal: AbortSignal) {
  const saved = await apiJson<unknown>(`${seriesPath}/${scope.seriesId}/plans`, { method: "POST", json: {
    game: { ...details, gameNumber: scope.gameNumber },
  }, signal });
  if (!isPlan(saved, scope.seriesId) || saved.choices.length) throw new ApiError("invalid-response");
  return saved;
}
