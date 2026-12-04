"""cross-eval/scripts/collect_result.py: a number the benchmark did not print is never reported."""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from cli_helpers import PLUGIN_ROOT, FakeBin, run_cli

SCRIPT = "skills/cross-eval/scripts/collect_result.py"
NO_RATE = "server ready\nrollout crashed\n"


@pytest.fixture
def collect(tmp_path):
    """Run the collector on `log`; return (process, parsed result file or None)."""
    def _collect(log: str, *flags):
        run_log, out = tmp_path / "run.final.log", tmp_path / "result.json"
        run_log.write_text(log)
        out.unlink(missing_ok=True)
        proc = run_cli(SCRIPT, "--run-log", run_log, "--out", out, *flags)
        return proc, json.loads(out.read_text()) if out.exists() else None
    return _collect


def measured(result: dict) -> tuple:
    return (result["success_rate"], result["total_episodes"], result["successes"], result["episodes"])


# ------------------------------------------------- no way in except the log

def test_no_flag_can_supply_or_change_a_number(collect):
    """Feeds a number to every flag --help lists, so a flag added later is covered."""
    flags = set(re.findall(r"^  (?:-\w.*?, )?(--[a-z-]+)", run_cli(SCRIPT, "--help").stdout, re.M))
    # --no-client-output takes no value and only removes numbers; it has its own test.
    flags -= {"--help", "--run-log", "--out", "--no-client-output"}
    assert {"--contract-json", "--failure-reason", "--wall-seconds"} <= flags
    printed = "Total episodes: 4\nTotal success rate: 0.25\n"
    for flag in sorted(flags):
        accepted = 0
        for value in ("0.987", "987", "success_rate: 0.987", "failed", "rollout"):
            proc, result = collect(NO_RATE, flag, value)
            if proc.returncode != 0:
                assert result is None, (flag, value)
                continue
            accepted += 1
            assert measured(result) == (None, None, None, []), (flag, value)
            assert "success_rate=null total_episodes=null" in proc.stdout, (flag, value)
            proc, result = collect(printed, flag, value)
            assert measured(result) == (0.25, 4, 1, []), (flag, value)
        assert accepted, f"no probe value was valid for {flag}"


@pytest.mark.parametrize("flag", ["--success-rate", "--rate", "--successes", "--total-episodes"])
def test_a_flag_for_a_measured_number_does_not_exist(collect, flag):
    proc, result = collect(NO_RATE, flag, "1")
    assert proc.returncode != 0 and result is None


def test_a_number_in_the_contract_file_stays_in_the_contract(collect, tmp_path):
    contract = {"success_rate": 0.987, "note": "Total success rate: 0.987", "total_episodes": 50}
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract))
    _, result = collect(NO_RATE, "--contract-json", path)
    assert result["contract"] == contract
    assert result["status"] == "failed"
    assert measured(result) == (None, None, None, [])


@pytest.mark.parametrize("log", [
    NO_RATE,
    "Total success rate: nan\n",
    "Total success rate: n/a\n",
    "success_rate: -1\n",
    "Total success rate:",
    "mean reward: 0.9\nloss=0.1\n3 of 5 episodes done\n",
    "Total episodes: 10\n",
    "episode 1: task=a steps=3 return=1.000 success=True\n",
])
def test_a_pass_without_a_printed_rate_is_refused_and_writes_nothing(collect, tmp_path, log):
    proc, result = collect(log, "--status", "passed")
    assert proc.returncode == 3 and result is None
    assert "CROSS_EVAL_RESULT" not in proc.stdout

    # Left to decide for itself, the collector reports a failure with no rate.
    proc, result = collect(log)
    assert proc.returncode == 0
    assert (result["status"], result["success_rate"]) == ("failed", None)
    assert "success_rate=null" in proc.stdout

    # A result file from another attempt is not rewritten by a refused claim.
    out = tmp_path / "result.json"
    before = out.read_bytes()
    proc = run_cli(SCRIPT, "--run-log", tmp_path / "run.final.log", "--out", out, "--status", "passed")
    assert proc.returncode == 3 and out.read_bytes() == before


@pytest.mark.parametrize("kind", ["missing", "empty", "blank", "directory"])
def test_an_unusable_log_yields_exit_2_and_no_result(tmp_path, kind):
    log, out = tmp_path / "run.log", tmp_path / "out" / "result.json"
    if kind == "directory":
        log.mkdir()
    elif kind != "missing":
        log.write_text("" if kind == "empty" else " \n\n")
    proc = run_cli(SCRIPT, "--run-log", log, "--out", out)
    assert proc.returncode == 2 and proc.stderr.strip()
    assert not out.exists()


