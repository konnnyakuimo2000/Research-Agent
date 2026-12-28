"""scripts/backup.sh と restore.sh: 失敗しても秘密の値を残さず、壊れた写しで今の記録を失わない。

docker は代わりの小さなスクリプトに差し替える（`docker run` は -v の対応どおりに住所を置き換えて、この PC の sh で動かす）。
"""
import os
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from tests.test_deploy_config import ROOT, _bash

FAKE_DOCKER = r'''#!/usr/bin/env bash
# テスト用の docker。FAKE_DOCKER_FAIL=run で docker run を失敗させる
case "$1" in
  info) exit 0 ;;
  image) exit 0 ;;
  compose) [ "${FAKE_DOCKER_FAIL:-}" = compose ] && { echo "fake docker: compose failed" >&2; exit 1; }
           exit 0 ;;                       # ps -q: 何も動いていない
  run) ;;
  *) echo "fake docker: $*" >&2; exit 2 ;;
esac
[ "${FAKE_DOCKER_FAIL:-}" = run ] && { echo "fake docker: run failed" >&2; exit 1; }
shift
from=(); to=()
while [ $# -gt 0 ]; do
  case "$1" in
    --rm) shift ;;
    --network) shift 2 ;;
    -v) spec="$2"; spec="${spec%:ro}"; host="${spec%:*}"; ctr="${spec##*:}"
        command -v cygpath >/dev/null && host="$(cygpath -u "$host")"   # Windows: tar が C: を別の機械と読まないように
        from+=("$ctr"); to+=("$host"); shift 2 ;;
    *) break ;;
  esac
done
shift                                      # イメージの名前
args=()
for a in "$@"; do
  for i in "${!from[@]}"; do a="${a//${from[$i]}/${to[$i]}}"; done
  args+=("$a")
done
exec "${args[@]}"
'''

# Windows では /tmp/... のような住所を Python が読めないので、C:/... に直して渡す
PYTHON3 = r'''#!/usr/bin/env bash
args=()
for a in "$@"; do
  case "$a" in /*) command -v cygpath >/dev/null && a="$(cygpath -m "$a")" ;; esac
  args+=("$a")
done
exec "{}" "${{args[@]}}"
'''


