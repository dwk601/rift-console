import { createEffect, createMemo, For, Show } from "solid-js";
import type { Role, Side } from "../reports/contracts";
import { ChampionArt, type ChampionAssets, PickBackdrop } from "./DraftArt";
import type { DraftKind, DraftPhase } from "./contracts";
import { DraftSelect, laneChoices, RoleChip, roleLabel } from "./DraftControls";
import type { DraftIntel } from "./draftIntel";
import type { DraftRoomState } from "./draftState";

const phases = [
  { phase: "ban1", title: "Bans phase 1", kind: "ban", sides: ["blue", "red", "blue", "red", "blue", "red"] },
  { phase: "pick1", title: "Picks phase 1", kind: "pick", sides: ["blue", "red", "red", "blue", "blue", "red"] },
  { phase: "ban2", title: "Bans phase 2", kind: "ban", sides: ["red", "blue", "red", "blue"] },
  { phase: "pick2", title: "Picks phase 2", kind: "pick", sides: ["red", "blue", "blue", "red"] },
] as const;
const counts = { blue: { pick: 0, ban: 0 }, red: { pick: 0, ban: 0 } };
let step = 0;
const timeline = phases.map(({ phase, title, kind, sides }) => ({
  phase, title, slots: sides.map((side) => ({ step: ++step, side, kind, number: ++counts[side][kind] })),
}));
const slots = timeline.flatMap((group) => group.slots);
export const phaseTitle = (phase: DraftPhase) => phases.find((item) => item.phase === phase)?.title;
export const slotNumber = (step: number) => slots[step - 1]?.number;

interface BoardProps {
  room: DraftRoomState;
  assets: ChampionAssets;
  championName: (id: number) => string;
}

export function DraftTimeline(props: BoardProps) {
  let strip!: HTMLDivElement;
  const explain = (step: number, side: Side, kind: DraftKind, action?: number) =>
    `Step ${step}, ${side} ${kind}: ${action === undefined ? "pending" : action === 0 ? "skipped" : props.championName(action)}`;
  createEffect(() => [props.room.turn()?.step, props.room.viewedGame()] as const, ([step]) => {
    const current = strip.querySelector<HTMLElement>('[aria-current="step"]');
    if (!step || !current) { strip.scrollLeft = 0; return; }
    const area = strip.getBoundingClientRect();
    const cell = current.getBoundingClientRect();
    if (cell.left < area.left || cell.right > area.right) {
      strip.scrollLeft += cell.left - area.left - (area.width - cell.width) / 2;
    }
  });
  return <div class="draft-card draft-timeline">
    <div class="draft-timeline-scroll" ref={strip} tabindex={0} role="region" aria-label="20-turn draft timeline">
      <ol class="draft-phases">
        <For each={timeline}>{(group) => <li>
          <span class="draft-phase-name">{group.title}</span>
          <ol class="draft-phase-steps">
            <For each={group.slots}>{(slot) => {
              const played = () => props.room.game()?.actions[slot.step - 1]?.championId;
              const current = () => slot.step === props.room.turn()?.step;
              return <li class="draft-step" data-side={slot.side} data-kind={slot.kind}
                aria-current={current() ? "step" : undefined} title={explain(slot.step, slot.side, slot.kind, played())}>
                <span class="draft-sr-only">{explain(slot.step, slot.side, slot.kind, played())}</span>
                <span class="draft-step-id mono" aria-hidden="true">{slot.side === "blue" ? "B" : "R"}{slot.number}</span>
                <span class="draft-step-cell" aria-hidden="true">
                  <Show when={played()} fallback={played() === 0 ? "—" : current() ? slot.step : ""}>
                    {(id) => <ChampionArt file={props.assets.get(id())?.file} name={props.championName(id())} />}
                  </Show>
                </span>
              </li>;
            }}</For>
          </ol>
        </li>}</For>
      </ol>
    </div>
  </div>;
}

