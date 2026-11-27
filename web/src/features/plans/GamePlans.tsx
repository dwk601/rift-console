import { Button } from "@ui-sdk/solid/button";
import { Popover, PopoverContent, PopoverDescription, PopoverTitle, PopoverTrigger } from "@ui-sdk/solid/popover";
import { createMemo, createSignal, For, onCleanup, Show, untrack } from "solid-js";
import { ApiError, apiJson } from "../../api";
import type { CoachPlan, DraftBoard, SeriesSummary } from "../draft/contracts";
import { Read } from "./controls";
import { blockedPicks, GamePlanFields, PlanDetails, type ChampionCatalog } from "./GamePlanEditor";
import {
  appendRevision, createPlan, decodeRevisions, emptyGamePlan, revisionPath, seriesPath,
  type GamePlan, type GamePlanRevision, type GamePlanScope,
} from "./gamePlanApi";

function proposalFrom(row?: GamePlanRevision): GamePlan {
  if (!row) return { ...emptyGamePlan };
  const { revision, ...details } = row;
  return details;
}

function GamePlanEditor(props: ChampionCatalog & {
  scope: GamePlanScope;
  latest: GamePlanRevision | undefined;
  locked: ReadonlySet<number>;
  replaceLatest: (revision: GamePlanRevision | undefined) => void;
  onCreated: (plan: CoachPlan) => void;
  setPending: (pending: boolean) => void;
  uncertainCreate: boolean;
  onUncertainCreate: () => void;
  close: () => void;
}) {
  const base = untrack(() => props.latest);
  const [initial, setInitial] = createSignal(proposalFrom(base));
  const [expected, setExpected] = createSignal(base?.revision ?? 0);
  const [pending, setPending] = createSignal(false);
  const [conflict, setConflict] = createSignal<"stale" | "review">();
  const [error, setError] = createSignal("");
  let active: AbortController | undefined;
  onCleanup(() => active?.abort());

  async function request(work: (signal: AbortSignal) => Promise<void>, fail: (error: unknown) => void) {
    if (active) return;
    const controller = new AbortController();
    active = controller;
    setPending(true);
    props.setPending(true);
    setError("");
    try {
      await work(controller.signal);
    } catch (reason) {
      if (!controller.signal.aborted) fail(reason);
    } finally {
      active = undefined;
      if (!controller.signal.aborted) {
        setPending(false);
        props.setPending(false);
      }
    }
  }

  function save(proposal: GamePlan) {
    if (conflict() || props.uncertainCreate) return;
    const { planId, ...scope } = props.scope;
    return request(async (signal) => {
      if (planId === undefined) {
        const plan = await createPlan(scope, proposal, signal);
        if (!signal.aborted) props.onCreated(plan);
        return;
      } else {
        const saved = await appendRevision({ ...scope, planId }, expected(), proposal, signal);
        if (!signal.aborted) props.replaceLatest(saved);
      }
      if (!signal.aborted) props.close();
    }, (reason) => {
      if (planId !== undefined && reason instanceof ApiError && reason.status === 409) {
        setConflict("stale");
      } else if (planId === undefined && (!(reason instanceof ApiError) || reason.kind !== "http" || (reason.status ?? 500) >= 500)) {
        props.onUncertainCreate();
        setError("Could not confirm creation. Your proposal is still here; refresh saved plans before creating another.");
      } else {
        setError("Could not confirm the save. Your edits are still here.");
      }
    });
  }

  function reload() {
    const { planId, ...game } = props.scope;
    if (planId === undefined || conflict() !== "stale") return;
    const scope = { ...game, planId };
    return request(async (signal) => {
      const list = await apiJson<unknown>(revisionPath(scope), { method: "GET", signal });
      if (signal.aborted) return;
      const latest = decodeRevisions(list, scope)[0];
      if (!latest || latest.revision <= expected()) throw new ApiError("invalid-response");
      props.replaceLatest(latest);
      setConflict("review");
    }, () => setError("Could not load the latest revision. Your edits are still here."));
  }

  function review(useSaved: boolean) {
    setExpected(props.latest?.revision ?? 0);
    if (useSaved) setInitial(proposalFrom(props.latest));
    setConflict(undefined);
  }

  return <>
    <Show when={conflict() === "stale"}>
      <p class="plans-error" role="alert">This game plan changed elsewhere. Load the latest revision before saving.</p>
      <div><Button class="button" disabled={pending()} focusableWhenDisabled onClick={reload}>Load latest revision</Button></div>
    </Show>
    <Show when={conflict() === "review" && props.latest}>
      <section class="plans-conflict">
        <p role="status">Latest saved revision: {props.latest?.revision}. Review it before choosing which version to edit.</p>
        <PlanDetails plan={props.latest!} championName={props.championName} />
        <div class="plans-actions">
          <Button class="button" onClick={() => review(false)}>Keep my edits</Button>
          <Button class="button" onClick={() => review(true)}>Use latest saved version</Button>
        </div>
      </section>
    </Show>
    <Show when={error()}><p class="plans-error" role="alert">{error()}</p></Show>
    <Show when={initial()} keyed>{(seed) => <GamePlanFields initial={seed} locked={props.locked}
      champions={props.champions} championName={props.championName} pending={pending()}
      saveBlocked={!!conflict() || props.uncertainCreate} onSave={save} />}</Show>
    <Show when={pending()}><p class="plans-note" role="status">{conflict() ? "Loading latest revision…" : "Saving game plan…"}</p></Show>
  </>;
}

