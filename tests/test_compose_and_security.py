"""Tests for Docker Compose topology, overlays, security rules, and clinical config bounds."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from stormlamp.config import load_settings, repo_root


def test_config_rejects_unsafe_temperature_invalid_mode_and_unbounded_reasoning(tmp_path: Path) -> None:
    bad_env = tmp_path / ".env"
    bad_env.write_text("CLINICAL_TEMPERATURE=1.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match="CLINICAL_TEMPERATURE"):
        load_settings(dotenv_path=bad_env)

    bad_env2 = tmp_path / ".env.reasoning"
    bad_env2.write_text("CLINICAL_REASONING_EFFORT=xhigh\n", encoding="utf-8")
    with pytest.raises(ValueError, match="CLINICAL_REASONING_EFFORT"):
        load_settings(dotenv_path=bad_env2)

    bad_env3 = tmp_path / ".env.mode"
    bad_env3.write_text("LLM_MODE=invalid_mode\n", encoding="utf-8")
    with pytest.raises(ValueError, match="LLM_MODE"):
        load_settings(dotenv_path=bad_env3)


def test_compose_yaml_enforces_self_contained_internal_network_ro_mounts_and_no_gpu_or_tor() -> None:
    root = repo_root()
    raw = yaml.safe_load((root / "compose.yaml").read_text(encoding="utf-8"))

    # 1. `stormlamp_internal` MUST be `internal: true`, and base compose MUST require ZERO external bridges
    nets = raw["networks"]
    assert nets["stormlamp_internal"]["internal"] is True
    for net_cfg in nets.values():
        assert net_cfg.get("external") is not True

    services = raw["services"]
    # 2. Backend services publish zero host ports and sit strictly on `stormlamp_internal` by default
    for svc_name in ("tool-server", "kiwix-serve", "open-webui"):
        svc = services[svc_name]
        assert svc["networks"] == ["stormlamp_internal"]
        assert "ports" not in svc
        assert "ALL" in svc["cap_drop"]
        assert "no-new-privileges:true" in svc["security_opt"]

    # 3. Stateless readers run non-root with read_only rootfs; curated packs stay :ro while
    #    tool-server mounts only custom uploads + derived index/pages/tables :rw for auto-indexing
    allowed_ts_rw = (
        "/pdfs/local_custom_pdfs:rw",
        "/index:rw",
        "/pages:rw",
        "/tables:rw",
    )
    ts_svc = services["tool-server"]
    assert ts_svc["user"] == "${STORMLAMP_UID:-65534}:${STORMLAMP_GID:-65534}"
    assert ts_svc["read_only"] is True
    for vol in ts_svc["volumes"]:
        v_str = str(vol)
        assert v_str.endswith(":ro") or any(v_str.endswith(sfx) for sfx in allowed_ts_rw)

    kiwix_svc = services["kiwix-serve"]
    assert kiwix_svc["user"] == "65534:65534"
    assert kiwix_svc["read_only"] is True
    assert all(str(v).endswith(":ro") for v in kiwix_svc["volumes"])

    # 4. Open WebUI MUST run without tor-egress, keep HF offline, route /v1 through grounded tool-server,
    #    and NEVER receive upstream cloud OPENAI_API_KEY
    ow_env = services["open-webui"]["environment"]
    assert ow_env["OFFLINE_MODE"] == "${OPEN_WEBUI_OFFLINE_MODE:-false}"
    assert ow_env["HF_HUB_OFFLINE"] == "1"
    assert ow_env["TRANSFORMERS_OFFLINE"] == "1"
    assert ow_env["ENABLE_PERSISTENT_CONFIG"] == "false"
    assert ow_env["OPENAI_API_BASE_URL"] == "http://tool-server:8090/v1"
    assert "${OPENAI_API_KEY" not in str(ow_env["OPENAI_API_KEY"])
    assert ow_env["RAG_EMBEDDING_MODEL"] == "${OPEN_WEBUI_RAG_EMBEDDING_MODEL:-}"
    assert ow_env["RAG_RERANKING_MODEL"] == "${OPEN_WEBUI_RAG_RERANKING_MODEL:-}"
    assert "tor-egress" not in services

    # Base compose llm-gateway has no Linux-only network_mode: host (portable to Docker Desktop)
    assert "network_mode" not in services["llm-gateway"]
    assert services["llm-gateway"]["networks"] == ["stormlamp_internal", "stormlamp_llm_egress"]

    # Lite overlay mounts /corpus strictly :ro and sets hashed embedder + LITE_STATIC_ONLY
    class _ComposeLoader(yaml.SafeLoader):
        pass

    _ComposeLoader.add_constructor(
        "!override",
        lambda loader, node: (
            loader.construct_sequence(node)
            if isinstance(node, yaml.SequenceNode)
            else loader.construct_mapping(node)
        ),
    )
    lite_raw = yaml.load((root / "compose.lite.yaml").read_text(encoding="utf-8"), Loader=_ComposeLoader)
    lite_ts = lite_raw["services"]["tool-server"]
    assert all(str(v).endswith(":ro") for v in lite_ts["volumes"])
    assert lite_ts["environment"]["EMBED_MODEL_NAME"] == "${LITE_EMBED_MODEL_NAME:-hashed}"
    assert lite_ts["environment"]["RERANK_MODEL_NAME"] == "${LITE_RERANK_MODEL_NAME:-none}"
    assert lite_raw["services"]["edge-proxy"]["environment"]["LITE_STATIC_ONLY"] == "true"

    # 5. tool-server defaults to root-relative URLs and forwards LLM_MODE + fallback env
    ts_env = services["tool-server"]["environment"]
    assert ts_env["PUBLIC_BASE_URL"] == "${PUBLIC_BASE_URL:-}"
    assert ts_env["LLM_MODE"] == "${LLM_MODE:-local}"
    assert ts_env["EMBED_MODEL_NAME"] == "${EMBED_MODEL_NAME:-BAAI/bge-m3}"
    assert ts_env["RERANK_MODEL_NAME"] == "${RERANK_MODEL_NAME:-BAAI/bge-reranker-v2-m3}"
    assert (
        nets["stormlamp_ingress"]["driver_opts"]["com.docker.network.bridge.name"]
        == "${STORMLAMP_INGRESS_BRIDGE:-br-stormlamp-in}"
    )
    assert services["kiwix-serve"]["volumes"] == ["${CORPUS_ROOT:-/data/stormlamp-corpus}:/corpus:ro"]

    # 6. Dockerfile.tool-server installs libzim and uses stormlamp entrypoint
    dockerfile_txt = (root / "Dockerfile.tool-server").read_text(encoding="utf-8")
    assert 'ARG INSTALL_EXTRAS="zim"' in dockerfile_txt
    assert "import libzim" in dockerfile_txt
    assert 'ENTRYPOINT ["stormlamp"]' in dockerfile_txt


def test_security_audit_script_overlays_and_caddy_validate(tmp_path: Path) -> None:
    root = repo_root()
    script = root / "scripts" / "check-security.sh"
    proc = subprocess.run(["bash", str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr

    # Verify check-security.sh permits cloud keys by default (`LLM_MODE=hybrid`),
    # blocks them when `STRICT_LOCAL_NO_CLOUD_KEYS=true`, and ALWAYS blocks private SSH keys!
    sandbox_repo = tmp_path / "sandbox-repo"
    (sandbox_repo / "scripts").mkdir(parents=True)
    shutil.copy2(root / "compose.yaml", sandbox_repo / "compose.yaml")
    shutil.copy2(script, sandbox_repo / "scripts" / "check-security.sh")

    dummy_or_key = "sk-or-" + "v1-abcdefghijklmnopqrstuvwxyz012345"
    (sandbox_repo / ".env").write_text(
        f"LLM_MODE=hybrid\nOPENAI_API_KEY={dummy_or_key}\n",
        encoding="utf-8",
    )
    r_cloud_ok = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_cloud_ok.returncode == 0, r_cloud_ok.stderr

    (sandbox_repo / ".env").write_text(
        "LLM_MODE=local\nSTRICT_LOCAL_NO_CLOUD_KEYS=true\n"
        f"OPENAI_API_KEY={dummy_or_key}\n",
        encoding="utf-8",
    )
    r_strict_block = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_strict_block.returncode != 0
    assert "STRICT_LOCAL_NO_CLOUD_KEYS=true" in r_strict_block.stderr

    (sandbox_repo / ".env").write_text(
        'export STRICT_LOCAL_NO_CLOUD_KEYS="true"\nOPENAI_API_KEY=custom-cloud-token-12345\n',
        encoding="utf-8",
    )
    r_export_block = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_export_block.returncode != 0

    (sandbox_repo / ".env").write_text(
        "STRICT_LOCAL_NO_CLOUD_KEYS=true\nLLM_MODE=hybrid\n",
        encoding="utf-8",
    )
    r_hybrid_block = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_hybrid_block.returncode != 0

    (sandbox_repo / ".env").write_text(
        "STRICT_LOCAL_NO_CLOUD_KEYS=true\nLLM_MODE=local\nEXA_API_KEY=exa-secret-123\n",
        encoding="utf-8",
    )
    r_exa_block = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_exa_block.returncode != 0

    (sandbox_repo / ".env").write_text(
        "STRICT_LOCAL_NO_CLOUD_KEYS=true\nALLOW_WEB_SEARCH_KEYS_IN_STRICT_LOCAL=true\n"
        "LLM_MODE=local\nOPENAI_API_KEY=local-offgrid\nEXA_API_KEY=exa-secret-123\n",
        encoding="utf-8",
    )
    r_exa_optin = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_exa_optin.returncode == 0, r_exa_optin.stderr

    (sandbox_repo / ".env").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n", encoding="utf-8")
    r_ssh_block = subprocess.run(
        ["bash", str(sandbox_repo / "scripts" / "check-security.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ssh_block.returncode != 0

    # Verify power-idle-check.sh tracks idle_seconds and resets on post-resume clock jumps
    power_script = root / "scripts" / "power-idle-check.sh"
    state_file = tmp_path / "power-test.state"
    import json as _json
    import time as _time

    old_ts = int(_time.time()) - 7200
    state_file.write_text(f"{old_ts} {old_ts}\n", encoding="utf-8")
    pproc = subprocess.run(
        ["bash", str(power_script), "--status"],
        capture_output=True,
        text=True,
        env={**os.environ, "STORMLAMP_POWER_STATE_FILE": str(state_file)},
        check=False,
    )
    assert pproc.returncode == 0, pproc.stderr
    pdata = _json.loads(pproc.stdout)
    assert pdata["idle_seconds"] == 0

    docker_bin = shutil.which("docker")
    if docker_bin is not None:
        # Verify Lite overlay works cleanly WITHOUT WEBUI_SECRET_KEY set in environment
        env_no_secret = {k: v for k, v in os.environ.items() if k != "WEBUI_SECRET_KEY"}
        lite_proc = subprocess.run(
            [
                docker_bin,
                "compose",
                "-f",
                str(root / "compose.yaml"),
                "-f",
                str(root / "compose.lite.yaml"),
                "config",
                "--quiet",
            ],
            capture_output=True,
            text=True,
            env=env_no_secret,
            check=False,
        )
        assert lite_proc.returncode == 0, lite_proc.stderr

        env = {
            **os.environ,
            "WEBUI_SECRET_KEY": "0123456789abcdef0123456789abcdef",
            "EXTERNAL_WAN_NETWORK": "example-wan-bridge",
        }
        for combo in (
            [str(root / "compose.yaml")],
            [str(root / "compose.yaml"), str(root / "compose.lite.yaml")],
            [str(root / "compose.yaml"), str(root / "compose.linux-hostnet.yaml")],
            [str(root / "compose.yaml"), str(root / "compose.wan.yaml")],
            [str(root / "compose.yaml"), str(root / "compose.ext-wan.yaml")],
        ):
            cmd = [docker_bin, "compose"]
            for cf in combo:
                cmd.extend(["-f", cf])
            cmd.extend(["config", "--quiet"])
            cproc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
            assert cproc.returncode == 0, f"{combo}: {cproc.stderr}"

        # Validate both Caddyfiles with real caddy:2.11.2-alpine if cached locally
        img_check = subprocess.run(
            [docker_bin, "image", "inspect", "caddy:2.11.2-alpine"],
            capture_output=True,
            check=False,
        )
        if img_check.returncode == 0:
            for caddyfile in ("Caddyfile", "llm-gateway.Caddyfile"):
                vproc = subprocess.run(
                    [
                        docker_bin,
                        "run",
                        "--rm",
                        "--network",
                        "none",
                        "--user",
                        "65534:65534",
                        "--cap-drop",
                        "ALL",
                        "--cap-add",
                        "NET_BIND_SERVICE",
                        "-e",
                        "HOME=/tmp",
                        "-e",
                        "XDG_DATA_HOME=/tmp",
                        "-e",
                        "XDG_CONFIG_HOME=/tmp",
                        "-v",
                        f"{root / 'caddy' / caddyfile}:/etc/caddy/Caddyfile:ro",
                        "caddy:2.11.2-alpine",
                        "caddy",
                        "validate",
                        "--config",
                        "/etc/caddy/Caddyfile",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert vproc.returncode == 0, f"{caddyfile} failed validation: {vproc.stderr}"


def test_open_webui_entrypoint_requires_both_config_and_weights_for_bge_m3(tmp_path: Path) -> None:
    root = repo_root()
    raw = yaml.safe_load((root / "compose.yaml").read_text(encoding="utf-8"))
    ep_script = str(raw["services"]["open-webui"]["entrypoint"][2]).replace("$$", "$")
    probe_script = ep_script.replace(
        "exec bash start.sh",
        'printf "%s|%s\\n" "${RAG_EMBEDDING_MODEL:-}" "${RAG_RERANKING_MODEL:-}"',
    )

    models_dir = tmp_path / "embeddings"
    (models_dir / "bge-m3").mkdir(parents=True)
    (models_dir / "bge-m3" / "config.json").write_text("{}", encoding="utf-8")
    (models_dir / "bge-m3" / "pytorch_model.bin").write_bytes(b"pickle-disallowed")
    rewritten = probe_script.replace("/models/embeddings", str(models_dir))

    r_partial = subprocess.run(
        ["bash", "-ec", rewritten],
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        check=True,
    )
    assert r_partial.stdout.strip() == "sentence-transformers/all-MiniLM-L6-v2|"

    (models_dir / "bge-m3" / "model.safetensors").write_bytes(b"stub")
    (models_dir / "bge-reranker-v2-m3").mkdir(parents=True)
    (models_dir / "bge-reranker-v2-m3" / "config.json").write_text("{}", encoding="utf-8")
    (models_dir / "bge-reranker-v2-m3" / "model.safetensors").write_bytes(b"stub")
    r_full = subprocess.run(
        ["bash", "-ec", rewritten],
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        check=True,
    )
    assert r_full.stdout.strip() == f"{models_dir / 'bge-m3'}|{models_dir / 'bge-reranker-v2-m3'}"

    egress_script = root / "scripts" / "enforce-egress-drop.sh"
    assert os.access(egress_script, os.X_OK)
    egress_body = egress_script.read_text(encoding="utf-8").replace(
        'if [[ "${EUID}" -ne 0 ]]; then\n  exec sudo -n "$0" "$@"\nfi\n',
        "",
    )
    probe_egress = tmp_path / "probe-egress.sh"
    probe_egress.write_text(egress_body, encoding="utf-8")
    r_missing_br = subprocess.run(
        ["bash", str(probe_egress), "br-nonexistent-999"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_missing_br.returncode != 0
    assert "does not exist" in r_missing_br.stderr


def test_edge_proxy_serves_plain_http_only_with_chat_on_its_own_port() -> None:
    root = repo_root()
    raw = yaml.safe_load((root / "compose.yaml").read_text(encoding="utf-8"))
    # Library on :8081, chat (plus the full portal) on :8084, both on BIND_IP; the reverse-proxy
    # hook stays on loopback. No HTTPS port: a self-signed certificate on a household network
    # only puts a browser warning in front of people.
    assert raw["services"]["edge-proxy"]["ports"] == [
        "${BIND_IP:-127.0.0.1}:${CHAT_HTTP_PORT:-8084}:8084",
        "${BIND_IP:-127.0.0.1}:${EMERGENCY_HTTP_PORT:-8081}:8081",
        "127.0.0.1:${LOOPBACK_HTTP_PORT:-8083}:8083",
    ]
    # The tool server is told the published chat port, so :8081 library pages can link to it.
    assert raw["services"]["tool-server"]["environment"]["CHAT_HTTP_PORT"] == "${CHAT_HTTP_PORT:-8084}"
    # Web microphone features cannot work over plain HTTP; phone keyboards dictate instead.
    webui_env = raw["services"]["open-webui"]["environment"]
    assert webui_env["USER_PERMISSIONS_CHAT_STT"] == "false"
    assert webui_env["USER_PERMISSIONS_CHAT_CALL"] == "false"
    caddy = (root / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert "\tauto_https off\n" in caddy
    assert "tls " not in caddy and "https://" not in caddy and "8443" not in caddy
    assert "http://:8081 {" in caddy
    assert "http://:8083, http://:8084 {" in caddy
    # The chat port keeps the tool and docs endpoints closed, as the HTTPS port did.
    chat_block = caddy[caddy.index("http://:8083, http://:8084 {") :]
    assert "path /tools /tools/* /mcp /mcp/* /docs /docs/* /redoc /openapi.json" in chat_block
    assert 'respond "Not Found" 404' in chat_block

    for rel in (".env.example", "README.md", "binder/cards.toml", "systemd/avahi-stormlamp.service"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "8443" not in text and "HTTPS_PORT" not in text, rel
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "**Keep Stormlamp on your own network.**" in readme
    assert "have **no login**, so never publish these ports on a public IP" in readme


@pytest.mark.skipif(
    os.environ.get("STORMLAMP_E2E_COMPOSE") != "1",
    reason="Set STORMLAMP_E2E_COMPOSE=1 to run full 5-service Docker Compose boot verification",
)
def test_live_five_service_compose_boot_and_grounded_sse(sample_clinical_corpus: Path) -> None:
    import http.server
    import json
    import threading
    import time
    import urllib.error
    import urllib.request

    from libzim.writer import Creator, Hint, Item, StringProvider

    from stormlamp.ingest import ingest_corpus
    from stormlamp.manifest import load_manifest
    from stormlamp.search import HashedClinicalEmbedder

    root = repo_root()
    seen_bodies: list[dict[str, object]] = []

    class _MockUpstream(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            _ = (fmt, args)

        def do_GET(self) -> None:
            if self.path.endswith("/models"):
                raw = json.dumps(
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": "gemma-4-26b-a4b-sompoa",
                                "name": "Gemma 4 26B-A4B SOMPOA-Heresy (Q8_0 + Vision)",
                                "description": "Fast 4B-active MoE uncensored",
                            },
                            {
                                "id": "huihui-qwen3.8-flash-next-ablit-v2",
                                "name": "Huihui Qwen3.8-Flash-Next Abliterated v2",
                                "meta": {"llamaswap": {"aliases": ["Qwen3.8-Flash-Next"]}},
                            },
                            {"id": "Qwen3.8-27B", "name": "Qwen3.8-27B Stock Instruct"},
                        ],
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_error(404)

        def do_POST(self) -> None:
            if self.path.endswith("/chat/completions"):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode())
                seen_bodies.append(body)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in (
                    "<think>verify row</think>",
                    "1. Perform McRoberts [msf-eonc, p. 1].\n",
                    "![Diagram](/emergency/pages/msf-eonc/page-0001.webp)",
                ):
                    ev = {"model": "Qwen3.8-27B", "choices": [{"delta": {"content": chunk}}]}
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            self.send_error(404)

    class _WaterZimItem(Item):  # type: ignore[misc]
        def get_path(self) -> str:
            return "Water_Disinfection"

        def get_title(self) -> str:
            return "Emergency Water Disinfection"

        def get_mimetype(self) -> str:
            return "text/html"

        def get_contentprovider(self) -> object:
            return StringProvider(
                "<h1>Emergency Water Disinfection</h1>"
                "<p>Add unscented sodium hypochlorite bleach drops per liter.</p>"
            )

        def get_hints(self) -> dict[object, bool]:
            return {Hint.FRONT_ARTICLE: True}

    manifest = load_manifest(root / "manifest.toml")
    ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=HashedClinicalEmbedder(),
        parser_backend="poppler-xml",
        dpi=150,
    )
    shutil.rmtree(sample_clinical_corpus / "zims", ignore_errors=True)

    embed_dir = sample_clinical_corpus.parent / "embed-empty"
    (embed_dir / "bge-m3").mkdir(parents=True, exist_ok=True)
    (embed_dir / "bge-m3" / "config.json").write_text("{}", encoding="utf-8")

    for base in (sample_clinical_corpus.parent, sample_clinical_corpus, embed_dir):
        os.chmod(base, 0o755)
    for item in [*sample_clinical_corpus.rglob("*"), *embed_dir.rglob("*")]:
        os.chmod(item, 0o755 if item.is_dir() else 0o644)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstream)
    mock_port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    compose_env = {
        **os.environ,
        "BIND_IP": "127.0.0.1",
        "CHAT_HTTP_PORT": "28084",
        "EMERGENCY_HTTP_PORT": "28081",
        "INTERNAL_LLM_GATEWAY_PORT": "28091",
        "UPSTREAM_LLM_HOST": "127.0.0.1",
        "UPSTREAM_LLM_PORT": str(mock_port),
        "CORPUS_ROOT": str(sample_clinical_corpus),
        "MODELS_EMBED_ROOT": str(embed_dir),
        "PUBLIC_BASE_URL": "",
        "WEBUI_SECRET_KEY": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    }
    compose_files = [
        "-f",
        str(root / "compose.yaml"),
        "-f",
        str(root / "compose.linux-hostnet.yaml"),
    ]
    try:
        subprocess.run(
            ["docker", "compose", *compose_files, "up", "-d"],
            env=compose_env,
            check=True,
        )
        healthy = False
        for _ in range(45):
            try:
                with urllib.request.urlopen("http://127.0.0.1:28084/health", timeout=3) as resp:
                    if resp.status == 200 and json.loads(resp.read().decode()).get("status") is True:
                        healthy = True
                        break
            except Exception:
                pass
            time.sleep(2)
        assert healthy, "open-webui did not reach healthy state over the plain-HTTP chat port"
        assert not (sample_clinical_corpus / "zims").exists()

        for url in (
            "http://127.0.0.1:28081/emergency/pages/msf-eonc/page-0001.webp",
            "http://127.0.0.1:28084/emergency/pages/msf-eonc/page-0001.webp",
        ):
            with urllib.request.urlopen(url, timeout=5) as img_r:
                assert img_r.status == 200 and img_r.headers["Content-Type"] == "image/webp"

        req_8081_v1 = urllib.request.Request(
            "http://127.0.0.1:28081/v1/chat/completions",
            data=b'{"messages":[{"role":"user","content":"hi"}]}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_8081_v1, timeout=5)
        assert exc_info.value.code == 404

        req_chat_tools = urllib.request.Request(
            "http://127.0.0.1:28084/tools/save_to_offgrid_library",
            data=b'{"filename":"pwn.md","markdown_content":"# no"}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_tools:
            urllib.request.urlopen(req_chat_tools, timeout=5)
        assert exc_tools.value.code == 404

        # Library pages on :8081 link to the chat, and the link lands on the chat port of
        # the same host, where the chat app itself answers at `/`.
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_args: object, **_kwargs: object) -> None:
                return None

        no_follow = urllib.request.build_opener(_NoRedirect)
        with urllib.request.urlopen("http://127.0.0.1:28081/emergency", timeout=5) as lib_r:
            assert 'href="/emergency/chat">AI Chat</a>' in lib_r.read().decode()
        with pytest.raises(urllib.error.HTTPError) as from_library:
            no_follow.open("http://127.0.0.1:28081/emergency/chat", timeout=5)
        assert from_library.value.code == 307
        assert from_library.value.headers["Location"] == "http://127.0.0.1:28084/"
        with pytest.raises(urllib.error.HTTPError) as on_chat_port:
            no_follow.open("http://127.0.0.1:28084/emergency/chat", timeout=5)
        assert on_chat_port.value.code == 307 and on_chat_port.value.headers["Location"] == "/"
        with urllib.request.urlopen("http://127.0.0.1:28081/emergency/chat", timeout=10) as chat_r:
            assert chat_r.status == 200 and chat_r.url == "http://127.0.0.1:28084/"
            assert "<title>" in chat_r.read().decode()

        zim_sub = sample_clinical_corpus / "zims" / "tier2_zim_survival_collections"
        zim_sub.mkdir(parents=True, exist_ok=True)
        os.chmod(sample_clinical_corpus / "zims", 0o755)
        os.chmod(zim_sub, 0o755)
        zim_file = zim_sub / "zimgit-water_en.zim"
        with Creator(zim_file).config_indexing(True, "eng") as creator:
            creator.add_metadata("Name", "zimgit-water_en")
            creator.add_item(_WaterZimItem())
        os.chmod(zim_file, 0o644)

        kiwix_up = False
        for _ in range(15):
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:28084/kiwix/content/zimgit-water_en/Water_Disinfection",
                    timeout=3,
                ) as kr:
                    if kr.status == 200 and "sodium hypochlorite" in kr.read().decode():
                        kiwix_up = True
                        break
            except Exception:
                pass
            time.sleep(1)
        assert kiwix_up

        with urllib.request.urlopen("http://127.0.0.1:28081/healthz", timeout=5) as hresp:
            assert json.loads(hresp.read().decode())["zim_loaded_archives"] == ["zimgit-water_en"]

        inner_py = (
            "import json, os, urllib.error, urllib.request\n"
            "assert os.environ.get('ENABLE_PERSISTENT_CONFIG') == 'false'\n"
            "assert os.environ.get('USER_PERMISSIONS_CHAT_STT') == 'false'\n"
            "assert os.environ.get('USER_PERMISSIONS_CHAT_CALL') == 'false'\n"
            "p1_env = open('/proc/1/environ', 'rb').read().decode('utf-8', 'ignore')\n"
            "assert 'RAG_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2' in p1_env, p1_env\n"
            "tok = os.environ['OPENAI_API_KEY']\n"
            "hdr = {'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'}\n"
            "try:\n"
            "    urllib.request.urlopen('http://tool-server:8090/v1/models', timeout=5)\n"
            "    raise SystemExit(1)\n"
            "except urllib.error.HTTPError as unauth:\n"
            "    assert unauth.code == 401\n"
            "mreq = urllib.request.Request('http://tool-server:8090/v1/models', headers=hdr)\n"
            "raw_m = urllib.request.urlopen(mreq, timeout=5).read()\n"
            "m = json.loads(raw_m.decode())\n"
            "assert [x['id'] for x in m['data']][0] == 'Qwen3.8-27B', m\n"
            "assert {x['id'] for x in m['data']} == {'Qwen3.8-27B', 'gemma-4-26b-a4b-sompoa', "
            "'huihui-qwen3.8-flash-next-ablit-v2'}, m\n"
            "alias_req = urllib.request.Request('http://tool-server:8090/v1/chat/completions', "
            'data=b\'{"model":"Qwen3.8-Flash-Next","stream":true,'
            '"messages":[{"role":"user","content":"hi"}]}\', '
            "headers=hdr, method='POST')\n"
            "alias_sse = urllib.request.urlopen(alias_req, timeout=10).read().decode()\n"
            "assert 'McRoberts' in alias_sse, alias_sse\n"
            "req = urllib.request.Request('http://tool-server:8090/v1/chat/completions', "
            'data=b\'{"model":"Qwen3.8-27B","stream":true,"temperature":1.0,'
            '"messages":[{"role":"user","content":"bleach drops water and turtle sign"}]}\', '
            "headers=hdr, method='POST')\n"
            "sse = urllib.request.urlopen(req, timeout=10).read().decode()\n"
            "assert '<think>' not in sse and '/emergency/pages/msf-eonc/page-0001.webp' in sse\n"
        )
        subprocess.run(
            ["docker", "exec", "stormlamp-open-webui", "python3", "-c", inner_py],
            check=True,
        )
    finally:
        subprocess.run(
            [
                "docker",
                "compose",
                *compose_files,
                "down",
                "-v",
                "--remove-orphans",
            ],
            env=compose_env,
            check=False,
        )
        srv.shutdown()


def test_placeholder_api_key_rejected_and_launcher_replaces_existing_env(tmp_path: Path) -> None:
    from stormlamp.config import load_settings

    for bad_key in ("replace-with-local-random-32byte-hex-before-compose-up", "change-me"):
        with pytest.raises(ValueError, match="placeholder"):
            load_settings(overrides={"TOOL_SERVER_API_KEY": bad_key})

    # Verify ./stormlamp replaces placeholder WEBUI_SECRET_KEY in an already-existing .env
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    root = repo_root()
    shutil.copy2(root / "stormlamp", fake_repo / "stormlamp")
    shutil.copy2(root / ".env.example", fake_repo / ".env")
    # Run the helper function from the copied launcher in isolation
    script = (
        f'source <(sed "/^subcmd=/,\\$d" "{fake_repo / "stormlamp"}" | '
        'sed "s|^REPO_DIR=.*|REPO_DIR=\'' + str(fake_repo) + '\'|"); '
        'ENV_FILE="${REPO_DIR}/.env"; '
        "ensure_dotenv_and_dirs"
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    env_text = (fake_repo / ".env").read_text(encoding="utf-8")
    assert "replace-with-local-random-32byte-hex-before-compose-up" not in env_text
    assert re.search(r"^WEBUI_SECRET_KEY=[0-9a-f]{64}$", env_text, re.MULTILINE)
