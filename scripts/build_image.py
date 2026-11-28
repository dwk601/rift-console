#!/usr/bin/env python3
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from inspect_image import BUNDLE, inventory, require, verify_image

ROOT = Path(__file__).resolve().parent.parent
IMAGE_RECIPE = "scripts/image"
SOURCE = re.compile(
    rf"{IMAGE_RECIPE}/(Dockerfile|\.dockerignore)|go\.(mod|sum)|cmd/rift-console/[a-z][a-z0-9_]*\.go|"
    r"cmd/rift-console/login/(index\.html|login\.css|login\.js|mark\.svg)|"
    r"internal/(appstore|dbconn|draft|draftapi|reportapi|reporting)/[a-z][a-z0-9_]*\.go|"
    r"internal/(appstore/migrations|reporting/sql)/[a-z0-9_]+\.sql|"
    r"web/(index\.html|package(-lock)?\.json|tsconfig\.json|vite\.config\.ts|scripts/(copy|fetch)-assets\.mjs)|"
    r"web/src/([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(ts|tsx|css)"
)
SOURCE_PATHS = [IMAGE_RECIPE, "go.mod", "go.sum", "cmd/rift-console", "internal/appstore",
                "internal/dbconn", "internal/draft", "internal/draftapi", "internal/reportapi", "internal/reporting",
                "web/index.html", "web/package.json", "web/package-lock.json", "web/tsconfig.json",
                "web/vite.config.ts", "web/scripts/copy-assets.mjs", "web/scripts/fetch-assets.mjs", "web/src"]


def stage_source(ref, destination, env):
    git = ["git", "-C", str(ROOT)]
    tree = subprocess.check_output(git + ["rev-parse", "--verify", "--end-of-options", ref + "^{tree}"], env=env).strip().decode()
    entries = subprocess.check_output(git + ["ls-tree", "-rz", tree, "--", *SOURCE_PATHS], env=env)
    paths = []
    for entry in entries.rstrip(b"\x00").split(b"\x00"):
        attrs, path = entry.decode().split("\t", 1)
        if SOURCE.fullmatch(path) and not path.endswith("_test.go"):
            require(attrs.startswith("100644 blob "), "build source is not a regular committed file")
            paths.append(path)
    require(paths, "no build inputs matched")
    with tempfile.TemporaryFile(dir=destination.parent) as exported:
        subprocess.run(git + ["archive", tree, "--", *paths], stdout=exported, check=True, env=env)
        exported.seek(0)
        with tarfile.open(fileobj=exported, mode="r:") as archive:
            copied = set()
            for member in archive:
                if not member.isdir():
                    require(member.isfile() and member.name in paths, "unexpected source archive entry")
                    path = destination / member.name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as output:
                        shutil.copyfileobj(archive.extractfile(member), output)
                    copied.add(member.name)
            require(copied == set(paths), "source archive is incomplete")
    return tree


