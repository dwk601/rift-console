import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxLabel, ComboboxList } from "@ui-sdk/solid/combobox";
import { Select, SelectContent, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@ui-sdk/solid/select";
import { createSignal, For, onCleanup } from "solid-js";

export { createRead, Read, ReadResult } from "../../components/RequestStates";

export interface Choice { value: string; label: string }

interface ChoiceProps {
  label: string;
  items: Choice[];
  value: string | null;
  disabled?: boolean;
}

export function ChoiceSelect(props: ChoiceProps & { onChange: (value: string) => void; placeholder?: string; variant?: "report" }) {
  const report = () => props.variant === "report";
  return <div class={report() ? "report-select" : "plans-field"}>
    <Select items={props.items} value={props.value} disabled={props.disabled} placeholder={props.placeholder}
      onValueChange={(value) => { if (value !== null) props.onChange(value); }}>
      <SelectLabel class={report() ? "report-label" : "plans-label"}>{props.label}</SelectLabel>
      <SelectTrigger class={report() ? "report-select-trigger" : "plans-trigger"}>
        <SelectValue />
        <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m4 6 4 4 4-4" /></svg>
      </SelectTrigger>
      <SelectContent class={report() ? "report-select-popup" : "plans-popup"}>
        <For each={props.items}>{(item) => <SelectItem class={report() ? "report-select-item" : "plans-option"} value={item.value}>{item.label}</SelectItem>}</For>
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
