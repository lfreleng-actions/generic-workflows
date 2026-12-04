<!--
SPDX-License-Identifier: Apache-2.0
SPDX-FileCopyrightText: 2026 The Linux Foundation
-->

<!-- markdownlint-disable MD013 -->

# Linting reusable workflow

`.github/workflows/linting.yaml` runs pre-commit hooks with
[prek](https://github.com/j178/prek), standalone from pre-commit.ci. A
thin caller in each consuming repository delegates to it on whichever
events that repository supports — pull requests where they exist, and
`push` for the Gerrit mirrors described below, which never see one.

This workflow serves two populations. Repositories with **no**
pre-commit.ci at all — every Gerrit-mirrored project among them —
need something to run their hooks in CI. Repositories that *do* have
it still need the hooks it cannot run: the pre-commit.ci sandbox
blocks network access at scan time and caps hook environment size, so
hooks such as `gha-workflow-linter` (which calls the GitHub API) or
`aislop` (which runs dependency audits) get listed under `ci.skip` and
never run in CI at all.

The default serves the first population: **every hook in the
configuration**. Set `ci_skipped: true` for the second, or name hooks
explicitly with `hooks`.

That default follows the direction it fails in. A repository
without pre-commit.ci has no meaningful `ci.skip`, so defaulting to
that set would resolve no tasks and report a green check having linted
nothing — silent, and on a mandated check nobody investigates a green
one. Defaulting to the whole configuration makes the same
misconfiguration *duplicated work*: visible, costed, and never unsafe.

For the post-merge `push` model, the workflow supersedes
`lfit/releng-reusable-workflows/.github/workflows/compose-repo-linting.yaml`,
which ran the inverse selection (every hook except a `SKIP` list) on a
Gerrit checkout, and installed actionlint from an unpinned script. A
Gerrit caller that lints each patchset uses
[`linting-verify.yaml`](linting-verify.md) instead; see
[Migration from compose-repo-linting](#migration-from-compose-repo-linting).

## What it does

```text
plan (single job)  ->  lint (matrix, one job per task)
repository-metadata   (informational)
```

1. **plan** — guards the trigger, validates the inputs, locates a
   configuration file, and resolves the set of lint tasks. Publishes
   the matrix and a `has_work` verdict.
2. **lint** — one job per task, in parallel. Each runs
   [`lfreleng-actions/standalone-linting-action`](https://github.com/lfreleng-actions/standalone-linting-action),
   which prepares any Rust or Node.js project toolchain (see
   [Project toolchains](#project-toolchains)), installs prek at the
   pinned version and runs the task's hooks against the task's
   configuration.
3. **repository-metadata** — runs beside them and writes the GitHub
   environment to the run summary. This informational job cannot
   fail the run, and no job needs it. It hardens its runner with the
   same `harden_runner_*` inputs as `plan`. See
   [Repository metadata](../README.md#repository-metadata).

## Fast abort

An organisation ruleset can mandate this workflow estate-wide, so the
common case — a repository with nothing extra to lint — must cost
close to nothing and must never block a merge.

The plan job decides as soon as it can, and each stage
avoids the work of the next:

1. A **sparse checkout** fetches the configuration file alone, not the
   repository (the JSON `plan` mode takes a full checkout, since it may
   name arbitrary paths).
2. A **grep pre-filter** looks for the word `skip` before any tooling
   gets installed, and aborts where a `ci.skip` key provably cannot be
   present. This applies in `ci_skipped` mode alone: under the default
   a configuration with no `ci.skip` still has a full run's worth of
   work, so aborting on its absence would be the silent-green the
   default exists to prevent.
3. Should that pass, the job installs `uv` and parses the
   configuration.
4. When no tasks resolve, `has_work` is `false`, the `lint` matrix
   never instantiates, and the run ends green with a step summary
   saying so.

A repository with no configuration and no organisation fallback never
provisions a lint runner; nor does one whose `ci.skip` is empty under
`ci_skipped`.

The pre-filter uses a loose substring test rather than a key-shaped
regex by design, because its failure modes are not symmetric. A false
positive costs one needless parse. A false negative reports a green
check having linted nothing, which is the worst outcome available to a
mandated check. YAML admits `skip:`, `skip :`, `"skip":` and the flow
form `ci: {"skip": [...]}`, and a pattern tight enough to match keys
alone missed three of those four; `tests/test-locate-rules.sh` pins
every
spelling.

A substring test alone still cannot *prove* a key absent, so the
filter aborts in one situation, where absence is provable: a file that
is printable
ASCII and carries no backslash. No YAML escape exists without a
backslash, so `"\x73kip"` — which PyYAML decodes as `skip` — cannot
hide there, and no alternate encoding such as UTF-16 can hide the
letters either. Every other file gets parsed.

An earlier version of this note claimed an escaped key could affect no
one but the repository that wrote it. That was wrong: on a fork pull
request the configuration is attacker-controlled, so an escaped key
would pass a mandated check having run nothing. The cost of the
correction is small, because the pre-filter saves an install in one
job and does not decide the matrix — a configuration full of regexes
still resolves to no tasks and provisions no lint runner.

An unreadable organisation fallback gets the same treatment. An HTTP
404 means "absent" and nothing else does: an authentication failure, a
rate limit, a server error or a network failure fails the job, because
"could not find out" must never resolve to "nothing to lint". Set
`org_fallback: false` to opt out of the lookup.

That lookup cannot always reach a verdict. GitHub answers `404` for a
repository the token cannot read, so an organisation with **no**
`.github` repository and one with a **private** `.github` are
indistinguishable. The workflow confirms what it can — a readable
repository makes a missing file a fact — and warns when it cannot,
proceeding as though the organisation has no fallback so the
documented green skip survives. Set `org_fallback_required: true`
where the organisation knows its fallback exists, so an unreadable
one fails rather than passing a check that linted nothing.

## Selecting what runs

Modes, in precedence order:

<!-- markdownlint-disable MD013 -->

| Given                      | Runs                                              |
| -------------------------- | ------------------------------------------------- |
| `plan` (JSON)              | The tasks the array describes, in parallel        |
| `hooks`                    | The named hook ids from the primary configuration |
| `ci_skipped: true`         | The hook ids listed under `ci.skip`               |
| `config_path`/`config_url` | Every hook in that configuration                  |
| Nothing                    | Every hook in the primary configuration (default) |

<!-- markdownlint-enable MD013 -->

Which hooks belong under `ci.skip`, and what keeps them enforced once
there, is in
[Hooks pre-commit.ci cannot run](#hooks-pre-commitci-cannot-run).

`skip_hooks` sits across these: it excludes ids from whichever set
the mode selected, and is how a caller says "everything except
these" — `hooks` names a subset to include, which cannot express an
exclusion. It replaces the legacy workflow's `pre_commit_skips`.

It applies to **every** task, plan entries included, so it reads as a
policy for the run rather than a property of one selection — which is
why it stands as the one selector that composes with `plan` instead of
conflicting with it. Nothing gets discarded, and a discarded input is
the whole reason the others conflict.

The executor applies it rather than the plan job, so there is one
implementation of prek's matching rather than two. That includes
matching a hook's `alias`, which prek's `--skip` accepts as readily
as an id, so an exclusion naming an alias behaves the same in every
mode.

A task that excludes every one of its hooks resolves to a job
reporting nothing to do.

### Which hook stages a run reaches

prek runs `pre-commit` hooks, plus `manual` ones when a task names
them. It passes over the other nine stages without output and exits
zero, so a hook declaring `stages: [commit-msg]` — `gitlint` being
the common one — does not run unless asked for.

`commit_range` asks for it. Set it to a `<from>..<to>` range and the
selected hooks also run at the `commit-msg` stage, once per commit in
the range, against that commit's message. For a pull request, a range
from the base commit to the head commit covers the commits under
review.

Without it, a task naming such a hook **fails the run** rather than
reporting a pass it did not earn:

<!-- markdownlint-disable MD013 -->

```console
::error::requested hooks run at no stage this action reaches: gitlint (commit-msg) ❌
```

<!-- markdownlint-enable MD013 -->

That holds with or without an exclusion in play, so a green check no
longer depends on which inputs a caller happened to set. A repository
whose `ci.skip` names `gitlint` gets a failure that says as much, and
`commit_range` is the answer to it.

Setting `commit_range` makes the executor fetch full history, and
refuse a range whose endpoints are missing, whose ends reach a
shallow boundary, or that selects no commits. Linting part of a range
would be the same silent green under another name.

A **run-all** task names no hooks, so there is no request to refuse
and nothing fails. The plan job warns instead, naming any hook the
configuration declares at an unreachable stage.

That warning reads the configuration and nothing else, while a remote
hook takes its stages from its own repository's
`.pre-commit-hooks.yaml` — and that is the ordinary spelling:

```yaml
  - repo: https://github.com/jorisroovers/gitlint
    hooks:
      - id: gitlint
```

Nothing there says `commit-msg`; prek learns it after fetching the
manifest. Resolving that at plan time would mean cloning every remote
repository the configuration names, which is what the executor
stopped doing because a hook excluded for being unavailable then
failed the run anyway.

So **silence from that warning means "the configuration does not
say", not "every hook runs"**. Under run-all, treat it as a help
rather than a guarantee; where a task names hooks, the executor's
refusal is the guarantee, and it needs no manifest to reach it.

Every id under `ci.skip` must name a hook the same configuration
defines. A stale or mistyped entry fails the run rather than dropping
out of the selection, because dropping it turns `ci.skip:
[mypy-typo]` into an empty selection, then into zero tasks and a green
check on a gate the organisation mandates. A partial mistake is worse
still: some hooks run while the rest disappear without trace. An
explicitly requested `hooks` list has always failed on an undefined
id, so holding `ci.skip` to the same standard closes a gap between two
spellings of one idea. An **empty** `ci.skip` stays legitimate and
selects nothing — a repository saying pre-commit.ci skips no hooks, so
this workflow has none to pick up.

`plan` and the scalar selectors are **mutually exclusive**: supplying
both fails, naming the conflicting inputs. Discarding a value a caller
supplied would look identical to running it, which is the failure this
workflow exists to avoid. Move each scalar into a plan entry instead.

<!-- markdownlint-enable MD013 -->

Configuration resolution, in precedence order:

1. `config_url` — an HTTPS download
2. `config_path` — a repository-relative path
3. `<path_prefix>/.pre-commit-config.yaml` — the repository's own
4. `<org_config_path>` in the organisation's `.github` repository

The organisation fallback means a repository estate needs one central
configuration rather than a copy in every repository. It applies
where the repository has no configuration of its own, and needs the
organisation's `.github` repository to be public: a workflow token
cannot read a private sibling repository. The lookup runs when
something may actually read the result, so naming a `config_path` or
`config_url` skips the API call entirely.

`split_hooks` (default `true`) gives each selected hook its own matrix
job. Set it `false` to run them in one job instead.

`per_hook_runs` (default `false`) divides something else: the number
of times prek runs **inside** one job. The default hands the whole
selection to prek at once; setting it invokes prek per hook, so the
job summary carries one row each. The two compose, and the pair of
names is worth keeping straight:

|                 | divides                                 |
| --------------- | --------------------------------------- |
| `split_hooks`   | a selection across matrix **jobs**      |
| `per_hook_runs` | the prek **invocations** inside one job |

Two shapes ignore `per_hook_runs`. A run-all task has no selection to
divide, so it stays one invocation; and the `commit-msg` stage runs
once per commit whatever the input says, because per hook *and* per
commit would multiply the runs for no added signal.

prek names the failing hook in its own output either way, so
`per_hook_runs` buys the summary table rather than the diagnosis.

The trade is wall-clock time against billable minutes, and worth
stating plainly. Within a single job prek runs repository fetches and
hook environment setup concurrently, and shares toolchains between
hooks. prek does not run the hooks themselves concurrently by
default: that needs the hook-level `priority` key, an extension unique
to prek which upstream pre-commit may reject, so a repository sharing
one `.pre-commit-config.yaml` with pre-commit.ci cannot adopt it.

Fan-out is the route to concurrent execution, and it pays
the per-job fixed price — runner start-up, hardening, checkout,
toolchain install — once per hook, forfeiting the shared toolchain
cache across jobs. One job pays that price once and runs the hooks in
sequence.

Fan-out also gives each hook its own check run, so an organisation
ruleset can require checks by name and a failed pull request names the
linter that failed. That, together with hooks under `ci.skip` tending
to be the heavy ones, is why the default stays `true`.

It divides a *selection*, so it leaves a task that runs the whole
configuration alone: a plan entry with neither `hooks` nor
`ci_skipped`, and a bare `config_path` or `config_url` input, each
stay a single job. prek runs a configuration in its declared order,
and fanning that out would rebuild every hook environment once per
job.

## The JSON plan

For anything the scalar inputs cannot express — CI-excluded hooks, an
explicitly named subset, a remote configuration and a local
supplemental one, all in the same run — pass a JSON array. Each entry
is an object:

<!-- markdownlint-disable MD013 -->

| Key             | Type              | Meaning                                              |
| --------------- | ----------------- | ---------------------------------------------------- |
| `name`          | string            | Task label shown in the job name                     |
| `ci_skipped`    | boolean           | `true` runs the hooks listed under `ci.skip`         |
| `hooks`         | string or array   | Hook ids to run (exclusive with `ci_skipped`)        |
| `config_path`   | string            | Repository-relative configuration path               |
| `config_url`    | string            | HTTPS configuration URL (exclusive with the above)   |
| `config_sha256` | string            | Expected digest; requires `config_url`               |

<!-- markdownlint-enable MD013 -->

The resolver enforces these types rather than coercing them, so
`"ci_skipped": "false"`, `"hooks": []` or `"name": 1` fails with a
message naming the offending value instead of selecting another mode
in silence. Presence decides a conflict too: the resolver refuses
`hooks` beside `ci_skipped` whatever the boolean says, since accepting
`"ci_skipped": false` would discard a selector the caller wrote.

<!-- markdownlint-enable MD013 -->

An entry with neither `hooks` nor `ci_skipped` runs every hook in its
configuration. The resolver refuses `ci_skipped: false` rather than
treating it as that case: it selects nothing, so falling through would
*broaden* the entry to every hook instead of narrowing it. An entry
naming no configuration uses the primary one. Under `split_hooks`, the
entry's `name` prefixes each job (`docs / markdownlint`), so a job
still says which entry produced it.

```yaml
with:
  plan: |
    [
      {"name": "ci-skip-defaults", "ci_skipped": true},
      {"name": "heavy", "hooks": "mypy basedpyright"},
      {"name": "org-standard",
       "config_url": "https://example.org/lint.yaml",
       "config_sha256": "<64 hex characters>"},
      {"name": "supplemental",
       "config_path": ".github/supplemental-linting.yaml"}
    ]
```

The plan job validates every entry before the matrix exists, so a
malformed plan, an undefined hook id or an unreadable configuration
fails once with a clear message rather than once per job.

`tests/test-lint-plan.sh` extracts the resolver from the workflow and
runs it against a fixture suite, most of it rejection cases:
traversal, absolute paths, non-HTTPS URLs, shell metacharacters and
leading hyphens in hook ids, globs, expression syntax in task names,
unknown plan keys, wrong types for `hooks`, `ci_skipped`, `name`,
`config_path` and `config_sha256`, explicit nulls in each of those, a
digest supplied without a URL, and the task cap. A second group feeds
the resolver structurally malformed configurations that carry a
non-empty `ci.skip`, where "no tasks" would be the silent wrong
answer: a scalar or null `ci.skip`, a scalar `ci`, a missing or null
`repos`, a missing or null `hooks`, and non-mapping entries.

`tests/test-locate-rules.sh` covers the shell decisions that sit
*earlier* than the resolver and determine whether it runs at all: the
dangling-symlink walk, the organisation-fallback status mapping, the
empty-prefix rule, the workspace-containment test, the fast-abort
pre-filter, the single-line sanitiser and the runner-hardening
verdict. Each turns an unknown into a verdict, so a
wrong answer there ends in a green check that linted nothing — or, as
repeated rounds of review found, a red one for a repository that was
entirely valid. It asserts that HTTP 404 alone reads as absent (401,
403, 429, 5xx and curl's own `000` are errors), that the walk catches
a dangling symlink at the configuration filename or at a parent
component, and that the workspace root itself counts as contained
while a same-prefix sibling does not.

A note on `path_prefix`, because the rule is blunt on purpose.
Earlier revisions classified the prefix — asking git and the
filesystem in turn to name the prefix a real directory, a file, a
symlink or a typo — to separate "the prefix is wrong" from "the prefix is
fine and holds no configuration". That classification took nine
corrections across review without settling, because every instrument
is authoritative for one case and blind in another: the filesystem
cannot see a valid prefix the sparse checkout never materialised, and
git cannot see through a symlink.

The distinction turned out to be unnecessary. Naming a directory
asserts a configuration is in it, so an absence is a caller error
whatever the cause, and one rule replaces the lot. It also closes the
case the classification let through while rejecting the implausible
ones: a valid directory whose configuration had since moved elsewhere
fell to the organisation fallback and linted against a configuration
the caller never named, reporting success. The empty default prefix is
exempt, since a repository root with no configuration is the ordinary
case this workflow exists to wave through.

One consequence is worth stating, as a trade rather than an
oversight. `path_prefix` is also the working directory each lint
task runs in, and when `config_path` or `config_url` replaces the
primary configuration the plan job stops inspecting the prefix at all
— so a bad prefix in that mode surfaces once per lint job rather than
once at plan time. Validating it at plan time would mean asking
whether a path is a real directory under a sparse checkout, which is
the question that took nine corrections above. The failure stays
loud and never green; it arrives later and more than once.

Both suites extract their subject from the workflow rather than
copying it, and fail if the extraction markers go missing. Pre-commit
hooks run them whenever the workflow or the fixtures change, so the
tests exercise the code that runs in CI rather than a copy of it.

### `prek.toml` is not supported

prek reads its own `prek.toml` in preference to either YAML spelling,
and says so when it finds both — a warning naming the two files and
then using the TOML one.

This workflow reads neither TOML nor a prek-native schema, so it
**refuses** a repository carrying one rather than guessing. Left
unnoticed, the two ways of meeting that file are both wrong: alone it
looks like a repository with no configuration and skips green, and
beside a YAML file it would lint the configuration prek ignores.

Use `.pre-commit-config.yaml`, or name a file explicitly with
`config_path`, which overrides discovery and takes the refusal with
it.

## Security

The workflow runs repository-defined tools against repository content,
including content from forks, so its threat model assumes the
configuration is attacker-controlled.

- **No `pull_request_target`.** The plan job refuses the trigger. Under
  it, both the tools and the content come from a fork while the token
  belongs to the base repository, which is the confusion an
  attacker needs. Callers trigger on `pull_request`, `push`,
  `schedule` or `workflow_dispatch`; any other event runs without the
  workflow token rather than with it.
- **No secrets consumed.** The workflow uses none. It passes the
  workflow token to hooks needing API access, and a called workflow's
  token cannot exceed its caller's, which grants `contents: read`.

  TRUSTED events receive one and no others: a push, a schedule, a
  manual dispatch, and a pull request whose head is this same
  repository.
  Every other event withholds it, whatever `export_github_token`
  says. That is an allow-list by design — enumerating the *unsafe*
  events kept missing cases (`merge_group`, whose temporary merge
  commit contains the queued pull requests; `pull_request_review`,
  which can check out a fork's commit), and any event GitHub adds
  later would default to trusted. Listing the safe shapes makes the
  default withhold. Where the hooks and the token share an origin,
  no gap exists; elsewhere a hook could exfiltrate the token and read
  private base-repository content. Set
  `export_github_token: false` to withhold it everywhere.
- **No expression interpolation in `run` blocks.** Every input, matrix
  value and repository-derived string reaches a shell through `env`,
  which closes template injection even though the configuration
  contents are attacker-controlled on a fork pull request.
- **The resolver runs isolated (`python -I -`) under `--no-config`.**
  Reading a script on stdin puts the current directory on `sys.path`,
  and that directory is the checkout. Without isolation a fork could
  commit `yaml.py`, `base64.py` or `sitecustomize.py`, have it
  imported ahead of the real module, write `has_work=false` to
  `GITHUB_OUTPUT` and exit 0 before the resolver ran a line — a green
  mandated check, and arbitrary code besides. `--no-config` closes
  the same door one layer earlier: `--no-project` stops uv treating
  the checkout as a project but not discovering a `uv.toml` in it,
  which could redirect the index PyYAML installs from so the hostile
  module arrives *as* PyYAML. `tests/test-lint-plan.sh` runs the
  resolver from a directory holding a hostile `yaml.py` and asserts
  no hijack.
- **uv never runs an interpreter from the checkout or the job's
  environment.** Neither `--no-project` nor `--no-config` stops
  `uv run` choosing the interpreter of a `.venv/` in the current
  directory or any parent, or one that `UV_PYTHON`, `VIRTUAL_ENV` or
  `CONDA_PREFIX` names, and `-I` takes effect after uv has chosen
  one. A committed `.venv/bin/python` would then run ahead of the
  resolver, free to write `has_work=false` and exit 0, and an
  earlier step of the job can export those variables, or a `PATH`
  entry, through `GITHUB_ENV` and `GITHUB_PATH`. So `Install Python`
  installs a uv-managed Python 3.13 under `RUNNER_TEMP`, running uv
  by the path setup-uv reports, from `RUNNER_TEMP`, under `env -i`
  passing through nothing but proxy and TLS settings, and fails unless
  the interpreter lies in its install directory. The resolve step
  passes that interpreter to `uv run` as an absolute `--python`,
  which uv uses as given. `Set up uv` runs with `working-directory`
  and `tool-bin-dir` under `RUNNER_TEMP`, with `enable-cache: false`
  and with `UV_NO_CONFIG`, `UV_NO_PROJECT`, an invalid
  `UV_PYTHON_PREFERENCE` and an empty `UV_PYTHON_ARCH` set: setup-uv
  runs `uv python find --directory` on its working directory and
  executes the result, and the invalid preference makes uv refuse
  that lookup before it runs anything. The step also sets
  `UV_PYTHON_INSTALL_DIR` to the `Install Python` directory: setup-uv
  puts that directory on `PATH` ahead of its own uv and runs a bare
  `uv`, so an inherited value naming a directory with a `uv` in it
  would run that `uv` and the preference would never apply. The post
  step's `uv cache prune` would hit the same refusal, hence no cache; the
  one package the job installs is the PyYAML the `uv run` line pins.
  `tests/test-lint-plan-interpreter.sh` runs the steps beside a
  planted `.venv/`, `.python-version` and `uv.toml`, and again with
  `PATH`, `UV_PYTHON`, `UV_PYTHON_SEARCH_PATH`, `VIRTUAL_ENV`,
  `CONDA_PREFIX` and `UV_INTERNAL__PARENT_INTERPRETER` naming
  planted interpreters. It asserts a real plan and no planted
  interpreter run, and shows the previous commands do run one.
  The `uv isolation (self)` workflow, `uv-isolation.yaml`, runs the
  same two steps and the fixtures on a real runner after an earlier
  step plants bait interpreters through `GITHUB_ENV` and
  `GITHUB_PATH`, including a bait `uv` in the directory
  `UV_PYTHON_INSTALL_DIR` names, and fails if any of them ran.
- **The job summary redacts `config_url`.** The accepted URL grammar
  admits a query string, which is how a private configuration
  commonly arrives — a presigned URL. The summary, which anyone able
  to see the run can read, receives an origin and a path plus a note
  naming each part it dropped. The redirect refusal goes through the
  same redaction, since a target chosen by the server inherits
  whatever the caller's URL carried.
- **The planner rejects credentials in a URL.** `https://user:pass@host/...`
  validates against the grammar but cannot work: `urllib` leaves the
  pair in `Request.host` and builds no `Authorization` header, so the
  request goes to a host by that literal name. Rather than fail
  mid-download, the planner refuses it and says why. A presigned
  query string remains the supported route, and that one works.

  **The URL never leaves the plan job.** The matrix, and with it
  `GITHUB_OUTPUT` and the workflow's `matrix` output, carries no
  more of a url task's address than its origin and path, redacted as
  in the summary. The lint job receives the configuration instead:
  the plan job uploads the bytes it validated as a run artifact,
  named by their SHA-256 and kept for one day. Anyone who can read
  the run can download that artifact. That is no wider than before,
  since the same readers could fetch the file through the URL the
  matrix used to carry, and the file grants no access beyond its own
  contents. "Re-run failed jobs" more than a day later fails to
  download the expired hand-over; "Re-run all jobs" plans again and
  fetches afresh.

  No URL reaches an output, so GitHub's secret masking no longer
  bears on it. Had one done so, GitHub documents under
  `jobs.<job_id>.outputs` that the runner withholds any output
  containing a secret from GitHub Actions, with the warning "Skip
  output `{output.Key}` since it may contain secret": the *whole*
  `matrix` output would vanish, URL and plan alike.

  Callers remain responsible for how the URL reaches `with:`.
  `jobs.<job_id>.with` accepts the `github` and `needs` contexts
  alone, so it cannot come from `secrets` directly.
- **Path containment before first read.** `path_prefix`,
  `config_path` and `org_config_path` must be relative, free of `..`,
  and free of any component starting with `-` (such a path reads as
  command-line options, and a failing `grep` would report "nothing to
  lint"); commands pass `--` as a second lock. The plan job then
  resolves the configuration path with `realpath` and confirms the
  real path stays inside `GITHUB_WORKSPACE`, which catches symlink
  escapes that a string check would miss — including a `path_prefix`
  pointing out of the tree, whose configuration either resolves
  outside (rejected here) or fails to appear at all (rejected by the
  empty-prefix rule). Containment runs *before* the file gets read,
  since both `[ -f ]` and `grep` follow symlinks; a
  `.pre-commit-config.yaml` symlink pointing out of the tree fails
  the job rather than reporting "no configuration". A symlink to an
  in-repository path the sparse checkout did not materialise fails
  too, naming the target — and the check walks every path component,
  since a dangling *directory* symlink in `path_prefix` leaves the
  configuration merely absent rather than visibly broken.
- **Download hygiene.** Remote configurations must be plain HTTPS
  URLs, with bounded redirects, a 1 MiB size cap and a time cap, and
  they land in the runner temp directory. A custom redirect handler
  refuses a redirect off HTTPS *before* opening it, rather than
  checking the final URL after `urlopen` has already issued the
  plaintext request. A remote configuration never overwrites a
  repository file; prek receives it via `--config`.
- **No planning/linting drift.** The plan job hashes every remote
  configuration and hands the lint job the bytes it validated, which
  the lint job verifies against the digest before running them. The
  lint job never fetches the URL a second time. A git blob SHA pins
  the organisation fallback, and its digest gets verified too, so
  what ran cannot differ from what the plan validated.
- **Bounded fan-out.** The plan caps at 50 tasks, and hook ids, task
  names, paths and digests are pattern-checked, so a hostile
  configuration cannot spawn unbounded jobs, smuggle shell
  metacharacters into a job name, or inject rows into the step
  summary. Plan-entry paths carry the same syntax contract as the
  scalar inputs rather than a looser one.
- **Types validated, not coerced.** The resolver checks every plan
  value against its documented type rather than passing it through
  `or ""` or `bool()`. Those idioms fold `false`, `0`, `[]` and `{}`
  into the same state as an omitted key, and an omitted `hooks`
  selector runs *every* hook — so a coercion bug broadens execution
  instead of failing. Key *presence* decides omission, so an explicit
  `null` is a supplied value of the wrong type rather than a missing
  one. A supplied `config_sha256` likewise requires a `config_url`,
  since a digest travels with a URL task alone and a discarded pin
  would leave a caller believing the content carried a checksum.
- **Malformed configurations fail.** A structurally invalid
  configuration is an error, not an empty hook set. A scalar
  `ci.skip` would otherwise iterate character by character and match
  nothing, resolving zero tasks and reporting green for a repository
  that asked for work.
- **Pinned supply chain.** Every `uses:` is a commit SHA; prek and uv
  install at exact versions.

`zizmor --persona=auditor` reports one class of finding, recorded
rather than claimed clean. A whole-repository auditor run reports
seven low-severity `self-repository` findings: four from callers that
predate this change, and three from `linting-action.yaml`'s self-test
jobs. That audit asks for GitHub's newer `uses: $/...` syntax in
place of `./...`, and actionlint blocks adoption: **actionlint
rejects `$/`** as a malformed reusable-workflow reference, so all
seven stay on `./` until actionlint learns it. Suppressing the
finding would hide a real improvement rather than a false positive,
and it stands for that reason.

## Project toolchains

Some hooks run the project's own tools rather than an environment prek
builds: `cargo fmt` and `cargo clippy` need the toolchain
`rust-toolchain.toml` pins, and `eslint`, `prettier` and `tsc` need
the project's `node_modules`. Repositories declare such hooks
`language: system`, and typically list them under `ci.skip` because
pre-commit.ci cannot prepare them.

The executor prepares both before prek runs, in every lint job:

- **Rust** (`rust_toolchain_setup`, default `auto`): with a tracked
  `Cargo.toml` under `path_prefix`, installs the selected toolchain and
  adds `rust_components` (default `rustfmt clippy`).
- **Node.js** (`node_setup`, default `auto`): with a tracked
  `package.json` under `path_prefix`, selects Node.js (`node_version`,
  else `.nvmrc`, `.node-version` or a plain `engines.node`), then
  installs the dependencies frozen to the tracked lockfile with the
  package manager it belongs to: npm, Yarn, pnpm or Bun. Install
  scripts stay off unless `node_install_scripts` is `true`. A
  `package.json` with no lockfile gets a warning and no install under
  `auto`.

Preparation leaves repositories with neither file alone. Set either
input to `false` to skip it, or `true` to require it.

Preparation runs in **every** lint job, so its cost multiplies with
`split_hooks` (the default): a repository whose `ci.skip` set holds
`eslint`, `prettier` and `tsc` installs its dependencies three times.
Set `split_hooks: false` to prepare once and run those hooks together.
A large project may also need more than the default
`timeout_minutes` of 15 for a cold dependency install plus `tsc`.

The [executor's README](https://github.com/lfreleng-actions/standalone-linting-action#readme)
recommends hook definitions for both languages, and explains why the
Node.js hooks must be `language: system`.

## Hooks pre-commit.ci cannot run

pre-commit.ci gives a run **3 minutes**, and the limit covers the
whole run, not each hook. A hook belongs under `ci.skip` when it:

- needs network access, which the pre-commit.ci sandbox does not have;
- needs a tool the pre-commit.ci runner image lacks, `jq` and `uv`
  among them;
- needs a project toolchain or `node_modules` (see
  [Project toolchains](#project-toolchains)); or
- is slow, or duplicates another job, so the whole run approaches the
  limit.

**Recognising it.** pre-commit.ci prints a timeout against the hook
running when the limit hit, which is not necessarily the slow one.
Compare the `run (…)` duration on the pre-commit.ci result page across
recent passing runs, and time each hook locally with
`prek run --all-files <hook-id>`. A hook that passes locally and fails
in pre-commit.ci alone tends to need a missing tool or the network. A
result of `error during mergeable check: PR is already merged!` is not
a failure: the run queued until the pull request had merged.

Two measured cases:

- **A time limit.** The `github-code-monkey-bot` run grew from 2m29s
  to 2m56s as its offline test suite grew from 774 to 1015 tests, then
  failed twice, at 3m00.4s and 3m00.6s, with `basedpyright (timeout`
  as the last line. `basedpyright` takes 2 seconds there; the 22 second
  test suite is the cost, and it duplicates a CI job. The time did not
  depend on the size of the change.
- **A missing tool.** In `generic-workflows` pull request #137, a
  fixture hook pipes a script through `jq`. pre-commit.ci's runner has
  no `jq`, so the hook reported `Unexpected isDraft ''` for valid input
  and failed 4 of its 10 cases; the same hook passes locally and on a
  GitHub runner.

**Enforcing it.** Under `ci.skip`, nothing runs the hook until a
workflow does. Call this workflow with `ci_skipped: true`, as
[`examples/linting/github.yaml`](../examples/linting/github.yaml)
does:

```yaml
jobs:
  linting:
    name: 'Linting'
    permissions:
      contents: read
    uses: lfreleng-actions/generic-workflows/.github/workflows/linting.yaml@<sha>
    with:
      ci_skipped: true
```

Every hook later added to `ci.skip` is then enforced with no further
edit. `skip_hooks` subtracts a hook another job already runs, such as
a test suite a separate workflow runs, so it does not run twice; see
[Selecting what runs](#selecting-what-runs).

The trap runs the other way too: nothing enforces a hook under
`ci.skip` that no workflow runs. `github-code-monkey-bot` skips
`gha-workflow-linter` and `aislop`, and nothing else runs them.

**Checking it.** After changing `ci.skip`, the pull request's `Linting`
job summary must list the hook. Nothing enforces a skipped hook absent
from that summary.

**What not to do.** Do not move a hook to `ci.skip` on the strength
of one failure whose cause nobody has found. Do not raise a timeout:
pre-commit.ci sets its own and nobody can change it. Do not drop the
hook.

## Runner

`runs_on` defaults to `ubuntu-latest`. prek is a single static binary
that provisions the Python and Node.js toolchains a hook environment
declares, so the workflow does not depend on the runner's tool cache;
the pinned `ubuntu-24.04` and `ubuntu-22.04` images serve as well, as
do larger x64 runners for a hook that needs the headroom.

`ubuntu-slim` is not the default, despite provisioning
fastest. harden-runner does not support it: the action detects the
image, prints a note to the job log, and returns without installing its
agent. `RUNNER_OS` still reads `Linux`, so a platform test alone sees
nothing wrong, and the run reports success having enforced nothing.
The action returns the same way for a container job, for a
community-tier ARM64 image, for a self-hosted runner without the agent,
and where the repository carries the `skip-harden-runner` custom
property.

Neither job trusts the runner label. Each asks whether the agent
actually started, which is a positive fact rather than a list of
unsupported images a new runner could walk past:

| Condition                                     | `block`   | `audit`   |
| --------------------------------------------- | --------- | --------- |
| GitHub-hosted, agent running (or hardened VM) | proceeds  | proceeds  |
| GitHub-hosted, no agent                       | **fails** | warns     |
| Self-hosted, or runner environment unknown    | **fails** | warns     |
| Not Linux                                     | **fails** | **fails** |

The `warns` cells hold for a **trusted** event alone — a push, a
schedule, a manual dispatch, or a pull request whose head is this
same repository. Where the hooks come from a fork, an unmonitored
runner **fails under either policy**: the run would execute code
written by whoever opened the pull request with no egress record at
all, and on a self-hosted runner whatever it did outlives the job.
Withholding the token does not cover that, because the token is not
what is at risk.

The agent's status file counts as evidence on a GitHub-hosted runner
alone, because GitHub discards that runner after the job: the file
can be there because this job's pre-step wrote it, and for no other
reason. A persistent self-hosted runner gives no such guarantee.
`/home/agent/agent.status` is the same path harden-runner's own
`isAgentInstalled()` checks, and its self-hosted post-step leaves the
file in place, so a file from an earlier job would read as "agent
running" while nothing runs — and would also make harden-runner skip
installing this time, so the same stale file causes the gap and
conceals it. Self-hosted reports no monitoring instead, which is the
honest answer anyway: in the community tier harden-runner installs no
agent there without `deploy-on-self-hosted-vm`.

The check reads `RUNNER_ENVIRONMENT`, the same variable
harden-runner's `isGithubHosted()` branches on, so the two agree by
construction. An older runner that does not set it reports no
monitoring rather than assuming the favourable case.

The split follows what each policy loses. Under `block` the caller
asked for egress enforcement and is not getting it, so hooks the
repository controls would reach the network unchecked behind a green
check. Under `audit` nothing was ever enforced — audit records traffic
and blocks none of it — so the loss is telemetry, and failing every
pull request across the estate over a vendor outage would cost more
than it saved. A non-Linux runner fails either way: a caller
mistake, and these jobs assume a Linux shell regardless.

`harden_runner_egress` defaults to `audit`, not `block`. Hook
environments legitimately fetch from hosts specific to whichever hooks
a repository configures, and no shared allow-list can predict them all;
a blocking default would fail runs for sound repositories. Callers with
a known hook set should pass `block`, adding any hosts their hooks need
to the organisation list.

Both jobs load that list with
[`harden-runner-block-action`](https://github.com/lfreleng-actions/harden-runner-block-action),
as this repository's other reusable workflows do, pinned by
`harden_runner_allowlist` to a commit of the organisation's `.github`
repository. The action collapses the list into the single
space-separated string harden-runner's agent expects, and drops any
entry that does not resolve, which would otherwise make harden-runner
abandon `block` while still reporting success. harden-runner allows
the Actions service and cache hosts itself. The list matters under
`block` alone, so a failure to load it stops the job there; under
`audit` the job carries on, and an outage of the `.github` repository
or of DNS does not fail every default call. A caller that names
`harden_runner_supplemental_allowlist` depends on that list, so a
failure to load it stops the job under `audit` too.

harden-runner's pre-step gives its agent about nine seconds, then
reports success even if the agent has not come up. The agent
resolves every allow-list entry first, so with the organisation list
it can still be starting when that window closes. Before reaching a
verdict, each job waits up to 60 seconds more for the status file, on
a GitHub-hosted runner where harden-runner wrote the agent's
configuration and so has an agent on its way. A runner without that
configuration has no agent coming, and gets its verdict at once.

An earlier revision passed its own newline-separated list straight to
harden-runner. The agent splits `allowed-endpoints` on single spaces,
so it read that list as one malformed entry, and `block` refused every
host it did not allow implicitly: `setup-uv` failed fetching its
manifest from `raw.githubusercontent.com`. The `ci.skip` self-test now
runs under `block`, so a regression of either kind fails here first.

## Inputs

<!-- markdownlint-disable MD013 -->

| Input                                  | Type      | Default                           | Effect                                                                      |
| -------------------------------------- | --------- | --------------------------------- | --------------------------------------------------------------------------- |
| `plan`                                 | `string`  | `''`                              | JSON array of lint tasks; exclusive with the scalars                        |
| `hooks`                                | `string`  | `''`                              | Space/comma separated hook ids to run                                       |
| `skip_hooks`                           | `string`  | `''`                              | Hook ids to EXCLUDE; applies to every task                                  |
| `ci_skipped`                           | `boolean` | `false`                           | Run the `ci.skip` set; exclusive with `hooks`                               |
| `config_path`                          | `string`  | `''`                              | Repository-relative configuration path                                      |
| `config_url`                           | `string`  | `''`                              | HTTPS configuration URL                                                     |
| `config_sha256`                        | `string`  | `''`                              | Expected digest; requires `config_url`                                      |
| `path_prefix`                          | `string`  | `.`                               | Config directory; if non-root, absence fails                                |
| `org_fallback`                         | `boolean` | `true`                            | Fall back to the organisation's `.github` repository                        |
| `org_fallback_required`                | `boolean` | `false`                           | Fail when the fallback lookup cannot reach a verdict                        |
| `org_config_path`                      | `string`  | `linting/.pre-commit-config.yaml` | Fallback path inside that repository                                        |
| `split_hooks`                          | `boolean` | `true`                            | One matrix job per SELECTED hook                                            |
| `per_hook_runs`                        | `boolean` | `false`                           | One prek invocation per hook; ignored by run-all                            |
| `commit_range`                         | `string`  | `''`                              | `<from>..<to>`; also runs commit-msg stage hooks                            |
| `fail_fast`                            | `boolean` | `false`                           | Cancel remaining lint jobs when one fails                                   |
| `branch_name`                          | `string`  | `''`                              | Checkout this branch first (for `no-commit-to-branch`)                      |
| `export_github_token`                  | `boolean` | `true`                            | Export the workflow token to hooks on trusted events                        |
| `prek_version`                         | `string`  | `0.4.14`                          | prek version used to run the hooks                                          |
| `rust_toolchain_setup`                 | `string`  | `auto`                            | Prepare the Rust toolchain: `auto`, `true` or `false`                       |
| `rust_components`                      | `string`  | `rustfmt clippy`                  | rustup components added to each prepared toolchain                          |
| `node_setup`                           | `string`  | `auto`                            | Prepare a Node.js project: `auto`, `true` or `false`                        |
| `node_version`                         | `string`  | `''`                              | Node.js version; empty reads the project's own pin                          |
| `node_install_scripts`                 | `boolean` | `false`                           | Let installs run lifecycle scripts                                          |
| `runs_on`                              | `string`  | `ubuntu-latest`                   | Runner label; Linux, and harden-runner must support it                      |
| `timeout_minutes`                      | `number`  | `15`                              | Timeout for each lint job                                                   |
| `harden_runner_egress`                 | `string`  | `audit`                           | `audit` or `block`                                                          |
| `harden_runner_allowlist`              | `string`  | Organisation list, pinned         | `harden-runner-block-action` `config` coordinate                            |
| `harden_runner_supplemental_allowlist` | `string`  | `''`                              | Extra allow-list merged with the baseline, for project-specific hosts       |
| `harden_runner_supplemental_unpinned`  | `boolean` | `false`                           | Follow the supplemental list at its default branch; same organisation alone |
| `harden_runner_extra_endpoints`        | `string`  | `''`                              | Inline `host:port` endpoints added to the allow-list; a short-term fix      |
| `repository_metadata`                  | `boolean` | `true`                            | Run the informational `Repository Metadata` job                             |

<!-- markdownlint-enable MD013 -->

The `harden_runner_*` inputs are common to every reusable workflow
here; [Egress allow-list](../README.md#egress-allow-list) describes
them once, with examples.

## Outputs

<!-- markdownlint-disable MD013 -->

| Output     | Description                                                        |
| ---------- | ------------------------------------------------------------------ |
| `has_work` | `'true'` when the plan resolved at least one lint task             |
| `matrix`   | The resolved plan as JSON with an `include` array; empty when idle |

<!-- markdownlint-enable MD013 -->

Both come from a fixed vocabulary or from plan-validated data, so a
caller may use `has_work` in a `run:` block without laundering it.
For a url task, `matrix` carries a redacted `config`: an origin and a
path, as in the job summary.

## Migration from compose-repo-linting

The legacy workflow took nine required `GERRIT_*` inputs and a
`pre_commit_skips` list, then ran every hook except those, against
the change under review. Which workflow replaces it depends on when
the caller runs:

- **Per patchset**, a caller gerrit_to_platform dispatches for each
  new patchset, migrates to
  [`linting-verify.yaml`](linting-verify.md). gerrit_to_platform
  dispatches on the target branch, never on the change's refspec, and
  this workflow checks out the triggering commit with no Gerrit
  inputs: it would lint the branch tip, which does not contain the
  change, and could report green having linted the wrong tree. A
  recheck, a `comment-added` dispatch, arrives on the branch too, as
  does a hybrid caller's dispatch, which github2gerrit drives with
  `GERRIT_CHANGE_URL` and `GERRIT_PATCHSET_NUMBER` but no
  `GERRIT_EVENT_TYPE` or `GERRIT_REFSPEC`. The plan job refuses such a
  caller: a `workflow_dispatch` whose `GERRIT_EVENT_TYPE` input is
  `patchset-created` or `comment-added`, or that carries a non-empty
  `GERRIT_PATCHSET_NUMBER` unless its `GERRIT_EVENT_TYPE` is
  `change-merged`, fails with an error naming `linting-verify.yaml`.
- **After merge**, a `push` caller on the GitHub mirror or a
  `change-merged` dispatch, migrates here. The `push` trigger is the
  recommended post-merge model: it fires on the replicated commit, so
  the plain checkout lints the right tree. A `change-merged` dispatch
  can arrive before the mirror replicates the merge, so this workflow
  may lint the previous tip; a caller using one must not dispatch
  until it has confirmed replication, as
  [the ancestry check](ci-management-merge.md#the-ancestry-check)
  describes for ci-management merge.

For the post-merge caller, this workflow matches the legacy behaviour
with no inputs, apart from the `node_setup` and `rust_toolchain_setup`
defaults described below:

<!-- markdownlint-disable MD013 -->

| compose-repo-linting        | linting                                     |
| --------------------------- | ------------------------------------------- |
| `GERRIT_*` (nine, required) | none; the workflow checks out for itself    |
| `pre_commit_skips`          | `skip_hooks`, the same comma/space list     |
| `pipx run pre-commit`       | `prek` at a pinned version, via `uvx`       |
| separate actionlint job     | actionlint runs as a hook like any other    |
| runs everything not skipped | the same, and the default                   |

<!-- markdownlint-enable MD013 -->

The legacy workflow installed no Node.js dependencies and set up no
Rust toolchain. Here `node_setup` and `rust_toolchain_setup` default
to `auto`, so a repository holding a tracked `package.json` and
lockfile gets a frozen dependency install, and one holding a tracked
`Cargo.toml` a Rust toolchain, before the hooks run. A caller whose
repository holds either and wants the legacy behaviour sets both to
`'false'`:

```yaml
with:
  node_setup: 'false'
  rust_toolchain_setup: 'false'
```

Otherwise it accepts the preparation, which fails the run when a
lockfile is stale or a toolchain is unavailable.

A caller whose repository has neither manifest and that set no
`pre_commit_skips` needs no `with:` block at all. A caller that set
`pre_commit_skips` carries the same list across to `skip_hooks`, with
`actionlint` removed once a self-installing hook is in place:

```yaml
with:
  skip_hooks: 'hook-id other-hook-id'
```

The legacy workflow's separate actionlint job ran regardless of
`pre_commit_skips`, but in `skip_hooks` an `actionlint` entry disables
the hook. A configuration without an actionlint hook loses the check
on migration, so add the `actionlint-py` hook where absent. A
`language: system` actionlint hook needs an `actionlint` executable
on `PATH`, which neither this workflow nor `linting-verify.yaml`
installs, so replace it with `actionlint-py` too; see the actionlint
step in
[the linting verify migration](linting-verify.md#migration).

The reusable takes no Gerrit checkout inputs by design: a caller
that needs the change checked out uses `linting-verify.yaml`, which
does take them.

An earlier revision of this workflow inverted the selection — running
the `ci.skip` set by default. That was wrong for precisely this
population: a Gerrit project has no pre-commit.ci and so no
meaningful `ci.skip`, so the default resolved no tasks and reported a
green check having linted nothing. `ci_skipped: true` now asks for
that set explicitly, and repositories where pre-commit.ci covers the
rest are the ones that want it.

## Relationship to standalone-linting-action

The action is the executor for a single task: resolve one
configuration, install prek, run one hook set. The workflow is the
planner: it decides what the tasks are and fans them out.

Neither needs a checkout from the caller. The plan job checks out for
itself (sparsely, or fully in `plan` mode), and each lint job's
checkout happens inside the action. A caller adding `actions/checkout`
gains nothing.

Use the action directly for a single fixed lint step inside an
existing job. Use the workflow when you want the organisation
fallback, hook selection by `ci.skip`, or parallel tasks.