def stage_payload(source, target, assets, env):
    web = source / "web"
    modules = json.loads(subprocess.check_output(["go", "mod", "edit", "-json"], cwd=source, env=env))
    require(not modules.get("Replace"), "Go module replacements are not build inputs")
    lock = json.loads((web / "package-lock.json").read_text())
    require(all(dep.get("integrity", "").startswith("sha512-") and
                dep.get("resolved", "").startswith("https://registry.npmjs.org/")
                for name, dep in lock["packages"].items() if name), "expected public, integrity-pinned npm tarballs")
    subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-mod=readonly", "-ldflags=-s -w",
                    "-o", str(target / "rift-console"), "./cmd/rift-console"], cwd=source, env=env, check=True)
    subprocess.run(["npm", "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=web, env=env, check=True)
    subprocess.run(["node", "node_modules/vite/bin/vite.js", "build"], cwd=web, env=env, check=True)
    dist = web / "dist"
    compiled = list(dist.rglob("*"))
    for entry in compiled:
        name = entry.relative_to(dist).as_posix()
        mode = entry.lstat().st_mode
        require((name == "assets" and stat.S_ISDIR(mode)) or
                (stat.S_ISREG(mode) and (name == "index.html" or
                 (entry.parent == dist / "assets" and BUNDLE.fullmatch(entry.name)))),
                "unexpected Vite output")
    require((dist / "index.html").is_file() and any(p.suffix == ".js" for p in compiled), "incomplete Vite output")
    asset_command = ["scripts/fetch-assets.mjs"] if assets is None else ["scripts/copy-assets.mjs", str(assets)]
    subprocess.run(["node", *asset_command, "--dist"], cwd=web, env=env, check=True)
    (target / "web").mkdir()
    dist.rename(target / "web/dist")
    ca = target / "etc/ssl/certs/ca-certificates.crt"
    ca.parent.mkdir(parents=True)
    with ca.open("wb") as output:
        subprocess.run(["node", "-p", 'require("node:tls").rootCertificates.join("\\n")'],
                       stdout=output, cwd=source, env=env, check=True)
    for path in target.rglob("*"):
        path.chmod(0o755 if path.is_dir() or path == target / "rift-console" else 0o644)


def build_environment(args, scratch):
    return {"PATH": os.environ["PATH"], "HOME": str(scratch), "TMPDIR": str(scratch), "LC_ALL": "C",
            "GOENV": "off", "GOWORK": "off", "GOTOOLCHAIN": "local", "GOPROXY": "off", "GOSUMDB": "off",
            "GOMODCACHE": str(args.go_cache.resolve()), "GOCACHE": str(scratch / "go-build"),
            "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": "amd64", "GOAMD64": "v1",
            "npm_config_cache": str(args.npm_cache.resolve()), "npm_config_offline": "true",
            "npm_config_logs_max": "0", "npm_config_update_notifier": "false",
            "VITE_DEMO_FEATURES": "true" if args.feature_map else "false"}


def build(args, scratch):
    home = Path.home()
    env = build_environment(args, scratch)
    context = scratch / "context"
    target = context / "payload"
    target.mkdir(parents=True)
    target.chmod(0o755)
    source = scratch / "source"
    tree = stage_source(args.source_ref, source, env)
    for name in ("Dockerfile", ".dockerignore"):
        shutil.copyfile(source / IMAGE_RECIPE / name, context / name)
    print(f"Building source tree {tree} from local dependency caches.", flush=True)
    print(f"Feature Map: {'enabled' if args.feature_map else 'disabled'}.", flush=True)
    stage_payload(source, target, args.assets, env)
    expected = inventory(target)
    config = scratch / "docker-config"
    config.mkdir()
    plugin = home / ".docker/cli-plugins/docker-buildx"
    if plugin.is_file():
        (config / "cli-plugins").mkdir()
        (config / "cli-plugins/docker-buildx").symlink_to(plugin.resolve())
    docker = ["docker", "--config", str(config), "--host", f"unix://{args.docker_socket.resolve(strict=True)}"]
    with tempfile.TemporaryFile(dir=scratch) as archive:
        subprocess.run(docker + ["buildx", "build", "--builder", "default", "--platform", "linux/amd64",
                                 "--network", "none", "--pull=false", "--provenance=false", "--sbom=false",
                                 "--output=type=docker,dest=-", str(context)], stdout=archive, env=env, check=True)
        archive.seek(0)
        manifest_id, config_id = verify_image(archive, expected)
        print(f"Verified {manifest_id}: linux/amd64, 1 layer, {len(expected)} files.", flush=True)
        archive.seek(0)
        result = subprocess.run(docker + ["load"], stdin=archive, stdout=subprocess.PIPE,
                                env=env, check=True, text=True)
        match = re.fullmatch(r"Loaded image ID: (sha256:[0-9a-f]{64})\s*", result.stdout)
        require(match and match[1] in {manifest_id, config_id}, "Docker did not report loading the verified image by ID")
    print(f"Local untagged image: {match[1]}")


def main():
    parser = argparse.ArgumentParser(description="Build and verify one local, untagged linux/amd64 Rift Console image. "
                                     "Only pinned public art is fetched; dependencies must be cached.")
    parser.add_argument("--assets", type=Path, help="explicit Open Design asset directory instead of fetching public art")
    parser.add_argument("--feature-map", action="store_true", help="include the opt-in Feature Map tour (default: disabled)")
    parser.add_argument("--source-ref", default="HEAD", help="local Git commit or tree (default: HEAD)")
    parser.add_argument("--docker-socket", type=Path, default=Path("/var/run/docker.sock"))
    parser.add_argument("--go-cache", type=Path, default=Path.home() / "go/pkg/mod")
    parser.add_argument("--npm-cache", type=Path, default=Path.home() / ".npm")
    args = parser.parse_args()
    try:
        require(stat.S_ISSOCK(args.docker_socket.stat().st_mode), "expected a local Docker Unix socket")
        if args.assets is not None:
            require(args.assets.is_dir(), "expected an Open Design asset directory")
            args.assets = args.assets.resolve()
        with tempfile.TemporaryDirectory(prefix="rift-image-") as scratch:
            build(args, Path(scratch))
        require(not Path(scratch).exists(), "build scratch remains")
    except (KeyError, TypeError, ValueError, AttributeError, OSError, tarfile.TarError, subprocess.CalledProcessError) as error:
        sys.exit(f"Image build failed: {error}")


if __name__ == "__main__":
    main()
