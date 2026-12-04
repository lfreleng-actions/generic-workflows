<!--
SPDX-License-Identifier: Apache-2.0
SPDX-FileCopyrightText: 2026 The Linux Foundation
-->

<!-- markdownlint-disable MD013 -->

# Change isolation reusable workflow

`.github/workflows/change-isolation.yaml` checks that a change keeps
sensitive files apart from everything else. A caller lists the
isolation policies it wants as data; each runs as its own named job,
in parallel. When the change touches `INFO.yaml`, a separate job
validates it. A final `report` job folds every result into one outcome
the caller votes on.

It replaces two workflows in `lfit/releng-reusable-workflows`:
`gerrit-compose-required-change-isolation-verify.yaml`, which bundles
the `INFO.yaml` and `.github/**` policies in one serial job, and
`gerrit-compose-required-info-yaml-verify.yaml`, which runs the
`INFO.yaml` policy alone. With the policies as data, a project that
wants one of them no longer inherits the other.

## Job graph

```text
[gerrit] ──► plan ──► Isolation: <check 1>   (matrix, one leg per check, no checkout) ──┐
                 ├──► Isolation: <check n>                                             ├──► report
                 └──► INFO.yaml                (when the change touches it)            ┘
[gerrit] ──► Repository Metadata   (informational)
```

