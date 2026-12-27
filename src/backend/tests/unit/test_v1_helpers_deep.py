"""Comprehensive unit and adversarial tests for all 10 AnvilGit Wave 3 backend helper modules."""

from __future__ import annotations

import hashlib
import struct
import zlib
from decimal import Decimal

import pytest

from anvilgit_base.helpers import (
    ast_analysis,
    ci_dag,
    crypto,
    csv_safety,
    git_protocol,
    network,
    registry,
)
from anvilgit_base.helpers.ast_analysis import (
    analyze_python_slop,
    compare_test_sources,
    evaluate_waiver_eligibility,
)
from anvilgit_base.helpers.ci_dag import (
    DagCycleError,
    DagNode,
    DagValidationError,
    RunnerPoolSpec,
    analyze_graph_anomalies,
    build_ci_execution_plan,
    compute_critical_path,
    compute_impact_closure,
    expand_matrix_jobs,
    find_cycle_paths,
    render_plan_dot,
    render_plan_json,
    render_plan_mermaid,
    schedule_on_runners,
    topological_layers,
)
from anvilgit_base.helpers.crypto import (
    GENESIS_PREV_HASH,
    BatchVerificationItem,
    CanonicalizationError,
    MerkleProofError,
    MerkleProofStep,
    SecretKeySpec,
    SignatureError,
    append_audit_event,
    build_audit_chain,
    build_forensic_report,
    build_signature_audit_diagnostics,
    build_signed_headers,
    canonical_json_str,
    compute_merkle_root,
    create_checkpoint,
    derive_scoped_signing_key,
    diff_checkpoints,
    generate_delivery_id,
    generate_merkle_proof,
    generate_nonce,
    generate_signing_secret,
    hkdf_derive,
    parse_signature_header,
    rotate_key_ring,
    verify_audit_chain,
    verify_batch_chains,
    verify_batch_signatures,
    verify_checkpoint,
    verify_merkle_proof,
    verify_signature_with_keys,
)
from anvilgit_base.helpers.csv_safety import (
    ColumnSchema,
    CsvSafetyError,
    detect_formula_injection,
    diff_csv_rows,
    export_redacted_csv,
    inspect_csv_bytes,
    parse_safe_csv,
    sanitize_cell,
    sanitize_filename,
    write_safe_csv,
)
from anvilgit_base.helpers.git_protocol import (
    OBJ_BLOB,
    OBJ_COMMIT,
    OBJ_OFS_DELTA,
    OBJ_REF_DELTA,
    ZERO_OID_SHA1,
    BranchProtectionRule,
    DecompressionGuardError,
    DeltaFormatError,
    NamespacePolicy,
    RefLeaseExpectation,
    apply_git_delta,
    build_idx_v2,
    build_packfile,
    check_namespace_policy,
    check_ref_case_collisions,
    check_ref_directory_conflicts,
    classify_ref,
    compute_git_object_oid,
    decode_ofs_delta_distance,
    decode_pack_object_header,
    decompress_bounded_zlib,
    detect_symbolic_ref_cycles,
    encode_ofs_delta_distance,
    encode_pack_object_header,
    evaluate_ref_leases,
    expand_refspec_destination,
    normalize_branch_shorthand,
    parse_and_verify_idx_v2,
    parse_refspec,
    parse_semver_tag,
    resolve_branch_protection,
    resolve_symbolic_ref,
    sort_semver_tags,
    validate_ref_name,
    verify_packfile,
)
from anvilgit_base.helpers.network import (
    SsrfPolicy,
    build_ssrf_audit_event,
    decode_obfuscated_ipv4,
    evaluate_ssrf_url,
    extract_embedded_ipv4,
    inspect_idn_homoglyphs,
    match_domain_rule,
    validate_redirect_chain,
)
from anvilgit_base.helpers.registry import (
    OCI_INDEX_V1_TYPE,
    OCI_MANIFEST_V2_TYPE,
    DigestFormatError,
    build_supply_chain_report,
    compute_layer_chain_root,
    compute_oci_digest,
    compute_sri_digest,
    is_wheel_compatible,
    normalize_pep503_name,
    parse_oci_digest,
    parse_pypi_artifact_filename,
    parse_sri_header,
    validate_oci_manifest,
    verify_attestation_binding,
    verify_cargo_checksum,
    verify_multi_digests,
    verify_oci_digest,
    verify_pypi_hash_url,
    verify_sri_integrity,
)


def _encode_delta_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _make_git_delta_copy_and_insert(base_len: int, copy_off: int, copy_len: int, insert_data: bytes) -> bytes:
    target_len = copy_len + len(insert_data)
    buf = bytearray()
    buf.extend(_encode_delta_varint(base_len))
    buf.extend(_encode_delta_varint(target_len))
    cmd = 0x80
    meta = bytearray()
    for shift in range(4):
        byte = (copy_off >> (shift * 8)) & 0xFF
        if byte:
            cmd |= 1 << shift
            meta.append(byte)
    for shift in range(3):
        byte = (copy_len >> (shift * 8)) & 0xFF
        if byte:
            cmd |= 1 << (4 + shift)
            meta.append(byte)
    buf.append(cmd)
    buf.extend(meta)
    if insert_data:
        buf.append(len(insert_data))
        buf.extend(insert_data)
    return bytes(buf)


