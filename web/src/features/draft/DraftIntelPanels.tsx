import { createMemo, For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import type { Side } from "../reports/contracts";
import { ChampionArt, type ChampionAssets } from "./DraftArt";
import { laneChoices, RoleChip } from "./DraftControls";
import { draftSource, evidenceSample, type DraftIntel } from "./draftIntel";
import { sideName, windowLabel } from "./DraftMatchups";
import type { DraftRoomState } from "./draftState";

interface IntelProps {
  room: DraftRoomState;
  intel: DraftIntel;
  assets: ChampionAssets;
  teamName: (key: string) => string;
  championName: (id: number) => string;
}

export function OpponentNext(props: IntelProps & { side: Side }) {
  const team = () => props.intel.teamOnSide(props.side)!;
  const teamReport = () => props.intel.teamReport(team());
  const league = props.room.leagueRoles;
  const ready = () => teamReport().state().status !== "loading" && league.state().status !== "loading";
  const entries = createMemo(() => ready() ? props.intel.nextPicks(props.side) : []);
  return <section class="draft-card draft-opponent" data-side={props.side} aria-label="What will they pick next?">
    <header class="draft-panel-header">
      <h2>What will they pick next?</h2>
      <p class="draft-rec-context"><strong>{props.teamName(team())} · {sideName(props.side)}</strong> · Most-picked available champions by open role, not a pick order.</p>
      <Show when={league.data() ?? teamReport().data()}>{(report) => <p class="draft-rec-context">{windowLabel(report().cohort, props.room.catalog.data())} · Both sides</p>}</Show>
    </header>
    <Show when={ready()} fallback={<p class="draft-panel-note" role="status">Loading observed picks…</p>}>
      <Show when={entries().length} fallback={<p class="draft-panel-note">No eligible suggestions for roles still open in the observed data.</p>}>
        <ul class="draft-next-list">
          <For each={entries()}>{({ pick, basis }) => <li>
            <ChampionArt file={props.assets.get(pick.championId)?.file} name={props.championName(pick.championId)} />
            <div><strong>{props.championName(pick.championId)}</strong> <RoleChip role={pick.role} />
              <p>{basis === "team" ? `${props.teamName(team())} picked it in ${pick.picks.n} of ${pick.picks.N} team role slots.`
                : `League fallback: picked in ${pick.picks.n} of ${pick.picks.N} league role slots.`}</p>
            </div>
            <EvidenceBadge label={`${props.championName(pick.championId)} · ${basis === "team" ? props.teamName(team()) : "league fallback"} ${pick.role}`}
              source={draftSource} sample={evidenceSample(pick.picks, `${basis} role slots`)} />
          </li>}</For>
        </ul>
      </Show>
    </Show>
    <Show when={teamReport().state().status === "error" || league.state().status === "error"}>
      <div class="draft-panel-note"><p>Some pick history is unavailable.</p><Button class="button" onClick={() => {
        if (teamReport().state().status === "error") teamReport().retry();
        if (league.state().status === "error") league.retry();
      }}>Retry pick history</Button></div>
    </Show>
  </section>;
}

export function FearlessPool(props: IntelProps) {
  return <section class="draft-card" aria-label="Fearless pool left">
    <header class="draft-panel-header"><h2>Fearless pool left</h2>
      <p class="draft-rec-context">Observed team picks by role. Earlier picks by either side stay out; this game’s picks and bans are also unavailable.</p>
    </header>
    <div class="draft-intel-sides">
      <For each={(["blue", "red"] as const)}>{(side) => {
        const team = () => props.intel.teamOnSide(side)!;
        const report = () => props.intel.teamReport(team());
        return <div data-side={side} class="draft-intel-side">
          <h3>{props.teamName(team())}</h3>
          <Show when={report().data()} fallback={<Show when={report().state().status === "error"}
            fallback={<p role="status">Loading team pool…</p>}>
            <p>Team pool unavailable.</p><Button class="button" aria-label={`Retry ${props.teamName(team())} pool`} onClick={() => report().retry()}>Retry</Button>
          </Show>}>
            {(data) => <>
              <p class="draft-rec-context">{windowLabel(data().cohort, props.room.catalog.data())} · {draftSource}</p>
              <ul class="draft-pools">
                <For each={laneChoices}>{({ role, label }) => {
                  const pool = () => props.intel.teamPicks(team()).get(role) ?? [];
                  return <li><div class="draft-pool-label"><RoleChip role={role} />
                    <Show when={pool().length} fallback={<span>No observed {label} picks</span>}>
                      <span>{pool().filter(({ championId }) => props.intel.available(championId)).length} of {pool().length} {label} champions left</span>
                    </Show>
                  </div>
                  <ul class="draft-pool-icons">
                    <For each={pool()}>{({ championId }) => {
                      const reason = () => props.intel.excluded().get(championId) ?? (props.intel.available(championId) ? undefined : "Unavailable");
                      const name = () => props.championName(championId);
                      const description = () => `${name()} · ${reason() ?? "Available"}`;
                      return <li title={description()} data-unavailable={reason()}>
                        <ChampionArt file={props.assets.get(championId)?.file} name={name()} /><span class="draft-sr-only">{description()}</span>
                      </li>;
                    }}</For>
                  </ul></li>;
                }}</For>
              </ul>
            </>}
          </Show>
        </div>;
      }}</For>
    </div>
  </section>;
}

const classes = ["Fighter", "Tank", "Mage", "Assassin", "Marksman", "Support"];
const marks = [1, 2, 3, 4, 5];

export function CompShape(props: IntelProps) {
  return <section class="draft-card" aria-label="Comp shape">
    <header class="draft-panel-header"><h2>Comp shape</h2>
      <p class="draft-rec-context">Shape from champion class tags. A champion can count in more than one class.</p>
      <p class="draft-rec-context">AD/AP unavailable: the catalog has no damage split.</p>
    </header>
    <div class="draft-intel-sides">
      <For each={(["blue", "red"] as const)}>{(side) => {
        const picks = createMemo(() => props.room.game()?.actions.filter((action) => action.side === side && action.kind === "pick") ?? []);
        const known = createMemo(() => picks().map(({ championId }) => props.assets.get(championId)?.tags)
          .filter((tags): tags is string[] => !!tags?.some((tag) => classes.includes(tag))));
        return <div class="draft-intel-side" data-side={side}>
          <h3>{props.teamName(props.intel.teamOnSide(side)!)}</h3>
          <Show when={picks().length} fallback={<p>No locked picks yet.</p>}>
            <p>{known().length} of {picks().length} locked picks have class tags.</p>
            <Show when={known().length} fallback={<p>Class tags unavailable.</p>}>
              <ul class="draft-shape">
                <For each={classes}>{(tag) => {
                  const count = () => known().filter((tags) => tags.includes(tag)).length;
                  return <li><span>{tag}</span><span class="draft-shape-bar" aria-hidden="true">
                    <For each={marks}>{(mark) => <i data-filled={mark <= count() || undefined} />}</For>
                  </span><span class="mono">{count()}</span></li>;
                }}</For>
              </ul>
            </Show>
          </Show>
        </div>;
      }}</For>
    </div>
  </section>;
}