interface GamePlansProps extends ChampionCatalog {
  series: SeriesSummary;
  planId?: number;
  onCreated: (plan: CoachPlan) => void;
  uncertainCreate: boolean;
  onUncertainCreate: () => void;
  pending: boolean;
  setPending: (pending: boolean) => void;
}

type CardProps = ChampionCatalog & Pick<GamePlansProps, "onCreated" | "uncertainCreate" | "onUncertainCreate" | "pending" | "setPending"> & {
  scope: GamePlanScope;
  locked: ReadonlySet<number>;
  open: boolean;
  setOpen: (open: boolean) => void;
};

function GamePlanSummary(props: CardProps & { initial?: GamePlanRevision }) {
  const [latest, setLatest] = createSignal(props.initial);
  const [message, setMessage] = createSignal("");
  const forbidden = createMemo(() => latest() ? blockedPicks(latest()!, props.locked) : []);

  return <>
    <Show when={latest()} fallback={<p class="plans-note">No plan saved for this game.</p>}>
      {(row) => <>
        <p class="plans-note">Revision {row().revision}</p>
        <PlanDetails plan={row()} championName={props.championName} />
      </>}
    </Show>
    <Show when={forbidden().length}>
      <p class="plans-error">Saved picks now locked by hard fearless: {forbidden().map(props.championName).join(", ")}.</p>
    </Show>
    <div><Popover open={props.open} modal="trap-focus" onOpenChange={(next, details) => {
      if (props.pending) { details.cancel(); return; }
      props.setOpen(next);
      if (next) setMessage("");
    }}>
      <PopoverTrigger class="button" disabled={!props.open && (props.pending || props.uncertainCreate)}
        aria-label={`Edit Game ${props.scope.gameNumber} plan`}>Edit game plan</PopoverTrigger>
      <PopoverContent class="plans-popup plans-edit-popup" align="start" sideOffset={6}>
        <PopoverTitle class="plans-edit-title">Edit Game {props.scope.gameNumber} plan</PopoverTitle>
        <PopoverDescription class="plans-note">Save a coaching proposal, not a live draft action.</PopoverDescription>
        <Show when={props.open}>
          <GamePlanEditor scope={props.scope} latest={latest()} locked={props.locked} champions={props.champions}
            championName={props.championName} replaceLatest={setLatest} onCreated={props.onCreated} setPending={props.setPending}
            uncertainCreate={props.uncertainCreate} onUncertainCreate={props.onUncertainCreate} close={() => {
              props.setOpen(false);
              props.setPending(false);
              setMessage(`Game ${props.scope.gameNumber} plan saved.`);
            }} />
        </Show>
      </PopoverContent>
    </Popover></div>
    <Show when={message()}><p class="plans-message" role="status">{message()}</p></Show>
  </>;
}

