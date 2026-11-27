#!/usr/bin/env python3
import argparse
import gzip
import hashlib
import json
import re
import stat
import sys
import tarfile
from pathlib import Path

ENTRYPOINT = ["/rift-console", "-dist=/web/dist"]
RUNTIME_CONFIG = {
    "User": "65532:65532",
    "Entrypoint": ENTRYPOINT,
    "WorkingDir": "/",
    "Env": ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"],
}
ROOT_FILES = {"rift-console", "etc/ssl/certs/ca-certificates.crt", "web/dist/index.html"}
ASSETS = "web/dist/assets/"
BUNDLE = re.compile(r"[A-Za-z0-9_-]+-[A-Za-z0-9_-]{8}\.(js|css|woff2?)")
ART = re.compile(r"(brand|map|teams)/[a-z0-9-]+\.(png|webp)|roles/[a-z]+\.svg|"
                 r"champions/(champion\.json|icons/[A-Za-z0-9]+\.png|splash/[A-Za-z0-9]+\.jpg)")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(file):
    sha = hashlib.sha256()
    for chunk in iter(lambda: file.read(1024 * 1024), b""):
        sha.update(chunk)
    return sha.hexdigest()


def inventory(root):
    require(root.is_dir() and not root.is_symlink(), "expected a staged payload directory")
    files = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        require(stat.S_ISREG(mode), "payload contains a non-regular file")
        asset = name.removeprefix(ASSETS)
        require(name in ROOT_FILES or (name.startswith(ASSETS) and
                (BUNDLE.fullmatch(asset) or ART.fullmatch(asset))), "unexpected payload file")
        with path.open("rb") as file:
            files[name] = digest(file)
    require(ROOT_FILES <= files.keys() and any(n.startswith(ASSETS) for n in files), "incomplete payload")
    return files


def verify_padding(file, start):
    file.seek(start)
    require(file.read(1024) == bytes(1024), "invalid tar terminator")
    for chunk in iter(lambda: file.read(1024 * 1024), b""):
        require(not any(chunk), "nonzero data after tar terminator")


def verify_layer(file, diff_id, expected):
    compressed = file.read(2) == b"\x1f\x8b"
    file.seek(0)
    layer = gzip.GzipFile(fileobj=file) if compressed else file
    require("sha256:" + digest(layer) == diff_id, "layer digest mismatch")
    layer.seek(0)
    dirs = {str(parent) for name in expected for parent in Path(name).parents} - {"."}
    seen, files = set(), set()
    with tarfile.open(fileobj=layer, mode="r:") as tar:
        for member in tar:
            name = member.name
            require(name not in seen, "duplicate layer member")
            seen.add(name)
            require((member.uid, member.gid) == (0, 0) and
                    not any("xattr" in k.lower() for k in member.pax_headers), "unexpected layer metadata")
            if member.isdir():
                require(name in dirs and member.mode == 0o755, "unexpected layer directory")
            else:
                require(member.isfile() and name in expected, "unexpected layer file")
                require(member.mode == (0o755 if name == "rift-console" else 0o644), "unexpected file mode")
                require(digest(tar.extractfile(member)) == expected[name], "layer file does not match the staged payload")
                files.add(name)
        verify_padding(layer, tar.offset)
    require(files == expected.keys(), "required payload file missing from layer")


def verify_image(file, expected):
    with tarfile.open(fileobj=file, mode="r:") as tar:
        entries = {}
        for member in tar:
            require(member.name not in entries and (member.isfile() or member.isdir()), "invalid archive member")
            entries[member.name] = member
        verify_padding(file, tar.offset)
        used = set()

        def open_member(name):
            require(isinstance(name, str) and name in entries and entries[name].isfile(), "missing archive member")
            used.add(name)
            return tar.extractfile(entries[name])

        def metadata(name):
            with open_member(name) as stream:
                require(entries[name].size <= 64 * 1024, "oversized image metadata")
                return json.load(stream)

        def blob_name(descriptor):
            match = re.fullmatch(r"sha256:([a-f0-9]{64})", descriptor["digest"])
            require(match, "invalid blob digest")
            name = "blobs/sha256/" + match[1]
            with open_member(name) as blob:
                require(entries[name].size == descriptor["size"] and digest(blob) == match[1], "archive blob mismatch")
            return name

        manifest = metadata("manifest.json")
        require(len(manifest) == 1, "expected exactly one image")
        image = manifest[0]
        require(not image.get("RepoTags") and len(image["Layers"]) == 1, "expected an untagged, single-layer image")
        require(metadata("oci-layout") == {"imageLayoutVersion": "1.0.0"}, "unexpected OCI layout")
        index = metadata("index.json")
        require(len(index["manifests"]) == 1, "expected exactly one OCI manifest")
        oci = metadata(blob_name(index["manifests"][0]))
        require(blob_name(oci["config"]) == image["Config"] and
                [blob_name(layer) for layer in oci["layers"]] == image["Layers"], "inconsistent image manifests")
        config = metadata(image["Config"])
        require(set(config) == {"os", "architecture", "config", "created", "history", "rootfs"},
                "unexpected image config fields")
        require((config["os"], config["architecture"]) == ("linux", "amd64"), "expected linux/amd64")
        require(config["config"] == RUNTIME_CONFIG, "unexpected runtime image config")
        require(set(config["rootfs"]) == {"type", "diff_ids"} and config["rootfs"]["type"] == "layers" and
                len(config["rootfs"]["diff_ids"]) == 1, "unexpected rootfs")
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", config["created"]),
                "unexpected creation timestamp")
        history = config["history"]
        require([item.get("created_by") for item in history] == [
            "COPY payload/ / # buildkit", "USER 65532:65532",
            'ENTRYPOINT ["/rift-console" "-dist=/web/dist"]',
        ], "unexpected build history")
        for step, item in enumerate(history):
            expected_history = {"created": config["created"], "created_by": item["created_by"],
                                "comment": "buildkit.dockerfile.v0"}
            if step:
                expected_history["empty_layer"] = True
            require(item == expected_history, "unexpected build history metadata")
        with open_member(image["Layers"][0]) as layer:
            verify_layer(layer, config["rootfs"]["diff_ids"][0], expected)
        require(all(name in used or (name in {"blobs", "blobs/sha256"} and member.isdir())
                    for name, member in entries.items()), "unreferenced archive member")
        return index["manifests"][0]["digest"], oci["config"]["digest"]


def main():
    parser = argparse.ArgumentParser(description="Verify an untagged Rift Console Docker export against its staged payload.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("payload", type=Path)
    args = parser.parse_args()
    try:
        with args.archive.open("rb") as file:
            expected = inventory(args.payload)
            manifest_id, _ = verify_image(file, expected)
        print(f"Verified {manifest_id}: linux/amd64, 1 layer, {len(expected)} files.")
    except (KeyError, TypeError, ValueError, AttributeError, OSError, tarfile.TarError) as error:
        sys.exit(f"Image inspection failed: {error}")


if __name__ == "__main__":
    main()
