import { createMemo, For, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import { EmptyState, Read } from "../../components/RequestStates";
import { Panel, ReportControls, createReportFilters, teamLabel } from "./ReportControls";
import type { Catalog, Filters, Role, RosterReport } from "./contracts";
import "./reports.css";

const apiRoot = "/api/v1";
type ReportPath = `${typeof apiRoot}/${"catalog" | "macro" | "league" | "rosters"}${string}`;

export const roles: Role[] = ["top", "jungle", "mid", "bot", "support"];
export const roleNames: Record<Role, string> = { top: "Top", jungle: "Jungle", mid: "Mid", bot: "Bot", support: "Support" };

export function reportPath(endpoint: "macro" | "league" | "rosters", filters: Filters, comparePatch?: string): ReportPath {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) if (value) query.set(name, String(value));
  if (endpoint === "league" && comparePatch) query.set("comparePatch", comparePatch);
  return `${apiRoot}/${endpoint}?${query}`;
}

export function ReportRequest<T>(props: {
  path: ReportPath;
  label: string;
  children: (data: T) => JSX.Element;
}) {
  return <Read<T> {...props} truthyOnly />;
}

export function ReportPage(props: {
  title: string;
  subtitle: string;
  scouting?: boolean;
  search?: string;
  children: (catalog: Catalog, state: ReturnType<typeof createReportFilters>) => JSX.Element;
}) {
  return (
    <div class="report-page">
      <header class="report-heading">
        <h1 class="page-title">{props.title}</h1>
        <p class="page-subtitle">{props.subtitle}</p>
      </header>
      <ReportRequest<Catalog> path={`${apiRoot}/catalog`} label="report catalog">
        {(catalog) => {
          const state = createReportFilters(catalog, !!props.scouting, props.search);
          return <>
            <ReportControls catalog={catalog} scouting={props.scouting} state={state} />
            <Show when={!props.scouting || state.filters().teamKey}
              fallback={<EmptyState title="Choose a team to scout" description="Select a team to see its sampled games." />}>
              {props.children(catalog, state)}
            </Show>
          </>;
        }}
      </ReportRequest>
    </div>
  );
}

export function RosterPanel(props: { catalog: Catalog; filters: Filters }) {
  return (
    <Panel title="Observed rosters" note="Role appearances · game participant records">
      <ReportRequest<RosterReport> path={reportPath("rosters", props.filters)} label="observed rosters">
        {(report) => <Show when={report.roles.length} fallback={<p class="report-note">No role appearances recorded for this cohort.</p>}>
          <RosterTable roles={report.roles} catalog={props.catalog} />
        </Show>}
      </ReportRequest>
    </Panel>
  );
}

export function RosterTable(props: { catalog: Catalog; roles: RosterReport["roles"]; renderRole?: (role: Role) => JSX.Element }) {
  const grouped = createMemo(() => {
    const byTeam = new Map<string, RosterReport["roles"]>();
    for (const entry of props.roles) {
      const observed = byTeam.get(entry.teamKey) ?? [];
      observed.push(entry);
      byTeam.set(entry.teamKey, observed);
    }
    return Array.from(byTeam, ([key, entries]) => ({ key, entries: entries.sort((a, b) => roles.indexOf(a.role) - roles.indexOf(b.role)) }));
  });
  return (
    <div class="report-rosters">
      <For each={grouped()}>{(team) => (
        <table class="report-table">
          <caption>{teamLabel(props.catalog, team.key)}</caption>
          <thead><tr><th scope="col">Role</th><th scope="col">Handle</th><th scope="col" class="report-num">Games</th></tr></thead>
          <tbody>
            <For each={team.entries}>{(entry) => (
              <tr><td>{props.renderRole ? props.renderRole(entry.role) : roleNames[entry.role]}</td><th scope="row">{entry.handle}</th><td class="report-num mono">{entry.games}</td></tr>
            )}</For>
          </tbody>
        </table>
      )}</For>
    </div>
  );
}