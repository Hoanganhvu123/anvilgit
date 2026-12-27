"""Unit and live Smart HTTP integration tests for all 6 pure-Python git_core engines."""

from __future__ import annotations

import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from anvilgit_base.config import reset_settings_cache
from anvilgit_base.git_core.diff_blame import (
    build_blame_author_summary,
    calculate_edit_radius,
    compute_diff_fingerprint,
    extract_assertion_tampers,
    extract_touched_symbols,
    lcs_line_ops,
    parse_unified_diff,
    render_unified_diff,
    resolve_file_blame,
    split_diff_by_file,
    summarize_diff_stats,
)
from anvilgit_base.git_core.hook_guard import (
    MAX_STACK_DEPTH,
    AuditChainRecorder,
    BranchRule,
    HookGuard,
    build_post_receive_dispatch_plan,
    check_blob_sizes,
    check_protected_paths,
    check_stack_depth,
    evaluate_branch_protection,
    scan_content_secrets,
    scan_diff_additions_for_secrets,
    shannon_entropy_bits,
    verify_serialized_audit_chain,
)
from anvilgit_base.git_core.object_store import (
    MODE_BLOB,
    MODE_TREE,
    ZERO_OID_SHA1,
    BareObjectStore,
    CorruptObjectError,
    GitSignature,
    RefUpdateError,
    TreeEntry,
    compute_object_id,
    format_packed_refs,
    init_bare_repo,
    parse_commit,
    parse_packed_refs,
    parse_tag,
    parse_tree,
    validate_ref_name,
)
from anvilgit_base.git_core.pkt_line import (
    DELIM_PKT,
    FLUSH_PKT,
    RESPONSE_END_PKT,
    SIDEBAND_DATA,
    SIDEBAND_ERROR,
    SIDEBAND_PROGRESS,
    PushCommand,
    build_minimal_pack,
    build_want_have_request,
    decode_pack_object_header,
    decode_pkt_line,
    demux_sideband,
    encode_pack_object_header,
    encode_pkt_line,
    encode_pkt_str,
    encode_sideband,
    format_report_status,
    format_v1_ref_advertisement,
    format_v2_capability_advertisement,
    negotiate_capabilities,
    parse_pack_header,
    parse_receive_pack_commands,
    parse_v1_ref_advertisement,
    parse_v2_command_request,
    parse_want_have_request,
    verify_pack_trailer,
)
from anvilgit_base.git_core.smart_http import (
    GitSmartHttpBridge,
    ServiceNotAllowedError,
    TraversalBlockedError,
    classify_smart_http_request,
    resolve_safe_repo_path,
    validate_repo_slug,
)
from anvilgit_base.git_core.worktree_manager import (
    WorktreeConflictError,
    WorktreeLockError,
    WorktreeManager,
)
from anvilgit_base.main import create_app