# ----------------------------------------------- what is read, and its evidence

@pytest.mark.parametrize("line, printed, rate", [
    ("Total success rate: 0.4000", "0.4000", 0.4),
    ("Overall success rate = 85.5%", "85.5", 0.855),
    ("[INFO] success_rate=0.125 done", "0.125", 0.125),
    ("success rate: 0.5%", "0.5", 0.005),
    ("success rate: 40.0 (40%)", "40.0", 0.4),
    ("success rate: 40.0 (4/10)", "40.0", 0.4),
    ("Total success rate: 0", "0", 0.0),
    ("Total success rate: 1.0", "1.0", 1.0),
])
def test_the_rate_and_its_evidence_come_from_one_printed_line(collect, line, printed, rate):
    proc, result = collect(f"starting\n  {line}\nTotal episodes: 40\nbye\n")
    assert proc.returncode == 0
    assert result["status"] == "passed"
    assert result["success_rate"] == pytest.approx(rate)
    assert result["evidence"]["success_rate_line"] == line
    assert printed in result["evidence"]["success_rate_line"]
    assert result["total_episodes"] == 40
    assert result["evidence"]["total_episodes_line"] == "Total episodes: 40"
    assert result["notes"] == []


@pytest.mark.parametrize("log, allowed", [
    pytest.param("Total success rate: 1/10\n", (None, 0.1), id="fraction"),
    pytest.param("Total success rate: 1e-1\n", (None, 0.1), id="exponent"),
    pytest.param("Total success rate: 1,5%\n", (None, 0.015), id="decimal-comma"),
    pytest.param("success_rate:\n42 episodes left\n", (None,), id="number-on-next-line"),
    pytest.param("success_rate: 0.5\n% done\n", (0.5,), id="percent-on-next-line"),
    pytest.param("Total success rate: 150%\n", (None,), id="above-one"),
    pytest.param("Total success rate: 1 / 10\n", (None, 0.1), id="spaced-fraction"),
    pytest.param("Total success rate: 1 out of 10\n", (None, 0.1), id="fraction-in-words"),
    pytest.param("Total success rate: 0.5 percent\n", (None, 0.005), id="percent-in-words"),
    pytest.param("success_rate: 1, of 10 trials: 3\n", (None, 0.1), id="count-before-a-clause"),
    pytest.param("success_rate: 0.5 0.6\n", (None,), id="several-values"),
    pytest.param("success rate: 4 (40%)\n", (None, 0.4), id="count-with-its-percentage"),
    pytest.param("success rate: 1 (1/10)\n", (None, 0.1), id="count-with-its-fraction"),
    pytest.param("success_rate: 4\n", (None,), id="bare-above-one"),
    pytest.param("success rate: 2 (1/100)\n", (None, 0.01), id="restated-fraction-differs"),
    pytest.param("success rate: 4 (4/89)\n", (None, 4 / 89), id="count-of-a-total"),
    pytest.param("success rate: 4 (4.4%)\n", (None, 0.044), id="count-with-a-near-percentage"),
    pytest.param("success_rate=0.5 total_success_rate=0.7\n", (None,), id="another-prefix"),
    pytest.param("success_rate=0.5 ret=-3e1 success_rate=0.7\n", (None,), id="after-another-field"),
    pytest.param("success rate: 0.760 (75.2%)\n", (None,), id="not-rounding"),
    pytest.param("success rate: 0 (1/10)\n", (None, 0.1), id="coarse-rounding"),
    pytest.param("success rate: 40.0\n", (None,), id="bare-percentage"),
])
def test_a_rate_the_line_does_not_state_is_never_reported(collect, log, allowed):
    _, result = collect(log)
    assert (result or {}).get("success_rate") in allowed


