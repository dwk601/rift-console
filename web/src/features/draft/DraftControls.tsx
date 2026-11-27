import { For, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import type { Role } from "../reports/contracts";
import { Select, SelectContent, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@ui-sdk/solid/select";

import { RoleIcon } from "./DraftArt";

export interface Choice { value: string; label: string; disabled?: boolean; role?: Role }

export function DraftSelect(props: {
  label: string; value: string | null; options: Choice[]; onChange: (value: string) => void;
  placeholder?: string; disabled?: boolean; compact?: boolean; trigger?: JSX.Element; description?: string;
}) {
  return <div class="draft-select"><Select items={props.options} value={props.value} disabled={props.disabled}
    placeholder={props.placeholder} onValueChange={(value) => { if (value !== null) props.onChange(value); }}>
    <SelectLabel class={props.compact ? "draft-sr-only" : undefined}>{props.label}</SelectLabel>
    <SelectTrigger class="draft-select-trigger" data-chip={props.trigger !== undefined || undefined} aria-description={props.description}>
      {props.trigger ?? <SelectValue />}<span aria-hidden="true">⌄</span>
    </SelectTrigger>
    <SelectContent class="draft-select-menu">
      <For each={props.options}>{(option) => <SelectItem value={option.value} disabled={option.disabled}>
        <Show when={option.role}>{(role) => <RoleIcon role={role()} />}</Show>{option.label}
      </SelectItem>}</For>
    </SelectContent>
  </Select></div>;
}

export const laneNames: Record<Role, string> = { top: "Top", jungle: "Jungle", mid: "Mid", bot: "ADC", support: "Support" };
export const laneChoices = (Object.keys(laneNames) as Role[]).map((role) => ({ value: role, role, label: laneNames[role] }));

export const roleLabel = (role?: Role, observed?: boolean) => role ? `${laneNames[role]}${observed ? " (observed)" : ""}` : "Role open";

export function RoleChip(props: { role?: Role; observed?: boolean }) {
  return <span class="draft-role-chip" data-role={props.role}>
    <Show when={props.role} fallback="Role open">{(role) => <><RoleIcon role={role()} />{roleLabel(role(), props.observed)}</>}</Show>
  </span>;
}

export const sides = [{ value: "blue", label: "Blue side" }, { value: "red", label: "Red side" }];
export const formats = [{ value: "3", label: "Best of 3" }, { value: "5", label: "Best of 5" }];