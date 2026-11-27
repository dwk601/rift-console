import { createEffect, createMemo, createSignal, For, Show, untrack } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/solid/tooltip";
import { Toggle } from "@ui-sdk/solid/toggle";
import type { Side } from "../reports/contracts";
import { loadChampionAssets, TeamArt, teamLabel, type ChampionAssets } from "./DraftArt";
import { DraftSide, DraftTimeline, phaseTitle, slotNumber } from "./DraftBoardView";
import { DraftSelect, formats, sides } from "./DraftControls";
import { DraftMatchups, sideName } from "./DraftMatchups";
import { DraftPhaseSuggestions, DraftRecommendations, topRecommendations } from "./DraftRecommendations";
import { CompShape, FearlessPool, OpponentNext } from "./DraftIntelPanels";
import { DraftPicker } from "./DraftPicker";
import { createDraftIntel } from "./draftIntel";
import type { DraftFormat, SeriesSummary } from "./contracts";
import { createDraftRoom, type DraftRoomState } from "./draftState";
import "./draft.css";

interface DraftRoomProps {
  selection?: {
    seriesId: () => number | undefined;
    saved: () => readonly SeriesSummary[];
    status: () => "ready" | "loading" | "error";
    chooseSeries: (id: number) => boolean;
    refresh: () => void;
    teamName?: (key: string) => string;
  };
  onSeriesCreated?: (series: SeriesSummary) => void;
}

function SeriesSetup(props: {
  room: DraftRoomState; teamName: (key: string) => string; start: (side: Side) => void; shared?: DraftRoomProps["selection"];
  onSeriesCreated?: DraftRoomProps["onSeriesCreated"];
}) {
  const room = props.room;
  const [showSetup, setShowSetup] = createSignal(false);
  const [team, setTeam] = createSignal<string | null>(null);
  const [opponent, setOpponent] = createSignal<string | null>(null);
  const [format, setFormat] = createSignal<DraftFormat>(3);
  const [side, setSide] = createSignal<Side>("blue");
  const [seriesId, setSeriesId] = createSignal<string | null>(null);
  const teams = createMemo(() => (room.catalog.data()?.teams ?? []).map((item) => ({ value: item.key, label: item.name })));
  const saves = createMemo(() => (props.shared?.saved() ?? room.saved.data()?.series ?? []).map((series) => ({ value: String(series.seriesId),
    label: `${props.teamName(series.teams[0])} vs ${props.teamName(series.teams[1])} · Bo${series.format} · #${series.seriesId}` })));
  const savedStatus = () => props.shared?.status() ?? room.saved.state().status;
  const ready = () => !!team() && !!opponent() && team() !== opponent();
  return <>
    <h1 class="page-title">Draft Room</h1>
    <p class="page-subtitle">Set up or resume a hard fearless series. Picks carry over; bans do not.</p>
    <Show when={room.error()}><p class="draft-error" role="alert">{room.error()}</p></Show>
    <div class="draft-setup">
      <section class="draft-card draft-setup-panel" aria-label="Start a series">
        <h2>Start a series</h2>
        <Show when={showSetup()} fallback={<>
          <p>Choose two teams, a series format and your starting side.</p>
          <Button class="button button-primary" disabled={room.busy()} onClick={() => { room.needCatalog(); setShowSetup(true); }}>Set up series</Button>
        </>}>
          <Show when={room.catalog.data()} fallback={<Show when={room.catalog.state().status === "error"}
            fallback={<p role="status">Loading draft catalog…</p>}>
            <p>Unable to load the draft catalog.</p><Button class="button" onClick={room.catalog.retry}>Retry catalog</Button>
          </Show>}>
            <Show when={teams().length >= 2} fallback={<p>At least two teams are needed to start a series.</p>}>
              <div class="draft-form">
                <DraftSelect label="Your team" value={team()} options={teams().filter((item) => item.value !== opponent())}
                  onChange={setTeam} placeholder="Choose team" disabled={room.busy()} />
                <DraftSelect label="Opponent" value={opponent()} options={teams().filter((item) => item.value !== team())}
                  onChange={setOpponent} placeholder="Choose opponent" disabled={room.busy()} />
                <DraftSelect label="Series format" value={String(format())} options={formats}
                  onChange={(value) => setFormat(value === "5" ? 5 : 3)} disabled={room.busy()} />
                <DraftSelect label="Your side in Game 1" value={side()} options={sides}
                  onChange={(value) => setSide(value as Side)} disabled={room.busy()} />
                <Button class="button button-primary" disabled={!ready() || room.busy()} onClick={() => {
                  const first = team(), second = opponent();
                  if (first && second && first !== second) {
                    props.start(side());
                    return room.createSeries({ format: format(), teams: [first, second] }, side()).then((created) => {
                      if (created) props.onSeriesCreated?.(created);
                    });
                  }
                }}>Create series</Button>
              </div>
            </Show>
          </Show>
        </Show>
      </section>
      <section class="draft-card draft-setup-panel" aria-label="Resume a series">
        <h2>Resume a series</h2>
        <Show when={savedStatus() === "ready" || saves().length} fallback={<Show when={savedStatus() === "error"}
          fallback={<p role="status">Loading saved series…</p>}>
          <p>Unable to load saved series.</p><Button class="button" onClick={() => (props.shared?.refresh ?? room.saved.retry)()}>Retry saved series</Button>
        </Show>}>
          <Show when={saves().length} fallback={<p>No series saved yet.</p>}>
            <div class="draft-form draft-resume">
              <DraftSelect label="Saved series" value={seriesId()} options={saves()} onChange={setSeriesId}
                placeholder="Choose series" disabled={room.busy()} />
              <Button class="button" disabled={!seriesId() || room.busy()}
                onClick={() => {
                  const id = Number(seriesId());
                  if (!props.shared || props.shared.seriesId() === id || !props.shared.chooseSeries(id)) return room.resume(id);
                }}>Resume series</Button>
            </div>
          </Show>
        </Show>
      </section>
    </div>
  </>;
}