export function DraftSide(props: BoardProps & {
  side: Side; teamKey: string; teamName: (key: string) => string; intel: DraftIntel; activeHint?: string;
}) {
  const picks = slots.filter((slot) => slot.side === props.side && slot.kind === "pick");
  const bans = slots.filter((slot) => slot.side === props.side && slot.kind === "ban");
  const history = createMemo(() => props.room.live()?.games.filter((g) => g.number < props.room.viewedGame()).flatMap((g) => {
    const side = g.blueTeamKey === props.teamKey ? "blue" : "red";
    return g.actions.filter((action) => action.side === side && action.kind === "pick")
      .map((action) => ({ id: action.championId, game: g.number }));
  }) ?? []);
  const name = () => props.teamName(props.teamKey);
  return <section class={`draft-side draft-side-${props.side}`} data-side={props.side} aria-label={`${name()} ${props.side} slots`}>
    <h2><strong>{name()}</strong> <span>{props.side === "blue" ? "Blue side" : "Red side"}</span></h2>
    <ol class="draft-side-picks">
      <For each={picks}>{(slot) => {
        const id = () => props.room.game()?.actions[slot.step - 1]?.championId;
        const active = () => props.room.turn()?.step === slot.step;
        return <li class="draft-card draft-side-pick" data-active={active() || undefined}>
          <Show when={id()} fallback={<>
            <span class="draft-pick-number" aria-hidden="true">{slot.number}</span>
            <span><strong>Pick {slot.number}</strong><small>{active() ? "Picking now" : "Awaiting pick"}</small>
              <Show when={active() && props.activeHint}><small class="draft-pick-hint">Top suggestion: {props.activeHint}</small></Show>
            </span>
          </>}>
            {(champion) => {
              const assigned = () => props.room.assignments()[champion()];
              const role = () => assigned() ?? props.intel.suggestedRole(props.teamKey, champion());
              const chip = () => <RoleChip role={role()} observed={!assigned()} />;
              return <>
                <span class="draft-pick-icon"><ChampionArt file={props.assets.get(champion())?.file} name={props.championName(champion())} /></span>
                <span class="draft-pick-copy"><small>Pick {slot.number}</small><strong>{props.championName(champion())}</strong></span>
                <PickBackdrop asset={props.assets.get(champion())} />
                <div class="draft-lock-role">
                  <Show when={props.room.canAssignRoles()} fallback={chip()}>
                    <DraftSelect compact label={`Assign role for ${props.championName(champion())}`}
                      description={roleLabel(role(), !assigned())}
                      trigger={chip()} value={assigned() ?? "observed"} disabled={props.room.busy()}
                      options={[{ value: "observed", label: "Use observed roles" }, ...laneChoices.map((choice) => ({
                        ...choice, disabled: props.room.assignedOnSide(props.side, champion()).has(choice.value),
                      }))]}
                      onChange={(role) => props.room.assignRole(champion(), role === "observed" ? undefined : role as Role)} />
                  </Show>
                </div>
              </>;
            }}
          </Show>
        </li>;
      }}</For>
    </ol>
    <div class="draft-card draft-side-detail">
      <h3>Bans <span class="mono">{bans.filter((slot) => props.room.game()?.actions[slot.step - 1]).length}/5</span></h3>
      <ol class="draft-side-bans">
        <For each={bans}>{(slot) => {
          const id = () => props.room.game()?.actions[slot.step - 1]?.championId;
          const label = () => id() === undefined ? "Pending" : id() === 0 ? "Skipped" : props.championName(id()!);
          return <li title={label()}>
            <span class="draft-sr-only">Ban {slot.number}: {label()}</span>
            <Show when={id()} fallback={id() === 0 ? "—" : ""}>
              {(champion) => <ChampionArt file={props.assets.get(champion())?.file} name={props.championName(champion())} />}
            </Show>
          </li>;
        }}</For>
      </ol>
    </div>
    <div class="draft-card draft-side-detail">
      <h3>Fearless history <span class="mono">{history().length}</span></h3>
      <Show when={history().length} fallback={<p>No earlier picks.</p>}>
        <ul class="draft-history">
          <For each={history()}>{(pick) => <li title={`${props.championName(pick.id)} · Game ${pick.game}`}>
            <ChampionArt file={props.assets.get(pick.id)?.file} name={props.championName(pick.id)} />
            <span class="draft-sr-only">{props.championName(pick.id)}, Game {pick.game}</span>
          </li>}</For>
        </ul>
      </Show>
    </div>
  </section>;
}