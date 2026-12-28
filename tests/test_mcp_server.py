"""The MCP server and the Claude Code (``claude -p``) LLM backend it defaults to."""

import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

import mcp_server
from libs.llm import claude_code
from libs.llm.client import build_text_llm


# ── Claude Code backend ───────────────────────────────────────────────────

def _fake_cli(tmp_path, body):
    """An executable standing in for `claude`, written in Python."""
    path = tmp_path / "claude"
    path.write_text(f"#!{sys.executable}\n" + textwrap.dedent(body))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


ECHO_CLI = """
    import json, sys
    message = json.loads(sys.stdin.readline())["message"]
    kinds = [block["type"] for block in message["content"]]
    answer = json.dumps({"argv": sys.argv[1:], "kinds": kinds,
                         "text": message["content"][0]["text"]})
    print(json.dumps({"type": "system", "subtype": "init"}))
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": answer}))
"""


def test_complete_sends_one_isolated_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("A_LIME_CLAUDE_BIN", str(_fake_cli(tmp_path, ECHO_CLI)))
    monkeypatch.delenv("A_LIME_CLAUDE_MODEL", raising=False)

    out = json.loads(claude_code.complete("read this", image_b64="aGk=", model="sonnet"))

    assert out["text"] == "read this"
    assert out["kinds"] == ["text", "image"]
    argv = out["argv"]
    # No tools and no MCP servers, so the nested CLI cannot start A-LiME again.
    assert argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert "--system-prompt" in argv
    # OAuth sign-in is the point of this backend; --bare would disable it.
    assert "--bare" not in argv


def test_complete_without_model_uses_cli_default(tmp_path, monkeypatch):
    monkeypatch.setenv("A_LIME_CLAUDE_BIN", str(_fake_cli(tmp_path, ECHO_CLI)))
    monkeypatch.delenv("A_LIME_CLAUDE_MODEL", raising=False)
    assert "--model" not in json.loads(claude_code.complete("hi"))["argv"]


def test_cli_error_is_raised(tmp_path, monkeypatch):
    failing = _fake_cli(tmp_path, """
        import json, sys
        sys.stdin.read()
        print(json.dumps({"type": "result", "subtype": "error_during_execution",
                          "is_error": True, "result": "Not logged in"}))
        sys.exit(1)
    """)
    monkeypatch.setenv("A_LIME_CLAUDE_BIN", str(failing))
    with pytest.raises(claude_code.ClaudeCodeError, match="Not logged in"):
        claude_code.complete("hi")


def test_missing_cli_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("A_LIME_CLAUDE_BIN", str(tmp_path / "no-such-claude"))
    with pytest.raises(claude_code.ClaudeCodeError, match="A_LIME_CLAUDE_BIN"):
        claude_code.find_claude_cli()


def test_parse_stream_falls_back_to_assistant_text():
    stream = "\n".join([
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "{\"a\": 1}"}]}}),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": ""}),
    ])
    assert claude_code.parse_stream(stream) == '{"a": 1}'
    with pytest.raises(claude_code.ClaudeCodeError, match="no result"):
        claude_code.parse_stream("not json\n")


def test_text_backend_ignores_other_backends_model(monkeypatch):
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "claude-code")
    monkeypatch.setenv("A_LIME_LLM_MODEL", "qwen3.8:27b")  # e.g. left in .env for Ollama
    monkeypatch.delenv("A_LIME_CLAUDE_MODEL", raising=False)
    llm = build_text_llm()
    assert isinstance(llm, claude_code.ClaudeCodeLLM)
    assert llm.model is None

    monkeypatch.setenv("A_LIME_CLAUDE_MODEL", "haiku")
    assert build_text_llm().model == "haiku"


def test_vision_calls_route_to_claude_code(monkeypatch):
    from libs.figure import vlm_digitizer

    calls = []
    monkeypatch.setattr(claude_code, "complete",
                        lambda prompt, **kw: calls.append((prompt, kw)) or ' {"series": []} ')
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "ollama")

    model = vlm_digitizer.normalize_vlm_model("claude-code")
    assert model == "claude-code"  # not rewritten to ollama/claude-code
    assert vlm_digitizer.call_vlm(model, "digitize", "aGk=", "image/png") == '{"series": []}'
    assert vlm_digitizer.call_vlm("claude-code/sonnet", "digitize", "aGk=") == '{"series": []}'
    assert calls[0][1]["image_b64"] == "aGk=" and calls[0][1]["mime_type"] == "image/png"
    assert calls[0][1]["model"] is None and calls[1][1]["model"] == "sonnet"