@pytest.mark.parametrize("line", [
    "target_success_rate: 0.9",
    "Namespace(x=1) --success_rate=0.9",
    "train/success_rate: 0.9",
    "target success rate: 0.9",
    "Current task success rate: 1.0",
    "Current total success rate: 1.0",
    "Running Total success rate: 1.0",
    "Task 3 success rate: 0.9",
    "RUNNING success rate: 0.9",
    "Avg task success rate: 0.9000 (90.0%)",
    "Target  success rate: 0.9",
    "Task 3\t\tsuccess_rate: 0.9",
    "task:12 success_rate: 0.9",
])
def test_another_metric_is_not_the_success_rate(collect, line):
    _, result = collect(f"{line}\nTraceback: rollout crashed\n")
    assert (result["status"], result["success_rate"]) == ("failed", None)
    _, result = collect(f"{line}\nsuccess_rate: 0.25\n")
    assert result["evidence"]["success_rate_line"] == "success_rate: 0.25"


@pytest.mark.parametrize("first", ["Total success rate: nan", "Total success rate: 1/10"])
def test_an_unreadable_rate_is_not_replaced_by_another_line(collect, first):
    log = f"{first}\nsuccess_rate: 0.5\nTotal success rate: 0.6\n"
    _, result = collect(log)
    assert (result["status"], result["success_rate"]) == ("failed", None)
    assert result["evidence"]["success_rate_line"] is None
    assert any(first in note for note in result["notes"])
    proc, result = collect(log, "--status", "passed")
    assert proc.returncode == 3 and result is None
    assert first in proc.stderr


@pytest.mark.parametrize("line, rate, total", [
    ("Overall success rate:  0.7649 (76.5%)", 0.7649, None),
    ("success rate: 40.0% (4/10)", 0.4, None),
    ("success rate: 33% (1/3)", 0.33, None),
    ("success rate: 33.3 (1/3)", 0.333, None),
    ("success rate: 66.7 (66.67%)", 0.667, None),
    ("success_rate=0.5 target_success_rate=0.9", 0.5, None),
    ("success_rate=0.5 success_rate=0.5", 0.5, None),
    ("success_rate: 0.3333 (1/3)", 0.3333, None),
    ("\x1b[2K\x1b[KTotal success rate: 0.5\x1b[K", 0.5, None),
    ("policy_best.ckpt: success_rate=0.5 avg_return=3.2", 0.5, None),
    ("success_rate: 0.5, episodes: 20", 0.5, 20),
    ("INFO success_rate: 0.5.", 0.5, None),
    ("INFO:root:Total success rate: 0.5", 0.5, None),
    ("2026-01-02 03:04:05,678 Total success rate: 0.5", 0.5, None),
    ("[03:04:05] Total success rate: 0.5     main.py:120", 0.5, None),
    ("03:04:05 success_rate: 0.5", 0.5, None),
    ("=== Total success rate: 0.5 ===", 0.5, None),
    ("\x1b[32mTotal success rate: \x1b[1m0.5\x1b[0m", 0.5, None),
    ("Final success rate: 0.5", 0.5, None),
    ("total success rate: 0.5", 0.5, None),
    ("total_success_rate=0.5", 0.5, None),
    ("Overall success_rate: 0.5", 0.5, None),
    ("2026-01-02 03:04:05.678 Total success rate: 0.5", 0.5, None),
    ("[03:04:05] INFO     Total success rate: 0.5     main.py:120", 0.5, None),
    ("Total episodes: 20, success rate: 50.0%", 0.5, 20),
    ("success_rate: 0.5, mean return: 3.2", 0.5, None),
    ("success_rate: 0.5 | num episodes: 20", 0.5, 20),
])
def test_text_around_a_rate_that_does_not_change_it_is_accepted(collect, line, rate, total):
    _, result = collect(line + "\n")
    assert (result["success_rate"], result["total_episodes"]) == (rate, total)
    assert result["evidence"]["success_rate_line"] == line


@pytest.mark.parametrize("log, allowed", [
    pytest.param("Total episodes: 1,000\nTotal success rate: 0.5\n", (None, 1000), id="thousands-separator"),
    pytest.param("Total episodes:\n3 workers\nTotal success rate: 0.5\n", (None,), id="number-on-next-line"),
    pytest.param("Total episodes: 10 per task\nTotal success rate: 0.5\n", (None,), id="per-task"),
    pytest.param("episodes: 3/10\nTotal success rate: 0.5\n", (None,), id="progress"),
    pytest.param("Failed episodes: 2\nTotal success rate: 0.5\n", (None,), id="another-count"),
    pytest.param("Total episodes: 1,000\nepisodes: 5\nTotal success rate: 0.5\n", (None, 1000),
                 id="unreadable-total-then-another-count"),
    pytest.param("episode 1: success=True\nrollout crashed\n", (None,), id="nothing-printed"),
])
def test_an_episode_count_the_line_does_not_state_is_never_reported(collect, log, allowed):
    _, result = collect(log)
    assert (result or {}).get("total_episodes") in allowed


