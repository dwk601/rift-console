import { Button } from "@ui-sdk/solid/button";
import { createMemo, createSignal, For, Match, Show, Switch } from "solid-js";
import { ErrorState, LoadingState } from "../../components/RequestStates";
import type { SeriesSelection } from "../../seriesSelection";
import type { CoachPlan, SeriesSummary } from "../draft/contracts";
import type { Catalog } from "../reports/contracts";
import { ChoiceSelect, createRead, Read, ReadResult } from "./controls";
import { sides, type ChampionCatalog } from "./GamePlanEditor";
import { decodePlans, seriesPath } from "./gamePlanApi";
import { GamePlans } from "./GamePlans";
import { PoolTiers } from "./PoolTiers";
import "./plans.css";

function LegacyPlans(props: { plans: CoachPlan[]; championName: ChampionCatalog["championName"] }) {
  const legacy = () => props.plans.filter(({ choices }) => choices.length > 0);
  return <Show when={legacy().length}>
    <div class="plans-history">
      <h3>Saved ordered choices</h3>
      <div class="plans-saved">
        <For each={legacy()}>{(plan) => <article class="plans-saved-card">
          <h4>Plan #{plan.planId}</h4>
          <ol class="plans-order" aria-label={`Plan ${plan.planId} choices`}>
            <For each={plan.choices}>{(choice) => <li><span class="plans-choice-text">
              <span class="plans-tag" data-side={choice.side}>{sides[choice.side]} {choice.kind === "pick" ? "Pick" : "Ban"}</span>
              <strong>{props.championName(choice.championId)}</strong>
            </span></li>}</For>
          </ol>
        </article>}</For>
      </div>
    </div>
  </Show>;
}

function EditablePlans(props: ChampionCatalog & { series: SeriesSummary; initial: CoachPlan[]; refreshPlans: () => void }) {
  const [plans, setPlans] = createSignal(props.initial);
  const [selected, setSelected] = createSignal(props.initial[0] ? String(props.initial[0].planId) : "new");
  const [uncertain, setUncertain] = createSignal(false);
  const [pending, setPending] = createSignal(false);
  const options = createMemo(() => [...plans().map(({ planId }) => ({ value: String(planId), label: `Plan #${planId}` })),
    { value: "new", label: "New series plan" }]);
  let heading: HTMLHeadingElement | undefined;

  function onCreated(plan: CoachPlan) {
    setPlans((rows) => [plan, ...rows.filter(({ planId }) => planId !== plan.planId)]);
    setSelected(String(plan.planId));
    setPending(false);
    queueMicrotask(() => heading?.focus());
  }

  return <>
    <h3 ref={heading} tabindex={-1}>Game plans for series #{props.series.seriesId}</h3>
    <ChoiceSelect label="Series plan" items={options()} value={selected()} onChange={setSelected} disabled={pending()} />
    <Show when={uncertain() && selected() === "new"}>
      <p class="plans-error" role="alert">Could not confirm creation. Copy your proposal if needed, then refresh saved plans before creating another.</p>
      <div><Button class="button" onClick={props.refreshPlans}>Refresh saved plans</Button></div>
    </Show>
    <Show when={selected()} keyed>{(value) => <GamePlans series={props.series} planId={value === "new" ? undefined : Number(value)}
      champions={props.champions} championName={props.championName} onCreated={onCreated}
      uncertainCreate={value === "new" && uncertain()} onUncertainCreate={() => setUncertain(true)} pending={pending()} setPending={setPending} />}</Show>
  </>;
}

function Workspace(props: { catalog: Catalog; selection: SeriesSelection }) {
  const champions = createMemo(() => (props.catalog.champions ?? []).filter(({ id }) => id > 0)
    .map(({ id, name }) => ({ value: String(id), label: name })).sort((a, b) => a.label.localeCompare(b.label)));
  const names = createMemo(() => new Map(champions().map(({ value, label }) => [Number(value), label])));
  const championName = (id: number) => names().get(id) ?? `Champion #${id}`;
  const seriesId = props.selection.seriesId;
  const read = createRead(() => {
    const id = seriesId();
    return id === undefined ? undefined : `${seriesPath}/${id}/plans`;
  }, (data) => decodePlans(data, seriesId()!));

  return <div class="plans-layout">
    <section class="plans-panel" aria-labelledby="series-plans-heading">
      <header><h2 id="series-plans-heading">Series plans</h2><p class="plans-note">Prepare picks, bans, and a win condition without changing the live draft.</p></header>
      <div class="plans-panel-body">
        <Switch>
          <Match when={seriesId()} keyed><ReadResult read={read} label="series plans">
            {(data) => <>
              <Show when={data.gameRevisionsAvailable} fallback={<p class="plans-note" role="status">
                Per-game plan editing is unavailable here. You can still view saved choices.
              </p>}>
                <EditablePlans series={props.selection.series()!} initial={data.plans} refreshPlans={read.retry}
                  champions={champions()} championName={championName} />
              </Show>
              <LegacyPlans plans={data.plans} championName={championName} />
            </>}
          </ReadResult></Match>
          <Match when={props.selection.status() === "loading"}><LoadingState label="Finding a working series…" /></Match>
          <Match when={props.selection.status() === "error"}><ErrorState title="Unable to load the working series" onRetry={props.selection.refresh} /></Match>
          <Match when={true}>
            <p class="plans-note">No working series selected. Choose one in the sidebar or set one up in <a href="#/draft">Draft Room</a>.</p>
          </Match>
        </Switch>
      </div>
    </section>
    <PoolTiers teams={props.catalog.teams ?? []} champions={champions()} championName={championName} />
  </div>;
}

export default function Plans(props: { selection: SeriesSelection }) {
  return <div class="plans-page">
    <header class="plans-heading">
      <h1 class="page-title">Plans &amp; Pools</h1>
      <p class="page-subtitle">Prepare game plans for the working series and manage champion tiers by team and role.</p>
    </header>
    <Read<Catalog> path="/api/v1/catalog" label="plans and pools catalog">{(catalog) => <Workspace catalog={catalog} selection={props.selection} />}</Read>
  </div>;
}