def test_top_level_facade_exports() -> None:
    for pkg in (ast_analysis, ci_dag, crypto, csv_safety, git_protocol, network, registry):
        assert hasattr(pkg, "__all__")
        assert len(pkg.__all__) >= 4


class TestAuditChain:
    def test_canonical_json_determinism_and_rejects_nan(self) -> None:
        a = {"b": Decimal("1.500"), "a": [1, {"z": True, "y": None}]}
        b = {"a": [1, {"y": None, "z": True}], "b": Decimal("1.5")}
        assert canonical_json_str(a) == canonical_json_str(b)
        with pytest.raises(CanonicalizationError):
            canonical_json_str({"bad": float("nan")})
        with pytest.raises(CanonicalizationError):
            canonical_json_str({1: "non-string-key"})

    def test_chain_build_append_verify_and_signed_events(self) -> None:
        records = [
            {"event_id": f"ev-{i}", "actor": "alice", "action": "push", "resource": "org/repo", "timestamp": 1700000000 + i * 10, "payload": {"n": i}}
            for i in range(5)
        ]
        chain = build_audit_chain(records, signing_secret="top-secret", key_id="k1")
        appended = append_audit_event(
            chain,
            {"event_id": "ev-5", "actor": "bob", "action": "merge", "resource": "org/repo", "timestamp": 1700000060},
            signing_secret="top-secret",
            key_id="k1",
        )
        assert appended.index == 5
        report = verify_audit_chain(
            chain,
            expected_genesis=GENESIS_PREV_HASH,
            expected_head=appended.entry_hash,
            now_ts=1700000100.0,
            signing_secrets={"k1": "top-secret"},
            require_signatures=True,
        )
        assert report.valid is True
        assert report.verified_entries == 6
        assert report.merkle_root is not None

        forensic = build_forensic_report(report, chain_name="audit-main", entries=chain)
        assert forensic["status"] == "VALID"
        assert forensic["anchor_proof_sample"] is not None

    def test_chain_detects_tamper_replay_gap_timestamp_regression_and_bad_sig(self) -> None:
        records = [
            {"event_id": "e0", "actor": "u", "action": "a", "resource": "r", "timestamp": 1700000100, "payload": {"v": 1}},
            {"event_id": "e1", "actor": "u", "action": "a", "resource": "r", "timestamp": 1700000110, "payload": {"v": 2}},
            {"event_id": "e2", "actor": "u", "action": "a", "resource": "r", "timestamp": 1700000120, "payload": {"v": 3}},
        ]
        chain = build_audit_chain(records, signing_secret="s1", key_id="k1")
        tampered = [e.as_dict() for e in chain]
        tampered[1]["payload"]["v"] = 999
        tampered[2]["event_id"] = "e0"
        tampered[2]["index"] = 9
        tampered[2]["timestamp"] = "2023-11-14T22:13:00Z"
        tampered[0]["signature"] = "deadbeef" * 8
        rep = verify_audit_chain(tampered, now_ts=1700000200.0, signing_secrets={"k1": "s1"})
        codes = {v.code for v in rep.violations}
        assert not rep.valid
        assert "TAMPERED_ENTRY_HASH" in codes
        assert "REPLAY_DUPLICATE_ID" in codes
        assert "SEQUENCE_GAP" in codes
        assert "TIMESTAMP_REGRESSION" in codes
        assert "INVALID_SIGNATURE" in codes

    def test_merkle_proof_generation_verification_and_tamper(self) -> None:
        chain = build_audit_chain(
            [{"event_id": f"m-{i}", "actor": "bot", "action": "ci", "resource": "r", "timestamp": 1700000000 + i} for i in range(7)]
        )
        leaves = [e.entry_hash for e in chain]
        root = compute_merkle_root(leaves)
        for i in range(len(leaves)):
            proof = generate_merkle_proof(leaves, i)
            assert proof.root_hash == root
            assert verify_merkle_proof(proof) is True
        bad_proof = generate_merkle_proof(leaves, 2)
        tampered_step = MerkleProofStep(sibling_hash="a" * 64, position=bad_proof.steps[0].position)
        from dataclasses import replace

        assert verify_merkle_proof(replace(bad_proof, steps=(tampered_step,) + bad_proof.steps[1:])) is False
        with pytest.raises(MerkleProofError):
            generate_merkle_proof([], 0)

    def test_checkpoints_diff_equivocation_and_batch(self) -> None:
        chain1 = build_audit_chain(
            [{"event_id": f"c-{i}", "actor": "sys", "action": "tag", "resource": "r", "timestamp": 1700000000 + i} for i in range(3)]
        )
        ckpt1 = create_checkpoint(chain1, checkpoint_id="cp-1", signing_secret="ck-secret", key_id="ck1", created_at=1700000010)
        ok, errs = verify_checkpoint(ckpt1, chain1, signing_secrets={"ck1": "ck-secret"})
        assert ok and not errs

        chain2 = list(chain1)
        append_audit_event(chain2, {"event_id": "c-3", "actor": "sys", "action": "tag", "resource": "r", "timestamp": 1700000020})
        ckpt2 = create_checkpoint(chain2, checkpoint_id="cp-2", signing_secret="ck-secret", key_id="ck1", created_at=1700000030)
        diff = diff_checkpoints(ckpt1, ckpt2, right_chain=chain2)
        assert diff.is_forward_extension is True
        assert diff.prefix_verified is True
        assert diff.count_delta == 1

        alt_chain = build_audit_chain(
            [{"event_id": f"x-{i}", "actor": "eve", "action": "tag", "resource": "r", "timestamp": 1700000000 + i} for i in range(3)]
        )
        ckpt_alt = create_checkpoint(alt_chain, checkpoint_id="cp-alt", signing_secret="ck-secret", key_id="ck1", created_at=1700000010)
        eq_diff = diff_checkpoints(ckpt1, ckpt_alt)
        assert eq_diff.is_forward_extension is False
        assert any("equivocation" in w for w in eq_diff.warnings)

        batch = verify_batch_chains({"good": chain2, "alt": alt_chain}, now_ts=1700000100.0)
        assert batch.total_chains == 2
        assert batch.valid_chains == 2


