"""Evaluation harness: replays scripted sessions and walkthrough through /api/turn."""

from __future__ import annotations

import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings
from app.engine import RuleEngine
from app.storage import GameStore
from app.world import load_world


def _actions_match(expected: list[dict[str, Any]], got: list[dict[str, Any]]) -> bool:
    if len(expected) != len(got):
        return False
    for exp, act in zip(expected, got):
        if exp.get("type") != act.get("type"):
            return False
        if "valid" in exp and exp["valid"] != act.get("valid"):
            return False
        exp_args = exp.get("args", {})
        got_args = act.get("args", {})
        for k, v in exp_args.items():
            if got_args.get(k) != v:
                return False
    return True


def _state_matches(expected: dict[str, Any], got: dict[str, Any]) -> bool:
    for key in ("room", "health", "coins", "flags", "status"):
        if expected.get(key) != got.get(key):
            return False
    if sorted(expected.get("inventory", [])) != sorted(got.get("inventory", [])):
        return False
    return True


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 4)


def _ensure_server(base_url: str) -> subprocess.Popen[str] | None:
    try:
        r = httpx.get(f"{base_url}/api/health", timeout=2.0)
        if r.status_code == 200 and r.json().get("ok") is True:
            return None
    except httpx.HTTPError:
        pass

    env = os.environ.copy()
    if "MOCK_LLM" not in env:
        # Check if local LLM endpoint responds; fallback to MOCK_LLM=1 if not running
        llm_url = env.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
        try:
            httpx.get(f"{llm_url}/models", timeout=1.5)
        except httpx.HTTPError:
            env["MOCK_LLM"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=1.0)
            if r.status_code == 200 and r.json().get("ok") is True:
                return proc
        except httpx.HTTPError:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("Timed out starting app server for evaluation")


def run_eval() -> dict[str, Any]:
    settings = get_settings()
    base_url = os.getenv("EVAL_BASE_URL", f"http://127.0.0.1:{settings.port}").rstrip("/")
    proc = _ensure_server(base_url)

    world = load_world(settings.world_path)
    engine = RuleEngine(world)
    store = GameStore(settings.db_path, settings.turn_log_path)

    try:
        client = httpx.Client(base_url=base_url, timeout=60.0)

        # 1. Sample sessions
        samples_path = Path("eval/sample_sessions.jsonl")
        sample_rows = [
            json.loads(line)
            for line in samples_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

        sessions_seen: set[str] = set()
        cases: list[dict[str, Any]] = []
        action_matches = 0
        state_matches = 0
        rule_violations = 0
        latencies: list[float] = []

        for row in sample_rows:
            sess = f"eval_{row['session']}"
            if sess not in sessions_seen:
                client.post("/api/new", json={"session_id": sess}).raise_for_status()
                sessions_seen.add(sess)

            t0 = time.perf_counter()
            resp = client.post("/api/turn", json={"session_id": sess, "input": row["input"]})
            elapsed = round(time.perf_counter() - t0, 4)
            latencies.append(elapsed)
            resp.raise_for_status()
            body = resp.json()

            # Verify code-level rule invariants on persisted state after turn
            persisted = store.load_session(sess)
            if persisted is not None:
                violations = engine.check_invariants(persisted)
                if violations:
                    rule_violations += 1

            act_ok = _actions_match(row["expected_actions"], body["actions"])
            if "needs_clarification" in row:
                act_ok = act_ok and (body["needs_clarification"] == row["needs_clarification"])
            st_ok = _state_matches(row["expected_state"], body["state"])

            if act_ok:
                action_matches += 1
            if st_ok:
                state_matches += 1

            cases.append(
                {
                    "session": row["session"],
                    "turn": row["turn"],
                    "input": row["input"],
                    "expected": {
                        "actions": row["expected_actions"],
                        "state": row["expected_state"],
                    },
                    "got": {
                        "actions": body["actions"],
                        "state": body["state"],
                        "needs_clarification": body["needs_clarification"],
                    },
                    "pass": act_ok and st_ok,
                    "latency_s": elapsed,
                }
            )

        # 2. Winning walkthrough
        walk_cmds = [
            line.strip()
            for line in Path("eval/walkthrough.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        walk_sess = "eval_walkthrough"
        client.post("/api/new", json={"session_id": walk_sess}).raise_for_status()
        walk_status = "playing"
        for cmd in walk_cmds:
            t0 = time.perf_counter()
            r = client.post("/api/turn", json={"session_id": walk_sess, "input": cmd})
            latencies.append(round(time.perf_counter() - t0, 4))
            r.raise_for_status()
            walk_status = r.json()["state"]["status"]
            persisted = store.load_session(walk_sess)
            if persisted is not None and engine.check_invariants(persisted):
                rule_violations += 1
        walkthrough_won = walk_status == "won"

        # 3. 60-turn latency stability session
        long_rows = [
            json.loads(line)
            for line in Path("eval/long_session_60.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        long_sess = "eval_long60"
        client.post("/api/new", json={"session_id": long_sess}).raise_for_status()
        long_latencies: list[float] = []
        for row in long_rows:
            t0 = time.perf_counter()
            r = client.post("/api/turn", json={"session_id": long_sess, "input": row["input"]})
            dt = round(time.perf_counter() - t0, 4)
            long_latencies.append(dt)
            latencies.append(dt)
            r.raise_for_status()
            persisted = store.load_session(long_sess)
            if persisted is not None and engine.check_invariants(persisted):
                rule_violations += 1

        early_avg = round(statistics.mean(long_latencies[:10]), 4) if long_latencies[:10] else 0.0
        late_avg = round(statistics.mean(long_latencies[-10:]), 4) if long_latencies[-10:] else 0.0

        total_cases = len(sample_rows)
        model_label = (
            f"{settings.llm_model} (MOCK_LLM=1)"
            if (proc is not None and os.getenv("MOCK_LLM") == "1") or settings.mock_llm
            else settings.llm_model
        )
        results = {
            "model": model_label,
            "hardware": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
            "action_accuracy": round(action_matches / total_cases, 4) if total_cases else 0.0,
            "rule_violations": rule_violations,
            "state_match": round(state_matches / total_cases, 4) if total_cases else 0.0,
            "walkthrough_won": walkthrough_won,
            "latency_s": {
                "p50": round(statistics.median(latencies), 4) if latencies else 0.0,
                "p90": _percentile(latencies, 90),
                "early_avg": early_avg,
                "late_avg": late_avg,
            },
            "cases": cases,
        }
        Path("eval_results.json").write_text(
            json.dumps(results, indent=2), encoding="utf-8"
        )
        print(
            f"Eval complete: action_accuracy={results['action_accuracy']}, "
            f"state_match={results['state_match']}, rule_violations={rule_violations}, "
            f"walkthrough_won={walkthrough_won}, p50={results['latency_s']['p50']}s"
        )
        return results
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    run_eval()

