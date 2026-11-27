import { For } from "solid-js";
import { screens, screenTarget, type ScreenPath } from "../../routes";
import "./feature-map.css";

const stops = [
  { path: "/draft", guide: "Set up or resume a series. Follow the current pick or ban, or try What-if without saving changes." },
  { path: "/brief", guide: "Use a saved series to review lane opponents, recorded bans and the available champion pool. Toggle TV mode to present it." },
  { path: "/scouting", guide: "Choose a team to see game snapshots, player results and available event coverage. Copy a proposal to use in Plans & Pools." },
  { path: "/compare", guide: "Choose two LCK teams and a shared window. Compare their form against all opponents, not just games against each other." },
  { path: "/plans", guide: "Use the working series to prepare per-game picks, bans and a win condition. Manage team and role tiers separately." },
  { path: "/league", guide: "Filter results and draft trends by stage or patch. Use Search to ask a question about the selected report." },
] satisfies { path: Exclude<ScreenPath, "/features">; guide: string }[];

export function FeatureMap() {
  return <div class="feature-map">
    <header>
      <h1 class="page-title">Feature Map</h1>
      <p class="page-subtitle">A guided tour of Rift Console. Each stop opens the working screen; reports depend on the available data.</p>
    </header>
    <ol class="feature-stops">
      <For each={stops}>{({ path, guide }, index) => <li class="feature-stop">
        <span class="feature-stop-number mono" aria-hidden="true">{String(index() + 1).padStart(2, "0")}</span>
        <h2><a href={`#${screenTarget(path)}`}>{screens[path].title}</a></h2>
        <p>{guide}</p>
      </li>}</For>
    </ol>
  </div>;
}