@pytest.fixture
def env(tmp_path):
    bash = _bash()
    fwd = lambda p: str(p).replace("\\", "/")   # noqa: E731
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER, encoding="utf-8", newline="\n")
    (bin_dir / "docker").chmod(0o755)
    # イメージの中の python3 の代わり（Windows の python3 はストアへの案内のことがあるので、このテストの Python を使う）
    (bin_dir / "python3").write_text(PYTHON3.format(fwd(sys.executable)), encoding="utf-8", newline="\n")
    (bin_dir / "python3").chmod(0o755)
    data = tmp_path / "runs"
    (data / "sub").mkdir(parents=True)
    with sqlite3.connect(data / "gateway.sqlite") as db:
        db.execute("create table runs (id text)")
        db.execute("insert into runs values ('r1')")
    db.close()
    (data / "sub" / "r1.events.jsonl").write_text("{}\n", encoding="utf-8")
    env_file = tmp_path / "test.env"
    env_file.write_text("AGENT_API_KEY=secret-value\n", encoding="utf-8")
    e = {**os.environ, "RA_ENV_FILE": fwd(env_file), "RA_DATA_DIR": fwd(data), "RA_IMAGE": "fake:1",
         "PATH": fwd(bin_dir) + os.pathsep + os.environ["PATH"]}

    def run(script, *args, **extra):
        return subprocess.run([bash, f"scripts/{script}", *[fwd(a) for a in args]], cwd=ROOT, env={**e, **extra},
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
    return run, tmp_path, data, env_file


def _leftovers(out: Path):
    return sorted(p.name for p in out.iterdir() if p.name.startswith(".") or not p.name.endswith(".tar.gz"))


def test_backup_holds_the_records_and_the_settings_and_leaves_nothing_else(env):
    run, tmp, data, _ = env
    out = tmp / "backups"
    r = run("backup.sh", out)
    assert r.returncode == 0, r.stderr + r.stdout
    [archive] = list(out.glob("research-agent-*.tar.gz"))
    names = {n.removeprefix("./") for n in tarfile.open(archive).getnames()}
    assert {"gateway.sqlite", "sub/r1.events.jsonl", ".env.for-backup", ".research-agent-backup"} <= names
    assert _leftovers(out) == []                                             # 一時ファイル・作業用のフォルダーなし
    if os.name != "nt":
        assert archive.stat().st_mode & 0o077 == 0                           # 持ち主だけが読める


def test_a_failed_backup_leaves_no_secret_copy_and_no_half_written_archive(env):
    run, tmp, _, _ = env
    out = tmp / "backups"
    r = run("backup.sh", out, FAKE_DOCKER_FAIL="run")
    assert r.returncode != 0
    assert list(out.iterdir()) == []                                         # .env の写しも作りかけの写しもない


def test_backup_without_a_settings_file_says_so_and_keeps_the_records(env):
    run, tmp, _, env_file = env
    env_file.unlink()
    out = tmp / "backups"
    r = run("backup.sh", out)
    assert r.returncode == 0, r.stderr
    assert "がないので" in r.stderr
    [archive] = list(out.glob("*.tar.gz"))
    assert ".env.for-backup" not in {n.removeprefix("./") for n in tarfile.open(archive).getnames()}


def test_restore_swaps_in_the_backup_and_keeps_the_current_records(env):
    run, tmp, data, env_file = env
    out = tmp / "backups"
    assert run("backup.sh", out).returncode == 0
    [archive] = list(out.glob("*.tar.gz"))
    (data / "newer.txt").write_text("after the backup", encoding="utf-8")
    r = run("restore.sh", archive)
    assert r.returncode == 0, r.stderr + r.stdout
    assert (data / "gateway.sqlite").exists() and not (data / "newer.txt").exists()
    [kept] = list(tmp.glob("runs.before-restore-*"))
    assert (kept / "newer.txt").exists()
    assert (env_file.parent / ".env.restored").read_text(encoding="utf-8") == "AGENT_API_KEY=secret-value\n"
    assert not list(tmp.glob("runs.restoring-*"))
    assert not (data / ".research-agent-backup").exists()                     # 写しの印は記録に残さない


@pytest.mark.parametrize("broken", ["not-gzip", "bad-sqlite", "empty", "unrelated", "newer-format"])
def test_a_broken_backup_leaves_the_current_records_where_they_are(env, broken):
    run, tmp, data, env_file = env
    archive = tmp / "broken.tar.gz"
    if broken == "not-gzip":
        archive.write_bytes(b"this is not a backup")
    else:
        src = tmp / "src"
        src.mkdir()
        if broken == "bad-sqlite":
            (src / "gateway.sqlite").write_bytes(b"SQLite format 3\x00" + b"\xff" * 4000)
        if broken == "unrelated":                                            # ほかの tar.gz（印も一覧の SQLite もない）
            (src / "photo.txt").write_text("holiday", encoding="utf-8")
        if broken == "newer-format":                                         # 新しい版の写し
            (src / ".research-agent-backup").write_text("format=2\n", encoding="utf-8")
            with sqlite3.connect(src / "gateway.sqlite") as db:
                db.execute("create table runs (id text)")
            db.close()
        with tarfile.open(archive, "w:gz") as t:
            for p in src.iterdir():
                t.add(p, arcname=p.name)
    before = sorted(p.relative_to(data).as_posix() for p in data.rglob("*"))
    r = run("restore.sh", archive)
    assert r.returncode != 0
    assert "今の記録はそのままです" in r.stderr
    assert sorted(p.relative_to(data).as_posix() for p in data.rglob("*")) == before
    assert not list(tmp.glob("runs.restoring-*")) and not list(tmp.glob("runs.before-restore-*"))
    assert not (env_file.parent / ".env.restored").exists()


def test_a_backup_made_before_the_marker_can_still_be_restored(env):
    run, tmp, data, _ = env
    src = tmp / "old"
    src.mkdir()
    with sqlite3.connect(src / "gateway.sqlite") as db:
        db.execute("create table runs (id text)")
        db.execute("insert into runs values ('old')")
    db.close()
    archive = tmp / "research-agent-20261101-000000.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        t.add(src / "gateway.sqlite", arcname="./gateway.sqlite")
    r = run("restore.sh", archive)
    assert r.returncode == 0, r.stderr + r.stdout
    with sqlite3.connect(data / "gateway.sqlite") as db:
        assert db.execute("select id from runs").fetchall() == [("old",)]
    db.close()


def test_restore_stops_when_it_cannot_tell_whether_the_services_are_running(env):
    run, tmp, data, _ = env
    out = tmp / "backups"
    assert run("backup.sh", out).returncode == 0
    [archive] = list(out.glob("*.tar.gz"))
    before = sorted(p.relative_to(data).as_posix() for p in data.rglob("*"))
    r = run("restore.sh", archive, FAKE_DOCKER_FAIL="compose")
    assert r.returncode != 0 and "確かめられませんでした" in r.stderr
    assert sorted(p.relative_to(data).as_posix() for p in data.rglob("*")) == before
    assert not list(tmp.glob("runs.restoring-*")) and not list(tmp.glob("runs.before-restore-*"))