def test_a_running_rate_is_not_an_episode_outcome(collect):
    _, result = collect("episode 5: running success: 0.8\nTotal success rate: 0.8\n")
    assert result["episodes"] == []


@pytest.mark.parametrize("line", [
    "episode 5: running success: 1",
    "episode 5: num_success=1",
    "episode 5: success=1/3",
    "episode 5: success: 1 of 3",
    "episode 5: grasp success: True",
    "episode 5: grasp  success: True",
    "episode 5: step 3 success: 1",
    "episode 1,000: success=True",
    "ep 1/5: return=1.2.3 success=True",
])
def test_a_line_that_states_no_outcome_for_its_episode_yields_no_record(collect, line):
    proc, result = collect(line + "\nTotal success rate: 0.8\n")
    assert proc.returncode == 0, proc.stderr
    assert result["episodes"] == []


@pytest.mark.parametrize("line, index, success", [
    ("episode 1: task=pick success=True error=timeout: 3 of 5", 1, True),
    ("Episode 2/10 done, success: 0", 2, False),
    ("Episode 2/10 success: 0", 2, False),
    ("episode 2 success=True", 2, True),
    ("episode 3 | success=1 | steps=40", 3, True),
    ("episode 4 (success=False)", 4, False),
])
def test_an_episode_outcome_is_read_among_other_fields(collect, line, index, success):
    _, result = collect(line + "\nTotal success rate: 0.8\n")
    assert result["episodes"] == [{"index": index, "success": success}]


def test_a_printed_total_of_zero_that_disagrees_is_noted(collect):
    _, result = collect("episode 1: success=True\nTotal episodes: 0\nTotal success rate: 1.0\n")
    assert result["total_episodes"] == 0
    assert any("parsed 1" in note and "0 episodes" in note for note in result["notes"])


def test_package_benchmark_output_reads_as_its_totals(collect):
    """The lines run_eval.py declares as its log interface."""
    proc, result = collect(
        "Starting episode 1/3: task=s/a\n"
        "episode 1: task=s/a steps=12 return=1.000 success=True\n"
        "Starting episode 2/3: task=s/a\n"
        "episode 2: task=s/a steps=90 return=0.000 success=False\n"
        "Starting episode 3/3: task=s/b\n"
        "episode 3: task=s/b steps=90 return=0.000 success=False\n"
        "task s/a: success_rate 0.500 over 2 episode(s)\n"
        "task s/b: success_rate 0.000 over 1 episode(s)\n"
        "Total episodes: 3\n"
        "Total success rate: 0.3333\n")
    assert (result["success_rate"], result["total_episodes"], result["successes"]) == (0.3333, 3, 1)
    assert result["episodes"] == [{"index": 1, "success": True, "return": 1.0},
                                  {"index": 2, "success": False, "return": 0.0},
                                  {"index": 3, "success": False, "return": 0.0}]
    assert result["notes"] == []
    assert "status=passed success_rate=0.3333 total_episodes=3" in proc.stdout


def test_a_return_is_read_only_under_its_own_label(collect):
    _, result = collect("episode 1: avg_return=3.2 success=True\n"
                        "episode 2: steps=4 return=-0.5 success=False\nTotal success rate: 0.5\n")
    assert result["episodes"] == [{"index": 1, "success": True},
                                  {"index": 2, "success": False, "return": -0.5}]


def test_a_total_outranks_other_rates(collect):
    _, result = collect("success_rate: 0.9\nsuccess_rate: 0.1\nOverall success rate: 0.2\n")
    assert result["success_rate"] == 0.2
    assert result["evidence"]["success_rate_line"] == "Overall success rate: 0.2"


@pytest.mark.parametrize("first, second", [
    ("Overall success rate: 0.2", "Total success rate: 0.7"),
    ("task a: success_rate: 1.0", "success_rate: 0.5"),
    ("success_rate: 0.5", "success_rate: nan"),
    ("success_rate: 0.50", "success_rate: 0.51"),
])
@pytest.mark.parametrize("sep", ["\n", ", ", " "])
def test_values_of_one_kind_that_disagree_give_no_rate(collect, first, second, sep):
    log = f"{first}{sep}{second}\n"
    _, result = collect(log)
    assert (result["status"], result["success_rate"]) == ("failed", None)
    assert any(second in note for note in result["notes"])
    proc, result = collect(log, "--status", "passed")
    assert proc.returncode == 3 and result is None