class TestHmacSigner:
    def test_hkdf_and_scoped_key_derivation(self) -> None:
        ikm = bytes.fromhex("0b" * 22)
        salt = bytes.fromhex("000102030405060708090a0b0c")
        info = bytes.fromhex("f0f1f2f3f4f5f6f7f8f9")
        derived = hkdf_derive(ikm, salt=salt, info=info, length=42, algorithm="sha256")
        assert derived.hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
        b1 = derive_scoped_signing_key("master-secret", "webhook:push")
        b2 = derive_scoped_signing_key("master-secret", "webhook:release")
        assert b1.key_hex != b2.key_hex
        assert len(generate_nonce(16)) == 32
        assert generate_delivery_id("hook").startswith("hook_")
        assert generate_signing_secret(24).startswith("whsec_")

    def test_sign_verify_replay_guard_and_key_rotation(self) -> None:
        payload = b'{"event":"push","repo":"anvilgit"}'
        now = 1700001000
        old_key = SecretKeySpec("k-old", "old-secret", algorithm="sha256", status="active")
        env_old = build_signed_headers(old_key.secret, payload, key_id="k-old", algorithm="sha256", timestamp=now, method="POST", path="/hook")

        ring = rotate_key_ring([old_key], "new-secret", new_key_id="k-new", now_ts=float(now), grace_seconds=600)
        seen_nonces: set[str] = set()
        seen_dlvs: set[str] = set()
        out = verify_signature_with_keys(
            payload, env_old.headers, ring, now_ts=float(now + 5), seen_nonces=seen_nonces, seen_deliveries=seen_dlvs, method="POST", path="/hook"
        )
        assert out.valid is True
        assert out.used_rotation_grace is True
        assert out.matched_key_id == "k-old"

        replay = verify_signature_with_keys(
            payload, env_old.headers, ring, now_ts=float(now + 6), seen_nonces=seen_nonces, seen_deliveries=seen_dlvs, method="POST", path="/hook"
        )
        assert replay.valid is False
        assert replay.reason == "replayed_nonce"

        expired_grace = verify_signature_with_keys(payload, env_old.headers, ring, now_ts=float(now + 700), tolerance_seconds=1000, method="POST", path="/hook")
        assert expired_grace.valid is False

        env_512 = build_signed_headers("s512", payload, key_id="k512", algorithm="sha512", timestamp=now)
        res_512 = verify_signature_with_keys(payload, env_512.headers, [SecretKeySpec("k512", "s512", algorithm="sha512")], now_ts=float(now))
        assert res_512.valid is True
        diag = build_signature_audit_diagnostics(res_512, header_names=list(env_512.headers.keys()))
        assert "s512" not in str(diag)

        batch = verify_batch_signatures([BatchVerificationItem("b1", payload, env_old.headers, "POST", "/hook")], ring, now_ts=float(now + 10))
        assert batch.passed == 1 and batch.grace_hits == 1
        with pytest.raises(SignatureError):
            parse_signature_header("invalid-token-no-equals")


