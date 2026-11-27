import { createEffect, createMemo, createSignal, onCleanup } from "solid-js";
import { apiJson, ApiError } from "../../api";
import type { Catalog, LeagueReport, Role, Side } from "../reports/contracts";
import type {
  CreateSeriesRequest, DraftAction, DraftBoard, DraftCommand, MatchupsResult, RecommendationQuery,
  RecommendationsResult, SeriesList, SimulationRequest, SimulationResult,
} from "./contracts";

const seriesPath = "/api/v1/draft/series";
const boardPath = (id: number) => `${seriesPath}/${id}` as const;

type Request<T> = { status: "loading" | "error" } | { status: "ready"; data: T };
type WithoutRevision<T> = T extends unknown ? Omit<T, "revision"> : never;
type Command = WithoutRevision<DraftCommand>;
type Preview = { action: DraftAction; board: DraftBoard };

function draftQuery<T>(path: () => `/api/${string}` | undefined, matches: (data: T) => boolean = () => true) {
  const key = createMemo(path);
  const [attempt, setAttempt] = createSignal(0);
  const request = createMemo(() => ({ path: key(), attempt: attempt() }));
  const [settled, setSettled] = createSignal<{ request: ReturnType<typeof request>; result: Request<T> }>();
  createEffect(request, (current) => {
    if (!current.path) return;
    const controller = new AbortController();
    const finish = (result: Request<T>) => {
      if (!controller.signal.aborted && request() === current) setSettled({ request: current, result });
    };
    void apiJson<T>(current.path, { signal: controller.signal }).then((data) => {
      finish(matches(data) ? { status: "ready", data } : { status: "error" });
    }, () => finish({ status: "error" }));
    return () => controller.abort();
  });
  const state = (): Request<T> => {
    const response = settled();
    return response?.request === request() ? response.result : { status: "loading" };
  };
  const data = () => {
    const result = state();
    return result.status === "ready" ? result.data : undefined;
  };
  return { state, data, retry: () => setAttempt((n) => n + 1) };
}

