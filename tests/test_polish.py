# tests/test_polish.py
import copy
import json

from daily import polish
from tests.test_schema import ISSUE

CFG = {"writer": {"polish": "gemini", "model": "m"}, "reader": "r"}


def setup(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(ISSUE))
    return tmp_path


def fake(rewrite):
    def call(model, key, prompt):
        items = json.loads(prompt.split("ITEMS:\n", 1)[1])
        return {"items": [{"id": i["id"], "text": rewrite(i["text"])} for i in items]}
    return call


def run(tmp_path, call, env={"GEMINI_API_KEY": "k"}, cfg=CFG):
    return polish.polish("2026-12-21", cfg, root=tmp_path, call=call, env=env, env_file=tmp_path / "no-env")


def issue(tmp_path):
    return json.loads((tmp_path / "data" / "2026-12-21.json").read_text())


def test_rewrites_prose_only(tmp_path):
    setup(tmp_path)
    assert run(tmp_path, fake(lambda s: s.upper())) == "polished"
    d = issue(tmp_path)
    mk = d["sections"]["must_know"][0]
    assert mk["summary"] == "IT SHIPPED. IT IS FAST." and mk["headline"] == "Model X ships"
    assert d["sections"]["idea"][0]["pitch"] == "DO Z."
    assert d["sections"]["sports"][0]["url"] == ISSUE["sections"]["sports"][0]["url"]


def test_invented_number_skips_and_keeps_file(tmp_path):
    setup(tmp_path)
    before = (tmp_path / "data" / "2026-12-21.json").read_text()
    reason = run(tmp_path, fake(lambda s: s + " Up 40%."))
    assert "40" in reason
    assert (tmp_path / "data" / "2026-12-21.json").read_text() == before
    assert (tmp_path / "work" / "2026-12-21" / "polish_skipped").exists()


def test_error_or_missing_key_skips(tmp_path):
    setup(tmp_path)
    def boom(*a):
        raise OSError("429 quota")
    assert "429" in run(tmp_path, boom)
    assert "GEMINI_API_KEY" in run(tmp_path, fake(str), env={})


def test_off_does_nothing(tmp_path):
    setup(tmp_path)
    cfg = copy.deepcopy(CFG); cfg["writer"]["polish"] = "off"
    assert run(tmp_path, fake(str.upper), cfg=cfg) == "off"
    assert issue(tmp_path) == ISSUE


def test_numbers_guard():
    assert polish.new_numbers("Raised 40 crore in 2026", "In 2026 it raised 40 crore") == set()
    assert polish.new_numbers("Raised 40 crore", "Raised 45 crore") == {"45"}


def test_key_falls_back_to_env_file(tmp_path):
    setup(tmp_path)
    f = tmp_path / "env"
    f.write_text("SLACK_BOT_TOKEN=x\nGEMINI_API_KEY=AQ.from-file\n")
    seen = []

    def call(model, key, prompt):
        seen.append(key)
        return fake(str)(model, key, prompt)

    assert polish.polish("2026-12-21", CFG, root=tmp_path, call=call, env={}, env_file=f) == "polished"
    assert seen == ["AQ.from-file"]