class TestCsvSafety:
    def test_formula_homoglyph_dde_multiline_and_nested_json(self) -> None:
        payloads = [
            "=SUM(A1:A2)",
            "+cmd|'/C calc'!A0",
            "-1+1",
            "@SUM(1,2)",
            "\uff1d1+1",
            "\u200b=HYPERLINK(\"http://evil\")",
            "safe\n=cmd|'/C whoami'!A0",
            '{"cmd":"=1+1","ok":"hello"}',
        ]
        for p in payloads:
            res = sanitize_cell(p, mode="strict")
            assert res.modified is True
            assert len(res.risk_flags) >= 1

        neg = sanitize_cell("-42.5", mode="strict", allow_numeric_negative=True)
        assert neg.modified is False
        assert detect_formula_injection("=WEBSERVICE('http://x')")

    def test_filename_sanitization_and_encoding_inspection(self) -> None:
        assert sanitize_filename("../../etc/passwd.exe.csv") == "passwd.csv"
        assert sanitize_filename("CON.csv").startswith("safe_CON")
        assert sanitize_filename("report\u202egnp.exe").endswith(".csv")
        meta = inspect_csv_bytes(b"\xef\xbb\xbfa,b\r\n1,2\r\n")
        assert meta["has_utf8_bom"] is True
        assert meta["line_ending"] == "crlf"
        mixed = inspect_csv_bytes(b"a,b\r\n1,2\n3,4\r\n")
        assert mixed["line_ending"] == "mixed"

    def test_parse_write_schema_diff_and_redact(self) -> None:
        schema = [
            ColumnSchema("id", dtype="int", required=True),
            ColumnSchema("email", dtype="email", required=True),
            ColumnSchema("secret_token", dtype="str", redact=True),
            ColumnSchema("score", dtype="float", allow_negative_number=True),
        ]
        csv_text = write_safe_csv(
            ["id", "email", "secret_token", "score", "note"],
            [{"id": 1, "email": "a@example.com", "secret_token": "tok_live_123", "score": "-3.5", "note": "=cmd|' /C calc'!A0"}],
            schema=schema,
            mode="excel",
        )
        assert "tok_live_123" not in csv_text
        assert "[REDACTED]" in csv_text
        assert "'=cmd" in csv_text

        _, rows, rep = parse_safe_csv(csv_text, schema=schema)
        assert rep.row_count == 1
        assert not rep.schema_errors

        _, _, bad_rep = parse_safe_csv("id,email\nabc,not-an-email\n", schema=schema[:2])
        assert len(bad_rep.schema_errors) == 2

        redacted = export_redacted_csv(["id", "api_key"], [{"id": "1", "api_key": "secret"}], redact_columns=["api_key"])
        assert "secret" not in redacted
        diff = diff_csv_rows(
            [{"id": "1", "val": "old", "tok": "a"}],
            [{"id": "1", "val": "=evil()", "tok": "b"}, {"id": "2", "val": "new", "tok": "c"}],
            key_column="id",
            redact_columns=["tok"],
        )
        assert len(diff.added_rows) == 1
        assert len(diff.modified_rows) == 1
        assert "tok" not in diff.modified_rows[0]["changes"]
        with pytest.raises(CsvSafetyError):
            parse_safe_csv('a,b\n"unclosed,quote\n')


class TestGitProtocolPackVerifier:
    def test_pack_roundtrip_with_ofs_delta_ref_delta_and_idx_v2(self) -> None:
        base_blob = b"hello world from anvilgit packfile engine!\n" * 4
        base_oid = compute_git_object_oid("blob", base_blob)
        commit_body = b"tree 0000000000000000000000000000000000000000\nauthor A <a@b> 0 +0000\n\ninit\n"
        delta1 = _make_git_delta_copy_and_insert(len(base_blob), 0, 20, b"OFS-TAIL!")
        delta2 = _make_git_delta_copy_and_insert(len(base_blob), 5, 16, b"REF-TAIL!")
        expected_ofs = apply_git_delta(base_blob, delta1)
        assert expected_ofs.endswith(b"OFS-TAIL!")

        base_hdr = encode_pack_object_header(OBJ_BLOB, len(base_blob))
        assert decode_pack_object_header(base_hdr, 0) == (OBJ_BLOB, len(base_blob), len(base_hdr))
        dist_enc = encode_ofs_delta_distance(12345)
        assert decode_ofs_delta_distance(dist_enc, 0) == (12345, len(dist_enc))

        blob_start = 12
        commit_start = blob_start + len(base_hdr) + len(zlib.compress(base_blob))
        commit_hdr = encode_pack_object_header(OBJ_COMMIT, len(commit_body))
        ofs_start = commit_start + len(commit_hdr) + len(zlib.compress(commit_body))
        distance = ofs_start - blob_start

        pack = build_packfile(
            [
                (OBJ_BLOB, base_blob, None),
                (OBJ_COMMIT, commit_body, None),
                (OBJ_OFS_DELTA, delta1, {"distance": distance}),
                (OBJ_REF_DELTA, delta2, {"base_oid": base_oid}),
            ],
            version=2,
            hash_algorithm="sha1",
        )
        rep = verify_packfile(pack, hash_algorithm="sha1")
        assert rep.valid is True
        assert rep.parsed_objects == 4
        assert rep.checksum_valid is True
        assert rep.type_counts == {"blob": 1, "commit": 1, "ofs_delta": 1, "ref_delta": 1}

        idx_entries = [(e.oid_hex, e.crc32, e.offset) for e in rep.entries if e.oid_hex]
        assert len(idx_entries) == 4
        idx_bytes = build_idx_v2(idx_entries, rep.expected_checksum or "", hash_algorithm="sha1")
        idx_rep = parse_and_verify_idx_v2(idx_bytes, hash_algorithm="sha1", expected_pack_checksum=rep.expected_checksum)
        assert idx_rep.valid is True
        assert idx_rep.object_count == 4
        assert idx_rep.oids_sorted is True

    def test_pack_corruption_and_zlib_bomb_guards(self) -> None:
        bomb = b"A" * 200_000
        comp = zlib.compress(bomb, level=9)
        with pytest.raises(DecompressionGuardError):
            decompress_bounded_zlib(comp, 0, len(comp), max_output_bytes=50_000, max_ratio=20.0)
        with pytest.raises(DecompressionGuardError):
            decompress_bounded_zlib(comp, 0, len(comp), max_output_bytes=500_000, max_ratio=10.0)

        pack = bytearray(build_packfile([(OBJ_BLOB, b"abc", None)]))
        pack[-1] ^= 0xFF
        bad = verify_packfile(bytes(pack))
        assert bad.valid is False
        assert bad.checksum_valid is False
        assert any(c.code == "CHECKSUM_MISMATCH" for c in bad.corruptions)

        bad_delta = _make_git_delta_copy_and_insert(10, 8, 5, b"")
        with pytest.raises(DeltaFormatError):
            apply_git_delta(b"0123456789", bad_delta)

        bad_magic = b"NOPE" + struct.pack(">II", 2, 0) + hashlib.sha1(b"x").digest()
        assert verify_packfile(bad_magic).valid is False


