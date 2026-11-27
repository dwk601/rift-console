import { copyFile, lstat, mkdir, readFile, realpath } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { constants } from "node:fs";

const fixedFiles = [
  "brand/lck-logo.png", "brand/cloud9.png", "map/summoners-rift.png", "champions/champion.json",
  ...["t1", "gen", "hle", "dk", "kt", "bfx", "ns", "bro", "krx"].map((name) => `teams/${name}.png`),
  "teams/dns.webp",
  ...["top", "jungle", "middle", "bottom", "utility"].map((name) => `roles/${name}.svg`),
  ...[
    "Azir", "Orianna", "Taliyah", "Rumble", "KSante", "Renekton", "Vi", "Sejuani", "XinZhao",
    "Kalista", "Varus", "Ezreal", "Rell", "Nautilus", "Alistar", "Rakan", "Jayce", "Yone",
    "Ahri", "Corki", "Aphelios", "Poppy", "Skarner",
  ].map((id) => `champions/splash/${id}.jpg`),
];

async function assetFile(root, file) {
  const path = join(root, file);
  if (await realpath(path) !== path || !(await lstat(path)).isFile()) {
    throw new Error(`Expected a regular file inside the asset directory: ${file}`);
  }
  return path;
}

async function copyAssets(sourceArg, outputDir) {
  const source = await realpath(resolve(sourceArg));
  const destination = join(await realpath(fileURLToPath(new URL("../", import.meta.url))), outputDir, "assets");
  const championFile = await assetFile(source, "champions/champion.json");
  const { type, data } = JSON.parse(await readFile(championFile, "utf8"));
  const champions = Object.entries(data ?? {});
  if (type !== "champion" || !champions.length || champions.some(([id, champion]) =>
    !/^[A-Za-z][A-Za-z0-9]*$/.test(id) || champion?.id !== id || champion.image?.full !== `${id}.png`)) {
    throw new Error("Invalid Data Dragon champion catalog.");
  }
  const files = [...fixedFiles, ...champions.map(([id]) => `champions/icons/${id}.png`)];
  const inputs = await Promise.all(files.map((file) => assetFile(source, file)));
  for (const [index, file] of files.entries()) {
    const output = join(destination, file);
    const folder = dirname(output);
    await mkdir(folder, { recursive: true });
    if (await realpath(folder) !== folder) {
      throw new Error(`Refusing to copy to a linked directory: ${file}`);
    }
    try {
      await copyFile(inputs[index], output, constants.COPYFILE_EXCL);
    } catch (error) {
      if (error.code !== "EEXIST") throw error;
      await assetFile(destination, file);
      await copyFile(inputs[index], output);
    }
  }
  console.log(`Copied ${files.length} allowlisted assets to web/${outputDir}/assets.`);
}

const [source, option, ...extra] = process.argv.slice(2);
if (!source || (option !== undefined && option !== "--dist") || extra.length) {
  console.error("Usage: npm run assets:copy -- <Open Design assets directory> [--dist]");
  process.exitCode = 1;
} else {
  try {
    await copyAssets(source, option === "--dist" ? "dist" : "public");
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
