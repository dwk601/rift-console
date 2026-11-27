import { createMemo, createSignal, For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { Input } from "@ui-sdk/solid/input";
import { Icon } from "../../components/Icon";
import type { Role } from "../reports/contracts";
import { ChampionArt, type ChampionAssets } from "./DraftArt";
import { DraftSelect, laneChoices } from "./DraftControls";
import type { DraftIntel } from "./draftIntel";
import { topRecommendations } from "./DraftRecommendations";
import type { DraftRoomState } from "./draftState";

const searchKey = (name: string) => name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]/g, "");
const roles = [{ value: "all", label: "All roles" }, ...laneChoices];
const modes = ["All", "Recommended", "Their comfort", "Available"] as const;

export function DraftPicker(props: {
  room: DraftRoomState; intel: DraftIntel; assets: ChampionAssets; championName: (id: number) => string;
  focusLock: () => void;
}) {
  const room = props.room;
  const [mode, setMode] = createSignal<typeof modes[number]>("All");
  const [role, setRole] = createSignal<Role | "all">("all");
  const ranked = createMemo(() => new Set(topRecommendations(room).map(({ championId }) => championId)));
  const champions = createMemo(() => [...new Set([
    ...(room.catalog.data()?.champions ?? []).map(({ id }) => id), ...room.legal(), ...props.intel.excluded().keys(),
  ])].sort((a, b) => props.championName(a).localeCompare(props.championName(b))));
  const results = createMemo(() => {
    const query = searchKey(room.search());
    const lane = role();
    return champions().filter((id) => searchKey(props.championName(id)).includes(query)
      && (lane === "all" || props.intel.matchesRole(id, lane))
      && (mode() === "All" || (mode() === "Recommended" && ranked().has(id))
        || (mode() === "Their comfort" && props.intel.comfort().has(id)) || (mode() === "Available" && room.legal().has(id))));
  });
  const empty = () => {
    if (mode() === "Recommended" && !room.recommendations.data()) return "Recommendations are not available for this board yet.";
    if (mode() === "Their comfort" && !room.teamRoles[1].data()) return "Opponent pick history is not available yet.";
    if (role() !== "all" && !room.leagueRoles.data()) return "League role history is not available yet.";
    return "No champions match these filters.";
  };
  return <section class="draft-card draft-picker" aria-label="Champion picker">
    <div class="draft-panel-header">
      <h2>Champion picker</h2>
      <div class="draft-picker-tools">
        <div class="draft-search"><Icon name="search" /><Input type="search" aria-label="Search champions"
          placeholder="Search champions" value={room.search()} onValueChange={room.setSearch} /></div>
        <DraftSelect label="Champion picker role" compact value={role()} options={roles} onChange={(lane) => setRole(lane as Role | "all")} />
      </div>
      <div class="draft-filter-chips" role="group" aria-label="Champion filters">
        <For each={modes}>{(filter) => <Button class="button" aria-pressed={mode() === filter ? "true" : "false"}
          onClick={() => setMode(filter)}>{filter}</Button>}</For>
      </div>
      <p class="draft-rec-context">{results().length} shown · {results().filter((id) => room.legal().has(id)).length} available</p>
    </div>
    <Show when={results().length} fallback={<p class="draft-panel-note">{empty()}</p>}>
      <ul class="draft-champion-grid">
        <For each={results()}>{(id) => {
          const legal = () => room.legal().has(id);
          const name = () => props.championName(id);
          const reason = () => legal() ? undefined : props.intel.excluded().get(id) ?? "Unavailable";
          const label = () => reason() === "Fearless" ? `${name()} — picked in an earlier game (Fearless)`
            : reason() ? `${name()} — ${reason()}` : name();
          return <li><Button class="draft-champion" disabled={!legal() || room.busy()} title={label()}
            aria-label={label()} aria-pressed={room.selected() === id ? "true" : "false"}
            onClick={() => room.chooseChampion(id)}>
            <ChampionArt file={props.assets.get(id)?.file} name={name()} />
            <span class="draft-champion-name">{name()}</span>
            <Show when={reason()}>{(text) => <span class="draft-eligibility">{text()}</span>}</Show>
          </Button></li>;
        }}</For>
      </ul>
    </Show>
    <div class="draft-picker-footer"><Button class="button" onClick={props.focusLock}
      disabled={!room.selectedLegal() || room.busy()}>Go to lock</Button></div>
  </section>;
}
