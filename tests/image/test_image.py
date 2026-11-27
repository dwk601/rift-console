import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = {
    "rift-console": b"synthetic executable",
    "etc/ssl/certs/ca-certificates.crt": b"synthetic certificate",
    "web/dist/index.html": b"synthetic index",
    "web/dist/assets/index-demoHash.js": b"synthetic bundle",
}


def archived(files):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        for name, content in files.items():
            item = tarfile.TarInfo(name)
            item.mode = 0o755 if name == "rift-console" else 0o644
            if isinstance(content, str):
                item.type = tarfile.SYMTYPE
                item.linkname = content
                tar.addfile(item)
            else:
                item.size = len(content)
                tar.addfile(item, io.BytesIO(content))
    return archive.getvalue()


def export(layers, mutation):
    outer = {}

    def blob(value):
        content = value if isinstance(value, bytes) else json.dumps(value).encode()
        sha = hashlib.sha256(content).hexdigest()
        name = "blobs/sha256/" + sha
        outer[name] = content
        return {"digest": "sha256:" + sha, "size": len(content)}, name

    created = "2026-01-02T03:04:05Z"
    history = [
        {"created": created, "created_by": "COPY payload/ / # buildkit", "comment": "buildkit.dockerfile.v0"},
        {"created": created, "created_by": "USER 65532:65532", "comment": "buildkit.dockerfile.v0", "empty_layer": True},
        {"created": created, "created_by": 'ENTRYPOINT ["/rift-console" "-dist=/web/dist"]',
         "comment": "buildkit.dockerfile.v0", "empty_layer": True},
    ]
    descriptors, paths = zip(*(blob(contents) for contents in layers))
    config = {"User": "65532:65532", "Entrypoint": ["/rift-console", "-dist=/web/dist"], "WorkingDir": "/",
              "Env": ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"]}
    if mutation == "environment":
        config["Env"].append("TEST_ENV=synthetic")
    diff_ids = [item["digest"] for item in descriptors]
    if mutation == "digest":
        diff_ids[0] = "sha256:" + "a" * 64
    descriptor, config_path = blob({"os": "linux", "architecture": "amd64", "created": created,
                                    "config": config, "history": history,
                                    "rootfs": {"type": "layers", "diff_ids": diff_ids}})
    manifest, _ = blob({"config": descriptor, "layers": descriptors})
    outer["index.json"] = json.dumps({"manifests": [manifest]}).encode()
    outer["manifest.json"] = json.dumps([{"Config": config_path, "RepoTags": None, "Layers": paths}]).encode()
    outer["oci-layout"] = b'{"imageLayoutVersion":"1.0.0"}'
    return archived(outer)


@pytest.mark.parametrize(("mutation", "error"), [
    ("clean", None),
    ("earlier layer", "single-layer"),
    ("extra file", "unexpected layer file"),
    ("extra staged file", "unexpected payload file"),
    ("link", "unexpected layer file"),
    ("changed content", "does not match the staged payload"),
    ("environment", "unexpected runtime image config"),
    ("digest", "layer digest mismatch"),
    ("hidden after terminator", "nonzero data after tar terminator"),
])
def test_image_inspection(mutation, error):
    with tempfile.TemporaryDirectory(prefix="rift-image-test-") as directory:
        root = Path(directory)
        payload = root / "payload"
        for name, contents in PAYLOAD.items():
            path = payload / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        files = dict(PAYLOAD)
        if mutation == "extra file":
            files["web/dist/assets/index-extrHash.js"] = b"synthetic non-allowlisted contents"
        if mutation == "extra staged file":
            (payload / "web/dist/assets/.env").write_bytes(b"synthetic")
        if mutation == "link":
            files["web/dist/index.html"] = "/unrelated"
        if mutation == "changed content":
            files["web/dist/index.html"] = b"changed"
        layers = [archived(files)]
        if mutation == "earlier layer":
            layers = [archived({"fixture.env": b"synthetic"}), archived({".wh.fixture.env": b"", **files})]
        if mutation == "hidden after terminator":
            layers[0] += archived({"fixture.env": b"synthetic"})
        path = root / "image.tar"
        path.write_bytes(export(layers, mutation))
        result = subprocess.run([sys.executable, str(ROOT / "scripts/inspect_image.py"), str(path), str(payload)],
                                capture_output=True, text=True)
        if error:
            assert result.returncode == 1
            assert error in result.stderr
        else:
            assert result.returncode == 0, result.stderr
            assert "linux/amd64, 1 layer, 4 files" in result.stdout
    assert not root.exists()