function SeriesScore(props: { room: DraftRoomState; teamName: (key: string) => string; side: Side }) {
  const live = () => props.room.live()!;
  const blue = () => props.room.game()?.blueTeamKey ?? live().teams[props.side === "blue" ? 0 : 1];
  const red = () => live().teams.find((key) => key !== blue())!;
  const score = (key: string) => live().score[live().teams.indexOf(key)];
  const badge = (teamKey: string, side: Side) => <div class="draft-team" data-side={side}>
    <TeamArt teamKey={teamKey} name={props.teamName(teamKey)} />
    <span><strong>{props.teamName(teamKey)}</strong><small>{sideName(side)} side</small></span>
  </div>;
  return <header class="draft-card draft-score">
    <h1 class="draft-sr-only">Draft Room</h1>
    {badge(blue(), "blue")}
    <div class="draft-score-center">
      <strong class="mono" aria-label={`Series score: ${props.teamName(blue())} ${score(blue())}, ${props.teamName(red())} ${score(red())}`}>
        {score(blue())}–{score(red())}
      </strong>
      <span>Game {props.room.viewedGame()} of {live().format} · Fearless</span>
    </div>
    {badge(red(), "red")}
  </header>;
}

function GameNavigation(props: { room: DraftRoomState; teamName: (key: string) => string }) {
  const room = props.room;
  const gameNumbers = createMemo(() => Array.from({ length: room.live()!.format }, (_, index) => index + 1));
  const historyCount = () => room.live()!.games.filter((game) => game.number < room.viewedGame())
    .reduce((count, game) => count + game.actions.filter((action) => action.kind === "pick").length, 0);
  return <nav class="draft-games" aria-label="Series games">
    <div class="draft-games-heading"><h2>Series · Bo{room.live()!.format}</h2>
      <Button class="button" disabled={room.busy()} onClick={room.back}>Switch series</Button>
    </div>
    <ol>
      <For each={gameNumbers()}>{(number) => {
        const game = () => room.live()!.games[number - 1];
        const winner = () => game()?.winnerTeamKey;
        return <li><Button class="draft-game" aria-label={`Game ${number}`}
          aria-current={room.viewedGame() === number ? "true" : undefined}
          disabled={room.busy() || (!game() && !(room.live()!.canStartGame && number === room.nextGame()))}
          onClick={() => room.chooseGame(number)}>
          <strong>G{number}</strong>
          <span>{winner() ? `${props.teamName(winner()!)} won` : game() ? "Drafting now" : "Not played"}</span>
        </Button></li>;
      }}</For>
    </ol>
    <p class="draft-games-note">Hard fearless: {historyCount()} earlier picks locked out for both sides.</p>
  </nav>;
}

export default function DraftRoom(props: DraftRoomProps) {
  return <Show when={props.selection?.seriesId() ?? "setup"} keyed>{(id) =>
    <DraftRoomView {...props} initialSeriesId={typeof id === "number" ? id : undefined} />
  }</Show>;
}

