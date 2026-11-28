import { createRouter, hashHistory, useLocation, useNavigate } from "@solidjs/router";
import { Button } from "@ui-sdk/solid/button";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@ui-sdk/solid/dialog";
import { createContext, createEffect, createMemo, createSignal, Errored, For, Match, Show, Switch, useContext } from "solid-js";
import { reloadDocument, sessionLostEvent } from "./api";
import { AppShell } from "./components/AppShell";
import { CommandEvidenceCitation, CommandPalette } from "./components/CommandPalette";
import { ReportEvidence } from "./components/ReportEvidence";
import { ErrorState } from "./components/RequestStates";
import Brief from "./features/brief";
import Compare from "./features/compare/Compare";
import DraftRoom from "./features/draft/DraftRoom";
import type { SeriesSummary } from "./features/draft/contracts";
import { FeatureMap } from "./features/demo/FeatureMap";
import Plans from "./features/plans/Plans";
import { League, Scouting } from "./features/reports";
import { defaultScreen, reportQuestion, reportScope, screenPath, screens, screenTarget, seriesScreen, type ScreenPath } from "./routes";
import { createSeriesSelection, type SeriesSelection } from "./seriesSelection";

const ShellContext = createContext<{
  route: () => ScreenPath | undefined;
  model: ReturnType<typeof createSeriesSelection>;
  presentation: () => boolean;
  setPresentation: (active: boolean) => void;
}>();