GIT_HTTP_BACKEND = Path("C:/Program Files/Git/mingw64/libexec/git-core/git-http-backend.exe")


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        check=True,
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_object_store_roundtrip_sha1_and_sha256(tmp_path: Path) -> None:
    for fmt in ("sha1", "sha256"):
        repo = init_bare_repo(tmp_path / f"bare-{fmt}.git", default_branch="main", object_format=fmt)
        store = BareObjectStore(repo, object_format=fmt)
        blob_oid = store.write_blob(b"print('anvilgit')\n")
        nested_tree = store.write_tree([TreeEntry(MODE_BLOB, "app.py", blob_oid)])
        root_tree = store.write_tree([TreeEntry(MODE_TREE, "src", nested_tree)])
        sig = GitSignature("Vance Shelby", "admin@anvil-labs.example", 1735300000, "+0000")
        c1 = store.write_commit(root_tree, [], sig, sig, "initial commit\n\nChange-Id: kmpqrstuvwxy\n")
        c2 = store.write_commit(root_tree, [c1], sig, sig, "second commit")
        tag_oid = store.write_tag(c2, "commit", "v1.0.0", "release tag", tagger=sig)

        parsed_c2 = store.read_commit(c2)
        assert parsed_c2.parents == (c1,)
        assert parsed_c2.subject == "second commit"
        parsed_c1 = store.read_commit(c1)
        assert parsed_c1.trailers()["Change-Id"] == ["kmpqrstuvwxy"]
        assert store.read_tag(tag_oid).tag_name == "v1.0.0"
        assert store.read_blob_at_path(c2, "src/app.py") == b"print('anvilgit')\n"
        assert len(store.walk_tree_entries(root_tree)) == 1
        assert len(store.log_commits(c2, limit=10)) == 2

        if fmt == "sha1":
            store.update_ref_atomic("refs/heads/main", c1, expected_old_oid=ZERO_OID_SHA1)
            with pytest.raises(RefUpdateError):
                store.update_ref_atomic("refs/heads/main", c2, expected_old_oid=ZERO_OID_SHA1)
            store.update_ref_atomic("refs/heads/main", c2, expected_old_oid=c1)
            assert store.resolve_ref("HEAD") == c2
            stats = store.compute_repo_stats()
            assert stats.corrupt_objects == []
            assert stats.branch_count == 1
            assert store.delete_ref_atomic("refs/heads/main", expected_old_oid=c2) is True

        packed = format_packed_refs({"refs/heads/main": c2})
        assert parse_packed_refs(packed)["refs/heads/main"] == c2
        with pytest.raises(RefUpdateError):
            validate_ref_name("refs/heads/bad..name")

    assert parse_commit(store.read_loose_object(c2).data, object_format="sha256").oid == c2
    assert parse_tree(store.read_loose_object(root_tree).data, object_format="sha256").lookup("src") is not None
    assert parse_tag(store.read_loose_object(tag_oid).data, object_format="sha256").target_oid == c2

    # Corrupt detection
    blob_path = store._loose_path(blob_oid)
    blob_path.write_bytes(b"not-zlib")
    with pytest.raises(CorruptObjectError):
        store.read_loose_object(blob_oid)
    assert compute_object_id("blob", b"abc", "sha1") != compute_object_id("blob", b"abc", "sha256")