class TestGitProtocolRefRules:
    def test_ref_format_and_refspec_validation(self) -> None:
        assert validate_ref_name("refs/heads/feature/auth-v2").valid is True
        assert validate_ref_name("HEAD").is_pseudoref is True
        for bad in (
            "refs/heads/.hidden",
            "refs/heads/foo.lock",
            "refs/heads/a..b",
            "refs/heads/a@{0}",
            "refs/heads/a//b",
            "refs/heads/space name",
            "refs/heads/bad~1",
            "refs/heads/bad^2",
            "refs/heads/bad:x",
            "refs/heads/bad?x",
            "refs/heads/bad*x",
            "refs/heads/bad[0]",
            "refs/heads/back\\slash",
            "refs/heads/trail.",
            "singlelevel",
        ):
            assert validate_ref_name(bad).valid is False, f"expected invalid: {bad}"

        rs = parse_refspec("+refs/heads/*:refs/remotes/origin/*")
        assert rs.valid and rs.force and rs.is_wildcard
        assert expand_refspec_destination(rs, "refs/heads/feat/ui") == "refs/remotes/origin/feat/ui"
        assert parse_refspec(":refs/heads/old").is_delete is True
        assert parse_refspec("refs/heads/*:refs/heads/main").valid is False

    def test_protection_precedence_cycles_semver_leases_and_namespace(self) -> None:
        rules = [
            BranchProtectionRule("r-all", "**", priority=1, required_approvals=1),
            BranchProtectionRule("r-rel", "release/*", priority=1, required_approvals=2),
            BranchProtectionRule("r-main", "main", priority=1, required_approvals=3),
            BranchProtectionRule("r-ovr", "release/hotfix", priority=10, required_approvals=4),
        ]
        assert resolve_branch_protection("refs/heads/main", rules).rule.rule_id == "r-main"
        assert resolve_branch_protection("refs/heads/release/1.0", rules).rule.rule_id == "r-rel"
        assert resolve_branch_protection("refs/heads/release/hotfix", rules).rule.rule_id == "r-ovr"

        symrefs = {
            "HEAD": "ref: refs/heads/a",
            "refs/heads/a": "ref: refs/heads/b",
            "refs/heads/b": "ref: refs/heads/a",
        }
        assert resolve_symbolic_ref("HEAD", symrefs).has_cycle is True
        cycles = detect_symbolic_ref_cycles(symrefs)
        assert len(cycles) == 1

        tags = ["refs/tags/v1.0.0", "refs/tags/v2.0.0-alpha.1", "refs/tags/v2.0.0-alpha.2", "refs/tags/v2.0.0", "refs/tags/not-semver"]
        assert sort_semver_tags(tags, descending=True) == [
            "refs/tags/v2.0.0",
            "refs/tags/v2.0.0-alpha.2",
            "refs/tags/v2.0.0-alpha.1",
            "refs/tags/v1.0.0",
        ]
        assert parse_semver_tag("v1.2.3+build.5").is_stable is True
        assert classify_ref("refs/remotes/origin/main").remote_name == "origin"

        old_oid = "a" * 40
        new_oid = "b" * 40
        ok, verdicts = evaluate_ref_leases(
            [
                RefLeaseExpectation("refs/heads/main", old_oid, new_oid),
                RefLeaseExpectation("refs/heads/new", ZERO_OID_SHA1, new_oid, allow_create=True),
            ],
            {"refs/heads/main": old_oid},
        )
        assert ok and len(verdicts) == 2
        ok_bad, _ = evaluate_ref_leases([RefLeaseExpectation("refs/heads/main", "c" * 40, new_oid)], {"refs/heads/main": old_oid})
        assert ok_bad is False

        pol = NamespacePolicy(required_head_prefix="team/")
        ok_ns, reasons = check_namespace_policy("refs/heads/direct", pol)
        assert not ok_ns and any("missing_head_prefix" in r for r in reasons)
        assert not check_namespace_policy("refs/tags/v1.0.0", pol, existing_tags=["refs/tags/v1.0.0"])[0]
        assert len(check_ref_case_collisions(["refs/heads/Main", "refs/heads/main"])) == 1
        assert check_ref_directory_conflicts(["refs/heads/feat", "refs/heads/feat/sub"]) == [("refs/heads/feat", "refs/heads/feat/sub")]
        assert normalize_branch_shorthand("origin/main") == "refs/remotes/origin/main"


