#!/usr/bin/env python3
"""
verify_replay_trace.py — Zero-Trust Verifier for Clean-Room Onboarding Replay Trace

Validates a clean_room_replay_trace.json artifact across 14 verification
categories and 90+ checks. Produces a dated verification report.

Zero external dependencies. Python 3.8+ stdlib only.

Usage:
    python3 verify_replay_trace.py clean_room_replay_trace.json
    python3 verify_replay_trace.py clean_room_replay_trace.json --json
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone


def sha256(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def check(check_id, passed, detail, severity="LOW"):
    return {"check_id": check_id, "passed": passed, "detail": detail, "severity": severity}


# ── Verification Categories ───────────────────────────────────────

def verify_structure(trace):
    checks = []
    required = [
        "schema", "generated_at", "date", "replay_type", "environment",
        "entrypoint", "repos_cloned", "onboarding_path", "friction_log",
        "fixes_applied", "before_after", "reproducibility_verdict", "source_hashes"
    ]
    for f in required:
        checks.append(check(f"STRUCT_{f.upper()}", f in trace,
                           f"'{f}' {'present' if f in trace else 'MISSING'}",
                           "CRITICAL" if f not in trace else "LOW"))

    checks.append(check("STRUCT_SCHEMA_VALUE",
                        trace.get("schema") == "pf-clean-room-onboarding-replay/v1",
                        f"Schema: {trace.get('schema')}", "HIGH"))

    checks.append(check("STRUCT_REPLAY_TYPE",
                        trace.get("replay_type") == "consumer_onboarding_cold_run",
                        f"Type: {trace.get('replay_type')}", "HIGH"))

    return {"category": "structure", "checks": checks}


def verify_timestamp(trace):
    checks = []
    gen = trace.get("generated_at", "")
    try:
        ts = datetime.fromisoformat(gen)
        checks.append(check("TS_PARSEABLE", True, f"Parseable: {gen}"))
        now = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        stale = (now - ts).total_seconds() > 30 * 86400
        checks.append(check("TS_NOT_STALE", not stale,
                           f"{'Stale (>30d)' if stale else 'Within 30d'}", "MEDIUM" if stale else "LOW"))
    except (ValueError, TypeError):
        checks.append(check("TS_PARSEABLE", False, f"Cannot parse: {gen}", "CRITICAL"))

    date_str = trace.get("date", "")
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
        checks.append(check("TS_DATE_FORMAT", True, f"Date valid: {date_str}"))
    except ValueError:
        checks.append(check("TS_DATE_FORMAT", False, f"Invalid: {date_str}", "HIGH"))

    return {"category": "timestamp", "checks": checks}


def verify_environment(trace):
    checks = []
    env = trace.get("environment", {})
    for f in ["workspace", "api_url", "python_version", "started_at", "completed_at"]:
        checks.append(check(f"ENV_{f.upper()}", f in env and env[f],
                           f"'{f}': {env.get(f, 'MISSING')}", "MEDIUM" if f not in env else "LOW"))
    return {"category": "environment", "checks": checks}


def verify_entrypoint(trace):
    checks = []
    ep = trace.get("entrypoint", {})
    checks.append(check("EP_REPO", isinstance(ep.get("repo"), str) and len(ep["repo"]) > 0,
                        f"Repo: {ep.get('repo')}", "HIGH"))
    checks.append(check("EP_URL", isinstance(ep.get("url"), str) and "github.com" in ep.get("url", ""),
                        f"URL: {ep.get('url')}", "HIGH"))
    checks.append(check("EP_README_CMD", isinstance(ep.get("readme_command"), str) and len(ep["readme_command"]) > 10,
                        f"README command: {'present' if ep.get('readme_command') else 'MISSING'}", "MEDIUM"))
    return {"category": "entrypoint", "checks": checks}


def verify_repos(trace):
    checks = []
    repos = trace.get("repos_cloned", {})
    checks.append(check("REPOS_COUNT", len(repos) >= 3,
                        f"Repos cloned: {len(repos)}", "HIGH"))

    for name, info in repos.items():
        checks.append(check(f"REPO_{name.upper().replace('-','_')}_URL",
                           isinstance(info.get("url"), str) and "github.com" in info["url"],
                           f"{name} URL: {info.get('url', 'MISSING')}", "MEDIUM"))
        checks.append(check(f"REPO_{name.upper().replace('-','_')}_COMMIT",
                           isinstance(info.get("commit"), str) and len(info["commit"]) >= 7,
                           f"{name} commit: {info.get('commit', 'MISSING')[:12]}", "MEDIUM"))

    return {"category": "repos_cloned", "checks": checks}


def verify_onboarding_path(trace):
    checks = []
    path = trace.get("onboarding_path", [])
    checks.append(check("PATH_NON_EMPTY", len(path) >= 5,
                        f"Steps: {len(path)}", "CRITICAL"))

    for step in path:
        sid = step.get("step_id", "?")
        checks.append(check(f"PATH_STEP_{sid}_TITLE",
                           isinstance(step.get("title"), str) and len(step["title"]) > 0,
                           f"Step {sid} title: {step.get('title', 'MISSING')}", "LOW"))
        checks.append(check(f"PATH_STEP_{sid}_RESULT",
                           step.get("result") is not None,
                           f"Step {sid} result: {str(step.get('result', 'MISSING'))[:60]}", "MEDIUM"))
        checks.append(check(f"PATH_STEP_{sid}_TIMESTAMPS",
                           step.get("started_at") and step.get("completed_at"),
                           f"Step {sid} timestamps: {'both present' if step.get('started_at') and step.get('completed_at') else 'MISSING'}", "LOW"))

    return {"category": "onboarding_path", "checks": checks}


def verify_friction_log(trace):
    checks = []
    log = trace.get("friction_log", {})
    total = log.get("total_friction_points", 0)
    points = log.get("friction_points", [])

    checks.append(check("FRICTION_COUNT_MATCH",
                        total == len(points),
                        f"Count ({total}) matches list ({len(points)})", "HIGH"))

    severity_counts = log.get("by_severity", {})
    computed_total = sum(severity_counts.values())
    checks.append(check("FRICTION_SEVERITY_SUM",
                        computed_total == total,
                        f"Severity sum ({computed_total}) matches total ({total})", "MEDIUM"))

    for i, fp in enumerate(points):
        checks.append(check(f"FRICTION_{i}_ID",
                           isinstance(fp.get("friction_id"), str) and len(fp["friction_id"]) > 0,
                           f"Friction {i} ID: {fp.get('friction_id', 'MISSING')}", "LOW"))
        checks.append(check(f"FRICTION_{i}_OBSERVED",
                           isinstance(fp.get("observed"), str) and len(fp["observed"]) > 0,
                           f"Friction {i} has observed field", "MEDIUM"))
        checks.append(check(f"FRICTION_{i}_EXPECTED",
                           isinstance(fp.get("expected"), str) and len(fp["expected"]) > 0,
                           f"Friction {i} has expected field", "MEDIUM"))
        checks.append(check(f"FRICTION_{i}_SEVERITY",
                           fp.get("severity") in ("HIGH", "MEDIUM", "LOW"),
                           f"Friction {i} severity: {fp.get('severity')}", "LOW"))

    return {"category": "friction_log", "checks": checks}


def verify_fixes(trace):
    checks = []
    fixes = trace.get("fixes_applied", {})
    total = fixes.get("total_fixes", 0)
    fix_list = fixes.get("fixes", [])

    checks.append(check("FIX_COUNT_MATCH",
                        total == len(fix_list),
                        f"Count ({total}) matches list ({len(fix_list)})", "HIGH"))

    for i, fix in enumerate(fix_list):
        checks.append(check(f"FIX_{i}_ID",
                           isinstance(fix.get("fix_id"), str) and len(fix["fix_id"]) > 0,
                           f"Fix {i} ID: {fix.get('fix_id', 'MISSING')}", "LOW"))
        checks.append(check(f"FIX_{i}_TYPE",
                           isinstance(fix.get("fix_type"), str),
                           f"Fix {i} type: {fix.get('fix_type', 'MISSING')}", "LOW"))

    return {"category": "fixes_applied", "checks": checks}


def verify_before_after(trace):
    checks = []
    ba = trace.get("before_after", {})

    cold = ba.get("cold_run_raw", {})
    fixed = ba.get("after_fix_adapted", {})
    improvement = ba.get("improvement", {})

    checks.append(check("BA_COLD_RUN",
                        cold is not None and isinstance(cold, dict),
                        f"Cold run data: {'present' if cold else 'MISSING'}", "HIGH"))
    checks.append(check("BA_AFTER_FIX",
                        fixed is not None and isinstance(fixed, dict),
                        f"After-fix data: {'present' if fixed else 'MISSING'}", "HIGH"))

    if cold and fixed:
        # Schema should go from FAIL to PASS
        checks.append(check("BA_SCHEMA_IMPROVEMENT",
                           cold.get("schema_validation") == "FAIL" and fixed.get("schema_validation") == "PASS",
                           f"Schema: {cold.get('schema_validation')} → {fixed.get('schema_validation')}", "HIGH"))

        # Grade should improve
        grade_order = {"F": 0, "D": 1, "C": 2, "B": 3, "A": 4}
        cold_grade = grade_order.get(cold.get("trust_grade", "F"), 0)
        fixed_grade = grade_order.get(fixed.get("trust_grade", "F"), 0)
        checks.append(check("BA_GRADE_IMPROVEMENT",
                           fixed_grade >= cold_grade,
                           f"Grade: {cold.get('trust_grade')} → {fixed.get('trust_grade')}", "MEDIUM"))

        # Hard gates should clear
        cold_gates = cold.get("hard_gate_failures", [])
        fixed_gates = fixed.get("hard_gate_failures", [])
        checks.append(check("BA_GATES_CLEARED",
                           len(fixed_gates) < len(cold_gates) or len(fixed_gates) == 0,
                           f"Hard gates: {cold_gates} → {fixed_gates}", "HIGH"))

    checks.append(check("BA_IMPROVEMENT_SECTION",
                        isinstance(improvement, dict) and len(improvement) > 0,
                        f"Improvement section: {'present' if improvement else 'MISSING'}", "MEDIUM"))

    return {"category": "before_after", "checks": checks}


def verify_reproducibility(trace):
    checks = []
    rv = trace.get("reproducibility_verdict", {})

    valid_verdicts = {"REPRODUCIBLE", "REPRODUCIBLE_WITH_ADAPTER", "PARTIALLY_REPRODUCIBLE", "NOT_REPRODUCIBLE"}
    checks.append(check("REPRO_VERDICT",
                        rv.get("verdict") in valid_verdicts,
                        f"Verdict: {rv.get('verdict')}", "HIGH"))

    checks.append(check("REPRO_DETAIL",
                        isinstance(rv.get("detail"), str) and len(rv["detail"]) > 20,
                        f"Detail: {'present' if rv.get('detail') else 'MISSING'}", "MEDIUM"))

    checks.append(check("REPRO_BUNDLED",
                        isinstance(rv.get("bundled_examples_work"), bool),
                        f"Bundled works: {rv.get('bundled_examples_work')}", "LOW"))

    checks.append(check("REPRO_NO_PRIVATE",
                        rv.get("private_clarification_needed") is False,
                        f"Private clarification: {rv.get('private_clarification_needed')}", "HIGH"))

    return {"category": "reproducibility_verdict", "checks": checks}


def verify_source_hashes(trace):
    checks = []
    hashes = trace.get("source_hashes", {})

    content_hash = hashes.get("content_hash", "")
    checks.append(check("HASH_FORMAT",
                        len(content_hash) == 64 and all(c in "0123456789abcdef" for c in content_hash),
                        f"Content hash format: {'valid' if len(content_hash) == 64 else 'invalid'}", "HIGH"))

    # Recompute
    trace_for_hash = {k: v for k, v in trace.items() if k != "source_hashes"}
    recomputed = sha256(json.dumps(trace_for_hash, sort_keys=True, separators=(",", ":")))
    checks.append(check("HASH_RECOMPUTE",
                        recomputed == content_hash,
                        f"Recomputation: {'MATCH' if recomputed == content_hash else 'MISMATCH'}", "CRITICAL"))

    return {"category": "source_hashes", "checks": checks}


def verify_cross_references(trace):
    checks = []
    path = trace.get("onboarding_path", [])
    friction = trace.get("friction_log", {}).get("friction_points", [])
    fixes = trace.get("fixes_applied", {}).get("fixes", [])

    # Each friction should reference a valid step
    step_ids = {s.get("step_id") for s in path}
    for fp in friction:
        sid = fp.get("step_id")
        checks.append(check(f"XREF_FRICTION_{fp.get('friction_id', '?')}_STEP",
                           sid in step_ids,
                           f"Friction {fp.get('friction_id')} step {sid} valid", "MEDIUM"))

    for fix in fixes:
        sid = fix.get("step_id")
        checks.append(check(f"XREF_FIX_{fix.get('fix_id', '?')}_STEP",
                           sid in step_ids,
                           f"Fix {fix.get('fix_id')} step {sid} valid", "MEDIUM"))

    # Before/after should be consistent with path results
    ba = trace.get("before_after", {})
    cold = ba.get("cold_run_raw", {})
    if cold:
        checks.append(check("XREF_BA_COLD_SCHEMA",
                           cold.get("schema_validation") in ("PASS", "FAIL"),
                           f"Cold run schema: {cold.get('schema_validation')}", "LOW"))

    return {"category": "cross_references", "checks": checks}


def verify_content_quality(trace):
    """Check that the trace captures meaningful content, not just structure."""
    checks = []
    path = trace.get("onboarding_path", [])

    # At least one step should have commands
    has_commands = any(len(s.get("commands", [])) > 0 for s in path)
    checks.append(check("QUALITY_HAS_COMMANDS", has_commands,
                        f"Steps with commands: {sum(1 for s in path if s.get('commands'))}", "HIGH"))

    # At least one friction point should have observed + expected
    friction = trace.get("friction_log", {}).get("friction_points", [])
    detailed = sum(1 for f in friction if f.get("observed") and f.get("expected"))
    checks.append(check("QUALITY_FRICTION_DETAIL",
                        detailed >= 1,
                        f"Friction with observed+expected: {detailed}/{len(friction)}", "HIGH"))

    # At least one fix should have detail
    fixes = trace.get("fixes_applied", {}).get("fixes", [])
    detailed_fixes = sum(1 for f in fixes if f.get("detail"))
    checks.append(check("QUALITY_FIX_DETAIL",
                        detailed_fixes >= 1 or len(fixes) == 0,
                        f"Fixes with detail: {detailed_fixes}/{len(fixes)}", "MEDIUM"))

    # Reproducibility verdict should have detail
    rv = trace.get("reproducibility_verdict", {})
    checks.append(check("QUALITY_REPRO_DETAIL",
                        len(rv.get("detail", "")) > 50,
                        f"Reproducibility detail length: {len(rv.get('detail', ''))}", "MEDIUM"))

    return {"category": "content_quality", "checks": checks}


def verify_completeness(trace):
    """Check that the replay covers the full onboarding path."""
    checks = []
    path = trace.get("onboarding_path", [])

    # Should have at least a clone, example run, tests, live fetch, and before/after
    step_titles = [s.get("title", "").lower() for s in path]
    has_clone = any("clone" in t for t in step_titles)
    has_example = any("example" in t or "quickstart" in t for t in step_titles)
    has_tests = any("test" in t for t in step_titles)
    has_live = any("live" in t or "fetch" in t for t in step_titles)
    has_fix = any("fix" in t or "adapter" in t for t in step_titles)

    checks.append(check("COMPLETE_CLONE", has_clone, "Clone step present", "MEDIUM"))
    checks.append(check("COMPLETE_EXAMPLE", has_example, "Example run step present", "HIGH"))
    checks.append(check("COMPLETE_TESTS", has_tests, "Test execution step present", "MEDIUM"))
    checks.append(check("COMPLETE_LIVE", has_live, "Live API step present", "HIGH"))
    checks.append(check("COMPLETE_FIX", has_fix, "Fix/adapter step present", "HIGH"))

    # Before/after should exist
    ba = trace.get("before_after", {})
    checks.append(check("COMPLETE_BEFORE_AFTER",
                        ba.get("cold_run_raw") and ba.get("after_fix_adapted"),
                        "Before/after both present", "HIGH"))

    return {"category": "completeness", "checks": checks}


# ── Main ──────────────────────────────────────────────────────────

def run_verification(trace_path):
    with open(trace_path) as f:
        trace = json.load(f)

    categories = [
        verify_structure, verify_timestamp, verify_environment, verify_entrypoint,
        verify_repos, verify_onboarding_path, verify_friction_log, verify_fixes,
        verify_before_after, verify_reproducibility, verify_source_hashes,
        verify_cross_references, verify_content_quality, verify_completeness,
    ]

    results = []
    total_passed = total_failed = 0

    for fn in categories:
        result = fn(trace)
        p = sum(1 for c in result["checks"] if c["passed"])
        f = sum(1 for c in result["checks"] if not c["passed"])
        result["passed"] = p
        result["failed"] = f
        result["total"] = p + f
        results.append(result)
        total_passed += p
        total_failed += f

    total = total_passed + total_failed
    pct = (total_passed / total * 100) if total > 0 else 0
    grade = "A" if pct >= 99 else "B" if pct >= 90 else "C" if pct >= 75 else "D" if pct >= 50 else "F"

    critical_fails = [c for r in results for c in r["checks"] if not c["passed"] and c["severity"] == "CRITICAL"]
    verdict = "FAIL" if critical_fails else "PASS" if total_failed == 0 else "PASS_WITH_WARNINGS" if total_failed <= 3 else "MARGINAL"

    return {
        "schema": "pf-replay-trace-verification/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "trace_path": trace_path,
        "trace_date": trace.get("date"),
        "summary": {
            "total_checks": total,
            "passed": total_passed,
            "failed": total_failed,
            "pass_rate": round(pct, 2),
            "grade": grade,
            "verdict": verdict,
        },
        "categories": results,
    }


def print_report(report):
    print("=" * 60)
    print("CLEAN-ROOM REPLAY TRACE VERIFICATION")
    print("=" * 60)
    print(f"  Trace date: {report['trace_date']}")
    print(f"  Verified: {report['generated_at']}")
    print()
    for cat in report["categories"]:
        status = "PASS" if cat["failed"] == 0 else "FAIL"
        print(f"  [{status:4}] {cat['category']:30} {cat['passed']}/{cat['total']}")
        if cat["failed"] > 0:
            for c in cat["checks"]:
                if not c["passed"]:
                    print(f"         [{c['severity']}] {c['check_id']}: {c['detail']}")
    s = report["summary"]
    print(f"\n  Total: {s['passed']}/{s['total_checks']} ({s['pass_rate']}%)")
    print(f"  Grade: {s['grade']}")
    print(f"  Verdict: {s['verdict']}")
    print("=" * 60)


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 verify_replay_trace.py <trace.json> [--json]")
        sys.exit(1)

    trace_path = sys.argv[1]
    json_out = "--json" in sys.argv

    report = run_verification(trace_path)
    if json_out:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)

    sys.exit(0 if report["summary"]["verdict"] in ("PASS", "PASS_WITH_WARNINGS") else 1)


if __name__ == "__main__":
    main()