# ── Tool argument building ────────────────────────────────────────────────

def test_backend_args_default_to_claude_code(monkeypatch):
    monkeypatch.delenv("A_LIME_MCP_BACKEND", raising=False)
    monkeypatch.delenv("A_LIME_CLAUDE_MODEL", raising=False)
    assert mcp_server.backend_args(None, "vlm") == [
        "--digitization-method", "vlm", "--llm-backend", "claude-code", "--vlm-model", "claude-code"]
    assert mcp_server.backend_args("sonnet", "ocr")[-4:] == [
        "--vlm-model", "claude-code/sonnet", "--llm-model", "sonnet"]


def test_backend_args_env_mode(monkeypatch):
    monkeypatch.setenv("A_LIME_MCP_BACKEND", "env")
    monkeypatch.setenv("A_LIME_VLM_MODEL", "ollama/qwen3-vl:32b")
    args = mcp_server.backend_args(None, "vlm")
    assert "--llm-backend" not in args
    assert args[args.index("--vlm-model") + 1] == "ollama/qwen3-vl:32b"


@pytest.mark.parametrize("value, expected", [
    ("figures", "figures"), ("Figures, tables", "figures,tables"), ("all", "all")])
def test_sources_accepted(value, expected):
    assert mcp_server._sources(value) == expected


def test_bad_inputs_rejected():
    with pytest.raises(mcp_server.ToolInputError):
        mcp_server._sources("figures,plots")
    with pytest.raises(mcp_server.ToolInputError):
        mcp_server._doi("not-a-doi")
    assert mcp_server._doi("https://doi.org/10.1002/batt.202300080") == "10.1002/batt.202300080"


def test_tool_argv_passes_the_cli_parser(tmp_path, monkeypatch):
    """Arguments the tools build must be accepted by download_and_extract's parser."""
    import download_and_extract

    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    si = tmp_path / "si.pdf"
    si.write_bytes(b"%PDF-1.4\n")
    monkeypatch.delenv("A_LIME_MCP_BACKEND", raising=False)
    argv = ["--pdf", str(pdf), "--doi", "10.1000/abc.1",
            *mcp_server.common_args("figures,tables", "auto", [str(si)], "extract"),
            *mcp_server.backend_args("sonnet", "vlm")]
    args = download_and_extract.parse_args(argv)
    assert args.llm_backend == "claude-code" and args.vlm_model == "claude-code/sonnet"
    assert args.sources == ("figures", "tables") and args.si == [str(si)]


# ── Result summaries ──────────────────────────────────────────────────────

def test_summarize_output(tmp_path):
    path = tmp_path / "extracted_data.json"
    (tmp_path / "knowledge_graph.ttl").write_text("")
    path.write_text(json.dumps({
        "doi": "10.1000/x", "title": "T", "provider": "local",
        "text_extraction": [{"cell": [{"name_cell": "Li||NMC"}, {"name_cell": "Li||LFP"}]}],
        "graph_digitization": {
            # VLM, schema 8+: axes per panel
            "Figure2": {"method": "vlm", "model": "claude-code/sonnet", "target_panels": ["a"],
                        "panels": {"a": {"description": "CE", "x_label": "Cycle", "x_unit": None,
                                         "y_label": "CE", "y_unit": "%", "property_fom": ["coulombic_efficiency"]}},
                        "series": [{"label": "A", "panel": "a", "data_points": [{"x": 1, "y": 99}] * 3}],
                        "warnings": ["w1", "w2", "w3", "x" * 300]},
            # OCR (MatGD)
            "Figure3": {"x_axis": {"label": "t", "unit": "h"}, "series": [
                {"label": "blue", "points": [[0, 1], [1, 2]], "pixel_points": [[0, 0], [1, 1]]}]},
            # VLM before schema 8: one flat axes block
            "Figure4": {"method": "vlm", "axes": {"x_label": "Capacity", "x_unit": "mAh/g", "y_label": "V"},
                        "series": [{"label": "B", "data_points": []}]},
        },
        "table_extraction": [{"source": {"label": "Table 1", "caption": "Conductivity"},
                              "rows": [{"label": "E1", "measurements": [{}, {}]}]}],
    }))
    s = mcp_server.summarize_output(path)
    assert s["cells_mentioned"] == ["Li||LFP", "Li||NMC"]
    fig2 = s["figures"]["Figure2"]
    assert fig2["panels"] == {"a": {"description": "CE", "n_series": 1, "x": "Cycle", "y": "CE [%]",
                                    "property": ["coulombic_efficiency"]}}
    assert fig2["n_points"] == 3 and fig2["model"] == "claude-code/sonnet"
    assert fig2["warnings"][:2] == ["w1", "w2"] and fig2["more_warnings"] == 1
    fig3 = s["figures"]["Figure3"]
    assert fig3["method"] == "ocr" and fig3["n_points"] == 2 and fig3["x"] == "t [h]"
    assert s["figures"]["Figure4"]["x"] == "Capacity [mAh/g]" and s["figures"]["Figure4"]["y"] == "V"
    assert s["tables"][0]["n_measurements"] == 2
    assert s["knowledge_graph_path"].endswith("knowledge_graph.ttl")
    assert "table_extraction" in s["available_sections"]


