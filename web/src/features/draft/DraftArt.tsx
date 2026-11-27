import { createSignal, Show } from "solid-js";
import type { Catalog, Role } from "../reports/contracts";

const assets = `${import.meta.env.BASE_URL}assets/`;
const teamFiles = {
  t1: "t1.png", geng: "gen.png", gen: "gen.png", hanwhalifeesports: "hle.png", hle: "hle.png",
  dpluskia: "dk.png", dk: "dk.png", ktrolster: "kt.png", kt: "kt.png", bnkfearx: "bfx.png", bfx: "bfx.png",
  nongshimredforce: "ns.png", ns: "ns.png", hanjinbrion: "bro.png", brion: "bro.png", bro: "bro.png",
  dnsoopers: "dns.webp", dnfreecs: "dns.webp", dns: "dns.webp", kiwoomdrx: "krx.png", drx: "krx.png", krx: "krx.png",
};
const normalize = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, "");

export function teamLabel(catalog: Catalog | undefined, key: string) {
  return catalog?.teams?.find((team) => team.key === key)?.name ?? key;
}

const splashFiles = new Set([
  "Azir", "Orianna", "Taliyah", "Rumble", "KSante", "Renekton", "Vi", "Sejuani", "XinZhao",
  "Kalista", "Varus", "Ezreal", "Rell", "Nautilus", "Alistar", "Rakan", "Jayce", "Yone",
  "Ahri", "Corki", "Aphelios", "Poppy", "Skarner",
]);

export type ChampionAsset = { file: string; splash?: string; tags: string[] };
export type ChampionAssets = ReadonlyMap<number, ChampionAsset>;

export async function loadChampionAssets(signal: AbortSignal): Promise<ChampionAssets> {
  const response = await fetch(`${assets}champions/champion.json`, { signal });
  if (!response.ok) throw new Error("Champion art unavailable");
  const { data } = await response.json() as { data?: Record<string, { key: string; image?: { full: string }; tags?: string[] }> };
  const catalog = new Map<number, ChampionAsset>();
  for (const champion of Object.values(data ?? {})) {
    const file = champion.image?.full;
    const id = Number(champion.key);
    if (!Number.isSafeInteger(id) || id <= 0 || !file || !/^[A-Za-z][A-Za-z0-9]*\.png$/.test(file)) continue;
    const name = file.slice(0, -4);
    catalog.set(id, { file, splash: splashFiles.has(name) ? `${name}.jpg` : undefined, tags: champion.tags ?? [] });
  }
  return catalog;
}

export function ChampionArt(props: { file?: string; name: string }) {
  return <span class="draft-champion-art" aria-hidden="true">
    <Show when={props.file} keyed fallback={<span>{props.name.slice(0, 2)}</span>}>
      {(file) => <Art path={`champions/icons/${file}`} fallback={props.name.slice(0, 2)} />}
    </Show>
  </span>;
}

export function PickBackdrop(props: { asset?: ChampionAsset }) {
  const path = () => props.asset?.splash ? `champions/splash/${props.asset.splash}` : props.asset ? `champions/icons/${props.asset.file}` : undefined;
  return <Show when={path()} keyed>{(file) => <span aria-hidden="true" class="draft-pick-backdrop" data-icon={!props.asset?.splash || undefined}>
    <img src={`${assets}${file}`} alt="" loading="lazy" onError={(event) => { event.currentTarget.hidden = true; }} />
  </span>}</Show>;
}

export function TeamArt(props: { name: string; teamKey: string }) {
  const file = () => teamFiles[normalize(props.teamKey) as keyof typeof teamFiles] ?? teamFiles[normalize(props.name) as keyof typeof teamFiles];
  return <span class="draft-team-art" aria-hidden="true">
    <Show when={file()} keyed fallback={<span>{props.name.slice(0, 2)}</span>}>
      {(file) => <Art path={`teams/${file}`} fallback={props.name.slice(0, 2)} />}
    </Show>
  </span>;
}

function Art(props: { path: string; fallback: string }) {
  const [missing, setMissing] = createSignal(false);
  return <Show when={!missing()} fallback={<span>{props.fallback}</span>}>
    <img src={`${assets}${props.path}`} alt="" loading="lazy" onError={() => setMissing(true)} />
  </Show>;
}

const roleFiles: Record<Role, string> = { top: "top", jungle: "jungle", mid: "middle", bot: "bottom", support: "utility" };

export function RoleIcon(props: { role: Role }) {
  return <Show when={props.role} keyed>{(role) => <img class="draft-role-icon" alt=""
    src={`${assets}roles/${roleFiles[role]}.svg`} onError={(event) => { event.currentTarget.hidden = true; }} />}</Show>;
}
