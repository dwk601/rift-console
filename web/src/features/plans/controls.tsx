import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxLabel, ComboboxList } from "@ui-sdk/solid/combobox";
import { Select, SelectContent, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@ui-sdk/solid/select";
import { createEffect, createSignal, For, Match, onCleanup, Switch } from "solid-js";
import type { JSX } from "@solidjs/web";
import { apiJson } from "../../api";
import { ErrorState, LoadingState } from "../../components/RequestStates";

export interface Choice { value: string; label: string }
type ApiPath = `/api/${string}`;
type ReadState<T> = { status: "loading" } | { status: "error" } | { status: "ready"; data: T };

interface ChoiceProps {
  label: string;
  items: Choice[];
  value: string | null;
  disabled?: boolean;
}

export function ChoiceSelect(props: ChoiceProps & { onChange: (value: string) => void; placeholder?: string }) {
  return <div class="plans-field">
    <Select items={props.items} value={props.value} disabled={props.disabled} placeholder={props.placeholder}
      onValueChange={(value) => { if (value !== null) props.onChange(value); }}>
      <SelectLabel class="plans-label">{props.label}</SelectLabel>
      <SelectTrigger class="plans-trigger">
        <SelectValue />
        <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m4 6 4 4 4-4" /></svg>
      </SelectTrigger>
      <SelectContent class="plans-popup">
        <For each={props.items}>{(item) => <SelectItem class="plans-option" value={item.value}>{item.label}</SelectItem>}</For>
      </SelectContent>
    </Select>
  </div>;
}

export function ChampionChoice(props: ChoiceProps & { onChange: (value: string | null) => void; inputRef?: (element: HTMLInputElement) => void }) {
  return <div class="plans-field">
    <Combobox items={props.items} value={props.value} disabled={props.disabled || !props.items.length}
      onValueChange={(value) => props.onChange(value)}>
      <ComboboxLabel class="plans-label">{props.label}</ComboboxLabel>
      <ComboboxInput class="plans-trigger" placeholder={props.items.length ? "Search champions…" : "No champions in catalog"}
        ref={(element) => props.inputRef?.(element)} />
      <ComboboxContent class="plans-popup">
        <ComboboxEmpty class="plans-option">No matching champions.</ComboboxEmpty>
        <ComboboxList>
          <For each={props.items}>{(item) => <ComboboxItem class="plans-option" value={item.value} label={item.label}>{item.label}</ComboboxItem>}</For>
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  </div>;
}

export function createRead<T>(getPath: () => ApiPath | undefined, decode?: (data: unknown) => T) {
  const [attempt, retry] = createSignal(0);
  const [response, setResponse] = createSignal<{ path: ApiPath; version: number; state: ReadState<T> }>();
  createEffect(() => ({ path: getPath(), version: attempt() }), ({ path, version }) => {
    if (!path) return;
    const controller = new AbortController();
    void apiJson<T>(path, { method: "GET", signal: controller.signal }).then((data) => decode ? decode(data) : data).then((data) => {
      if (!controller.signal.aborted) setResponse({ path, version, state: { status: "ready", data } });
    }, () => {
      if (!controller.signal.aborted) setResponse({ path, version, state: { status: "error" } });
    });
    return () => controller.abort();
  });
  const result = (): ReadState<T> => {
    const row = response();
    return row && row.path === getPath() && row.version === attempt() ? row.state : { status: "loading" };
  };
  return { result, retry: () => { retry((n) => n + 1); } };
}

export function ReadResult<T>(props: { read: ReturnType<typeof createRead<T>>; label: string; children: (data: T) => JSX.Element }) {
  const ready = () => {
    const state = props.read.result();
    return state.status === "ready" ? state : undefined;
  };
  return <Switch>
    <Match when={ready()} keyed>{(state) => props.children(state.data)}</Match>
    <Match when={props.read.result().status === "error"}>
      <ErrorState title={`Unable to load ${props.label}`} onRetry={props.read.retry} />
    </Match>
    <Match when={true}><LoadingState label={`Loading ${props.label}…`} /></Match>
  </Switch>;
}

export function Read<T>(props: { path: ApiPath; label: string; decode?: (data: unknown) => T; children: (data: T) => JSX.Element }) {
  const read = createRead<T>(() => props.path, props.decode);
  return <ReadResult read={read} label={props.label}>{props.children}</ReadResult>;
}

export function createSave() {
  const [pending, setPending] = createSignal(false);
  const [failed, setFailed] = createSignal(false);
  let active: AbortController | undefined;
  onCleanup(() => active?.abort());

  async function run(write: (signal: AbortSignal) => Promise<void>) {
    if (active) return;
    const controller = new AbortController();
    active = controller;
    setPending(true);
    setFailed(false);
    try {
      await write(controller.signal);
    } catch {
      if (!controller.signal.aborted) setFailed(true);
    } finally {
      active = undefined;
      if (!controller.signal.aborted) setPending(false);
    }
  }
  return { pending, failed, run };
}
