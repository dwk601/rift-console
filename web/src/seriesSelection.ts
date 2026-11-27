import { createEffect, createMemo, createSignal } from "solid-js";
import { ApiError, apiJson } from "./api";
import type { DraftBoard, SeriesList, SeriesSummary } from "./features/draft/contracts";
import type { Catalog } from "./features/reports/contracts";
import type { SeriesScreenPath } from "./routes";

const seriesPath = "/api/v1/draft/series";
const storageKey = "rift-console.series.v1";
const briefNames = ["T1", "Gen.G"] as const;

type Status = "loading" | "ready" | "error";
export interface SeriesSelection {
  saved: () => readonly SeriesSummary[];
  series: () => SeriesSummary | undefined;
  seriesId: () => number | undefined;
  status: () => Status;
  teamName: (key: string) => string;
  briefTeams: () => readonly [string, string] | undefined;
  chooseSeries: (id: number) => boolean;
  refresh: () => void;
}

function readChoice() {
  try {
    const raw = localStorage.getItem(storageKey);
    if (raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw))) return Number(raw);
  } catch { /* Storage may be unavailable in private or embedded contexts. */ }
}

function persistChoice(id?: number) {
  try {
    if (id === undefined) localStorage.removeItem(storageKey);
    else localStorage.setItem(storageKey, String(id));
  } catch { /* The choice still works for this session. */ }
}

function isSeries(entry: SeriesSummary) {
  return entry && Number.isSafeInteger(entry.seriesId) && entry.seriesId > 0 &&
    (entry.format === 3 || entry.format === 5) && Array.isArray(entry.teams) && entry.teams.length === 2 &&
    entry.teams.every((key) => typeof key === "string" && key.length > 0) && entry.teams[0] !== entry.teams[1];
}

function resolveBriefKeys(teams?: Catalog["teams"]) {
  const normalize = (name: string) => name.toLowerCase().replace(/[^a-z0-9]/g, "");
  const [t1, gen] = briefNames.map((name) => teams?.filter((team) => team.hasLck && normalize(team.name) === normalize(name)));
  return t1?.length === 1 && gen?.length === 1 ? [t1[0].key, gen[0].key] as const : undefined;
}

async function recentUnfinished(saved: readonly SeriesSummary[], signal: AbortSignal) {
  for (const entry of saved) {
    signal.throwIfAborted();
    try {
      const board = await apiJson<DraftBoard>(`${seriesPath}/${entry.seriesId}`, { method: "GET", signal });
      if (board?.seriesId !== entry.seriesId || !Array.isArray(board.games)) throw new ApiError("invalid-response");
      if (!board.winnerTeamKey) return entry;
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) throw error;
    }
  }
}

export function createSeriesSelection(route: () => SeriesScreenPath | undefined, linkedPlan: () => string | null) {
  const active = createMemo(() => route() !== undefined);
  const [list, setList] = createSignal<SeriesSummary[]>();
  const [created, setCreated] = createSignal<SeriesSummary[]>([]);
  const [preferred, setPreferred] = createSignal(readChoice());
  const [attempt, setAttempt] = createSignal(0);
  const [listStatus, setListStatus] = createSignal<Status>("loading");
  const [listAttempt, setListAttempt] = createSignal(-1);
  const readyList = () => listAttempt() === attempt();
  const saved = createMemo(() => {
    const entries = new Map<number, SeriesSummary>();
    for (const entry of [...created(), ...(list() ?? [])]) entries.set(entry.seriesId, entry);
    return [...entries.values()].sort((a, b) => b.seriesId - a.seriesId);
  });
  const [catalog, setCatalog] = createSignal<Catalog | null>();
  const needsCatalog = createMemo(() => active() && saved().length > 0 && catalog() === undefined);
  createEffect(needsCatalog, (needed) => {
    if (!needed) return;
    const controller = new AbortController();
    void apiJson<Catalog>("/api/v1/catalog", { method: "GET", signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setCatalog(data ?? null);
    }, () => { if (!controller.signal.aborted) setCatalog(null); });
    return () => controller.abort();
  });
  const briefTeams = createMemo(() => resolveBriefKeys(catalog()?.teams));
  const pinned = createMemo(() => saved().find(({ seriesId }) => seriesId === preferred()));
  const brief = createMemo(() => {
    const keys = briefTeams();
    return route() === "/brief" && keys ? saved().find((entry) => keys.every((key) => entry.teams.includes(key))) : undefined;
  });
  const linked = createMemo(() => route() === "/plans" ? saved().find(({ seriesId }) => String(seriesId) === linkedPlan()) : undefined);
  const direct = createMemo(() => pinned() ?? brief() ?? linked());
  const awaitingBrief = () => route() === "/brief" && needsCatalog() && !pinned();

  const listRequest = createMemo(() => active() && !readyList() ? attempt() : undefined);
  createEffect(listRequest, (version) => {
    if (version === undefined) return;
    const controller = new AbortController();
    setListStatus("loading");
    const fail = () => {
      if (!controller.signal.aborted) {
        setListStatus("error");
        setListAttempt(version);
      }
    };
    void apiJson<SeriesList>(seriesPath, { method: "GET", signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (!Array.isArray(result?.series) || !result.series.every(isSeries)) return fail();
      const choice = preferred();
      if (choice !== undefined && !result.series.some(({ seriesId }) => seriesId === choice) &&
          !created().some(({ seriesId }) => seriesId === choice)) {
        setPreferred(undefined);
        persistChoice();
      }
      setList(result.series);
      setListStatus("ready");
      setListAttempt(version);
    }, fail);
    return () => controller.abort();
  });

  const candidates = createMemo(() => active() && readyList() && listStatus() === "ready" && !direct() && !awaitingBrief() && saved().length ? saved() : undefined);
  const [fallback, setFallback] = createSignal<{ candidates: readonly SeriesSummary[]; status: Status; series?: SeriesSummary }>();
  createEffect(candidates, (entries) => {
    if (!entries) { setFallback(undefined); return; }
    const controller = new AbortController();
    void recentUnfinished(entries, controller.signal).then((series) => {
      if (!controller.signal.aborted) setFallback({ candidates: entries, status: "ready", series });
    }, () => {
      if (!controller.signal.aborted) setFallback({ candidates: entries, status: "error" });
    });
    return () => controller.abort();
  });
  const currentFallback = () => fallback()?.candidates === candidates() ? fallback() : undefined;
  const series = createMemo(() => active() ? direct() ?? currentFallback()?.series : undefined);

  function pin(id: number) {
    setPreferred(id);
    persistChoice(id);
  }

  const selection: SeriesSelection = {
    saved, series, seriesId: () => series()?.seriesId, briefTeams,
    teamName: (key) => catalog()?.teams?.find((team) => team.key === key)?.name ?? key,
    status: () => series() ? "ready" : !readyList() || awaitingBrief() ? "loading" : candidates()
      ? currentFallback()?.status ?? "loading" : listStatus(),
    chooseSeries: (id) => {
      if (!active() || !saved().some(({ seriesId }) => seriesId === id)) return false;
      pin(id);
      return true;
    },
    refresh: () => {
      if (catalog() === null) setCatalog(undefined);
      setAttempt((n) => n + 1);
    },
  };

  return {
    selection,
    onSeriesCreated: (entry: SeriesSummary) => {
      if (route() !== "/draft" || !isSeries(entry)) return;
      const { seriesId, format, teams, revision } = entry;
      setCreated((previous) => [{ seriesId, format, teams, revision }, ...previous.filter((row) => row.seriesId !== seriesId)]);
      pin(seriesId);
    },
  };
}