def test_pkt_line_protocol_v1_v2_sideband_and_pack() -> None:
    pkt, next_pos = decode_pkt_line(encode_pkt_str("hello") + FLUSH_PKT + DELIM_PKT + RESPONSE_END_PKT)
    assert pkt.text == "hello\n"
    d_flush, p2 = decode_pkt_line(FLUSH_PKT + DELIM_PKT + RESPONSE_END_PKT)
    d_delim, p3 = decode_pkt_line(FLUSH_PKT + DELIM_PKT + RESPONSE_END_PKT, p2)
    d_end, _ = decode_pkt_line(FLUSH_PKT + DELIM_PKT + RESPONSE_END_PKT, p3)
    assert d_flush.is_flush and d_delim.is_delim and d_end.is_response_end and next_pos > 4

    oid1 = "a" * 40
    oid2 = "b" * 40
    adv = format_v1_ref_advertisement(
        "git-upload-pack",
        {"refs/heads/main": oid1, "refs/tags/v1.0.0": oid2},
        symref_head="refs/heads/main",
    )
    parsed_adv = parse_v1_ref_advertisement(adv)
    assert parsed_adv.service == "git-upload-pack"
    assert parsed_adv.refs["refs/heads/main"] == oid1
    assert parsed_adv.symrefs["HEAD"] == "refs/heads/main"
    assert "side-band-64k" in negotiate_capabilities(["side-band-64k", "agent=test"], parsed_adv.capabilities)

    v2_adv = format_v2_capability_advertisement()
    assert b"version 2" in v2_adv
    v2_req = parse_v2_command_request(encode_pkt_str("command=ls-refs") + encode_pkt_str("agent=ag") + DELIM_PKT + encode_pkt_str("peel") + FLUSH_PKT)
    assert v2_req.command == "ls-refs" and v2_req.args == ("peel",)

    sb = encode_sideband(SIDEBAND_DATA, b"PACKDATA") + encode_sideband(SIDEBAND_PROGRESS, b"Counting\n") + encode_sideband(SIDEBAND_ERROR, b"denied\n") + FLUSH_PKT
    demuxed = demux_sideband(sb)
    assert bytes(demuxed.pack_bytes) == b"PACKDATA"
    assert demuxed.has_errors is True
    assert demuxed.summary()["pack_size"] == 8

    wh = build_want_have_request([oid1], [oid2], capabilities=["side-band-64k"], depth=2, done=True)
    parsed_wh = parse_want_have_request(wh)
    assert parsed_wh.wants == (oid1,) and parsed_wh.haves == (oid2,) and parsed_wh.depth == 2 and parsed_wh.done

    upd_raw = encode_pkt_line(f"{'0' * 40} {oid1} refs/heads/feat\x00report-status push-options\n".encode()) + FLUSH_PKT + encode_pkt_str("trail=TRL-1") + FLUSH_PKT
    upd = parse_receive_pack_commands(upd_raw)
    assert upd.commands[0].is_create and upd.push_options == ("trail=TRL-1",)
    rep = format_report_status("ok", {"refs/heads/feat": None, "refs/heads/main": "protected"})
    assert b"ok refs/heads/feat" in rep and b"ng refs/heads/main protected" in rep

    pack = build_minimal_pack([(3, b"hello pack")])
    ph = parse_pack_header(pack)
    assert ph.version == 2 and ph.object_count == 1
    obj_hdr_bytes = encode_pack_object_header(3, 500)
    obj_hdr = decode_pack_object_header(obj_hdr_bytes, 0)
    assert obj_hdr.obj_type == 3 and obj_hdr.uncompressed_size == 500
    ok, _, _ = verify_pack_trailer(pack)
    assert ok is True


