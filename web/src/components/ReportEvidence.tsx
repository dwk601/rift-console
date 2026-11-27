import { For, Show } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import { evidenceQuestions, type EvidenceQuestion } from "../routes";
import type { Catalog, LeagueReport, MacroReport } from "../features/reports/contracts";
import { teamLabel } from "../features/reports/ReportControls";
import { EvidenceBadge, type EvidenceSample } from "./EvidenceBadge";
import { Icon } from "./Icon";

type Badge = { label: string; sample: EvidenceSample | null; championId?: number };
type Evidence = { text: string; source: string; note?: string; badges: Badge[] };
const signed = new Intl.NumberFormat("en", { signDisplay: "exceptZero", maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const noGames = "No games match the selected filters.";

function gameCoverage(numerator: number, denominator: number): EvidenceSample {
  return { numerator, denominator, unit: "cohort games", sampleSize: "numerator" };
}

function scoutingAnswer(question: EvidenceQuestion, report: MacroReport, catalog: Catalog): Evidence | undefined {
  if (question === "map-coverage") {
    const coverage = report.gridCoverage;
    const measured = coverage?.measuredGames;
    const total = coverage?.cohortGames;
    return { source: "Scouting · GRID event coverage",
      badges: [{ label: "Map event coverage", sample: measured != null && total != null ? gameCoverage(measured, total) : null }],
      text: report.cohort.games === 0 ? noGames : measured == null || total == null
        ? "Event-level data is unavailable for this cohort."
        : `${measured} of ${total} games have usable event coverage.${measured === 0 ? " Event-level data is unavailable for this cohort." : ""}` };
  }
  if (question === "gold-at-10") {
    const gold = report.snapshots.find(({ minute }) => minute === 10)?.goldDiff;
    const value = gold?.value;
    const n = gold?.n;
    const measured = value != null && n != null && n > 0;
    const coverage = report.oeCoverage;
    return { source: "Scouting · Oracle’s Elixir snapshots",
      note: coverage?.measuredGames > 0 ? ` (${coverage.measuredGames} of ${coverage.cohortGames} games measured)` : undefined,
      badges: [{ label: "Gold difference at 10 minutes", sample: measured || n === 0 ? gameCoverage(n, report.cohort.games) : null }],
      text: report.cohort.games === 0 ? noGames : measured
        ? `${teamLabel(catalog, report.cohort.filters.teamKey)} averaged ${signed.format(value)} gold versus its opponents at 10 minutes (n = ${n}).`
        : "The 10-minute gold difference was not measured for this cohort." };
  }
}

function leagueAnswer(question: EvidenceQuestion, report: LeagueReport, catalog: Catalog): Evidence | undefined {
  if (question === "complete-series") {
    const gamesBySeries = new Map(report.series?.map(({ matchId, gamesWon, gamesLost }) => [matchId, gamesWon + gamesLost]));
    const count = gamesBySeries.size;
    const coveredGames = Array.from(gamesBySeries.values()).reduce((total, games) => total + games, 0);
    return { source: "League Overview · Complete series results",
      badges: [{ label: "Games in complete series", sample: report.series ? gameCoverage(coveredGames, report.cohort.games) : null }],
      text: report.cohort.games === 0 ? noGames :
        `${count} complete ${count === 1 ? "series" : "series results"} in the ${report.cohort.games}-game cohort. A series counts only if all its games are in the cohort and it has a decided result.` };
  }
  if (question === "top-picks") {
    const picks = report.draft.rolePicks.filter(({ role, picks }) => role === "top" && picks.n > 0 && picks.N > 0);
    const max = picks.reduce((count, pick) => Math.max(count, pick.picks.n), 0);
    const names = new Map(catalog.champions?.map(({ id, name }) => [id, name]));
    const leaders = picks.filter(({ picks }) => picks.n === max).sort((a, b) => a.championId - b.championId);
    const badges = leaders.map(({ championId, picks: { n, N } }) => ({
      championId, label: names.get(championId) ?? `Champion ${championId}`,
      sample: { numerator: n, denominator: N, unit: "recorded top picks", sampleSize: "denominator" } satisfies EvidenceSample,
    }));
    const descriptions = badges.map(({ label, sample: { numerator, denominator, unit } }) =>
      `${label} (${numerator} of ${denominator} ${unit}, ${percent.format(numerator / denominator)})`);
    return { source: "League Overview · Leaguepedia draft frequencies · Current cohort only",
      badges: report.cohort.games > 0 && badges.length > 0 ? badges : [{ label: "Top pick frequency", sample: null }],
      text: report.cohort.games === 0 ? noGames : leaders.length === 0 ? "No top-lane picks were recorded in this cohort." :
        `${leaders.length > 1 ? "Tied for most picked" : "Most picked"}: ${descriptions.join("; ")}.` };
  }
}

export function ReportEvidence(props: {
  question?: EvidenceQuestion;
  catalog: Catalog;
  report: MacroReport | LeagueReport;
  dismiss: () => void;
}) {
  const answer = () => {
    const question = props.question;
    const report = props.report;
    if (!question) return;
    return "snapshots" in report ? scoutingAnswer(question, report, props.catalog) : leagueAnswer(question, report, props.catalog);
  };
  return (
    <Show when={answer()}>{(evidence) => (
      <section class="report-panel evidence-panel" aria-label="Report evidence">
        <header class="report-panel-head">
          <h2>{evidenceQuestions[props.question!].title}</h2>
          <Button class="icon-button" onClick={props.dismiss} aria-label="Dismiss report question"><Icon name="close" /></Button>
        </header>
        <p class="evidence-answer" role="status">{evidence().text}</p>
        <div class="report-note evidence-source">
          <For each={evidence().badges} keyed={(badge) => badge.championId ?? badge.label}>{(badge) => (
            <EvidenceBadge label={badge().label} source={evidence().source} sample={badge().sample} showLabel={badge().championId !== undefined} />
          )}</For>
          <span>Source: {evidence().source}{evidence().note}</span>
        </div>
      </section>
    )}</Show>
  );
}
