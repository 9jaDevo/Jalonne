"""Validate projects.v1 in j doctor without modifying files or disclosing paths."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

binary = Path(sys.argv[1]).resolve()
fault_binary = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
if not __debug__:
    raise RuntimeError("Run with assertions enabled")

PLACE = "$XDG_STATE_HOME/jarvis, or ~/.local/state/jarvis by default"
DAMAGED = "damaged or incompatible. Run j scan --clear, then scan again"
UNSAFE = (
    "check projects.v1 is a regular file you own, mode 0600, one link. "
    f"It is in {PLACE}"
)
UNREADABLE = f"cannot read projects.v1 in {PLACE}"


def run(exe, *args, code=0, extra_env=None):
    argv = ["git", "-c", "maintenance.auto=false", *args] if exe == "git" else [exe, *args]
    run_env = env if extra_env is None else {**env, **extra_env}
    proc = sp.run(argv, cwd=cwd, env=run_env, stdin=sp.DEVNULL, capture_output=True, timeout=15)
    assert proc.returncode == code, (argv[:4], proc.returncode, proc.stdout, proc.stderr)
    return proc


def snapshot(base):
    state = {}
    for p in base.rglob("*"):
        st = p.lstat()
        rel = p.relative_to(base)
        if p.is_symlink():
            data = os.readlink(p)
        elif p.is_file():
            data = p.read_bytes()
        else:
            data = None
        state[rel] = (st.st_mode, data)
    return state


def check_doctor(exe=None, code=0, extra_env=None, **expected):
    exe = exe or binary
    before = snapshot(root)
    proc = run(exe, "doctor", "--json", code=code, extra_env=extra_env)
    assert not proc.stderr, proc.stderr
    assert b"private-marker" not in proc.stdout, proc.stdout
    assert os.fsencode(root) not in proc.stdout, proc.stdout
    report = json.loads(proc.stdout)
    assert set(report) == {"schema", "checks", "exit_code"}, report
    assert report["schema"] == 1 and report["exit_code"] == code, report
    for row in report["checks"]:
        assert set(row) <= {"id", "status", "detail", "hint"}, row
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    details = {c["id"]: c["detail"] for c in report["checks"]}
    for key, value in expected.items():
        assert key in statuses, (key, statuses)
        assert statuses[key] == value, (key, statuses[key], value, details.get(key))

    plain = run(exe, "doctor", code=code, extra_env=extra_env)
    assert not plain.stderr, plain.stderr
    assert b"private-marker" not in plain.stdout, plain.stdout
    assert os.fsencode(root) not in plain.stdout, plain.stdout
    assert snapshot(root) == before
    return details


with tempfile.TemporaryDirectory(prefix="jarvis-doctor-index-") as home:
    cwd = root = Path(home).resolve()
    env = dict(
        PATH=os.environ["PATH"],
        HOME=str(root),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="file",
        LC_ALL="C",
        GIT_CEILING_DIRECTORIES=str(root.parent),
        XDG_STATE_HOME=str(root / "state"),
    )

    # Before any state exists, project_index is optional and skipped.
    details = check_doctor(code=0, state="SKIPPED", history="SKIPPED", project_index="SKIPPED")
    assert details["project_index"] == "no readable state directory", details

    # Create a synthetic project tree and a session so state and history pass.
    workspace = root / "private-marker-projects"
    repo = workspace / "private-marker-repo"
    empty_dir = root / "private-marker-empty"
    empty_dir.mkdir()
    run("git", "init", "-q", repo)
    cwd = repo
    run(binary, "pause", "private-marker-note")
    cwd = root

    # State and history exist, but no projects.v1 yet -> optional SKIPPED.
    details = check_doctor(code=0, state="PASS", history="PASS", project_index="SKIPPED")
    assert details["project_index"] == "no project index", details

    # Valid zero-project index -> PASS (distinct from absent).
    run(binary, "scan", empty_dir)
    details = check_doctor(code=0, state="PASS", history="PASS", project_index="PASS")
    assert details["project_index"] == "project index readable", details

    # Valid index with a discovered project -> PASS, no paths/names disclosed,
    # and doctor does not walk project directories (unreadable workspace still passes).
    run(binary, "scan", workspace)
    details = check_doctor(code=0, state="PASS", history="PASS", project_index="PASS")
    assert details["project_index"] == "project index readable", details
    if os.geteuid():
        workspace.chmod(0o000)
        try:
            proc = run(binary, "doctor", "--json", code=0)
            statuses = {c["id"]: c["status"] for c in json.loads(proc.stdout)["checks"]}
            assert statuses["project_index"] == "PASS", statuses
        finally:
            workspace.chmod(0o700)

    state = root / "state" / "jarvis"
    index = state / "projects.v1"
    valid_bytes = index.read_bytes()

    # Damaged index: invalid bytes, empty file, bad magic/non-canonical path.
    for payload in (
        b"private-marker-corrupt-bytes",
        b"",
        b"JARVIS-PROJECTS-1\x00relative-private-marker\x00\x00",
    ):
        index.write_bytes(payload)
        index.chmod(0o600)
        details = check_doctor(code=1, state="PASS", history="PASS", project_index="FAIL")
        assert details["project_index"] == DAMAGED, details

    # Unsafe permissions (0644, 0400).
    index.write_bytes(valid_bytes)
    for mode in (0o644, 0o400):
        index.chmod(mode)
        details = check_doctor(code=1, state="PASS", history="PASS", project_index="FAIL")
        assert details["project_index"] == UNSAFE, details
    index.chmod(0o600)

    # Extra hard link.
    hardlink = root / "private-marker-hardlink"
    os.link(index, hardlink)
    details = check_doctor(code=1, state="PASS", history="PASS", project_index="FAIL")
    assert details["project_index"] == UNSAFE, details
    hardlink.unlink()

    # Symlink to a valid index file.
    target = root / "private-marker-target"
    target.write_bytes(valid_bytes)
    target.chmod(0o600)
    index.unlink()
    index.symlink_to(target)
    details = check_doctor(code=1, state="PASS", history="PASS", project_index="FAIL")
    assert details["project_index"] == UNSAFE, details
    index.unlink()
    target.unlink()

    # Directory in place of projects.v1.
    index.mkdir(mode=0o600)
    details = check_doctor(code=1, state="PASS", history="PASS", project_index="FAIL")
    assert details["project_index"] == UNSAFE, details
    index.rmdir()

    # Restore valid index and check unsafe state directory -> project_index SKIPPED.
    index.write_bytes(valid_bytes)
    index.chmod(0o600)
    state.chmod(0o755)
    details = check_doctor(code=1, state="FAIL", history="SKIPPED", project_index="SKIPPED")
    assert details["project_index"] == "no readable state directory", details
    state.chmod(0o700)

    # Transient I/O failure on projects.v1 -> UNKNOWN (exit 2).
    if fault_binary is not None:
        details = check_doctor(
            exe=fault_binary,
            code=2,
            extra_env={"FAULT_READ": "projects.v1"},
            state="PASS",
            history="PASS",
            project_index="UNKNOWN",
        )
        assert details["project_index"] == UNREADABLE, details

    print("ok doctor project_index validation, privacy and fault handling")