class TestAstAnalysis:
    def test_slop_detector_catches_stubs_dead_code_swallowed_and_duplicates(self) -> None:
        source = '''
import os
import json

def stub_one():
    pass

def stub_two():
    raise NotImplementedError("todo")

def wrapper(x, y):
    return helper(x, y)

def dead_fn(flag):
    # TODO: clean this up
    if flag:
        return 1
        x = 2
    try:
        return int("3")
    except Exception:
        pass

def dup_a(alpha, beta):
    tmp = alpha + beta
    if tmp > 10:
        return tmp * 2
    value = tmp - 1
    return value

def dup_b(first, second):
    res = first + second
    if res > 10:
        return res * 2
    out = res - 1
    return out
'''
        rep = analyze_python_slop(source)
        rules = {f.rule_id for f in rep.findings}
        assert rep.valid_syntax is True
        assert "empty_stub" in rules
        assert "not_implemented_placeholder" in rules
        assert "trivial_wrapper" in rules
        assert "unreachable_code" in rules
        assert "swallowed_exception" in rules
        assert "duplicate_function_body" in rules
        assert "unused_import" in rules
        assert "todo_comment" in rules
        assert rep.grade in ("risky", "slop")
        assert rep.to_dict()["finding_count"] == len(rep.findings)

    def test_tamper_rules_detects_weakened_tests_and_waiver_policy(self) -> None:
        before = '''
import pytest

def test_auth():
    with pytest.raises(ValueError, match="bad"):
        raise ValueError("bad")
    score = 95
    assert score >= 90
    assert 2 + 2 == 4

def test_removed():
    assert True is True
'''
        after = '''
import pytest

@pytest.mark.skip(reason="flaky")
def test_auth():  # type: ignore
    with pytest.raises(ValueError):
        raise ValueError("bad")
    score = 95
    assert score >= 40
    assert True
    try:
        pass
    except Exception:
        pass

def _test_removed():
    assert True is True
'''
        rep = compare_test_sources(before, after)
        rules = {f.rule_id for f in rep.findings}
        assert rep.passed is False
        assert "tautology_assertion" in rules
        assert "skip_marker_added" in rules
        assert "raises_match_weakened" in rules
        assert "threshold_lowered" in rules
        assert "test_exception_swallowed" in rules
        assert "test_renamed_or_deactivated" in rules
        assert "suppression_pragma_added" in rules
        waived, reason = evaluate_waiver_eligibility(rep, approver_role="admin", justification="long enough justification text here")
        assert waived is False
        assert "Non-waivable" in reason

        waivable_after = before.replace("def test_auth():", "@pytest.mark.skip(reason='temp')\ndef test_auth():")
        wrep = compare_test_sources(before, waivable_after)
        assert wrep.waiver_eligible is True
        assert evaluate_waiver_eligibility(wrep, approver_role="maintainer", justification="Tracking upstream outage in issue #42 for 24h.")[0] is True


