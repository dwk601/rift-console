import { createMemo, For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/solid/collapsible";
import { EvidenceBadge } from "../../components/EvidenceBadge";
import type { Frequency, Role } from "../reports/contracts";
import type { Recommendation, RecommendationsResult } from "./contracts";
import { ChampionArt, type ChampionAssets, teamLabel } from "./DraftArt";
import { phaseTitle } from "./DraftBoardView";
import { DraftSelect, laneChoices, laneNames, RoleChip, roleLabel } from "./DraftControls";
import { draftSource, evidenceSample, type DraftIntel } from "./draftIntel";
import { gameCount, sideName, windowLabel } from "./DraftMatchups";
import type { DraftRoomState } from "./draftState";

const choices = [{ value: "all", label: "All roles" }, ...laneChoices];

interface RecommendationProps {
  room: DraftRoomState;
  assets: ChampionAssets;
  intel: DraftIntel;
  championName: (id: number) => string;
}

function RecommendationCard(props: RecommendationProps & { rec: Recommendation; result: RecommendationsResult; rank?: number; phaseRole?: Role }) {
  const rec = () => props.rec;
  const ban = () => props.result.action === "ban";
  const teamKey = () => ban() ? props.result.opponentKey : props.result.teamKey;
  const team = () => teamLabel(props.room.catalog.data(), teamKey());
  const byTeam = () => rec().why === "team_role_picks" || rec().why === "team_all_role_picks" || rec().why === "opponent_picks";
  const counter = () => rec().counter?.wins.N ? rec().counter : undefined;
  const pair = () => rec().synergy?.coPicks.N ? rec().synergy : undefined;
  const scope = () => props.rank === undefined ? ` phase ${ban() ? "ban" : "pick"}` : " recommendation";
  const scopedRole = () => props.phaseRole ?? counter()?.role ?? pair()?.partnerRole ??
    (props.result.role === "all" ? undefined : props.result.role);
  const observedRole = () => scopedRole() ? undefined : props.intel.suggestedRole(teamKey(), rec().championId);
  const reason = createMemo((): { tag: string; text: string; count: Frequency; unit: string } => {
    const { championName, primary, cohort } = rec();
    const vs = counter();
    if (vs) return { tag: "Counter", count: vs.wins, unit: "lane matchup games",
      text: `${championName} won ${vs.wins.n} of ${vs.wins.N} ${sideName(vs.side)}-side games against ${props.championName(vs.anchorChampionId)} in ${laneNames[vs.role]}.` };
    const duo = pair();
    if (duo) return { tag: "Synergy", count: duo.coPicks, unit: "games with the anchor champion",
      text: `${duo.basis === "team" ? team() : "The league"} picked ${championName} with ${props.championName(duo.anchorChampionId)} in ${duo.coPicks.n} of ${duo.coPicks.N} games with that anchor in ${laneNames[duo.anchorRole]}.` };
    const flex = !ban() && (rec().openRoleFlex?.length ?? 0) > 1;
    const count = byTeam() ? primary : cohort;
    const unit = rec().why === "cohort_role_picks" ? "league role slots" : "games";
    if (!count.N) return { tag: "No history", count, unit, text: `No measured ${ban() ? "ban" : "pick"} history for ${championName} in this scope.` };
    const subject = byTeam() ? team() : "The league";
    const verb = ban() && !byTeam() ? "banned" : "picked";
    const text = count.n ? `${subject} ${verb} ${championName} in ${count.n} of ${count.N} ${unit}.`
      : `${subject} did not ${verb === "banned" ? "ban" : "pick"} ${championName} in these ${count.N} ${unit}.`;
    return { tag: flex ? "Flex" : byTeam() ? "Comfort" : "League meta", count, unit, text };
  });
  const counts = () => [
    { label: `${team()} ${ban() ? "opponent picks" : "picks"}`, sample: rec().primary, unit: "games" },
    { label: `League ${ban() ? "bans" : "picks"}`, sample: rec().cohort,
      unit: !ban() && (props.phaseRole || props.result.role !== "all") ? "role slots" : "games" },
  ];
  return <li>
    <Collapsible>
      <div class="draft-rec-row" data-phase-item={props.rank === undefined || undefined}>
        <Show when={props.rank}>{(rank) => <span class="mono draft-rec-rank" aria-hidden="true">{rank()}</span>}</Show>
        <Button class="draft-rec-choice" aria-label={`Select ${rec().championName}${scope()}${props.phaseRole ? ` for ${laneNames[props.phaseRole]}` : ""}`}
          aria-description={roleLabel(scopedRole() ?? observedRole(), !!observedRole())}
          aria-pressed={props.room.selected() === rec().championId ? "true" : "false"} disabled={props.room.busy()}
          onClick={() => props.room.chooseChampion(rec().championId)}>
          <ChampionArt file={props.assets.get(rec().championId)?.file} name={rec().championName} />
          <span><strong>{rec().championName}</strong><RoleChip role={scopedRole() ?? observedRole()} observed={!!observedRole()} /></span>
        </Button>
        <CollapsibleTrigger class="draft-why" aria-label={`Why ${rec().championName}${props.rank === undefined ? scope() : ""}${props.phaseRole ? ` for ${laneNames[props.phaseRole]}` : ""}`}>
          Why <span aria-hidden="true">⌄</span>
        </CollapsibleTrigger>
      </div>
      <div class="draft-rec-reason">
        <div><span class="draft-reason-tag">{reason().tag}</span>
          <EvidenceBadge label={`${rec().championName}${scope()}${props.phaseRole ? ` · ${laneNames[props.phaseRole]}` : ""} · ${reason().tag}`}
            source={draftSource} sample={evidenceSample(reason().count, reason().unit)} /></div>
        <p>{reason().text}</p>
      </div>
      <CollapsiblePanel class="draft-rec-evidence">
        <p>Source: {draftSource}</p>
        <dl><For each={counts()}>{({ label, sample, unit }) => <div>
          <dt>{label}</dt><dd>{sample.N ? `${sample.n} of ${sample.N} ${unit}` : "Not measured"}
            <EvidenceBadge label={`${rec().championName}${scope()} · ${label}`} source={draftSource} sample={evidenceSample(sample, unit)} />
          </dd>
        </div>}</For></dl>
        <Show when={rec().openRoleFlex?.length}>
          <p>Also seen in open roles: {rec().openRoleFlex!.map(({ role }) => laneNames[role]).join(", ")}.</p>
        </Show>
      </CollapsiblePanel>
    </Collapsible>
  </li>;
}

export function DraftPhaseSuggestions(props: RecommendationProps & { result: RecommendationsResult }) {
  const phase = () => props.result.phaseSuggestions;
  const ban = () => props.result.action === "ban";
  const remaining = () => phase().remainingBans ?? 0;
  const entries = createMemo<(Recommendation & { role?: Role })[]>(() =>
    (ban() ? phase().bans : phase().picks).filter((rec) => props.room.legal().has(rec.championId)));
  return <section class="draft-card draft-phase-suggestions" data-side={phase().side} aria-label="Phase suggestions">
    <header class="draft-panel-header">
      <h2>Phase suggestions</h2>
      <p class="draft-rec-context">{sideName(phase().side)} · {phaseTitle(phase().phase)} · {ban()
        ? `${remaining()} own ${remaining() === 1 ? "ban" : "bans"} left in this phase`
        : "Suggestions across open roles, not a pick order"}</p>
    </header>
    <Show when={entries().length} fallback={<p class="draft-panel-note">No suggested {ban() ? "bans" : "picks"} in this sample.</p>}>
      <ul class="draft-rec-list">
        <For each={entries()}>{(rec) => <RecommendationCard {...props} rec={rec} phaseRole={rec.role} />}</For>
      </ul>
    </Show>
  </section>;
}

export function topRecommendations(room: DraftRoomState) {
  return room.recommendations.data()?.recommendations.filter((rec) => room.legal().has(rec.championId)).slice(0, 5) ?? [];
}

export function DraftRecommendations(props: RecommendationProps & { teamName: (key: string) => string }) {
  const room = props.room;
  const report = room.recommendations.data;
  const entries = createMemo(() => topRecommendations(room));
  const heading = () => {
    const turn = room.turn();
    return turn ? `What should ${room.isYourTurn() ? "we" : props.teamName(turn.teamKey)} ${turn.kind}?` : "Recommendations";
  };
  const context = (result: RecommendationsResult) => {
    const side = result.side === "all" ? "Both sides" : `${sideName(result.side)} ${result.action === "ban" ? "opponent history" : "draft side"}`;
    return `${windowLabel(result.cohort, room.catalog.data())} · ${gameCount(result.cohort.games)} · ${side}`;
  };
  return <section class="draft-card draft-recs" data-side={room.turn()?.side} aria-label="Recommendations">
    <header class="draft-panel-header">
      <h2>{heading()}</h2>
      <div class="draft-rec-controls">
        <Show when={room.turn()?.kind === "pick"} fallback={<span class="draft-tag">Ban ranking · all roles</span>}>
          <DraftSelect label="Recommendation role" compact value={room.role()} options={choices} disabled={!!room.previews().length}
            onChange={(role) => room.setRole(role as Role | "all")} />
        </Show>
      </div>
      <Show when={report()}>{(result) => <p class="draft-rec-context">{context(result())}</p>}</Show>
      <Show when={report()?.roleFit}>{(fit) => <p class="draft-rec-context">
        Roles covered: {fit().definitelyFilled.map((lane) => laneNames[lane]).join(", ") || "none confirmed"} · {fit().basis === "observed" ? "Observed roles" : "Your assignments and observed roles"}
      </p>}</Show>
    </header>
    <Show when={!room.previews().length} fallback={<p class="draft-panel-note">Rankings are only available for the live board. You can still preview any legal champion.</p>}>
      <Show when={report()} fallback={<Show when={room.recommendations.state().status === "error"}
        fallback={<p class="draft-panel-note" role="status">Loading rankings… You can still select a champion.</p>}>
        <div class="draft-panel-note">
          <p role="status">Rankings unavailable. You can still select and lock a champion.</p>
          <Button class="button" onClick={room.recommendations.retry}>Retry rankings</Button>
        </div>
      </Show>}>
        {(result) => <Show when={entries().length} fallback={<p class="draft-panel-note">No ranked champions in this sample. You can still select any legal champion.</p>}>
          <ol class="draft-rec-list">
            <For each={entries()}>{(rec, index) => <RecommendationCard {...props} rec={rec} result={result()} rank={index() + 1} />}</For>
          </ol>
        </Show>}
      </Show>
    </Show>
  </section>;
}