function DraftRoomView(props: DraftRoomProps & { initialSeriesId?: number }) {
  const room = createDraftRoom({ shared: !!props.selection });
  const intel = createDraftIntel(room);
  const [side, setSide] = createSignal<Side>("blue");
  const [assets, setAssets] = createSignal<ChampionAssets>(new Map());
  const [opening, setOpening] = createSignal(!!props.initialSeriesId);
  let lockBar: HTMLDivElement | undefined;
  createEffect(() => props.initialSeriesId, (id) => {
    if (!id) return;
    let current = true;
    void untrack(() => room.resume(id)).then(() => { if (current) setOpening(false); });
    return () => { current = false; };
  });
  createEffect(() => !!room.live(), (live) => {
    if (!live) return;
    const controller = new AbortController();
    void loadChampionAssets(controller.signal).then((next) => { if (!controller.signal.aborted) setAssets(next); }, () => {});
    return () => controller.abort();
  });
  const catalogChampions = createMemo(() => room.catalog.data()?.champions ?? []);
  const championNames = createMemo(() => new Map(catalogChampions().map((champion) => [champion.id, champion.name])));
  const teamName = (key: string) => room.catalog.data() ? teamLabel(room.catalog.data(), key) : props.selection?.teamName?.(key) ?? key;
  const championName = (id: number) => championNames().get(id) ?? `Champion ${id}`;
  const selectedName = () => room.selectedLegal() ? championName(room.selected()!) : undefined;
  const blocked = () => !room.selectedLegal() || room.busy();
  const focusLock = () => { lockBar?.querySelector<HTMLButtonElement>(".draft-lock")?.focus(); };
  const hint = () => room.isYourTurn() ? topRecommendations(room)[0]?.championName : undefined;
  const boardProps = { room, intel, get assets() { return assets(); }, championName, teamName };
  const opponentSide = () => room.game()?.blueTeamKey === room.live()?.teams[1] ? "blue" : "red";
  const opponentStillPicks = () => !!room.turn() && (room.game()?.actions.filter((action) =>
    action.kind === "pick" && action.side === opponentSide()).length ?? 0) < 5;

  return <div class="draft-room" data-board={!!room.live() || undefined} data-shared={!!props.selection || undefined}>
    <Show when={room.live()} fallback={<Show when={!opening()} fallback={<p role="status">Loading selected series…</p>}>
      <SeriesSetup room={room} shared={props.selection} onSeriesCreated={props.onSeriesCreated} teamName={teamName} start={setSide} />
      <Show when={props.initialSeriesId && room.error()}>
        <Button class="button" disabled={room.busy()} onClick={() => room.resume(props.initialSeriesId!)}>Retry selected series</Button>
      </Show>
    </Show>}>
      <SeriesScore room={room} teamName={teamName} side={side()} />
      <GameNavigation room={room} teamName={teamName} />
      <div class="draft-work">
        <Show when={room.error()}><div class="draft-error" role="alert">{room.error()}</div></Show>
        <Show when={!room.catalog.data() && room.catalog.state().status === "error"}>
          <div class="draft-error">Champion names unavailable. <Button class="button" onClick={room.catalog.retry}>Retry catalog</Button></div>
        </Show>
        <Show when={room.game()} fallback={<section class="draft-card draft-setup-panel draft-next-game">
          <h2>Start Game {room.nextGame()}</h2>
          <p>Choose a side for {teamName(room.live()!.teams[0])}. Earlier picks stay locked out for both teams.</p>
          <DraftSelect label={`Side for ${teamName(room.live()!.teams[0])}`} value={side()} options={sides}
            onChange={(value) => setSide(value as Side)} disabled={room.busy()} />
          <div class="draft-result-actions">
            <Button class="button button-primary" disabled={room.busy()} onClick={() => room.startGame(side())}>Start game</Button>
            <Button class="button" disabled={room.busy()} onClick={() => room.resume(room.live()!.seriesId)}>Refresh board</Button>
          </div>
        </section>}>
          {(game) => <>
            <DraftTimeline {...boardProps} />
            <div class="draft-workspace">
              <div class="draft-center">
                <Show when={room.turn()} fallback={<section class="draft-card draft-result" aria-label="Game and series result">
                  <Show when={room.live()?.winnerTeamKey}>{(winner) => <p class="draft-series-winner">{teamName(winner())} wins the series</p>}</Show>
                  <Show when={game().winnerTeamKey} fallback={<>
                    <h2>{room.simulating() ? "What-if draft complete" : "Draft complete"}</h2>
                    <div class="draft-result-actions">
                      <Show when={room.simulating()} fallback={<>
                        <Show when={room.live()?.canFinishGame && room.viewingLive()}>
                          <span>Record winner:</span>
                          <For each={room.live()!.teams}>{(key) => <Button class="button button-primary"
                            aria-label={`Record ${teamName(key)} as winner`} disabled={room.busy()} onClick={() => room.recordWinner(key)}>{teamName(key)}</Button>}</For>
                        </Show>
                      </>}>
                        <Button class="button" disabled={room.busy()} onClick={() => room.setSimulation(false)}>Exit what-if</Button>
                      </Show>
                      <Show when={room.canUndo()}><Button class="button" disabled={room.busy()} onClick={room.undo}>Undo</Button></Show>
                    </div>
                  </>}>
                    {(winner) => <h2>Game {game().number} · {teamName(winner())} won</h2>}
                  </Show>
                  <Button class="button" disabled={room.busy()} onClick={() => room.resume(room.live()!.seriesId)}>Refresh board</Button>
                </section>}>
                  {(turn) => <>
                    <div class="draft-card draft-action-bar" ref={lockBar} data-side={turn().side}>
                      <div class="draft-turn" aria-live="polite">
                        <strong class="draft-eyebrow">{room.isYourTurn() ? "Your turn" : "Opponent turn"}</strong>
                        <span>Step {turn().step} of 20 · {phaseTitle(turn().phase)}</span>
                        <h2>{teamName(turn().teamKey)}, {turn().side} {turn().kind} {slotNumber(turn().step)}</h2>
                      </div>
                      <div class="draft-selection" aria-live="polite">{selectedName() ?? "Select a champion"}</div>
                      <div class="draft-action-buttons">
                        <Toggle class="button draft-simulate" pressed={room.simulating()} disabled={room.busy()}
                          onPressedChange={room.setSimulation}><span aria-hidden="true" /> What-if</Toggle>
                        <Button class="button draft-undo" aria-label="Undo" title="Undo last action" disabled={!room.canUndo() || room.busy()}
                          onClick={room.undo}>↶</Button>
                        <Tooltip type="description" disabled={!blocked()} delay={200}>
                          <TooltipTrigger render={(triggerProps) => <Button {...triggerProps}
                            class="button button-primary draft-lock" disabled={blocked()} focusableWhenDisabled
                            onClick={() => room.apply()}>{room.simulating() ? "Preview" : "Lock in"}</Button>} />
                          <TooltipContent class="evidence-badge-tip" collisionPadding={12}>
                            {room.busy() ? "Waiting for the board" : "Select a champion first"}
                          </TooltipContent>
                        </Tooltip>
                      </div>
                    </div>
                    <Show when={room.simulating() || room.board()?.canSkipBan || room.error()}>
                      <div class="draft-actions-secondary">
                        <Show when={room.simulating()}><span role="status">What-if only · {room.previews().length} previewed · nothing saved</span></Show>
                        <Show when={room.board()?.canSkipBan}>
                          <Button class="button" disabled={room.busy()} onClick={() => room.apply(0)}>{room.simulating() ? "Preview skipped ban" : "Skip ban"}</Button>
                        </Show>
                        <Show when={room.error()}>
                          <Button class="button" disabled={room.busy()} onClick={() => room.resume(room.live()!.seriesId)}>Refresh board</Button>
                        </Show>
                      </div>
                    </Show>
                    <DraftRecommendations {...boardProps} />
                  </>}
                </Show>
              </div>
              <DraftSide {...boardProps} side="blue" teamKey={game().blueTeamKey} activeHint={hint()} />
              <DraftSide {...boardProps} side="red" teamKey={game().redTeamKey} activeHint={hint()} />
            </div>
            <div class="draft-analysis">
              <Show when={room.turn()}><DraftPicker {...boardProps} focusLock={focusLock} /></Show>
              <Show when={opponentStillPicks()}><OpponentNext {...boardProps} side={opponentSide()} /></Show>
              <FearlessPool {...boardProps} />
              <CompShape {...boardProps} />
              <Show when={room.recommendations.data()}>{(result) => <DraftPhaseSuggestions {...boardProps} result={result()} />}</Show>
              <DraftMatchups room={room} championName={championName} />
            </div>
          </>}
        </Show>
      </div>
    </Show>
  </div>;
}