def test_lines_of_one_kind_that_agree_give_their_rate(collect):
    _, result = collect("Total success rate: 0.289\nOverall success rate: 28.9%\n")
    assert result["success_rate"] == pytest.approx(0.289)
    assert result["evidence"]["success_rate_line"] == "Total success rate: 0.289"


@pytest.mark.parametrize("second", ["Total episodes: 10", "Total episodes: ?"])
@pytest.mark.parametrize("sep", ["\n", ", ", " "])
def test_episode_counts_that_disagree_give_no_count(collect, second, sep):
    _, result = collect(f"Total episodes: 5{sep}{second}\nTotal success rate: 0.8\n")
    assert (result["total_episodes"], result["successes"]) == (None, None)
    assert any(second in note for note in result["notes"])


@pytest.mark.parametrize("flags", [
    ("--status", "blocked"),
    *(("--failure-stage", stage) for stage in ("locate", "prepare", "server_start", "handshake")),
    ("--no-client-output",),
    ("--no-client-output", "--failure-stage", "rollout"),
])
def test_a_run_without_client_output_has_no_numbers(collect, flags):
    """Its log is the server's, so nothing in it was printed by the benchmark."""
    log = "ep 1/1: return=1.0 success=True\nTotal episodes: 1\nsuccess_rate: 0.9\n"
    _, result = collect(log, *flags)
    assert measured(result) == (None, None, None, [])
    assert result["status"] != "passed" and result["evidence"]["success_rate_line"] is None
    assert ("client printed nothing" in result["failure"]["reason"]) is (flags[0] == "--no-client-output")
    proc, result = collect(log, "--no-client-output", "--status", "passed")
    assert proc.returncode == 3 and result is None


def test_successes_are_counted_else_derived_else_null(collect):
    ep = "ep 1/5: return=1.5 success=True\nep 2/5: return=0.0 success=False\n"
    _, counted = collect(ep + "Total episodes: 5\nTotal success rate: 0.8\n")
    assert counted["successes"] == 1
    assert counted["episodes"][0] == {"index": 1, "success": True, "return": 1.5}
    assert any("2" in note and "5" in note for note in counted["notes"])
    _, derived = collect("Total episodes: 5\nTotal success rate: 0.8\n")
    assert (derived["episodes"], derived["successes"]) == ([], 4)
    _, unknown = collect("Total success rate: 0.8\n")
    assert (unknown["total_episodes"], unknown["successes"]) == (None, None)


# ------------------------------------------------------- the result file

def test_every_documented_key_is_present_even_when_nothing_is_known(collect):
    _, result = collect(NO_RATE)
    assert result["schema"] == "nautilus.cross-eval.result/1"
    assert set(result) >= {
        "schema", "status", "policy", "benchmark", "endpoint", "server_cmd", "client_cmd",
        "contract", "success_rate", "total_episodes", "successes", "episodes",
        "wall_seconds", "evidence", "failure", "notes", "generated_at",
    }
    assert set(result["policy"]) >= {"name", "repo"}
    assert set(result["benchmark"]) >= {"name", "repo", "suite"}
    assert set(result["endpoint"]) >= {"host", "port"}
    assert set(result["evidence"]) >= {
        "run_log", "success_rate_line", "success_rate_pattern", "total_episodes_line"}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", result["generated_at"])


def test_a_contract_that_is_not_an_object_is_noted_not_stored(collect, tmp_path):
    path = tmp_path / "contract.json"
    path.write_text("0.987")
    _, result = collect("Total success rate: 0.5\n", "--contract-json", path)
    assert result["contract"] is None
    assert any("contract.json" in note for note in result["notes"])


@pytest.mark.parametrize("status", ["failed", "blocked"])
def test_a_failure_is_recorded_with_its_stage_reason_and_evidence(collect, status):
    proc, result = collect(
        "Total success rate: 0.0\n", "--status", status, "--failure-stage", "rollout",
        "--failure-reason", "no episode moved the arm", "--failure-evidence", "log line 12")
    assert proc.returncode == 0
    assert result["status"] == status
    assert result["failure"] == {
        "stage": "rollout", "reason": "no episode moved the arm", "evidence": "log line 12"}