export function createDraftRoom(options: { shared: boolean }) {
  const [live, setLive] = createSignal<DraftBoard>();
  const [viewedGame, setViewedGame] = createSignal(0);
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal("");
  const [selected, setSelected] = createSignal<number>();
  const [search, setSearch] = createSignal("");
  const [role, setRole] = createSignal<Role | "all">("all");
  const [assignments, setAssignments] = createSignal<Record<number, Role>>({});
  const [simulating, setSimulating] = createSignal(false);
  const [previews, setPreviews] = createSignal<Preview[]>([]);
  const [catalogNeeded, needCatalog] = createSignal(false);
  const saved = draftQuery<SeriesList>(() => options.shared || live() ? undefined : seriesPath);
  const catalog = draftQuery<Catalog>(() => catalogNeeded() || saved.data()?.series.length ? "/api/v1/catalog" : undefined);
  const controller = new AbortController();
  onCleanup(() => controller.abort());

  const board = createMemo(() => previews().at(-1)?.board ?? live());
  const lastGame = () => live()?.games.length ?? 0;
  const nextGame = () => lastGame() + 1;
  const game = createMemo(() => board()?.games.find((g) => g.number === viewedGame()));
  const roleReport = (teamIndex?: 0 | 1) => draftQuery<LeagueReport>(() => {
    if (!game()) return;
    if (teamIndex === undefined) return "/api/v1/league";
    const teamKey = live()?.teams[teamIndex];
    return teamKey ? `/api/v1/league?${new URLSearchParams({ teamKey })}` : undefined;
  }, (report) => Array.isArray(report?.draft?.rolePicks));
  const teamRoles = [roleReport(0), roleReport(1)] as const;
  const leagueRoles = roleReport();
  const viewingLive = () => lastGame() > 0 && lastGame() === viewedGame();
  const turn = createMemo(() => viewingLive() ? board()?.nextTurn : undefined);
  const isYourTurn = () => {
    const current = turn();
    return !!current && current.teamKey === live()?.teams[0];
  };
  const legal = createMemo(() => new Set(board()?.legalChampionIds));
  const selectedLegal = () => selected() !== undefined && legal().has(selected()!);
  const canUndo = () => viewingLive() && (simulating() ? previews().length > 0 : !!live()?.canUndo);
  const canAssignRoles = () => !!turn() && !simulating();
  const assignedOnSide = (side: Side, except: number) => new Set(game()?.actions
    .filter((action) => action.kind === "pick" && action.side === side && action.championId !== except)
    .map((action) => assignments()[action.championId]).filter(Boolean));

  function assignRole(id: number, lane?: Role) {
    if (!canAssignRoles() || busy()) return;
    const lock = game()?.actions.find((action) => action.kind === "pick" && action.championId === id);
    if (!lock || (lane && assignedOnSide(lock.side, id).has(lane))) return;
    setAssignments((previous) => {
      const next = { ...previous };
      if (lane) next[id] = lane;
      else delete next[id];
      return next;
    });
  }

  function evidencePath(state: DraftBoard, endpoint: "recommendations" | "matchups", scope: RecommendationQuery) {
    const query = new URLSearchParams(Object.entries(scope).map(([key, value]) => [key, String(value)]));
    const annotations = Object.entries(assignments());
    if (annotations.length) {
      query.set("boardId", String(state.seriesId));
      query.set("assign", annotations.map(([id, lane]) => `${id}:${lane}`).join(","));
    }
    return `${boardPath(state.seriesId)}/${endpoint}?${query}` as const;
  }
  const currentRevision = (data: MatchupsResult) => data?.revision === live()?.revision;
  const recommendations = draftQuery<RecommendationsResult>(() => {
    const state = live(), current = turn();
    if (!state || !current || previews().length) return;
    return evidencePath(state, "recommendations", { revision: state.revision, role: current.kind === "pick" ? role() : "all" });
  }, currentRevision);
  const showFinalMatchups = () => viewingLive() && !turn() && !previews().length && game()?.actions.length === 20;
  const finalMatchups = draftQuery<MatchupsResult>(() => {
    const state = live();
    if (!state || !showFinalMatchups()) return;
    return evidencePath(state, "matchups", { revision: state.revision });
  }, currentRevision);

  function resetPreview() {
    setSelected(undefined);
    setPreviews([]);
    setSimulating(false);
  }

  function accept(updated: DraftBoard, keepAssignments = false) {
    const previous = live();
    if (previous?.seriesId !== updated.seriesId || (!keepAssignments && previous.revision !== updated.revision)) {
      setAssignments({});
    }
    setLive(updated);
    setViewedGame(updated.canStartGame ? updated.games.length + 1 : updated.games.length);
    resetPreview();
  }

  async function perform<T>(label: string, run: () => Promise<T>, recover?: DraftBoard) {
    if (busy()) return;
    setError("");
    setBusy(true);
    try {
      return await run();
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (recover && cause instanceof ApiError && cause.status === 409) {
        try {
          const fresh = await apiJson<DraftBoard>(boardPath(recover.seriesId), { signal: controller.signal });
          if (controller.signal.aborted) return;
          accept(fresh);
          setError(fresh.revision !== recover.revision
            ? "The series changed elsewhere. The latest board is loaded; review the turn before trying again."
            : `${label} was rejected. Review the refreshed board before trying again.`);
        } catch {
          if (!controller.signal.aborted) setError(`${label} was rejected. Refresh the board to continue.`);
        }
      } else {
        setError(`${label} failed. Try again.`);
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const post = <T,>(path: `/api/${string}`, json: unknown) => apiJson<T>(path, { method: "POST", json, signal: controller.signal });

  function resume(id: number) {
    needCatalog(true);
    return perform("Loading the series", async () => {
      const updated = await apiJson<DraftBoard>(boardPath(id), { signal: controller.signal });
      if (!controller.signal.aborted) accept(updated);
    });
  }

  function command(label: string, state: DraftBoard, cmd: Command) {
    return perform(label, async () => {
      const payload: DraftCommand = { ...cmd, revision: state.revision };
      const updated = await post<DraftBoard>(`${boardPath(state.seriesId)}/commands`, payload);
      if (!controller.signal.aborted) accept(updated, cmd.kind === "apply");
    }, state);
  }

  function startGame(side: Side) {
    const state = live();
    if (state?.canStartGame && viewedGame() === nextGame()) {
      return command("Starting the game", state, { kind: "start_game", teamKey: state.teams[side === "blue" ? 0 : 1] });
    }
  }

  function createSeries(request: CreateSeriesRequest, side: Side) {
    return perform("Creating the series", async () => {
      const updated = await post<DraftBoard>(seriesPath, request);
      if (controller.signal.aborted) return;
      accept(updated);
      const payload: DraftCommand = { kind: "start_game", revision: updated.revision, teamKey: request.teams[side === "blue" ? 0 : 1] };
      try {
        const started = await post<DraftBoard>(`${boardPath(updated.seriesId)}/commands`, payload);
        if (!controller.signal.aborted) accept(started);
      } catch {
        if (!controller.signal.aborted) setError("Series created, but the game could not be started. Try again or refresh the board.");
      }
      return controller.signal.aborted ? undefined : live();
    });
  }

  function apply(championId = selected()) {
    const state = live();
    const current = turn();
    if (!state || !current || championId === undefined || (championId === 0 ? !board()?.canSkipBan : !legal().has(championId))) return;
    const action: DraftAction = { side: current.side, kind: current.kind, championId };
    if (!simulating()) return command("Locking the action", state, { kind: "apply", action });
    return perform("Previewing the action", async () => {
      const payload: SimulationRequest = { revision: state.revision, actions: [...previews().map((p) => p.action), action] };
      const result = await post<SimulationResult>(`${boardPath(state.seriesId)}/simulate`, payload);
      if (controller.signal.aborted) return;
      if (result.baseRevision !== state.revision) throw new ApiError("invalid-response");
      setPreviews((list) => [...list, { action, board: result.board }]);
      setSelected(undefined);
    }, state);
  }

  function undo() {
    const state = live();
    if (!state || !canUndo() || busy()) return;
    if (!simulating()) return command("Undoing the action", state, { kind: "undo" });
    setSelected(undefined);
    setError("");
    setPreviews((list) => list.slice(0, -1));
  }

  function recordWinner(teamKey: string) {
    const state = live();
    if (state?.canFinishGame && viewingLive() && !simulating() && state.teams.includes(teamKey)) {
      return command("Recording the result", state, { kind: "record_winner", teamKey });
    }
  }

  return {
    needCatalog: () => needCatalog(true), catalog, saved, live, board, game, viewedGame, nextGame, viewingLive, turn, isYourTurn, recommendations,
    teamRoles, leagueRoles,
    finalMatchups, showFinalMatchups, busy, error, selected, selectedLegal, legal, search, setSearch, role, setRole, simulating, previews, canUndo,
    assignments, assignRole, assignedOnSide, canAssignRoles,
    createSeries, startGame, resume, apply, undo, recordWinner,
    chooseChampion: (id: number) => { if (turn() && legal().has(id) && !busy()) setSelected(id); },
    chooseGame: (number: number) => {
      if (busy()) return;
      if (number !== viewedGame()) resetPreview();
      setViewedGame(number);
      setError("");
    },
    setSimulation: (enabled: boolean) => {
      if (busy()) return;
      if (enabled) setSimulating(true);
      else resetPreview();
      setError("");
    },
    back: () => {
      if (busy()) return;
      resetPreview();
      setLive(undefined);
      setAssignments({});
      setRole("all");
      setSearch("");
      setError("");
    },
  };
}

export type DraftRoomState = ReturnType<typeof createDraftRoom>;