def test_smart_http_guards_and_live_git_clone_push(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage_root = tmp_path / "git_repos"
    storage_root.mkdir()
    db_file = tmp_path / "smart_http.db"
    monkeypatch.setenv("ANVILGIT_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("ANVILGIT_GIT_STORAGE_DIR", str(storage_root))
    monkeypatch.setenv("ANVILGIT_GIT_HTTP_BACKEND", str(GIT_HTTP_BACKEND))
    reset_settings_cache()

    # Unit guard tests
    with pytest.raises(TraversalBlockedError):
        validate_repo_slug("../etc")
    with pytest.raises(TraversalBlockedError):
        resolve_safe_repo_path(storage_root, "anvil-labs", "..%2fsecret", must_exist=False)
    with pytest.raises(ServiceNotAllowedError):
        classify_smart_http_request("GET", "anvil-labs", "demo", "info/refs", "")
    with pytest.raises(ServiceNotAllowedError):
        classify_smart_http_request("GET", "anvil-labs", "demo", "info/refs", "service=evil-exec")

    bridge = GitSmartHttpBridge(storage_root, GIT_HTTP_BACKEND)
    bridge.ensure_bare_repo("anvil-labs", "demo", default_branch="main")
    app = create_app()
    client = TestClient(app)

    r_adv = client.get("/git/anvil-labs/demo.git/info/refs?service=git-upload-pack")
    assert r_adv.status_code == 200
    assert "x-git-upload-pack-advertisement" in r_adv.headers.get("content-type", "")
    assert client.get("/git/anvil-labs/demo.git/info/refs?service=git-receive-pack").status_code == 200
    assert client.get("/git/anvil-labs/..%2fetc.git/info/refs?service=git-upload-pack").status_code == 400
    assert client.get("/git/anvil-labs/missing.git/info/refs?service=git-upload-pack").status_code == 404

    if not GIT_HTTP_BACKEND.is_file():
        pytest.skip("git-http-backend not installed")

    # Live uvicorn server verifying real `git clone` and `git push`!
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        remote_url = f"http://127.0.0.1:{port}/git/anvil-labs/demo.git"
        work1 = tmp_path / "work1"
        work1.mkdir()
        _run_git(work1, "init", "-b", "main")
        _run_git(work1, "config", "user.name", "Anvil Bot")
        _run_git(work1, "config", "user.email", "bot@anvil-labs.example")
        (work1 / "README.md").write_text("# AnvilGit Live Smart HTTP\n", encoding="utf-8")
        _run_git(work1, "add", "README.md")
        _run_git(work1, "commit", "-m", "feat: live push via smart http")
        _run_git(work1, "remote", "add", "origin", remote_url)
        _run_git(work1, "push", "-u", "origin", "main")

        clone_dir = tmp_path / "cloned"
        _run_git(tmp_path, "clone", remote_url, str(clone_dir))
        assert (clone_dir / "README.md").read_text(encoding="utf-8") == "# AnvilGit Live Smart HTTP\n"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        reset_settings_cache()


def test_worktree_manager_full_lifecycle(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.name", "Anvil Bot")
    _run_git(repo, "config", "user.email", "bot@anvil-labs.example")
    (repo / "base.txt").write_text("v1\n", encoding="utf-8")
    _run_git(repo, "add", "base.txt")
    _run_git(repo, "commit", "-m", "init")

    mgr = WorktreeManager(tmp_path / "worktrees", default_lease_seconds=120)
    wt = mgr.create(repo, "agent/task-1", agent_id="claude-01", base_ref="main", worktree_id="wt-t1")
    with pytest.raises(WorktreeConflictError):
        mgr.create(repo, "agent/task-1", agent_id="claude-02", base_ref="main", worktree_id="wt-t2")

    (Path(wt.worktree_path) / "dirty.txt").write_text("wip\n", encoding="utf-8")
    st = mgr.status("wt-t1")
    assert st.clean is False and "dirty.txt" in st.untracked_files

    mgr.lock("wt-t1", reason="eval running")
    with pytest.raises(WorktreeLockError):
        mgr.remove("wt-t1")
    mgr.unlock("wt-t1")
    assert mgr.check_merge_base("wt-t1", "main")["can_fast_forward"] is True
    assert mgr.reconcile_registry(repo)["healthy"] is True
    mgr.renew_lease("wt-t1", extend_seconds=600)
    assert mgr.snapshot_summary(repo_path=repo)["total_live"] == 1

    # Simulate expiry and prune unlocked dirty worktree cleanly
    mgr.get("wt-t1").lease_expires_at = time.time() - 5
    pruned = mgr.prune(repo, force_dirty=True)
    assert "wt-t1" in pruned.reaped_worktree_ids
    assert mgr.list_worktrees(repo_path=repo) == []


def test_diff_blame_tamper_and_edit_radius() -> None:
    old = "def calc(x):\n    return x * 2\n"
    new = "def calc(x):\n    if x < 0:\n        return 0\n    return x * 2\n"
    assert any(op[0] == "add" for op in lcs_line_ops(old.splitlines(), new.splitlines()))
    diff = render_unified_diff(old, new, old_path="src/calc.py", new_path="src/calc.py")
    parsed = parse_unified_diff(diff)
    assert len(parsed) == 1 and parsed[0].additions == 2
    assert "calc" in extract_touched_symbols(diff)["src/calc.py"]
    assert summarize_diff_stats(diff)["total_additions"] == 2
    assert len(compute_diff_fingerprint(diff)) == 64

    tamper_diff = (
        "diff --git a/src/payments/charge.py b/src/payments/charge.py\n"
        "--- a/src/payments/charge.py\n"
        "+++ b/src/payments/charge.py\n"
        "@@ -1,2 +1,3 @@ def run():\n"
        " def run():\n"
        "+    except Exception: pass\n"
        "diff --git a/tests/test_charge.py b/tests/test_charge.py\n"
        "--- a/tests/test_charge.py\n"
        "+++ b/tests/test_charge.py\n"
        "@@ -1,3 +1,3 @@ def test_ok():\n"
        "-    assert charge(10) == 10\n"
        "+    assert True\n"
        "+@pytest.mark.skip\n"
    )
    tampers = extract_assertion_tampers(tamper_diff)
    rule_ids = {t.rule_id for t in tampers}
    assert {"python_assert_removed", "tautology_assert_added", "test_skip_added", "broad_except_swallow"} <= rule_ids
    assert len(split_diff_by_file(tamper_diff)) == 2

    radius = calculate_edit_radius(tamper_diff, ["src/ui/**"])
    assert len(radius.collateral_files) == 2 and radius.risk_tier in ("high", "critical")

    blame = resolve_file_blame(
        [
            ("1" * 40, "Alice", "a@x.dev", 100, "a\nb\n"),
            ("2" * 40, "Bob", "b@x.dev", 200, "a\nc\nb\n"),
        ]
    )
    assert blame[1].author_name == "Bob"
    summary = build_blame_author_summary(blame)
    assert summary[0]["author"] == "Alice" and summary[0]["lines"] == 2


def test_hook_guard_secrets_protection_stack_and_audit_chain() -> None:
    fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
    fake_gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
    hits = scan_content_secrets(f"k={fake_aws}\nt={fake_gh}\n", file_path="cfg.py")
    assert {h.rule_id for h in hits} >= {"aws_access_key", "github_token"}
    assert shannon_entropy_bits("Ab9$xK2!mQ7#pL4") > 3.5

    diff_hits = scan_diff_additions_for_secrets(
        f"diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,1 +1,2 @@\n x=1\n+tok='{fake_gh}'\n"
    )
    assert len(diff_hits) == 1 and diff_hits[0].lineno == 2

    assert check_stack_depth(MAX_STACK_DEPTH) is None
    assert check_stack_depth(MAX_STACK_DEPTH + 1) is not None
    assert len(check_blob_sizes({"big.bin": 30_000_000}, max_bytes=1024)) == 1
    assert len(check_protected_paths([".github/workflows/ci.yml"], actor_role="developer")) == 1
    assert check_protected_paths([".github/workflows/ci.yml"], actor_role="maintainer") == []

    guard = HookGuard(rules=(BranchRule(pattern="main", block_force_push=True, block_delete=True, require_trail_gate=True),))
    cmd_del = PushCommand("1" * 40, "0" * 40, "refs/heads/main")
    assert len(evaluate_branch_protection(cmd_del, guard.rules)) >= 1

    decision = guard.evaluate_pre_receive(
        "anvil-labs",
        "anvil-core",
        [cmd_del],
        blobs_by_path={"a.py": f"k='{fake_aws}'"},
        stack_depth=6,
        non_fast_forward_refs={"refs/heads/main"},
        trail_gate_passed=False,
    )
    assert decision.allowed is False
    assert b"ng refs/heads/main" in guard.format_rejection_report(decision)

    plan = build_post_receive_dispatch_plan("anvil-labs", "anvil-core", [PushCommand("0" * 40, "1" * 40, "refs/heads/main")])
    assert plan["trigger_ci"] is True and "push" in plan["webhook_events"]

    recorder = AuditChainRecorder()
    recorder.append("push", "anvil-labs", "anvil-core", "alice", {"ok": True})
    recorder.append("merge", "anvil-labs", "anvil-core", "bob", {"batch": "BTC-1"})
    assert recorder.verify_chain()[0] is True
    exported = recorder.entries()
    assert verify_serialized_audit_chain(exported)[0] is True
    exported[0]["payload"]["ok"] = False
    assert verify_serialized_audit_chain(exported)[0] is False
