import { Button } from "@ui-sdk/solid/button";
import { createMemo, createSignal, For, Show } from "solid-js";
import { apiJson } from "../../api";
import type { ChampionTier, PutTierRequest, Tier, TierList } from "../draft/contracts";
import type { Role, Team } from "../reports/contracts";
import { ChampionChoice, ChoiceSelect, createSave, Read, type Choice } from "./controls";

const roleNames = { top: "Top", jungle: "Jungle", mid: "Mid", bot: "Bot", support: "Support" } satisfies Record<Role, string>;
const roles = Object.entries(roleNames).map(([value, label]) => ({ value, label }));
const tiers: Tier[] = ["S", "A", "B", "Practice"];
const tierOptions = tiers.map((tier) => ({ value: tier, label: tier }));
type TierPath = `/api/v1/draft/teams/${string}/tiers/${Role}`;

function TierEditor(props: { path: TierPath; initial: TierList; champions: Choice[]; championName: (id: number) => string }) {
  const [saved, setSaved] = createSignal(props.initial.tiers);
  const [champion, setChampion] = createSignal<string | null>(null);
  const [tier, setTier] = createSignal<Tier | null>(null);
  const [message, setMessage] = createSignal("");
  const save = createSave();
  const current = () => saved().find((entry) => String(entry.championId) === champion());
  const selected = () => tier() ?? current()?.tier ?? null;
  const changed = () => !!champion() && !!selected() && selected() !== current()?.tier;
  const sorted = createMemo(() => [...saved()].sort((a, b) => tiers.indexOf(a.tier) - tiers.indexOf(b.tier) ||
    props.championName(a.championId).localeCompare(props.championName(b.championId))));

  function saveTier() {
    const label = selected();
    if (!changed() || save.pending() || !label) return;
    const json: PutTierRequest = { championId: Number(champion()), tier: label };
    setMessage("");
    return save.run(async (signal) => {
      const result = await apiJson<ChampionTier>(props.path, { method: "PUT", json, signal });
      if (signal.aborted) return;
      setSaved((previous) => [...previous.filter((entry) => entry.championId !== result.championId), result]);
      setTier(null);
      setMessage(`${props.championName(result.championId)} saved as ${result.tier}.`);
    });
  }

  return <>
    <fieldset class="plans-editor">
      <legend>Set champion tier</legend>
      <div class="plans-controls">
        <ChampionChoice label="Pool champion" items={props.champions} value={champion()} disabled={save.pending()}
          onChange={(value) => { setChampion(value); setTier(null); setMessage(""); }} />
        <ChoiceSelect label="Tier label" items={tierOptions} value={selected()} placeholder="Select a tier"
          disabled={!champion() || save.pending()} onChange={(value) => { setTier(value as Tier); setMessage(""); }} />
      </div>
      <Show when={champion()}><p class="plans-note">Saved tier: {current()?.tier ?? "Not assigned"}</p></Show>
      <div class="plans-actions">
        <Button class="button button-primary" disabled={!changed() || save.pending()} focusableWhenDisabled
          onClick={saveTier} pendingAnnouncement="Saving tier">Save tier</Button>
      </div>
      <p class="plans-message" role="status">{message()}</p>
      <Show when={save.failed()}><p class="plans-error" role="alert">Could not save the tier. Check your selection and try again.</p></Show>
    </fieldset>
    <div class="plans-history">
      <h3>Saved tiers</h3>
      <Show when={sorted().length} fallback={<p class="plans-note">No tiers saved for this team and role yet.</p>}>
        <ul class="plans-tier-list" aria-label="Saved champion tiers">
          <For each={sorted()}>{(entry) => <li>
            <span class="plans-tag">{entry.tier}</span><strong>{props.championName(entry.championId)}</strong>
          </li>}</For>
        </ul>
      </Show>
    </div>
  </>;
}

export function PoolTiers(props: { teams: Team[]; champions: Choice[]; championName: (id: number) => string }) {
  const [team, setTeam] = createSignal<string | null>(null);
  const [role, setRole] = createSignal<Role>("top");
  const teams = createMemo(() => props.teams.map(({ key, name }) => ({ value: key, label: name })));
  const path = (): TierPath | null => team() ? `/api/v1/draft/teams/${encodeURIComponent(team()!)}/tiers/${role()}` : null;

  return <section class="plans-panel" aria-labelledby="pool-tiers-heading">
    <header><h2 id="pool-tiers-heading">Champion pool tiers</h2><p class="plans-note">Assign tiers to champions for a team and role, not to individual players.</p></header>
    <div class="plans-panel-body">
      <Show when={teams().length} fallback={<p class="plans-note">No teams are available in the catalog.</p>}>
        <div class="plans-controls">
          <ChoiceSelect label="Pool team" items={teams()} value={team()} placeholder="Select a team" onChange={setTeam} />
          <ChoiceSelect label="Pool role" items={roles} value={role()} onChange={(value) => setRole(value as Role)} />
        </div>
        <Show when={path()} keyed fallback={<p class="plans-note">Choose a team to see its tiers for this role.</p>}>
          {(key) => <Read<TierList> path={key} label="champion tiers">
            {(data) => <TierEditor path={key} initial={data} champions={props.champions} championName={props.championName} />}
          </Read>}
        </Show>
      </Show>
    </div>
  </section>;
}
