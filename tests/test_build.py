# tests/test_build.py
import json
import pathlib
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

REPO = pathlib.Path(__file__).resolve().parent.parent
FIX = REPO / "tests" / "fixtures"


def make_site(tmp_path):
    for name in ("build.py", "config.yaml"):
        shutil.copy(REPO / name, tmp_path / name)
    shutil.copytree(REPO / "daily", tmp_path / "daily")
    (tmp_path / "data").mkdir()
    issue = json.loads((FIX / "issue.json").read_text())
    issue["sections"]["must_know"][0]["topic"] = next(iter(
        __import__("yaml").safe_load((REPO / "config.yaml").read_text())["topics"]))
    issue["sections"]["try"][0]["topic"] = issue["sections"]["must_know"][0]["topic"]
    mk = issue["sections"]["must_know"][0]
    issue["sections"]["local"] = [  # India listed first on purpose: the page must still show Bangalore first
        dict(mk, topic="india", headline="Parliament passes the data bill", url="https://www.thehindu.com/n/1"),
        dict(mk, topic="bangalore", headline="Yellow Line metro opens to Electronic City", url="https://indianexpress.com/b/1"),
    ]
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(issue))
    shutil.copy(REPO / "data" / "2026-12-19.json", tmp_path / "data")  # legacy Top 5 format
    return tmp_path


def test_builds_new_and_legacy_issues(tmp_path):
    site = make_site(tmp_path)
    r = subprocess.run([sys.executable, "build.py"], cwd=site, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    index = (site / "index.html").read_text()
    for text in ("Must know", "Model X ships", "Try this", "Sports", "1st Test · Melbourne", "Idea", "07:10 IST"):
        assert text in index, text
    assert "7:42" not in index
    for text in ("The 30-second version", 'href="#mk-1"', 'id="mk-1"', "314/1", "47.2 ov", "India won by 9 wickets",
                 "05:00 IST", 'class="sb-row win"'):
        assert text in index, text
    assert "googleapis" not in index  # system font only
    lb, li = index.find("Yellow Line metro"), index.find("Parliament passes")
    brief = index[index.find('class="brief"'):index.find("</section>", index.find('class="brief"'))]
    assert '<a href="#lc-1"><span class="brief-tag">Bangalore</span>Yellow Line metro' in brief
    assert '<a href="#lc-2"><span class="brief-tag">India</span>Parliament passes' in brief
    assert 'id="lc-1"' in index and 'id="lc-2"' in index
    assert "Bangalore &amp; India" in index and -1 < index.find(">Bangalore<") < lb < index.find(">India<") < li
    assert (site / "issues" / "2026-12-19.html").exists()
    ET.fromstring((site / "feed.xml").read_bytes())
    assert "Must know" in (site / "feed.xml").read_text()


def test_bad_new_issue_fails_with_reason(tmp_path):
    site = make_site(tmp_path)
    p = site / "data" / "2026-12-21.json"
    d = json.loads(p.read_text())
    del d["sections"]["must_know"][0]["why"]
    p.write_text(json.dumps(d))
    r = subprocess.run([sys.executable, "build.py"], cwd=site, capture_output=True, text=True)
    assert r.returncode != 0 and "'why'" in r.stderr
