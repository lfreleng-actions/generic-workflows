# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Check the 'repository-metadata' job and input of reusable workflows.

Usage: check-repository-metadata.py [WORKFLOW ...]

With no argument, checks every workflow in SPEC under
.github/workflows. Standard library only, like
check-harden-runner-pins.py, so the fixture hooks need no PyYAML.
"""

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Required, TypedDict

JOB = "repository-metadata"
INPUT = "repository_metadata"
METADATA = "lfreleng-actions/repository-metadata-action"
CHECKOUT = "actions/checkout"
GERRIT_CHECKOUT = "lfreleng-actions/checkout-gerrit-change-action"
LOADER = "lfreleng-actions/harden-runner-block-action"
HARDEN = "step-security/harden-runner"
REFSPEC_SET = "inputs.gerrit_refspec != ''"
REFSPEC_UNSET = "inputs.gerrit_refspec == ''"


class Spec(TypedDict, total=False):
    """How one workflow's job should look.

    validation: the job the new one needs; main: the job whose hardening
    and checkout it copies; gerrit: the Gerrit input it reports.
    """

    validation: str
    main: Required[str]
    gerrit: str
    shared_list: str
    no_contents: bool


@dataclass
class Step:
    keys: dict[str, str] = field(default_factory=dict[str, str])
    given: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def action(self) -> str:
        return self.keys.get("uses", "").split("@", 1)[0]


SPEC: dict[str, Spec] = {
    "tox-verify.yaml": {"validation": "gerrit", "main": "tox", "gerrit": "refspec"},
    "linting-verify.yaml": {
        "validation": "gerrit",
        "main": "lint",
        "gerrit": "refspec",
    },
    "ci-management-verify.yaml": {
        "validation": "gerrit",
        "main": "lint",
        "gerrit": "refspec",
    },
    "ci-management-merge.yaml": {"main": "update", "gerrit": "branch"},
    # No job here loads the shared list; see check_isolation_hardening.
    "change-isolation.yaml": {
        "validation": "gerrit",
        "main": "plan",
        "gerrit": "refspec",
        "shared_list": "tox-verify.yaml",
    },
    "release.yaml": {"main": "tag-validate"},
    "linting.yaml": {"main": "plan"},
    "autolabeler.yaml": {"main": "autolabel"},
    "semantic-pull-request.yaml": {"main": "semantic-pull-request"},
    # Callers grant 'actions: write' alone, so no 'contents: read' and
    # no checkout.
    "clear-action-cache.yaml": {"main": "clear-cache", "no_contents": True},
}

PIN = re.compile(r"[^@\s]+@[0-9a-f]{40}\s+#\s*v[0-9]+(\.[0-9]+){2}")
JOB_HEADER = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
STEP_KEY = re.compile(r"^        ([A-Za-z0-9_-]+):\s*(.*)$")
WITH_KEY = re.compile(r"^          ([A-Za-z0-9_-]+):\s*(.*)$")
JOB_KEY = re.compile(r"^    ([A-Za-z0-9_-]+):\s*(.*)$")


def code(line: str) -> str:
    """Return a line with no comment-only content, or ''."""
    return "" if line.lstrip().startswith("#") else line


def jobs_of(text: str) -> dict[str, list[str]]:
    lines = text.splitlines()
    start = lines.index("jobs:") + 1
    jobs: dict[str, list[str]] = {}
    name: str | None = None
    for line in lines[start:]:
        if line and not line.startswith(" ") and not line.startswith("#"):
            break
        header = JOB_HEADER.match(line)
        if header:
            job: str = header.group(1)
            name = job
            jobs[job] = []
        elif name is not None:
            jobs[name].append(line)
    return jobs


def job_keys(block: list[str]) -> dict[str, str]:
    keys: dict[str, str] = {}
    current: str | None = None
    for line in map(code, block):
        match = JOB_KEY.match(line)
        if match:
            job_key: str = match.group(1)
            current = job_key
            keys[job_key] = match.group(2).strip()
        elif current and line.startswith("      ") and current != "steps":
            keys[current] = (keys[current] + "\n" + line.strip()).strip()
    return keys


def steps_of(block: list[str]) -> list[Step]:
    steps: list[list[str]] = []
    raw: list[str] | None = None
    for line in map(code, block):
        if line.startswith("      - "):
            raw = [" " * 8 + line[8:]]
            steps.append(raw)
        elif raw is not None and line.startswith("        "):
            raw.append(line)
    return [parse_step(lines) for lines in steps]


def parse_step(lines: list[str]) -> Step:
    step = Step()
    key: str | None = None
    in_with = False
    for line in lines:
        match = STEP_KEY.match(line)
        if match:
            in_with = match.group(1) == "with"
            step.keys[match.group(1)] = match.group(2).strip()
            key = None
            continue
        match = WITH_KEY.match(line)
        if in_with and match:
            with_key: str = match.group(1)
            key = with_key
            step.given[with_key] = match.group(2).strip()
        elif in_with and key and line.strip():
            step.given[key] = (step.given[key] + "\n" + line.strip()).strip()
    return step


def unquote(value: str) -> str:
    return value.strip().strip("'\"")


def inputs_of(text: str) -> dict[str, dict[str, str]]:
    """Map each workflow_call input to its single-line keys."""
    lines = text.splitlines()
    try:
        start = lines.index("    inputs:") + 1
    except ValueError:
        return {}
    inputs: dict[str, dict[str, str]] = {}
    name: str | None = None
    for line in lines[start:]:
        if line.strip() and not line.startswith("     "):
            break
        header = re.match(r"^      ([A-Za-z0-9_]+):\s*$", line)
        if header:
            input_name: str = header.group(1)
            name = input_name
            inputs[input_name] = {}
            continue
        key = re.match(r"^        ([a-z]+):\s*(.*)$", line)
        if name and key:
            inputs[name][key.group(1)] = key.group(2).split(" #")[0].strip()
    return inputs


def by_action(steps: list[Step], action: str) -> list[Step]:
    return [step for step in steps if step.action == action]


def hardening_problems(steps: list[Step], main_steps: list[Step]) -> list[str]:
    problems: list[str] = []
    want = [s.action for s in main_steps if s.action in (LOADER, HARDEN)]
    got = [s.action for s in steps[: len(want)]]
    if got != want:
        return [f"starts with {got}, expected the main job's {want}"]
    for action in want:
        mine, theirs = by_action(steps, action)[0], by_action(main_steps, action)[0]
        if mine.keys.get("continue-on-error") != theirs.keys.get("continue-on-error"):
            problems.append(f"{action} continue-on-error differs from the main job")
        if action == LOADER:
            ignore = {"allow_list_summary"}
            mine_with = {k: v for k, v in mine.given.items() if k not in ignore}
            theirs_with = {k: v for k, v in theirs.given.items() if k not in ignore}
            if mine_with != theirs_with:
                problems.append(f"{action} inputs differ from the main job")
        else:
            for key in ("egress-policy", "disable-telemetry"):
                if mine.given.get(key) != theirs.given.get(key):
                    problems.append(f"harden-runner {key} differs from the main job")
            if "${{ env.CONNECTION_ALLOW_LIST }}" not in mine.given.get(
                "allowed-endpoints", ""
            ):
                problems.append("harden-runner does not allow the loaded list")
    return problems


def isolation_hardening_problems(
    steps: list[Step], main_steps: list[Step], shared_list: Path
) -> list[str]:
    problems: list[str] = []
    if [s.action for s in steps[:2]] != [LOADER, HARDEN]:
        return ["does not start with the shared-list loader and harden-runner"]
    shared_inputs = inputs_of(shared_list.read_text(encoding="utf-8"))
    allowlist = shared_inputs.get("harden_runner_allowlist")
    if allowlist is None:
        return [f"{shared_list.name} has no harden_runner_allowlist input"]
    default = allowlist.get("default", "")
    config = steps[0].given.get("config", "").split(" #")[0]
    if unquote(config) != unquote(default):
        problems.append(f"loader config is not {shared_list.name}'s default list")
    harden = by_action(main_steps, HARDEN)[0]
    policy = steps[1].given.get("egress-policy")
    if policy != harden.given.get("egress-policy"):
        problems.append("harden-runner egress-policy differs from the other jobs")
    return problems


def checkout_problems(
    steps: list[Step],
    main_steps: list[Step],
    spec: Spec,
    inputs: dict[str, dict[str, str]],
) -> list[str]:
    problems: list[str] = []
    checkouts = by_action(steps, CHECKOUT)
    gerrit = by_action(steps, GERRIT_CHECKOUT)
    if spec.get("no_contents"):
        if checkouts or gerrit:
            problems.append("checks out with no 'contents: read'")
        return problems
    if spec.get("gerrit") == "refspec":
        theirs = by_action(main_steps, GERRIT_CHECKOUT)
        if len(gerrit) != 1 or gerrit[0].keys.get("if") != REFSPEC_SET:
            problems.append(f"needs one {GERRIT_CHECKOUT} under '{REFSPEC_SET}'")
        elif not theirs or gerrit[0].given != theirs[0].given:
            problems.append("the Gerrit checkout differs from the main job's")
        elif gerrit[0].keys.get("uses") != theirs[0].keys.get("uses"):
            problems.append("the Gerrit checkout pin differs from the main job's")
        if len(checkouts) != 1 or checkouts[0].keys.get("if") != REFSPEC_UNSET:
            problems.append(f"needs one {CHECKOUT} under '{REFSPEC_UNSET}'")
    elif gerrit or len(checkouts) != 1 or "if" in checkouts[0].keys:
        problems.append(f"needs one unconditional {CHECKOUT} and nothing else")
    for step in checkouts:
        given = step.given
        if unquote(given.get("fetch-depth", "")) != "0":
            problems.append("a checkout lacks fetch-depth: 0")
        if given.get("persist-credentials") != "false":
            problems.append("a checkout lacks persist-credentials: false")
        for name in ("repository", "ref"):
            if (name in given) != (name in inputs):
                problems.append(
                    f"a checkout passes '{name}' "
                    + ("without" if name in given else "despite")
                    + " the input"
                )
    return problems


def gather_problems(steps: list[Step], spec: Spec) -> list[str]:
    problems: list[str] = []
    gather = by_action(steps, METADATA)
    if len(gather) != 1 or steps[-1] is not gather[0]:
        return [f"{METADATA} is not the single, last step"]
    given = gather[0].given
    want = {"github_summary": "'true'", "artifact_upload": "'false'"}
    mode = spec.get("gerrit")
    if mode == "refspec":
        want["gerrit_summary"] = "${{ inputs.gerrit_refspec != '' }}"
        want["gerrit_refspec"] = "${{ inputs.gerrit_refspec }}"
    elif mode == "branch":
        want["gerrit_summary"] = "${{ inputs.gerrit_branch != '' }}"
    else:
        want["gerrit_summary"] = "'false'"
    if given != want:
        problems.append(f"{METADATA} receives {given}, expected {want}")
    return problems


def problems_of(path: Path, spec: Spec, text: str | None = None) -> list[str]:
    if text is None:
        text = path.read_text(encoding="utf-8")
    jobs = jobs_of(text)
    inputs = inputs_of(text)
    problems: list[str] = []

    declared = {
        key: value
        for key, value in (inputs.get(INPUT) or {}).items()
        if key != "description"
    }
    if declared != {"required": "false", "type": "boolean", "default": "true"}:
        problems.append(f"input '{INPUT}' is {declared}, expected optional true")
    if JOB not in jobs:
        return problems + [f"no '{JOB}' job"]

    order = list(jobs)
    validation = spec.get("validation")
    position = order.index(validation) + 1 if validation else 0
    if order.index(JOB) != position:
        problems.append(f"'{JOB}' is job {order.index(JOB)}, expected {position}")

    keys = job_keys(jobs[JOB])
    if unquote(keys.get("name", "")) != "Repository Metadata":
        problems.append("job name is not 'Repository Metadata'")
    if keys.get("needs") != validation:
        problems.append(f"needs {keys.get('needs')!r}, expected {validation!r}")
    if f"inputs.{INPUT}" not in keys.get("if", ""):
        problems.append(f"'if' does not test inputs.{INPUT}")
    others = [job_keys(jobs[name]).get("runs-on") for name in order if name != JOB]
    runs_on = "${{ inputs.runs_on }}"
    if "runs_on" not in inputs or runs_on not in others:
        runs_on = "ubuntu-latest"
    if unquote(keys.get("runs-on", "")) != runs_on:
        problems.append(f"runs-on is {keys.get('runs-on')!r}, expected {runs_on!r}")
    permissions = "{}" if spec.get("no_contents") else "contents: read"
    if keys.get("permissions", "").strip() != permissions:
        problems.append(f"permissions are not exactly '{permissions}'")
    if keys.get("continue-on-error") != "true":
        problems.append("job lacks continue-on-error: true")
    if keys.get("timeout-minutes") != "5":
        problems.append("job lacks timeout-minutes: 5")

    for name in order:
        if name != JOB and JOB in job_keys(jobs[name]).get("needs", ""):
            problems.append(f"job '{name}' needs '{JOB}'")
    for pattern in (f"needs.{JOB}", f"jobs.{JOB}"):
        if pattern in text:
            problems.append(f"the workflow reads '{pattern}'")

    steps = steps_of(jobs[JOB])
    main_steps = steps_of(jobs[spec["main"]])
    shared_list = spec.get("shared_list")
    if shared_list:
        shared = path.with_name(shared_list)
        problems += isolation_hardening_problems(steps, main_steps, shared)
    else:
        problems += hardening_problems(steps, main_steps)
    problems += checkout_problems(steps, main_steps, spec, inputs)
    problems += gather_problems(steps, spec)

    all_uses: list[str] = re.findall(r"uses:\s+(\S+@\S+(?:\s+#\s*\S+)?)", text)
    for step in steps:
        if not PIN.fullmatch(step.keys.get("uses", "")):
            problems.append(f"{step.action} is not pinned to a tagged SHA")
        refs = {use.split()[0] for use in all_uses if use.startswith(step.action + "@")}
        if len(refs) > 1:
            problems.append(f"{step.action} pins disagree across the workflow")
    return problems


def self_test(path: Path, spec: Spec) -> bool:
    """Each mutant must fail, or the checker proves nothing."""
    text = path.read_text(encoding="utf-8")
    mutants = {
        "continue-on-error dropped": ("    continue-on-error: true\n", ""),
        "artifact upload on": (
            "          artifact_upload: 'false'\n",
            "          artifact_upload: 'true'\n",
        ),
        "input renamed": (f"      {INPUT}:\n", f"      {INPUT}_x:\n"),
        "job renamed": ("    name: 'Repository Metadata'\n", "    name: 'Other'\n"),
    }
    for label, (old, new) in mutants.items():
        if old not in text:
            print(f"{path.name}: mutant '{label}' found nothing", file=sys.stderr)
            return False
        if not problems_of(path, spec, text.replace(old, new, 1)):
            print(f"{path.name}: mutant '{label}' passed", file=sys.stderr)
            return False
    return True


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    paths = [Path(arg) for arg in argv] or [root / name for name in SPEC]
    status = 0
    for path in paths:
        spec = SPEC.get(path.name)
        if spec is None:
            print(f"{path}: not a workflow this check covers", file=sys.stderr)
            status = 1
            continue
        problems = problems_of(path, spec)
        for problem in problems:
            print(f"{path}: {problem}", file=sys.stderr)
        if problems or not self_test(path, spec):
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
