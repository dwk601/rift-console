import { Button } from "@ui-sdk/solid/button";
import { Field, FieldDescription, FieldLabel } from "@ui-sdk/solid/field";
import { PopoverClose } from "@ui-sdk/solid/popover";
import { Textarea } from "@ui-sdk/solid/textarea";
import { createMemo, createSignal, For, Show } from "solid-js";
import { ChampionChoice, ChoiceSelect, type Choice } from "./controls";
import { championLimit, conditionLimit, type GamePlan } from "./gamePlanApi";

export const sides = { blue: "Blue", red: "Red" } satisfies Record<GamePlan["side"], string>;
export const statuses = { draft: "Draft", ready: "Ready" } satisfies Record<GamePlan["status"], string>;
const sideOptions = Object.entries(sides).map(([value, label]) => ({ value, label }));
const statusOptions = Object.entries(statuses).map(([value, label]) => ({ value, label }));

export interface ChampionCatalog {
  champions: Choice[];
  championName: (id: number) => string;
}

function ChampionListField(props: ChampionCatalog & {
  label: string;
  values: number[];
  onChange: (ids: number[]) => void;
  disabled: boolean;
}) {
  const [candidate, setCandidate] = createSignal<string | null>(null);
  const options = createMemo(() => props.champions.filter(({ value }) => !props.values.includes(Number(value))));
  const canAdd = () => !props.disabled && props.values.length < championLimit && options().some(({ value }) => value === candidate());
  function add() {
    if (!canAdd()) return;
    props.onChange([...props.values, Number(candidate())]);
    setCandidate(null);
  }
  return <fieldset class="plans-champion-field">
    <legend>{props.label} ({props.values.length}/{championLimit})</legend>
    <Show when={props.values.length}>
      <ol class="plans-chips">
        <For each={props.values}>{(id) => <li>
          <span>{props.championName(id)}</span>
          <Button class="button" disabled={props.disabled} aria-label={`Remove ${props.championName(id)} from ${props.label.toLowerCase()}`}
            onClick={() => props.onChange(props.values.filter((entry) => entry !== id))}>×</Button>
        </li>}</For>
      </ol>
    </Show>
    <div class="plans-controls">
      <ChampionChoice label={`${props.label} champion`} items={options()} value={candidate()}
        disabled={props.disabled || props.values.length >= championLimit} onChange={setCandidate} />
      <Button class="button" aria-label={`Add to ${props.label.toLowerCase()}`} disabled={!canAdd()} focusableWhenDisabled onClick={add}>Add</Button>
    </div>
  </fieldset>;
}

export function blockedPicks(plan: GamePlan, locked: ReadonlySet<number>) {
  return [...new Set([plan.firstPickTarget, ...plan.flexPicks].filter((id): id is number => id !== undefined && locked.has(id)))];
}

export function PlanDetails(props: { plan: GamePlan; championName: ChampionCatalog["championName"] }) {
  const names = (ids: number[]) => ids.map(props.championName).join(", ") || "None";
  return <dl class="plans-details">
    <div><dt>Side</dt><dd>{sides[props.plan.side]}</dd></div>
    <div><dt>Status</dt><dd>{statuses[props.plan.status]}</dd></div>
    <div><dt>Priority bans</dt><dd>{names(props.plan.priorityBans)}</dd></div>
    <div><dt>First-pick target</dt><dd>{props.plan.firstPickTarget === undefined ? "None" : props.championName(props.plan.firstPickTarget)}</dd></div>
    <div><dt>Flex picks</dt><dd>{names(props.plan.flexPicks)}</dd></div>
    <div><dt>Win condition</dt><dd class="plans-condition">{props.plan.winCondition || "None"}</dd></div>
  </dl>;
}

export function GamePlanFields(props: ChampionCatalog & {
  initial: GamePlan;
  locked: ReadonlySet<number>;
  pending: boolean;
  saveBlocked: boolean;
  onSave: (proposal: GamePlan) => void;
}) {
  const [proposal, setProposal] = createSignal<GamePlan>(props.initial);
  const change = (details: Partial<GamePlan>) => setProposal((previous) => ({ ...previous, ...details }));
  const availablePicks = createMemo(() => props.champions.filter(({ value }) => !props.locked.has(Number(value))));
  const blocked = createMemo(() => blockedPicks(proposal(), props.locked));
  const length = () => Array.from(proposal().winCondition).length;
  const invalid = () => length() > conditionLimit || proposal().winCondition.includes("\0") || blocked().length > 0;
  return <>
    <div class="plans-controls">
      <ChoiceSelect label="Planned side" value={proposal().side} items={sideOptions} disabled={props.pending}
        onChange={(side) => change({ side: side as GamePlan["side"] })} />
      <ChoiceSelect label="Plan status" value={proposal().status} items={statusOptions} disabled={props.pending}
        onChange={(status) => change({ status: status as GamePlan["status"] })} />
    </div>
    <ChampionListField label="Priority bans" values={proposal().priorityBans} champions={props.champions} championName={props.championName}
      disabled={props.pending} onChange={(ids) => change({ priorityBans: ids })} />
    <div class="plans-controls">
      <ChampionChoice label="First-pick target" items={availablePicks()} value={proposal().firstPickTarget?.toString() ?? null}
        disabled={props.pending} onChange={(value) => change({ firstPickTarget: value ? Number(value) : undefined })} />
      <Show when={proposal().firstPickTarget !== undefined}>
        <Button class="button" disabled={props.pending} onClick={() => change({ firstPickTarget: undefined })}>Clear first-pick target</Button>
      </Show>
    </div>
    <ChampionListField label="Flex picks" values={proposal().flexPicks} champions={availablePicks()} championName={props.championName}
      disabled={props.pending} onChange={(ids) => change({ flexPicks: ids })} />
    <Field disabled={props.pending}>
      <FieldLabel class="plans-label">Win condition</FieldLabel>
      <Textarea class="plans-trigger plans-textarea" rows={4} value={proposal().winCondition} onValueChange={(winCondition) => change({ winCondition })} />
      <FieldDescription class="plans-note">Write a proposal or paste one copied from Scouting and edit it here. {length()} / {conditionLimit} characters.</FieldDescription>
    </Field>
    <Show when={blocked().length}>
      <p class="plans-error" role="alert">Remove picks locked by hard fearless before saving: {blocked().map(props.championName).join(", ")}.</p>
    </Show>
    <Show when={length() > conditionLimit || proposal().winCondition.includes("\0")}>
      <p class="plans-error" role="alert">Use up to {conditionLimit} characters of plain text for the win condition.</p>
    </Show>
    <div class="plans-actions">
      <Button class="button button-primary" disabled={props.pending || props.saveBlocked || invalid()} focusableWhenDisabled
        onClick={() => { if (!props.pending && !props.saveBlocked && !invalid()) return props.onSave(proposal()); }}>Save</Button>
      <PopoverClose class="button" disabled={props.pending}>Cancel</PopoverClose>
    </div>
  </>;
}