1. `gerrit` (shown as `Gerrit endpoint`) runs in Gerrit mode, with
   `gerrit_refspec` set. It requires the Gerrit project, branch and
   URL, and derives the one Gerrit endpoint `plan` may reach (see
   [Network egress](#network-egress)), so Gerrit mode fails before
   any job checks the change out. Without a refspec the workflow
   skips the job, which costs no runner, and `plan` runs anyway.
2. `plan` checks the change out at depth 2, lists the files it touches
   with `git diff --no-renames`, validates `checks`, and works out
   what the change does to `INFO.yaml`. When the `INFO.yaml` job is
   due, it uploads that file, and `.gitreview` when it exists and
   `gerrit_project` is empty, as artifact
   `change-isolation-info-yaml-<key>` (one-day retention), and
   refuses a symlink in place of either file.
3. `Isolation: <name>` runs once per check.
   [`change-isolation-action`](https://github.com/lfreleng-actions/change-isolation-action)
   receives the plan's file list through its `changed-files` input, so
   no leg checks anything out. `fail-fast` is off: every policy reports.
   Each leg uploads its result as artifact
   `change-isolation-result-<key>-<id>` (one-day retention). The id is
   the plan's number for the check, never the caller's check name,
   and the key is a random token the plan draws per call, keeping two
   calls in one run apart.
4. `INFO.yaml` runs when `info_yaml_validate` is on and the change
   touches the file. A changed file goes through
   [`info-yaml-validate-action`](https://github.com/lfreleng-actions/info-yaml-validate-action);
   a removed one fails before it. The job checks nothing out: it
   downloads the artifact `plan` uploaded into the workspace at the
   same relative paths, so it validates the revision `plan`
   listed files for, and a run fetches the change once. When the
   change leaves the file alone, the job shows as skipped, which reads
   in the run as "INFO.yaml not touched".
5. `report` runs whatever happened before it, collects the result
   artifacts, writes a step-summary table and sets the `results`
   output.
6. `Repository Metadata` writes the GitHub environment and, in
   Gerrit mode, the change to the run summary. This informational
   job cannot fail the run, and no job needs it; `report` ignores it.
   See [Repository metadata](../README.md#repository-metadata).

Adding a check adds one parallel leg, not serial time.

### What the report fails on

- the `plan` job did not succeed, including when a failed `gerrit`
  job left it skipped;
- a check that is not advisory found the change not isolated;
- a planned check left **no** result, or one the report cannot read:
  a missing result never counts as a pass;
- a check's action ended in error;
- the `INFO.yaml` job failed, ended cancelled, or did not run although
  the change touched the file;
- an isolation job did not succeed, even one whose recorded result
  reads clean, such as a leg that failed after uploading it.

A change that triggers no check and leaves `INFO.yaml` alone passes.

## `checks`

```yaml
with:
  checks: |
    [
      {"name": "INFO.yaml", "paths": "/INFO.yaml"},
      {"name": "CI/CD",     "paths": ".github/**"}
    ]
```

| Key        | Required | Meaning                                                                        |
| ---------- | -------- | ------------------------------------------------------------------------------ |
| `name`     | yes      | Non-empty, unique, at most 100 characters; the job becomes `Isolation: <name>` |
| `paths`    | yes      | gitignore-style patterns, as a newline-separated string or an array of strings |
| `advisory` | no       | `true` reports a violation without failing; defaults to `false`                |

The patterns follow `change-isolation-action`'s semantics: a leading
`/` anchors to the repository root, a bare name matches at any depth,
`**` crosses directories and `!` negates. A check passes when the
change touches none of its paths (not triggered) or touches nothing
else (isolated).

`checks` has no default. Releng writes a mandatory `.github` workflow
once, and a project must never run a policy it did not state. The `plan` job fails, naming the offending entry, on malformed
JSON, anything but a non-empty array of objects, an unknown key, a
duplicate or missing name, a name with control characters or
surrounding whitespace, `paths` with no pattern or a pattern holding a
control character, and an `advisory` that is not a boolean. The shape
mirrors the `plan` input of `linting.yaml` on purpose.

## Inputs

| Input                     | Type      | Default           | Notes                                                                |
| ------------------------- | --------- | ----------------- | -------------------------------------------------------------------- |
| `checks`                  | `string`  | **required**      | JSON array; see above                                                |
| `info_yaml_validate`      | `boolean` | `true`            | Run the `INFO.yaml` job when the change touches the file             |
| `info_yaml_path`          | `string`  | `INFO.yaml`       | Root-relative and normalised; also the path that triggers the job    |
| `repository`              | `string`  | `''`              | Target `owner/name`; empty means the caller                          |
| `ref`                     | `string`  | `''`              | Ref to check out without a Gerrit refspec; empty is the run's commit |
| `gerrit_refspec`          | `string`  | `''`              | Gerrit change under test; selects the Gerrit checkout                |
| `gerrit_project`          | `string`  | `''`              | Gerrit project; also the project `INFO.yaml` must describe           |
| `gerrit_branch`           | `string`  | `''`              | Short branch name (`master`) or full ref (`refs/meta/config`)        |
| `gerrit_url`              | `string`  | `''`              | Gerrit URL; falls back to the `GERRIT_URL` variable                  |
| `runs_on`                 | `string`  | `ubuntu-latest`   | Linux runner harden-runner supports, Python 3.11+; not `ubuntu-slim` |
| `timeout_minutes`         | `number`  | `10`              | Timeout for each isolation leg and the `INFO.yaml` job               |
| `harden_runner_egress`    | `string`  | `block`           | `block` or `audit`; see [Network egress](#network-egress)            |
| `repository_metadata`     | `boolean` | `true`            | Run the informational `Repository Metadata` job                      |

With `gerrit_refspec` set, `gerrit_project`, `gerrit_branch` and a
Gerrit URL are mandatory, and the `gerrit` job fails without them.
`gerrit_to_platform` sets `GERRIT_BRANCH` to the short name for a
change against a branch (`master`), but to the full ref for a change
against any other ref. The `gerrit` job hands `plan` the ref to check
the change out against: a value starting with `refs/` as given, and
`refs/heads/` plus the value otherwise. It fails, without echoing the value, on a
`gerrit_branch` holding whitespace, a control character, `..` or
`//`, starting with `-`, or ending in `/` or `.lock`.

A project-configuration change, uploaded with
`git push origin HEAD:refs/for/refs/meta/config`, arrives with
`gerrit_branch` set to `refs/meta/config` and verifies like any other
change: `plan` lists the files it touches, and a `.github/**` check
finds none of its paths there and passes.
The URL must be a plain `https://` URL; see
[Network egress](#network-egress). With
`gerrit_project` empty, `info-yaml-validate-action` reads the project
from `.gitreview`.

| Secret  | Required | Notes                                                                                  |
| ------- | -------- | -------------------------------------------------------------------------------------- |
| `token` | no       | Checks out a private `repository`; `GITHUB_TOKEN` reaches the calling repository alone |

## Outputs

| Output            | From     | Value                                                                                            |
| ----------------- | -------- | ------------------------------------------------------------------------------------------------ |
| `changed_files`   | `plan`   | Newline-separated paths the change touches                                                       |
| `info_yaml_state` | `plan`   | `untouched`, `changed` or `removed`                                                              |
| `results`         | `report` | JSON array, one object per check: `name`, `advisory`, `triggered`, `isolated`, `violating_files` |

`triggered` and `isolated` are booleans, or `null` for a check that
left no result. A caller can read `results` to automate a judgement,
such as which changes releng may self-approve, instead of reading it
off the run.

## Renames and deletions

The plan lists files with rename detection **off**, as
`change-isolation-action` does when it asks git itself, so a rename
surfaces as both its old and its new path:

- `git mv src/foo.py .github/foo.py` reports `src/foo.py` beside
  `.github/foo.py`, so the `.github/**` check sees a change that
  reaches outside its scope and fails;
- renaming `INFO.yaml` to `INFO.yml` reports `INFO.yaml` as deleted,
  and the state reads `removed`, not `untouched`.

`INFO.yaml` is mandatory in every Gerrit project, and
committer-management automation depends on it. A change that deletes
it, or renames it away, **fails** the `INFO.yaml` job; the workflow
never skips or warns.

The plan also fails closed when:

- `HEAD~1` is unreachable, leaving nothing to diff against;
- the change touches no files;
- a path holds a control character or surrounding whitespace. The
  list travels newline-separated, and the action strips whitespace
  around each entry, so it would read `.github/x` as `.github/x`.

The plan reads the file list from git directly rather than from
`repository-metadata-action`. That action reports a rename as a change
to the new path alone and returns an empty list when git fails, which
would make every check pass.

## Voting

The reusable casts no vote. Voting stays in the caller, as
[`examples/change-isolation/`](../examples/change-isolation/) shows:
`visibility` checks that the voting account can read the change (see
[Private changes](#private-changes-and-the-visibility-gate)),
`prepare` clears the vote, this workflow runs, and `vote` reads the
run's conclusion with `im-open/workflow-conclusion` and posts it with
`lfreleng-actions/gerrit-review-action`. That keeps the Gerrit SSH key
out of the reusable, leaves the choice of voting account with the
caller, and lets a caller compose this workflow with other verifiers
under a single vote.

`workflow-conclusion` sees called-workflow matrix legs and treats a
skipped job as a success; the `report` job's result makes the outcome
explicit regardless. It does not recognise a timed-out job, so the
examples vote `failure` whenever `prepare` or this workflow did not
succeed and the conclusion still reads `success`.

`vote` runs under `always()`, so a failed `prepare` or change
isolation still earns a vote, provided `visibility` reported the
change readable. A run cancelled by hand or by the platform still
votes its conclusion. A recheck of the same change queues behind the
run in flight rather than cancelling it.

The examples' concurrency group names the Gerrit project as well as
the branch and Change-Id: Gerrit allows the same Change-Id in more
than one project, and a central `.github` repository dispatches for
every project. The examples set `cancel-in-progress: false`. A
repeat dispatch for one change waits for the run in flight rather
than cancelling it: cancelling a run cannot retract a vote it has
already sent over SSH, which could then land after the new run's
`prepare` clear. GitHub keeps one pending run per group and replaces
a pending one with a newer.

## Private changes and the visibility gate

`gerrit_to_platform` dispatches the verify for every patchset,
private changes included. The account that clears and sets the vote
cannot read a private change, so without a gate `prepare` and `vote`
fail with `Not found: <number>` and mail the author. GitHub holds no
copy of a private change's refs either, so no account could check it
out. Making the change public dispatches a fresh run, so skipping the
private patchsets loses no verification.

The examples start with a `visibility` job that runs
[`gerrit-change-visible-action`](https://github.com/lfreleng-actions/gerrit-change-visible-action)
in its default `ssh` mode, as the voting account with the voting
account's key. Every later job needs it, and none runs unless it
reports `visible` as `true`:

| Case                                                    | `visibility`              | Later jobs                                         |
| ------------------------------------------------------- | ------------------------- | -------------------------------------------------- |
| Readable change                                         | succeeds, `visible=true`  | run as before                                      |
| Private (unreadable) change                             | succeeds, `visible=false` | skipped: no vote, no failure email                 |
| Gerrit unreachable, bad credential or unreadable answer | **fails**, no output      | skipped; the failed `visibility` job is the signal |

A change is visible in any status, so merged and abandoned changes
pass the gate. The action never reports a check it could not complete
as "not visible": it fails the step instead.

The gate defends the caller until the dispatcher stops sending private
changes (lfit/releng-gerrit_to_platform#116, released in v0.4.0).
Once the project's Gerrit runs that release, remove the `visibility`
job and the `needs` and `if:` entries that name it.

## When the mirror is the problem

A Gerrit-dispatched run checks the change out from the project's
GitHub mirror. git reports a change or branch the mirror lacks as
`couldn't find remote ref`, whatever the reason. When that checkout
fails, the `Plan` job's `Checkout Gerrit change` step now ends with a
diagnosis of the mirror, in one annotation and one line of the job
summary. It names the mirror's state (not found or not visible,
archived, empty, branch missing, change ref missing, or cannot tell)
and who can act, from the caller to LF Releng. The
[action's README](https://github.com/lfreleng-actions/checkout-gerrit-change-action/blob/7c4a868e1f8e82a27948748eeda306d8e8c117db/README.md#when-the-mirror-is-the-problem)
holds the full table of states, messages and who acts.

Gerrit does not replicate private change refs, so a mirror never holds
a private change and no checkout from it can succeed. The
[`visibility` gate](#private-changes-and-the-visibility-gate) in the
examples exists for that case.

The diagnosis is informational. It runs after the checkout fails and
at no other time, never changes the job's result, and says nothing
about a mirror that looks healthy.

A missing change ref can mean replication lags behind the action's
`delay`. This workflow passes `delay: '0s'` and offers no input to
change it, so a message naming a delay of `0s` calls for a retry, and
for LF Releng if the failure persists, not for a setting.

## Security notes

- `plan` is the one job that checks the change out, with read access
  and without persisted credentials on the GitHub path. The
  `gerrit`, isolation, `INFO.yaml` and `report` jobs hold no
  repository permission at all.
- The Gerrit endpoint, plan and report scripts run as `python3 -I`, so a module in the
  checkout cannot replace one they import. The plan runs `git diff`
  with `--no-ext-diff` and `--no-textconv`, and with
  `--ignore-submodules=none`, so an `ignore` setting in the change's
  `.gitmodules` cannot hide a submodule bump from the file list.
- All variable data reaches `run:` blocks through `env:`, and every
  `uses:` pins a commit SHA.
- Each job starts with harden-runner and, by default, blocks every
  host it does not need; see [Network egress](#network-egress).
- Lines the plan prints about paths and names carry a prefix, so a
  path cannot start a line with `::` and act as a workflow command.

## Network egress

Every job's first step is `step-security/harden-runner`, in block mode
unless `harden_runner_egress` is `audit`, with an allow-list of its
own. No job but `Repository Metadata` loads the organisation's shared
allow-list.

| Job                    | `allowed-endpoints`                                                                                                                                                   |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `gerrit` (Gerrit mode) | `github.com:443`                                                                                                                                                      |
| `plan`                 | `github.com:443`, plus the Gerrit endpoint in Gerrit mode                                                                                                             |
| `Isolation: <name>`    | `github.com:443`                                                                                                                                                      |
| `INFO.yaml`            | `github.com:443`, `raw.githubusercontent.com:443`, `release-assets.githubusercontent.com:443`, `releases.astral.sh:443`, `pypi.org:443`, `files.pythonhosted.org:443` |
| `report`               | `github.com:443`                                                                                                                                                      |
| `Repository Metadata`  | The organisation list, plus the Gerrit endpoint in Gerrit mode                                                                                                        |

- harden-runner always allows GitHub's own endpoints in block mode,
  so checkouts from GitHub and artifact upload and download need no
  entry. Each list names `github.com:443` anyway: harden-runner
  v2.22.2 warns whenever block mode meets an empty list.
- The five hosts after `github.com` in the `INFO.yaml` row serve the
  `uv`, Python and schema-validation installs that
  `info-yaml-validate-action` makes at run time.
- The isolation legs install nothing: `change-isolation-action`
  v0.3.3 runs on the runner's own `python3` with the standard library
  alone. It needs Python 3.11 or newer, and fails with a clear
  message otherwise. `ubuntu-latest` has it; a self-hosted runner
  named in `runs_on` must provide it.
- `Repository Metadata` runs `repository-metadata-action`, which
  installs Python, `uv` and its own packages at run time, hosts no
  short list can name. It loads the organisation list through
  `harden-runner-block-action`, at the pin `tox-verify.yaml` defaults
  to, since this workflow takes no allow-list input. The Gerrit
  endpoint goes through the loader's `extra_endpoints`, so its DNS
  check covers it.
- In block mode, `disable-telemetry` is on, since the telemetry host
  is not on any list.
- In Gerrit mode, the `gerrit` job reads `gerrit_url`, or the
  `GERRIT_URL` variable when that is empty, and hands `plan` the
  server's `host:port` as a job output: harden-runner reads
  `allowed-endpoints` when a job starts, so a step output would arrive
  too late. An `https://` URL without a port maps to port 443, and an
  explicit port stands. The job fails, naming the problem, on any other
  scheme, user information, a query or fragment, an invalid port, or
  a hostname that is not plain ASCII letters, digits, hyphens and
  dots.

Set `harden_runner_egress: audit` to diagnose a blocked connection:
the jobs then log egress without blocking it.

The callers in
[`examples/change-isolation/`](../examples/change-isolation/) harden
their own Gerrit-talking jobs (`visibility`, `prepare` and `vote`)
differently. Each loads the organisation's Gerrit-servers list,
`.github/harden-runner/lf-gerrit-servers/gerrit_servers.txt` in
`lfreleng-actions/.github`, through `harden-runner-block-action` by
explicit path, and runs harden-runner in block mode with telemetry off
and that list alone. Those jobs talk to the project's Gerrit over SSH
and to GitHub's own endpoints, which harden-runner always allows, and
to nothing else. A project whose Gerrit is not on the list must add it
there. The reusable keeps the per-job lists above.

## Migration

| Legacy input                                                                                                                               | This workflow                                 |
| ------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------- |
| `GERRIT_REFSPEC`                                                                                                                           | `gerrit_refspec`                              |
| `GERRIT_PROJECT`                                                                                                                           | `gerrit_project`                              |
| `GERRIT_BRANCH`                                                                                                                            | `gerrit_branch`                               |
| `TARGET_REPO`                                                                                                                              | `repository`                                  |
| `GERRIT_CHANGE_ID`, `GERRIT_CHANGE_NUMBER`, `GERRIT_CHANGE_URL`, `GERRIT_EVENT_TYPE`, `GERRIT_PATCHSET_NUMBER`, `GERRIT_PATCHSET_REVISION` | dropped: the legacy workflows never used them |
| `vars.GERRIT_URL`                                                                                                                          | unchanged fallback, or pass `gerrit_url`      |
| secret `token` (change isolation)                                                                                                          | secret `token`                                |
| secret `GERRIT_SSH_REQUIRED_PRIVKEY` (INFO.yaml verify)                                                                                    | dropped: the reusable needs no SSH key        |
| (policy fixed in the workflow)                                                                                                             | `checks`                                      |

| Legacy workflow                                   | `checks`                                                                                   |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `gerrit-compose-required-change-isolation-verify` | `[{"name": "INFO.yaml", "paths": "/INFO.yaml"}, {"name": "CI/CD", "paths": ".github/**"}]` |
| `gerrit-compose-required-info-yaml-verify`        | `[{"name": "INFO.yaml", "paths": "/INFO.yaml"}]`                                           |

Behaviour that changes on migration:

- `INFO.yaml` validation uses `info-yaml-validate-action` and its
  bundled schema rather than downloading `info-schema.yaml` from
  `releng-global-jjb` at run time.
- The legacy INFO.yaml verify workflow failed any change that touched
  `INFO.yaml` and anything else, matching the file name anywhere in
  the path; the `/INFO.yaml` pattern anchors to the root file.
- Deleting or renaming `INFO.yaml` away now fails.

While migrating, also:

- replace the `@main` reference that `FDio/.github` uses with a
  release **commit** SHA of this repository;
- replace `lfit/gerrit-review-action` with
  `lfreleng-actions/gerrit-review-action`;
- replace the archived `technote-space/workflow-conclusion-action`
  with `im-open/workflow-conclusion`.

[`examples/change-isolation/`](../examples/change-isolation/) holds
two callers: `gerrit.yaml`, the full ONAP-style caller with both
checks, and the FD.io shape beside it, which checks `INFO.yaml`
alone.

## Testing

`tests/test-change-isolation-plan.sh` extracts the Gerrit endpoint,
plan and report scripts from between their `BEGIN`/`END` markers and
runs them against Gerrit URLs, throwaway git repositories and result
files: accepted and rejected Gerrit URLs, valid and invalid `checks`, renames, `INFO.yaml` modified, removed and renamed away, an
empty change, control characters in paths, violations, advisory
violations and missing results. It also fails when either Gerrit
example's concurrency group stops being one per change or stops
queueing in progress, and when `tests/check-repository-metadata.py`
finds the `Repository Metadata` job or its input out of line. The `change-isolation-fixtures` prek hook runs
it whenever the workflow, either Gerrit example or the script
changes.

`.github/workflows/change-isolation-action.yaml` calls the workflow on
this repository's own pull requests, which exercises the job wiring
and the `INFO.yaml` skip. No arbitrary pull request can force a
violation, so the offline fixtures cover that path.