function GamePlanCard(props: CardProps) {
  const scope = () => props.scope.planId === undefined ? undefined : { ...props.scope, planId: props.scope.planId };
  const remaining = createMemo(() => props.champions.filter(({ value }) => !props.locked.has(Number(value))).length);
  const lockedNames = createMemo(() => [...props.locked].map(props.championName).sort((a, b) => a.localeCompare(b)));
  return <li class="plans-game-card">
    <h4>Game {props.scope.gameNumber}</h4>
    <div class="plans-burn">
      <p>{remaining()} of {props.champions.length} catalog champions not locked by earlier picks</p>
      <Show when={lockedNames().length} fallback={<p class="plans-note">No picks recorded in earlier games.</p>}>
        <details><summary>{lockedNames().length} locked by hard fearless</summary><p>{lockedNames().join(", ")}</p></details>
      </Show>
    </div>
    <Show when={scope()} fallback={<GamePlanSummary {...props} />}>
      {(existing) => <Read path={revisionPath(existing())} decode={(data) => decodeRevisions(data, existing())}
        label={`Game ${props.scope.gameNumber} plan`}>
        {(revisions) => <GamePlanSummary {...props} initial={revisions[0]} />}
      </Read>}
    </Show>
  </li>;
}

function decodeGames(data: unknown, series: SeriesSummary): DraftBoard["games"] {
  const board = data as Partial<DraftBoard> | null;
  if (board?.seriesId !== series.seriesId || board.format !== series.format || !Array.isArray(board.games) ||
    !board.games.every((game) => game && Number.isInteger(game.number) && game.number >= 1 && game.number <= series.format &&
      Array.isArray(game.actions) && game.actions.every((action) => action && (action.kind === "ban" ||
        (action.kind === "pick" && Number.isSafeInteger(action.championId) && action.championId > 0))))) throw new ApiError("invalid-response");
  return board.games;
}

export function GamePlans(props: GamePlansProps) {
  const numbers = createMemo(() => Array.from({ length: props.series.format }, (_, index) => index + 1));
  const [openGame, setOpenGame] = createSignal<number>();
  return <section class="plans-games" aria-label="Per-game plans">
    <h3>Per-game plans</h3>
    <p class="plans-note"><strong>Fearless burn-down:</strong> Picks recorded for either team in earlier games lock out champions. Bans and coaching proposals don’t carry over.</p>
    <Read path={`${seriesPath}/${props.series.seriesId}`} decode={(data) => decodeGames(data, props.series)} label="draft history for fearless burn-down">
      {(games) => <ol class="plans-games-list">
        <For each={numbers()}>{(gameNumber) => {
          const locked = new Set(games.filter(({ number }) => number < gameNumber).flatMap(({ actions }) =>
            actions.filter(({ kind }) => kind === "pick").map(({ championId }) => championId)));
          return <GamePlanCard scope={{ gameNumber, seriesId: props.series.seriesId, planId: props.planId }} locked={locked}
            open={openGame() === gameNumber} setOpen={(open) => setOpenGame((current) => open ? gameNumber : current === gameNumber ? undefined : current)}
            champions={props.champions} championName={props.championName} onCreated={props.onCreated}
            uncertainCreate={props.uncertainCreate} onUncertainCreate={props.onUncertainCreate} pending={props.pending} setPending={props.setPending} />;
        }}</For>
      </ol>}
    </Read>
  </section>;
}
