"""CaptionMiner: a reply that cannot be read is not the answer "no figures"."""

import download_and_extract
import pytest

from libs.caption.Caption_miner import CaptionMiner, RETRY_NOTE


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def predict(self, prompt):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def mine(*replies):
    llm = FakeLLM(*replies)
    return CaptionMiner([{"label": "Figure 4", "caption": "a Cycling."}], llm=llm), llm


def test_self_corrected_reply_is_read_without_a_retry():
    cm, llm = mine('[["4","a"],["6","a"]]\n\nWait, 6a is a photograph.\n\n[["4","a"]]')
    assert cm.index == [["4", "a"]] and cm.error is None and len(llm.prompts) == 1


def test_unreadable_reply_is_retried_once():
    cm, llm = mine("Figures 4a and 5b.", '[["4","a"]]')
    assert cm.index == [["4", "a"]] and cm.error is None
    assert llm.prompts[1] == llm.prompts[0] + RETRY_NOTE


def test_two_unreadable_replies_are_an_error():
    cm, llm = mine("Figures 4a and 5b.", "Sorry, 4a and 5b.")
    assert not cm.index and cm.cycle_figure_index is None
    assert "not usable JSON" in cm.error and len(llm.prompts) == 2


def test_list_without_one_usable_entry_is_an_error():
    cm, _ = mine('[["4"]]', '[["4"]]')
    assert not cm.index and cm.error


def test_failed_call_is_an_error():
    cm, llm = mine(RuntimeError("Not logged in"))
    assert not cm.index and cm.error == "Not logged in" and len(llm.prompts) == 1


def test_empty_list_is_a_valid_answer():
    cm, llm = mine("[]")
    assert not cm.index and cm.error is None and len(llm.prompts) == 1


@pytest.mark.parametrize("reply, status", [("[]", "no_target_figures"),
                                           ("Figure 4a.", "caption_mining_failed")])
def test_pipeline_status(tmp_path, monkeypatch, reply, status):
    from types import SimpleNamespace
    from libs.monitor.store import TERMINAL_STATUSES

    class Pages(SimpleNamespace):
        def __init__(self, *args, **kwargs):
            super().__init__(metadata={"title": "T"}, texts=[], experimental_texts=[],
                             caption=[{"label": "Figure 4", "caption": "a Cycling."}])

    issues = []
    monkeypatch.setattr(download_and_extract, "Preprocessing", Pages)
    monkeypatch.setattr(download_and_extract, "build_text_llm", lambda **kw: FakeLLM(reply, reply))
    monkeypatch.setattr(download_and_extract, "report_issue", lambda kind, *a, **kw: issues.append(kind))
    monkeypatch.setattr("libs.formulations.scan_formulations", lambda *a, **kw: {})
    monkeypatch.setattr("libs.formulations.prompt_context", lambda scan: "")

    result = download_and_extract._run_extraction_pipeline(
        "10.1/x", "local", "x.pdf", tmp_path / "x", sources=("figures",))
    assert result["status"] == status and issues == [status]
    assert (status in TERMINAL_STATUSES) == (status == "no_target_figures")
    assert bool(result.get("warnings")) == (status == "caption_mining_failed")


class TestRequestedPanels:
    def test_parse(self):
        from libs.caption.Caption_miner import parse_figure_panels
        assert parse_figure_panels("2a, 5(b),Fig. 10,S3c,2a") == [["2", "a"], ["5", "b"], ["10", ""], ["S3", "c"]]
        assert parse_figure_panels(None) == []

    @pytest.mark.parametrize("bad", ["a", "2a-c", "table 1"])
    def test_anything_else_is_rejected(self, bad):
        from libs.caption.Caption_miner import parse_figure_panels
        with pytest.raises(ValueError):
            parse_figure_panels(bad)

    def test_requested_panels_join_the_selected_ones(self):
        from libs.caption.Caption_miner import CaptionMiner
        miner = CaptionMiner([], llm=type("L", (), {"predict": lambda self, p: '[["3", "a"]]'})())
        miner.add_panels([["3", "a"], ["2", "b"]])
        assert miner.index == miner.cycle_figure_index == [["3", "a"], ["2", "b"]]
