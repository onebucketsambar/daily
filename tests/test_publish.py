# tests/test_publish.py
import json

import pytest

from daily import publish
from tests.test_schema import CFG, ISSUE

CFG = {**CFG, "site": {**CFG["site"], "title": "Daily", "base_url": "https://news.test"},
       "delivery": {"slack_user": "U123"}}


class Recorder:
    def __init__(self, fail_on=None):
        self.cmds, self.posts, self.fail_on = [], [], fail_on

    def sh(self, cmd, **kw):
        self.cmds.append(cmd)
        line = " ".join(map(str, cmd))
        if self.fail_on and self.fail_on in line:
            raise publish.subprocess.CalledProcessError(1, cmd, stderr="boom")
        rc = 1 if "diff --cached --quiet" in line else 0  # 1 = there are staged changes to commit
        return publish.subprocess.CompletedProcess(cmd, rc, stdout="", stderr="")

    def post(self, token, channel, text):
        self.posts.append((token, channel, text))


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(ISSUE))
    return tmp_path


ENV = {"SLACK_BOT_TOKEN": "xoxb-t", "GITHUB_TOKEN": "ghp-t"}


def test_digest_text():
    text = publish.digest_text(ISSUE, CFG)
    assert "Model X ships" in text and "India v Australia" in text and "Z: Do z." in text
    assert "https://news.test/issues/2026-12-21.html" in text
    assert "India v Australia, 1st Test (Sat 26 Dec)" in text  # fixtures carry their date


def test_digest_mentions_skipped_polish():
    assert "Polish skipped: quota" in publish.digest_text(ISSUE, CFG, skipped="quota")


def test_run_builds_pushes_posts_and_marks_done(repo):
    r = Recorder()
    publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV)
    flat = [" ".join(map(str, c)) for c in r.cmds]
    assert any("build.py" in c for c in flat)
    assert any(c.startswith("git add data issues s index.html archive.html feed.xml") for c in flat)
    assert any("git commit" in c and "Digest 2026-12-21" in c for c in flat)
    assert any("push" in c for c in flat)
    assert not any("ghp-t" in c for c in flat)  # token never on the command line
    assert r.posts[0][:2] == ("xoxb-t", "U123")
    assert (repo / "state" / "2026-12-21.done").exists()


def test_dry_run_never_commits_or_pushes(repo):
    r = Recorder()
    publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV, dry_run=True)
    flat = [" ".join(map(str, c)) for c in r.cmds]
    assert not any("commit" in c or "push" in c for c in flat)
    assert r.posts[0][2].startswith("[dry run]")


def test_rebase_conflict_aborts_and_raises(repo):
    r = Recorder(fail_on="pull")
    with pytest.raises(publish.subprocess.CalledProcessError):
        publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV)
    assert any("rebase --abort" in " ".join(map(str, c)) for c in r.cmds)
    assert not (repo / "state" / "2026-12-21.done").exists()


def test_notify_failure_posts_and_marks(repo):
    r = Recorder()
    publish.notify_failure("2026-12-21", "gather", "no candidates", CFG, root=repo, post=r.post, env=ENV)
    assert "gather" in r.posts[0][2] and "no candidates" in r.posts[0][2]
    assert (repo / "state" / "2026-12-21.failed").exists()
