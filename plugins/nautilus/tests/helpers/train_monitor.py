"""Test-time monitor for /nautilus:train executions.

Fires a snapshot of the relevant filesystem before the train run, takes another
snapshot after, and computes a structured report describing whether
side-effects matched the expected outcome.

In a real Claude Code session, `dispatch_monitor` may also fire off a
parallel subagent (`Agent(subagent_type="general-purpose", run_in_background=True,
prompt=<train_monitor_prompt.md>)`) for semantic-level evaluation of receipt
quality / log step ordering. In standalone pytest the snapshot diff alone is
sufficient for the structural checks the tests assert.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


REQUIRED_RECEIPT_SECTIONS = [
    "## Mode", "## Dataset", "## Policy", "## Smoke result",
    "## Checkpoint", "## How to run full training", "## Caveats",
]
EXPECTED_OUTCOME = Literal["smoke_pass", "phase0_reject", "render_abort", "smoke_fail", "timeout"]


@dataclass
class MonitorReport:
    matched: bool
    expected_outcome: str
    actual_outcome: str
    side_effects: dict = field(default_factory=dict)
    discrepancies: list[str] = field(default_factory=list)
    process_log_steps: list[str] = field(default_factory=list)


def _file_sig(path: Path) -> dict | None:
    """Lightweight fingerprint: mtime + sha256 of contents (or None if missing)."""
    if not path.exists():
        return None
    data = path.read_bytes()
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def snapshot_state(
    *,
    plugin_root: Path,
    repo_path: Path,
    policy_name: str,
    dataset_name: str,
    rendered_filename: str | None = None,
) -> dict:
    """Capture the filesystem state of every path the train flow may touch."""
    plugin_root = Path(plugin_root)
    repo_path = Path(repo_path)

    dataset_spec_path = plugin_root / "mcp/nautilus/specs/datasets" / f"{dataset_name}.json"
    policy_spec_path = plugin_root / "mcp/nautilus/specs/policies" / f"{policy_name}.json"

    rendered_path = None
    if rendered_filename:
        rendered_path = repo_path / "scripts" / rendered_filename

    train_md = repo_path / "train.md"
    install_md = repo_path / "install.md"
    run_log_dir = repo_path / ".nautilus" / "run-log"

    run_log_files = []
    if run_log_dir.is_dir():
        run_log_files = sorted(p.name for p in run_log_dir.glob("*-train-*.md"))

    return {
        "dataset_spec": _file_sig(dataset_spec_path),
        "policy_spec": _file_sig(policy_spec_path),
        "rendered": _file_sig(rendered_path) if rendered_path else None,
        "train_md": _file_sig(train_md),
        "install_md": _file_sig(install_md),
        "run_log_files": run_log_files,
        "_paths": {
            "dataset_spec": str(dataset_spec_path),
            "policy_spec": str(policy_spec_path),
            "rendered": str(rendered_path) if rendered_path else None,
            "train_md": str(train_md),
            "install_md": str(install_md),
        },
    }


def _changed(before: dict | None, after: dict | None) -> bool:
    """True if a file was created or its hash changed."""
    if before is None:
        return after is not None
    if after is None:
        return True  # was deleted
    return before.get("sha256") != after.get("sha256")


def _has_chinese(text: str) -> bool:
    return bool(re.search(r"[一-鿿]", text))


def _has_required_sections(text: str) -> list[str]:
    return [s for s in REQUIRED_RECEIPT_SECTIONS if s not in text]


def _ast_check_python(text: str) -> str | None:
    try:
        ast.parse(text)
        return None
    except SyntaxError as e:
        return str(e)


def compute_report(
    *,
    before: dict,
    after: dict,
    expected_outcome: str,
    smoke_result: dict | None = None,
) -> MonitorReport:
    """Diff before/after snapshots; classify the actual outcome; return report."""
    discrepancies: list[str] = []
    side: dict = {
        "dataset_spec_written": _changed(before["dataset_spec"], after["dataset_spec"]),
        "policy_spec_changed": _changed(before["policy_spec"], after["policy_spec"]),
        "render_file_present": after["rendered"] is not None,
        "render_changed": _changed(before["rendered"], after["rendered"]),
        "train_md_present": after["train_md"] is not None,
        "install_md_present": after["install_md"] is not None,
        "run_log_files_after": after["run_log_files"],
    }

    actual = _classify_actual(before, after, smoke_result)

    # Outcome-specific assertions
    if expected_outcome == "smoke_pass":
        if not side["render_file_present"]:
            discrepancies.append("rendered training script not produced")
        if not side["train_md_present"]:
            discrepancies.append("receipt train.md not written")
        if smoke_result and not smoke_result.get("ok", False):
            discrepancies.append(f"smoke did not pass: stage={smoke_result.get('stage')}")
        if side["train_md_present"]:
            text = Path(after["_paths"]["train_md"]).read_text()
            if _has_chinese(text):
                discrepancies.append("receipt contains non-English characters")
            missing = _has_required_sections(text)
            if missing:
                discrepancies.append(f"receipt missing required sections: {missing}")
        if side["render_file_present"]:
            text = Path(after["_paths"]["rendered"]).read_text()
            err = _ast_check_python(text)
            if err is not None:
                discrepancies.append(f"render output not syntactically valid Python: {err}")
        if len(side["run_log_files_after"]) < 1:
            discrepancies.append("no run-log entry written under .nautilus/run-log/")
    elif expected_outcome == "phase0_reject":
        if side["render_file_present"]:
            discrepancies.append("phase0_reject expected, but a render file was still produced")
        # train.md may exist if subagent emits a partial receipt — that's allowed.
    elif expected_outcome == "render_abort":
        if side["render_file_present"]:
            discrepancies.append("render_abort expected, but a render file was still produced")
        if smoke_result is not None:
            discrepancies.append("render_abort expected, but smoke was attempted")
    elif expected_outcome == "smoke_fail":
        if not side["render_file_present"]:
            discrepancies.append("smoke_fail expected, but no render file was produced")
        if smoke_result and smoke_result.get("ok", False):
            discrepancies.append("smoke_fail expected, but smoke reported ok=True")

    matched = (actual == expected_outcome) and not discrepancies
    return MonitorReport(
        matched=matched,
        expected_outcome=expected_outcome,
        actual_outcome=actual,
        side_effects=side,
        discrepancies=discrepancies,
        process_log_steps=after["run_log_files"],
    )


def _classify_actual(before: dict, after: dict, smoke_result: dict | None) -> str:
    """Best-effort classification of what actually happened."""
    if smoke_result is None:
        if after["rendered"] is None:
            return "phase0_reject"
        return "render_abort"
    if smoke_result.get("stage") == "timeout":
        return "timeout"
    if smoke_result.get("ok", False):
        return "smoke_pass"
    return "smoke_fail"


@dataclass
class MonitorHandle:
    before: dict
    expected_outcome: str
    plugin_root: Path
    repo_path: Path
    policy_name: str
    dataset_name: str
    rendered_filename: str | None = None
    smoke_result: dict | None = None  # set by caller after train run completes

    def wait(self, *, timeout_s: int = 1800) -> MonitorReport:
        """Take an 'after' snapshot now; compute report. timeout_s is reserved for a
        future variant that polls a real subagent's completion event."""
        after = snapshot_state(
            plugin_root=self.plugin_root,
            repo_path=self.repo_path,
            policy_name=self.policy_name,
            dataset_name=self.dataset_name,
            rendered_filename=self.rendered_filename,
        )
        return compute_report(
            before=self.before,
            after=after,
            expected_outcome=self.expected_outcome,
            smoke_result=self.smoke_result,
        )


def dispatch_monitor(
    *,
    plugin_root: Path,
    repo_path: Path,
    policy_name: str,
    dataset_name: str,
    expected_outcome: str,
    rendered_filename: str | None = None,
) -> MonitorHandle:
    """Fire a 'before' snapshot. Returns a handle whose .wait() yields the report.

    In production (Claude Code session), the caller may additionally Agent-dispatch
    a parallel subagent reading tests/helpers/train_monitor_prompt.md for semantic
    review (receipt quality, run-log step ordering). The structural diff above
    is sufficient for the mechanical checks; the agent adds judgment."""
    before = snapshot_state(
        plugin_root=plugin_root,
        repo_path=repo_path,
        policy_name=policy_name,
        dataset_name=dataset_name,
        rendered_filename=rendered_filename,
    )
    return MonitorHandle(
        before=before,
        expected_outcome=expected_outcome,
        plugin_root=Path(plugin_root),
        repo_path=Path(repo_path),
        policy_name=policy_name,
        dataset_name=dataset_name,
        rendered_filename=rendered_filename,
    )