# ── Job lifecycle (stub pipeline in a real subprocess) ────────────────────

STUB_PIPELINE = """
    import json, os, sys, time
    from pathlib import Path

    def main(argv):
        print("stub pipeline", argv)  # pipeline chatter must land in the log, not MCP stdout
        if "--fail" in argv:
            raise RuntimeError("boom")
        if "--slow" in argv:
            time.sleep(60)
        out = Path(os.environ["STUB_OUT"]) / "extracted_data.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"doi": "10.1000/x", "title": "Stub", "graph_digitization": {}}))
        return [{"doi": "10.1000/x", "status": "extracted", "title": "Stub", "output_path": str(out)}]
"""


@pytest.fixture
def stub_manager(tmp_path, monkeypatch):
    (tmp_path / "stub_pipeline.py").write_text(textwrap.dedent(STUB_PIPELINE))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(tmp_path), os.getenv("PYTHONPATH")])))
    monkeypatch.setenv("A_LIME_MCP_PIPELINE", "stub_pipeline:main")
    monkeypatch.setenv("STUB_OUT", str(tmp_path / "out"))
    monkeypatch.setattr(mcp_server, "JOBS_DIR", tmp_path / "jobs")
    manager = mcp_server.JobManager(workers=1)
    yield manager
    manager.shutdown()


def _wait(manager, job, seconds=60):
    manager.wait(job.job_id, seconds)
    return manager.get(job.job_id)


def test_job_succeeds_and_reports_summary(stub_manager):
    job = _wait(stub_manager, stub_manager.submit("pdf", "x.pdf", ["--pdf", "x.pdf"]))
    assert job.state == "succeeded", mcp_server.log_tail(job)
    view = mcp_server._job_view(job)
    assert view["papers"][0]["summary"]["title"] == "Stub"
    assert "stub pipeline" in (job.dir / "log.txt").read_text()

    # A new server session finds the finished job on disk.
    stub_manager.jobs.clear()
    assert stub_manager.get(job.job_id).state == "succeeded"
    assert [j.job_id for j in stub_manager.all()] == [job.job_id]


def test_job_failure_is_reported(stub_manager):
    job = _wait(stub_manager, stub_manager.submit("pdf", "x.pdf", ["--fail"]))
    assert job.state == "failed" and "boom" in job.error


def test_job_can_be_cancelled(stub_manager):
    job = stub_manager.submit("pdf", "x.pdf", ["--slow"])
    stub_manager.wait(job.job_id, 0.5)
    stub_manager.cancel(job.job_id)
    job = _wait(stub_manager, job, 5)
    assert job.state == "cancelled"


def test_extra_figures_argument():
    args = mcp_server.common_args("all", "auto", None, "off", "2a,5b")
    assert args[-2:] == ["--extra-figures", "2a,5b"]
    for sources, figures in (("all", "nope"), ("tables", "2a")):
        with pytest.raises(mcp_server.ToolInputError):
            mcp_server.common_args(sources, "auto", None, "off", figures)