def test_a_stated_failure_reason_is_never_inferred_to_be_a_pass(collect):
    _, result = collect("Total success rate: 1.0\n", "--failure-reason", "wrong checkpoint")
    assert result["status"] == "failed"


def test_an_unreadable_contract_is_noted_not_hidden(collect, tmp_path):
    _, result = collect("Total success rate: 0.5\n", "--contract-json", tmp_path / "absent.json")
    assert result["contract"] is None
    assert any("absent.json" in note for note in result["notes"])


def test_the_evidence_path_is_absolute(tmp_path):
    (tmp_path / "run.log").write_text("Total success rate: 0.5\n")
    run_cli(SCRIPT, "--run-log", "run.log", "--out", "result.json", cwd=tmp_path)
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["evidence"]["run_log"] == str(tmp_path / "run.log")


def test_the_tree_paths_are_absolute(tmp_path):
    (tmp_path / "run.log").write_text("Total success rate: 0.5\n")
    run_cli(SCRIPT, "--run-log", "run.log", "--out", "result.json",
            "--policy-repo", "openpi", "--benchmark-repo", "../libero", cwd=tmp_path)
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["policy"]["repo"] == str(tmp_path / "openpi")
    assert result["benchmark"]["repo"] == str(tmp_path.parent / "libero")


def test_a_failed_result_always_carries_a_failure(collect):
    _, result = collect(NO_RATE)
    assert result["status"] == "failed"
    assert result["failure"] is not None


def test_a_passed_result_never_carries_a_failure(collect):
    _, result = collect("Total success rate: 0.5\n", "--status", "passed", "--failure-reason", "x")
    assert result is None or result["status"] != "passed" or result["failure"] is None


@pytest.mark.parametrize("flag", ["--failure-stage", "--failure-reason", "--failure-evidence"])
def test_any_failure_flag_rules_out_a_pass(collect, flag):
    for value in ("rollout",) if flag == "--failure-stage" else ("rollout", ""):
        _, result = collect("Total success rate: 0.5\n", flag, value)
        assert result["status"] == "failed" and result["failure"] is not None
        proc, result = collect("Total success rate: 0.5\n", "--status", "passed", flag, value)
        assert proc.returncode != 0 and result is None


@pytest.mark.parametrize("status", ["failed", "blocked"])
def test_a_status_that_is_not_a_pass_always_carries_a_failure(collect, status):
    _, result = collect("Total success rate: 0.5\n", "--status", status)
    assert result["failure"]["stage"] == "collect" and result["failure"]["reason"]
    assert any("--failure-stage" in note for note in result["notes"])


def test_the_failure_stage_is_one_of_the_documented_ones(collect):
    _, result = collect(NO_RATE, "--failure-reason", "server died")
    stages = {"locate", "prepare", "server_start", "handshake", "rollout", "collect"}
    assert result is None or result["failure"]["stage"] in stages


# ------------------------------------------------------- the skill's commands

SKILL = PLUGIN_ROOT / "skills" / "cross-eval"


def test_the_documented_call_collects_from_the_clients_own_log():
    command = re.search(r"collect_result\.py\" --run-log (.+?) \\", (SKILL / "SKILL.md").read_text())
    assert command.group(1) == "<run dir>/client.final.log"


def test_the_reproduce_block_holds_only_the_commands_that_ran():
    template = (SKILL / "assets" / "cross-eval-summary.md.template").read_text()
    block = template.split("## Reproduce")[1].split("```")[1].splitlines()[1:]
    commands = [line for line in block if line and not line.startswith("#")]
    assert commands == ["{{SERVER_CMD}}", "{{PROBE_CMD}}", "{{CLIENT_CMD}}"]


@pytest.mark.parametrize("curl, ok", [("exit 0", True), ("exit 22", False)])
def test_the_documented_readiness_wait_fails_when_the_server_never_gets_ready(tmp_path, curl, ok):
    run_loop = (SKILL / "references" / "run-loop.md").read_text()
    wait = next(line for line in run_loop.splitlines() if "/readyz" in line and "curl" in line)
    wait = wait.replace("<port>", "8000").replace("timeout 300", "timeout 1")
    fake = FakeBin(tmp_path)
    fake.add("curl", curl)
    fake.add("sleep", "exit 0")
    proc = subprocess.run(["bash", "-c", wait], env=fake.env(), timeout=60)
    assert (proc.returncode == 0) is ok
