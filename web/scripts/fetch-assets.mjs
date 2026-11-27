import { lstat, mkdir, mkdtemp, realpath, rename, rm, writeFile } from "node:fs/promises";
import { dirname, extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const dataDragonVersion = "16.23.1";
const dataDragon = `https://ddragon.leagueoflegends.com/cdn/${dataDragonVersion}/`;
const communityDragon = "https://raw.communitydragon.org/16.23/plugins/";
const gameData = `${communityDragon}rcp-be-lol-game-data/global/default/`;
const staticAssets = `${communityDragon}rcp-fe-lol-static-assets/global/default/`;
const esports = "https://static.lolesports.com/";
const catalogFile = "champions/champion.json";

// Logo URLs are published in https://lolesports.com/en-US/leagues/lck.
const logos = {
  "brand/lck-logo.png": "leagues/lck-color-on-black.png",
  "brand/cloud9.png": "teams/1736924120254_C9Kia_IconBlue_Transparent_2000x2000.png",
  "teams/t1.png": "teams/1726801573959_539px-T1_2019_full_allmode.png",
  "teams/gen.png": "teams/1773829250929_GENGLOGO_GOLD.png",
  "teams/hle.png": "teams/1631819564399_hle-2021-worlds.png",
  "teams/dk.png": "teams/1673260049703_DPlusKIALOGO11.png",
  "teams/kt.png": "teams/kt_darkbackground.png",
  "teams/bfx.png": "teams/1734691810721_BFXfullcolorfordarkbg.png",
  "teams/ns.png": "teams/NSFullonDark.png",
  "teams/bro.png": "teams/1716454325887_Nowyprojekt.png",
  "teams/krx.png": "teams/1774247803537_horizontal_EN_Wh.png",
  "teams/dns.webp": "teams/1767340467921_DN_SOOPerslogo_profile.webp",
};

const splashIds = [
  "Azir", "Orianna", "Taliyah", "Rumble", "KSante", "Renekton", "Vi", "Sejuani", "XinZhao",
  "Kalista", "Varus", "Ezreal", "Rell", "Nautilus", "Alistar", "Rakan", "Jayce", "Yone",
  "Ahri", "Corki", "Aphelios", "Poppy", "Skarner",
];
const fixedAssets = [
  ...Object.entries(logos).map(([file, path]) => [file, esports + path]),
  ["map/summoners-rift.png", `${dataDragon}img/map/map11.png`],
  ...["top", "jungle", "middle", "bottom", "utility"].map((role) =>
    [`roles/${role}.svg`, `${staticAssets}svg/position-${role}.svg`]),
  ...splashIds.map((id) => {
    const folder = id.toLowerCase();
    const name = id === "XinZhao" ? "xinzhaorework" : folder;
    return [`champions/splash/${id}.jpg`, `${gameData}assets/characters/${folder}/skins/base/images/${name}_splash_uncentered_0.jpg`];
  }),
];

const pngSignature = Buffer.from("89504e470d0a1a0a", "hex");
const jpegSignature = Buffer.from("ffd8ff", "hex");
const formats = {
  ".json": ["application/json", (bytes) => bytes.length > 0],
  ".png": ["image/png", (bytes) => bytes.subarray(0, 8).equals(pngSignature)],
  ".jpg": ["image/jpeg", (bytes) => bytes.subarray(0, 3).equals(jpegSignature)],
  ".webp": ["image/webp", (bytes) => bytes.toString("ascii", 0, 4) === "RIFF" && bytes.toString("ascii", 8, 12) === "WEBP"],
  ".svg": ["image/svg+xml", (bytes) => /^\s*(?:<\?xml\b[^?]*\?>\s*)?<svg[\s>]/.test(bytes.toString("utf8"))],
};

async function download(file, url) {
  const [expectedType, matches] = formats[extname(file)];
  try {
    const response = await fetch(url, {
      method: "GET", redirect: "error", credentials: "omit", signal: AbortSignal.timeout(20_000),
    });
    if (response.status !== 200) throw new Error(`HTTP ${response.status}`);
    const type = response.headers.get("content-type")?.split(";")[0].trim();
    if (type !== expectedType && !(file in logos && /^(?:binary|application)\/octet-stream$/.test(type))) {
      throw new Error(`expected ${expectedType}, received ${type ?? "no content type"}`);
    }
    const bytes = Buffer.from(await response.arrayBuffer());
    if (!matches(bytes)) throw new Error(`invalid ${expectedType} payload`);
    return bytes;
  } catch (error) {
    throw new Error(`${file} (${url}): ${error.message}`);
  }
}

function championIds(bytes, url) {
  const invalid = new Error(`${catalogFile} (${url}): invalid Data Dragon ${dataDragonVersion} champion catalog`);
  let catalog;
  try {
    catalog = JSON.parse(bytes.toString("utf8"));
  } catch {
    throw invalid;
  }
  const champions = Object.entries(catalog?.data ?? {});
  const keys = new Set();
  if (catalog?.type !== "champion" || catalog.version !== dataDragonVersion || !champions.length) throw invalid;
  for (const [id, champion] of champions) {
    if (!/^[A-Za-z][A-Za-z0-9]*$/.test(id) || champion?.id !== id || champion.image?.full !== `${id}.png` ||
        typeof champion.key !== "string" || !/^[1-9]\d*$/.test(champion.key) || keys.has(champion.key)) throw invalid;
    keys.add(champion.key);
  }
  return champions.map(([id]) => id);
}

async function outputDirectory(root, relative) {
  for (const part of relative.split("/")) {
    root = join(root, part);
    await mkdir(root).catch((error) => { if (error.code !== "EEXIST") throw error; });
    if (!(await lstat(root)).isDirectory()) throw new Error(`Expected a real directory: ${root}`);
  }
  return root;
}

async function publish(output, files) {
  const web = await realpath(fileURLToPath(new URL("../", import.meta.url)));
  const destination = await outputDirectory(web, `${output}/assets`);
  const outputs = [];
  for (const [file] of files) {
    await outputDirectory(destination, dirname(file));
    const path = join(destination, file);
    const existing = await lstat(path).catch((error) => { if (error.code !== "ENOENT") throw error; });
    if (existing && !existing.isFile()) throw new Error(`Expected a regular file: ${path}`);
    outputs.push(path);
  }
  const stage = await mkdtemp(join(destination, ".fetch-"));
  try {
    for (const [index, [, bytes]] of files.entries()) await writeFile(join(stage, `${index}`), bytes);
    for (const [index, path] of outputs.entries()) await rename(join(stage, `${index}`), path);
  } finally {
    await rm(stage, { recursive: true });
  }
}

async function fetchAssets(output) {
  const catalogUrl = `${dataDragon}data/en_US/champion.json`;
  const catalog = await download(catalogFile, catalogUrl);
  const assets = [
    ...fixedAssets,
    ...championIds(catalog, catalogUrl).map((id) => [`champions/icons/${id}.png`, `${dataDragon}img/champion/${id}.png`]),
  ];
  const files = [[catalogFile, catalog]];
  for (let i = 0; i < assets.length; i += 8) {
    files.push(...await Promise.all(assets.slice(i, i + 8).map(async ([file, url]) => [file, await download(file, url)])));
  }
  await publish(output, files);
  console.log(`Fetched ${files.length} assets to web/${output}/assets (Data Dragon ${dataDragonVersion}, CommunityDragon 16.23).`);
}

const args = process.argv.slice(2);
if (args.length && (args.length !== 1 || args[0] !== "--dist")) {
  console.error("Usage: node web/scripts/fetch-assets.mjs [--dist]");
  process.exitCode = 1;
} else {
  try {
    await fetchAssets(args.length ? "dist" : "public");
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
