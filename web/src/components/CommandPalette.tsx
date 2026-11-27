import { useLocation, useNavigate } from "@solidjs/router";
import { createEffect, createMemo, createSignal, For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { Command, CommandEmpty, CommandGroup, CommandGroupLabel, CommandInput, CommandItem, CommandList } from "@ui-sdk/solid/command";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogDescription, DialogShortcut, DialogTitle, DialogTrigger } from "@ui-sdk/solid/dialog";
import { apiJson } from "../api";
import type { Catalog, LeagueReport, MacroReport } from "../features/reports/contracts";
import { evidenceQuestions, reportScope, screenLinks, screenPath, screens, screenTarget, type EvidenceQuestion } from "../routes";
import { Icon } from "./Icon";

type Action = { id: string; label: string; target: string; keywords?: string[] };
function navigation(demoFeatures?: boolean): Action[] {
  return screenLinks(demoFeatures).map((path) => ({
    id: path, label: `Open ${screens[path].title}`, target: path, keywords: [screens[path].short],
  }));
}

export function CommandEvidenceCitation(props: { question?: EvidenceQuestion; report: LeagueReport | MacroReport }) {
  const sample = () => {
    const { report, question } = props;
    if (question !== "gold-at-10" || !("snapshots" in report) || !report.cohort.games) return;
    const gold = report.snapshots.find(({ minute }) => minute === 10)?.goldDiff;
    if (gold) return { n: gold.n, N: report.cohort.games };
  };
  return <Show when={sample()}>{(count) => <p class="report-note palette-citation">
    Oracle’s Elixir · Gold at 10 minutes: {count().n} of {count().N} cohort games measured.
  </p>}</Show>;
}

function catalogActions(catalog: Catalog): Action[] {
  return [
    ...(catalog.teams ?? []).map((team) => ({
      id: `team:${team.key}`, label: `Scout ${team.name}`,
      keywords: [team.key], target: screenTarget("/scouting", { teamKey: team.key }),
    })),
    ...(catalog.stages ?? []).map((stage) => ({
      id: `stage:${stage.key}`, label: `View ${stage.name} (${stage.season})`,
      keywords: [stage.key], target: screenTarget("/league", { stage: stage.key }),
    })),
    ...catalog.patches.map((patch) => ({
      id: `patch:${patch}`, label: `View patch ${patch}`, target: screenTarget("/league", { patch }),
    })),
  ];
}

function Actions(props: { title: string; items: Action[] }) {
  return (
    <CommandGroup>
      <CommandGroupLabel class="palette-group-label">{props.title}</CommandGroupLabel>
      <For each={props.items}>{(action) => (
        <CommandItem class="palette-item" value={action.id} label={action.label} keywords={action.keywords}>
          {action.label}
        </CommandItem>
      )}</For>
    </CommandGroup>
  );
}

export function CommandPalette(props: { demoFeatures?: boolean }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = createSignal(false);
  const [query, setQuery] = createSignal("");
  const [attempt, setAttempt] = createSignal(0);
  const [catalog, setCatalog] = createSignal<Catalog>();
  const [failed, setFailed] = createSignal(false);
  const searching = () => query().trim().length > 0;
  const showCatalog = createMemo(() => open() && searching());
  const [navigating, setNavigating] = createSignal(false);

  createEffect(() => [showCatalog(), catalog(), attempt()] as const, ([active, loaded]) => {
    if (!active || loaded) return;
    const controller = new AbortController();
    setFailed(false);
    void apiJson<Catalog>("/api/v1/catalog", { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setCatalog(result);
    }, () => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  });

  const destinations = createMemo(() => navigation(props.demoFeatures));
  const questions = createMemo(() => Object.entries(evidenceQuestions).map(([key, question]): Action => {
    const params = new URLSearchParams(screenPath(location.pathname, props.demoFeatures) === question.screen ? reportScope(location.search) : "");
    params.set("question", key);
    return { id: key, label: question.title, target: screenTarget(question.screen, params), keywords: [...question.keywords] };
  }));
  const results = createMemo(() => {
    const data = catalog();
    return showCatalog() && data ? catalogActions(data) : [];
  });
  const run = (value: string) => {
    const action = [...destinations(), ...questions(), ...results()].find(({ id }) => id === value);
    if (!action) return;
    setNavigating(true);
    setOpen(false);
    navigate(action.target, { resolve: false });
  };

  return (
    <Dialog open={open()} onOpenChange={(next) => {
      if (next) {
        setNavigating(false);
        setQuery("");
      }
      setOpen(next);
    }}>
      <DialogTrigger class="button palette-trigger" shortcut="mod+k">
        <Icon name="search" /> Search <DialogShortcut class="palette-keys" />
      </DialogTrigger>
      <DialogBackdrop class="palette-backdrop" />
      <DialogContent class="palette-dialog" initialFocus='[data-slot="command-input"]'
        finalFocus={navigating() ? "#main-content" : "trigger"}>
        <Command query={query()} onQueryChange={setQuery} filter="contains" onAction={run}
          announcement={(change) => change.type === "results" && catalog()
            ? `${change.count} matching ${change.count === 1 ? "command" : "commands"}` : null}>
          <div class="palette-heading">
            <DialogTitle>Command palette</DialogTitle>
            <DialogClose class="icon-button" aria-label="Close command palette"><Icon name="close" /></DialogClose>
          </div>
          <DialogDescription class="palette-note">Go to a screen, find a team, stage or patch, or ask a report question answered from the selected data.</DialogDescription>
          <CommandInput class="palette-input" aria-label="Search commands" placeholder="Search teams, screens or questions…" />
          <Show when={showCatalog() && !catalog()} fallback={
            <CommandEmpty class="palette-note">No matching screens, questions, teams, stages or patches.</CommandEmpty>
          }>
            <Show when={failed()} fallback={<p class="palette-note" role="status">Loading teams, stages and patches…</p>}>
              <p class="palette-note" role="alert">Unable to load teams, stages and patches. Screen and question commands are still available.</p>
              <Button class="button palette-retry" onClick={() => setAttempt((n) => n + 1)}>Retry catalog search</Button>
            </Show>
          </Show>
          <CommandList class="palette-list">
            <Actions title="Ask" items={questions()} />
            <Actions title="Go to" items={destinations()} />
            <Show when={results().length}><Actions title="Actions" items={results()} /></Show>
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