class TestCiDagToposort:
    def test_layers_impact_cpm_binpack_anomalies_and_renderers(self) -> None:
        nodes = [
            DagNode("lint", (), 10, 1, 512, "cpu", ("src/**",)),
            DagNode("build", ("lint",), 40, 2, 2048, "cpu", ("src/**",)),
            DagNode("unit", ("build",), 25, 2, 2048, "cpu", ("src/**",)),
            DagNode("e2e", ("build",), 60, 2, 4096, "cpu", ("frontend/**",), tier_hint="merge-queue"),
            DagNode("deploy", ("lint", "unit", "e2e"), 15, 1, 1024, "cpu", ("infra/**",), tier_hint="release-full"),
            DagNode("orphan", (), 5, 1, 512, "cpu", ("docs/**",)),
        ]
        layers = topological_layers(nodes)
        assert layers[0] == ("lint", "orphan")
        assert layers[-1] == ("deploy",)

        impact = compute_impact_closure(nodes, ["src/api.py"])
        assert "build" in impact.selected_jobs
        assert "deploy" in impact.impacted_descendants
        assert "orphan" in impact.skipped_jobs

        cpm = compute_critical_path(nodes)
        assert cpm.critical_path == ("lint", "build", "e2e", "deploy")
        assert cpm.total_duration_s == 125.0
        assert cpm.timings["unit"].slack == 35.0

        slots, makespan = schedule_on_runners(nodes, [RunnerPoolSpec("cpu", max_concurrency=2, cpu_per_runner=4, memory_mb_per_runner=8192)])
        assert len(slots) == 6
        assert makespan >= 125.0

        anomalies = analyze_graph_anomalies(nodes)
        assert anomalies.has_cycles is False
        assert "orphan" in anomalies.orphan_nodes
        assert ("lint", "deploy") in anomalies.redundant_edges
        assert "deploy" in anomalies.diamond_joins

        plan = build_ci_execution_plan(nodes, ["src/app.py"])
        assert "flowchart LR" in render_plan_mermaid(nodes, plan)
        assert "digraph ci_dag" in render_plan_dot(nodes, plan)
        assert '"critical_duration_s": 125.0' in render_plan_json(plan)

    def test_cycles_and_matrix_expansion(self) -> None:
        cyclic = [DagNode("a", ("c",)), DagNode("b", ("a",)), DagNode("c", ("b",))]
        cycles = find_cycle_paths(cyclic)
        assert len(cycles) == 1
        with pytest.raises(DagCycleError):
            topological_layers(cyclic)

        matrix_nodes = [
            DagNode("test", (), 20, matrix={"py": ("3.11", "3.12"), "os": ("linux", "win")}),
            DagNode("release", ("test",), 10),
        ]
        exp = expand_matrix_jobs(matrix_nodes, max_matrix_per_job=8, default_fail_fast_budget=2)
        assert exp.total_matrix_jobs == 4
        assert len(exp.expanded_nodes) == 5
        rel = [n for n in exp.expanded_nodes if n.job_id == "release"][0]
        assert len(rel.depends_on) == 4
        with pytest.raises(DagValidationError):
            expand_matrix_jobs(matrix_nodes, max_matrix_per_job=2)


class TestNetworkSsrfRules:
    @pytest.mark.parametrize(
        "url",
        [
            "https://127.0.0.1/hook",
            "http://2130706433/hook",
            "http://0x7f000001/hook",
            "http://0177.0.0.1/hook",
            "http://127.1/hook",
            "https://169.254.169.254/latest/meta-data",
            "https://100.100.100.200/latest/meta-data",
            "https://[fd00:ec2::254]/latest/meta-data",
            "https://[::ffff:127.0.0.1]/admin",
            "https://[64:ff9b::169.254.169.254]/",
            "https://100.64.0.10/",
            "https://198.18.0.1/",
            "https://0.0.0.0/",
            "https://metadata.google.internal/",
            "https://user:pass@example.com/hook",
            "https://example.com/a%0d%0aX-Injected:1",
            "https://example.com\\@127.0.0.1/",
            "https://[fe80::1%25eth0]/",
            "https://xn--e1afmkfd.xn--p1ai/",
        ],
    )
    def test_blocks_ssrf_attack_vectors(self, url: str) -> None:
        v = evaluate_ssrf_url(url, policy=SsrfPolicy(allow_http=True))
        assert v.allowed is False, f"expected blocked: {url}"

    def test_ipv4_obfuscation_embedded_idn_policies_and_redirects(self) -> None:
        ip, notes = decode_obfuscated_ipv4("0x7f.0.0.1")
        assert str(ip) == "127.0.0.1"
        assert "hex_octet" in notes
        import ipaddress

        emb, kind = extract_embedded_ipv4(ipaddress.IPv6Address("2002:c000:0201::1"))
        assert str(emb) == "192.0.2.1" and kind == "6to4_embedded_v4"

        is_idn, _, idn_notes = inspect_idn_homoglyphs("p\u0430ypal.com")
        assert is_idn and any("mixed_script_homoglyph" in n for n in idn_notes)

        assert match_domain_rule("api.github.com", ["*.github.com"]) == "*.github.com"
        assert match_domain_rule("evilgithub.com", ["*.github.com"]) is None

        pol = SsrfPolicy(allow_http=False, allowed_domains=("*.example.com",), enforce_same_origin_redirect=False)
        ok_v = evaluate_ssrf_url("https://hooks.example.com/cb?token=secret123", policy=pol, resolved_ips=["93.184.216.34"])
        assert ok_v.allowed is True
        event = build_ssrf_audit_event(ok_v, request_id="req-1")
        assert "secret123" not in event["redacted_url"]

        rebind = evaluate_ssrf_url("https://hooks.example.com/cb", policy=pol, resolved_ips=["127.0.0.1"])
        assert rebind.allowed is False and "dns_rebinding" in rebind.reason_code

        hops_bad = validate_redirect_chain(
            ["https://hooks.example.com/1", "http://hooks.example.com/2"],
            policy=SsrfPolicy(allow_http=True),
        )
        assert hops_bad.allowed is False and "downgrade" in hops_bad.reason.lower()

        loop_bad = validate_redirect_chain(["https://a.example.com/1", "https://a.example.com/2", "https://a.example.com/1"], policy=pol)
        assert loop_bad.allowed is False and "loop" in loop_bad.reason.lower()


