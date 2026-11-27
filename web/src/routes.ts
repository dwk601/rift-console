export const screens = {
  "/draft": { title: "Draft Room", short: "Draft", icon: "draft" },
  "/brief": { title: "Player Brief", short: "Brief", icon: "plans" },
  "/scouting": { title: "Scouting", short: "Scouting", icon: "scouting" },
  "/compare": { title: "Head to Head", short: "Compare", icon: "draft" },
  "/plans": { title: "Plans & Pools", short: "Plans", icon: "plans" },
  "/league": { title: "League Overview", short: "League", icon: "league" },
  "/features": { title: "Feature Map", short: "Features", icon: "scouting" },
} as const;

export type ScreenPath = keyof typeof screens;
export type SeriesScreenPath = "/draft" | "/brief" | "/plans";
export const defaultScreen = "/draft";

const paths = Object.keys(screens) as ScreenPath[];
export const screenLinks = (demoFeatures = false) => paths.filter((path) => demoFeatures || path !== "/features");

export function seriesScreen(path?: ScreenPath): SeriesScreenPath | undefined {
  return path === "/draft" || path === "/brief" || path === "/plans" ? path : undefined;
}

export const evidenceQuestions = {
  "gold-at-10": { screen: "/scouting", title: "What was the average gold difference at 10 minutes?", keywords: ["scouting", "gold lead", "snapshot"] },
  "map-coverage": { screen: "/scouting", title: "How many games have map event data?", keywords: ["scouting", "coverage", "objectives", "GRID"] },
  "complete-series": { screen: "/league", title: "How many complete series are in this cohort?", keywords: ["league", "match results", "records"] },
  "top-picks": { screen: "/league", title: "Which champions were picked most in top lane?", keywords: ["league", "meta", "draft", "pick rate"] },
} as const;

export type EvidenceQuestion = keyof typeof evidenceQuestions;

export function reportScope(search: string): string {
  const params = new URLSearchParams(search);
  params.delete("question");
  return params.toString();
}

export function reportQuestion(path: ScreenPath, search: string): EvidenceQuestion | undefined {
  const key = new URLSearchParams(search).get("question") as EvidenceQuestion | null;
  return key && Object.hasOwn(evidenceQuestions, key) && evidenceQuestions[key].screen === path ? key : undefined;
}

export function screenTarget(path: ScreenPath, params: Record<string, string> | URLSearchParams = {}): string {
  const query = new URLSearchParams(params).toString();
  return query ? `${path}?${query}` : path;
}

export function screenPath(pathname: string, demoFeatures = false): ScreenPath | undefined {
  const path = pathname.replace(/\/+$/, "") || defaultScreen;
  if (path === "/features" && !demoFeatures) return undefined;
  return Object.hasOwn(screens, path) ? (path as ScreenPath) : undefined;
}
