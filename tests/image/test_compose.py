import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_app_compose_uses_only_the_local_gated_app():
    runtime_env = {
        "C9_BASIC_AUTH_USER": "synthetic-user",
        "C9_BASIC_AUTH_PASSWORD": "synthetic-password",
        "C9_HOSTED_POSTGRES_DSN": "synthetic-runtime-dsn",
    }
    image = "sha256:" + "a" * 64
    origin = "https://rift.example.invalid"
    result = subprocess.run(
        ["docker", "compose", "--env-file", os.devnull, "-f", "compose.app.yaml", "config", "--format", "json"],
        cwd=ROOT, capture_output=True, check=True,
        env={"PATH": os.environ["PATH"], "HOME": str(Path.home()), "RIFT_IMAGE": image,
             "C9_PUBLIC_ORIGIN": origin, **runtime_env},
    )
    config = json.loads(result.stdout)
    assert set(config["services"]) == {"app"}
    assert not config.get("volumes")
    app = config["services"]["app"]
    assert app["image"] == image
    assert app["pull_policy"] == "never"
    assert app["command"] == ["-hosted", "-port=8080", f"-public-origin={origin}"]
    forwards_only_runtime_env = app["environment"] == runtime_env
    assert forwards_only_runtime_env
    assert app.get("entrypoint") is None
    assert not {"build", "env_file", "volumes", "depends_on", "network_mode"} & app.keys()
    port, = app["ports"]
    assert (port["host_ip"], str(port["published"]), port["target"]) == ("127.0.0.1", "8080", 8080)