class TestRegistryDigestVerifier:
    def test_oci_sri_pypi_cargo_digests(self) -> None:
        blob = b"anvilgit-release-tarball-content"
        d256 = compute_oci_digest(blob, algorithm="sha256")
        assert parse_oci_digest(d256).algorithm == "sha256"
        assert verify_oci_digest(blob, d256)[0] is True
        assert verify_oci_digest(blob, compute_oci_digest(blob, algorithm="md5"), allow_weak=False)[0] is False

        sri384 = compute_sri_digest(blob, algorithm="sha384")
        sri512 = compute_sri_digest(blob, algorithm="sha512")
        assert len(parse_sri_header(f"{sri384} {sri512}")) == 2
        ok_sri, chosen, _ = verify_sri_integrity(blob, f"{sri384} {sri512}")
        assert ok_sri and chosen == "sha512"

        assert normalize_pep503_name("My_Cool.Pkg--Name") == "my-cool-pkg-name"
        whl = parse_pypi_artifact_filename("My_Pkg-1.2.3-py3-none-any.whl")
        assert whl.is_pure_python is True
        assert is_wheel_compatible(whl, python_tags=("py3",), abi_tags=("none",), platform_tags=("any",)) is True
        assert verify_pypi_hash_url(f"https://files.example/pkg.whl#sha256={hashlib.sha256(blob).hexdigest()}", blob)[0] is True

        assert verify_cargo_checksum(blob, hashlib.sha256(blob).hexdigest(), version="1.2.3", yanked=False)[0] is True
        assert verify_cargo_checksum(blob, hashlib.sha256(blob).hexdigest(), version="1.2.3", yanked=True)[0] is False

        with pytest.raises(DigestFormatError):
            parse_oci_digest("sha256:short")

    def test_oci_manifest_index_attestation_and_supply_chain_report(self) -> None:
        blob = b"layer-content-xyz"
        d1 = compute_oci_digest(blob, algorithm="sha256")
        d2 = compute_oci_digest(b"layer-two", algorithm="sha256")
        manifest = {
            "schemaVersion": 2,
            "mediaType": OCI_MANIFEST_V2_TYPE,
            "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": d1, "size": 120},
            "layers": [
                {"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": d1, "size": len(blob)},
                {"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": d2, "size": 9},
            ],
        }
        mrep = validate_oci_manifest(manifest)
        assert mrep.valid is True
        assert mrep.layer_chain_root == compute_layer_chain_root([d1, d2])

        dup_index = {
            "schemaVersion": 2,
            "mediaType": OCI_INDEX_V1_TYPE,
            "manifests": [
                {"mediaType": OCI_MANIFEST_V2_TYPE, "digest": d1, "size": 100, "platform": {"os": "linux", "architecture": "amd64"}},
                {"mediaType": OCI_MANIFEST_V2_TYPE, "digest": d2, "size": 100, "platform": {"os": "linux", "architecture": "amd64"}},
            ],
        }
        irep = validate_oci_manifest(dup_index)
        assert irep.valid is False and any("Duplicate platform" in e for e in irep.errors)

        statement = {
            "_type": "https://in-toto.io/Statement/v1",
            "predicateType": "https://slsa.dev/provenance/v1",
            "subject": [{"name": "anvilgit", "digest": {"sha256": d1.split(":")[1]}}],
            "predicate": {"runDetails": {"builder": {"id": "https://ci.anvilgit.dev/builder/v1"}, "metadata": {"finishedOn": "2024-01-01T00:00:00Z"}}},
        }
        arep = verify_attestation_binding(statement, [d1], allowed_builders=["https://ci.anvilgit.dev/builder/v1"], now_ts=1705000000.0)
        assert arep.valid is True

        multi = verify_multi_digests(blob, {"oci": d1, "sri": compute_sri_digest(blob, algorithm="sha384")})
        assert multi.all_passed is True

        sc = build_supply_chain_report(
            "anvilgit:1.0.0",
            blob,
            oci_digest=d1,
            sri_integrity=compute_sri_digest(blob, algorithm="sha384"),
            cargo_sha256=hashlib.sha256(blob).hexdigest(),
            manifest=manifest,
            attestation=statement,
            allowed_builders=["https://ci.anvilgit.dev/builder/v1"],
        )
        assert sc["verified"] is True