function SavedSeriesPicker(props: { selection: SeriesSelection }) {
  const [open, setOpen] = createSignal(false);
  const hasSaved = () => props.selection.saved().length > 0;
  const matchup = (series: SeriesSummary) => series.teams.map(props.selection.teamName).join(" vs ");
  return <div class="rail-selection">
    <Show when={props.selection.series()} fallback={
      <Switch fallback={<p class="rail-empty">No series selected.</p>}>
        <Match when={props.selection.status() === "loading"}><p class="rail-empty" role="status">Finding a saved series…</p></Match>
        <Match when={props.selection.status() === "error"}>
          <p class="rail-empty" role="alert">Could not check saved series.</p>
          <Button class="button" onClick={props.selection.refresh}>Retry series selection</Button>
        </Match>
      </Switch>
    }>{(series) => <p class="rail-selected"><strong>{matchup(series())}</strong><span>Bo{series().format} · #{series().seriesId}</span></p>}</Show>
    <Show when={hasSaved()} fallback={<Show when={props.selection.status() === "ready"}>
      <p class="rail-empty">No saved series yet. <a href="#/draft">Set up a series in Draft Room</a>.</p>
    </Show>}>
      <Dialog open={open()} onOpenChange={setOpen}>
        <DialogTrigger class="button rail-picker">Choose working series</DialogTrigger>
        <DialogBackdrop class="palette-backdrop" />
        <DialogContent class="palette-dialog series-dialog">
          <div class="palette-heading">
            <DialogTitle>Series picker</DialogTitle>
            <DialogClose class="button">Close</DialogClose>
          </div>
          <DialogDescription class="palette-note">Use a saved series in Draft Room, Player Brief, and Plans &amp; Pools.</DialogDescription>
          <ul class="series-choices">
            <For each={props.selection.saved()}>{(series) => <li>
              <Button class="button" aria-current={props.selection.seriesId() === series.seriesId ? "true" : undefined}
                onClick={() => { if (props.selection.chooseSeries(series.seriesId)) setOpen(false); }}>
                Use {matchup(series)} · Bo{series.format} · #{series.seriesId}
              </Button>
            </li>}</For>
          </ul>
        </DialogContent>
      </Dialog>
    </Show>
  </div>;
}

function ReportScreen(props: { route: "/scouting" | "/league" }) {
  const location = useLocation();
  const navigate = useNavigate();
  const scope = () => reportScope(location.search);
  const question = () => reportQuestion(props.route, location.search);
  const dismiss = () => {
    document.getElementById("main-content")?.focus({ preventScroll: true });
    navigate(screenTarget(props.route, new URLSearchParams(scope())), { resolve: false, replace: true, scroll: false });
  };
  const Report = props.route === "/scouting" ? Scouting : League;
  return (
    <Show when={scope() || "?"} keyed>{(search) => (
      <Report search={search} evidence={(report, catalog) => <>
        <ReportEvidence question={question()} report={report} catalog={catalog} dismiss={dismiss} />
        <CommandEvidenceCitation question={question()} report={report} />
      </>} />
    )}</Show>
  );
}

function RouteContent(props: { path: ScreenPath }) {
  const { model, presentation, setPresentation } = useContext(ShellContext);
  const location = useLocation();
  switch (props.path) {
    case "/draft": return <DraftRoom selection={model.selection} onSeriesCreated={model.onSeriesCreated} />;
    case "/brief": return <Brief selection={model.selection} presentation={presentation()} setPresentation={setPresentation} />;
    case "/compare": return <Compare search={location.search} />;
    case "/plans": return <Plans selection={model.selection} />;
    case "/scouting":
    case "/league": return <ReportScreen route={props.path} />;
    case "/features": return <FeatureMap />;
  }
}

function RouteBoundary(props: { path: ScreenPath }) {
  const alternate = props.path === defaultScreen ? "/league" : defaultScreen;
  return <Errored fallback={(_error) => <>
    <h1 class="page-title">{screens[props.path].title}</h1>
    <ErrorState title="This screen stopped working" description="Open another screen and return to try again." />
    <p class="page-subtitle"><a href={`#${alternate}`}>Go to {screens[alternate].title}</a></p>
  </>}>
    <RouteContent path={props.path} />
  </Errored>;
}

function Screen() {
  const { route } = useContext(ShellContext);
  return <Show when={route()} keyed fallback={<>
    <h1 class="page-title">Page not found</h1>
    <p class="page-subtitle"><a href={`#${defaultScreen}`}>Go to {screens[defaultScreen].title}</a></p>
  </>}>
    {(path) => <RouteBoundary path={path} />}
  </Show>;
}

const Router = createRouter({
  history: hashHistory(),
  explicitLinks: true,
  routes: [{ path: "*screen", component: Screen }],
});

const sessionReloadKey = "riftSessionReloaded";

function SessionEnded() {
  let heading!: HTMLHeadingElement;
  createEffect(() => 0, () => heading.focus());
  return <main class="main-content">
    <div class="state-panel">
      <h1 class="page-title" ref={heading} tabindex={-1}>Your session has ended</h1>
      <p>Reload this page to sign in again.</p>
      <div class="state-actions"><Button class="button" onClick={reloadDocument}>Reload page</Button></div>
    </div>
  </main>;
}

export function App(props: { demoFeatures?: boolean }) {
  const [sessionEnded, setSessionEnded] = createSignal(false);
  let leaving = false;
  const endSession = (userInitiated: boolean) => {
    if (leaving) return;
    leaving = true;
    setSessionEnded(true);
    if (userInitiated) {
      reloadDocument();
      return;
    }
    // Keep the latch on this history entry across a full reload, without changing the URL.
    if (window.history.state?.[sessionReloadKey]) return;
    try {
      window.history.replaceState({ ...window.history.state, [sessionReloadKey]: true }, "");
    } catch {
      return; // If the latch cannot persist, leave reload to the user.
    }
    reloadDocument();
  };
  createEffect(() => 0, () => {
    const lost = () => endSession(false);
    window.addEventListener(sessionLostEvent, lost);
    return () => window.removeEventListener(sessionLostEvent, lost);
  });
  return <Show when={!sessionEnded()} fallback={<SessionEnded />}>
    <ConsoleRoutes demoFeatures={props.demoFeatures} onLogout={() => endSession(true)} />
  </Show>;
}

function ConsoleRoutes(props: { demoFeatures?: boolean; onLogout: () => void }) {
  const demoFeatures = () => props.demoFeatures ?? (import.meta.env.VITE_DEMO_FEATURES === "true");
  return (
    <Router>{(router) => {
      const location = useLocation();
      const route = createMemo(() => screenPath(location.pathname, demoFeatures()));
      const inSeries = createMemo(() => seriesScreen(route()));
      const model = createSeriesSelection(inSeries, () => inSeries() === "/plans"
        ? new URLSearchParams(location.search).get("seriesId") : null);
      const [tv, setTv] = createSignal(false);
      createEffect(route, (path) => { if (path !== "/brief") setTv(false); });
      const presentation = () => route() === "/brief" && tv();
      return <ShellContext value={{ route, model, presentation, setPresentation: (active) => {
        if (route() === "/brief") setTv(active);
      } }}>
        <AppShell route={route()} demoFeatures={demoFeatures()} presentation={presentation()}
          series={inSeries() ? <SavedSeriesPicker selection={model.selection} /> : undefined}
          headerActions={<CommandPalette demoFeatures={demoFeatures()} />}
          onLogout={props.onLogout}>
          {router.children}
        </AppShell>
      </ShellContext>;
    }}</Router>
  );
}
