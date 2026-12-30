Created: 2026-12-29 15:15
#note

Designing a [[Software Factories|Software Factory]] is mostly an environment and verification problem, not a model-selection problem. The autonomy ceiling of any agentic pipeline is set by what its automated checks can reliably reject before code reaches production. This guide covers the design constraints, typology decision criteria, reference stack, and how the architecture scales from a small startup to a regulated enterprise.

## Design Constraints

Before wiring up agents, six constraints decide whether the factory ships faster or floods the team with subtle regressions:

- **Verification oracle strength:** Autonomy scales directly with test quality. Weak tests -> human diff review stays mandatory; strict types, hermetic builds, and independent E2E scenarios -> higher autonomy.
- **Blast radius and reversibility:** Stateless UI changes behind feature flags tolerate far more autonomy than payment ledgers, auth policies, or destructive schema migrations.
- **Repo hygiene and feedback speed:** Agents amplify whatever is already in the repo. Fast local tests (<1–2 min), clean module boundaries, and a concise `AGENTS.md` (see [[Evaluating AGENTS.md - Are Repository-Level Context Files Helpful for Coding Agents]]) outperform a smarter model running in a noisy codebase.
- **Runtime confinement:** Treat coding agents as untrusted code execution with filesystem and network access. Require OS/container sandboxing, egress allowlists, secret brokering, and prompt-injection isolation on external inputs (see [[Local Coding Agent Runtime Security and Sandboxing]]).
- **Loop economics and circuit breakers:** Raw tool I/O (logs, file reads, test dumps) typically accounts for 80–90% of token burn. Every autonomous loop needs hard stops: max iterations, no-progress detection, and per-task dollar caps (see [[Loop Engineering]]).
- **Disposability:** Keep custom orchestration thin so workarounds for current model limits are easy to prune as models improve (see [[Build to Delete]]).

## Choosing a Typology

Do not force one typology across every repo; match it to the risk profile and verification oracle of each workload:

| Typology | Best Workloads | Primary Gate | Human Code Review |
| :--- | :--- | :--- | :--- |
| **Fleet / Maintenance** | Dep bumps, migrations, dead flags, flaky tests | Deterministic (types, AST checks, CI) | Small mechanical diffs or auto-merge |
| **PR / Release** | Scoped features, API endpoints, bug fixes | Deterministic CI + critic agent + human merge | Architecture and blast radius |
| **Dark Factory** | Self-contained services regenerable from specs | Holdout E2E scenarios + Digital Twins + judges | None (spec-only ownership) |

**Rule of thumb:** Start with a **Fleet Factory** (lowest risk, fastest ROI) -> graduate to a **PR / Release Factory** with upstream spec review -> only carve out **Dark Factory** islands where holdout suites and simulated dependencies make human diff reading redundant.

## Architecture and Tech Stack

A production software factory separates work intake, isolated execution, verification, and merge governance into six layers:

```mermaid
graph LR
    Intake[Specs & Tickets] --> Sandbox[Sandboxed Agent Loop]
    Sandbox --> Det[Deterministic Gates]
    Det -->|Fail| Sandbox
    Det -->|Pass| Beh[Holdouts & Critic Agent]
    Beh -->|Fail| Sandbox
    Beh -->|Pass| Merge[Merge Queue & Telemetry]
```

1. **Work Intake and Specs:** Linear / GitHub Issues (with agent assignment), Sentry / Datadog alerts, in-repo ADRs, `AGENTS.md`, spec tooling (`OpenSpec`), and the [[Research-Plan-Implement Loop]] / [[Plan Annotation Cycle]].
2. **Isolated Execution and Sandboxing:** Local `git worktree`s for parallel dev runs; containers or microVMs (Docker, Firecracker, E2B, Modal, Daytona) for cloud runs; OS confinement (`@anthropic-ai/sandbox-runtime`); secret brokering (`1Password CLI`, Vault).
3. **Agent Runtime, Harness, and Loop:** Coding runtimes (`Claude Code`, `Codex`, `goose`, `Pi`, `OpenHands`) wrapped in durable loops (GitHub Actions, Temporal, Hatchet, or Ralph-style cron ticks). Use **cross-model routing** (different model families for Builder vs. Critic) to avoid self-review blind spots.
4. **Context and Tool Bus:** [[MCP Protocol]] servers for trackers/CI/telemetry, local navigation graphs / LSPs ([[Code Navigation Graphs]]), and CLI/MCP compression proxies (`rtk`, `headroom`) to cut I/O token inflation.
5. **Deterministic and Behavioural Verification:**
   - *Inner loop (deterministic):* Strict type checkers (`pyright`, `mypy`, `tsc`), custom architectural linters (`import-linter`, `dependency-cruiser`, Semgrep), hermetic builds (Bazel, Nix), unit/property tests.
   - *Outer loop (behavioural):* **Holdout E2E scenarios** stored outside the agent's read/write scope (Playwright, k6); **Digital Twins** for external APIs (WireMock, LocalStack, custom fakes); cross-model critic/security review agents.
6. **Merge, Observability, and Entropy Control:** Merge queues (GitHub Merge Queue, Graphite, Aviator), agent trace and cost telemetry ([[Langfuse]], OpenTelemetry, `cxdb`), and scheduled garbage-collection agents that open cleanup PRs for doc drift and boundary violations (see [[Harness Engineering]]).

## Scaling by Team and Company Size

### Solo and Small Startups (1–15 Engineers)
- **Typology:** Lightweight PR Factory + a few Fleet scripts.
- **Stack:** Local `git worktree`s, CLI coding agent, GitHub Actions CI, concise `AGENTS.md`, strict types and linters.
- **Focus:** Fast spec-to-PR cycles and automated test generation. Avoid building custom orchestration platforms or Digital Twins before product-market fit.

### Mid-Size Engineering Orgs (15–150 Engineers)
- **Typology:** PR / Release Factory for product squads + Fleet Factory for platform hygiene.
- **Stack:** Shared golden-path harnesses and skills, ephemeral cloud sandboxes (Docker/E2B), ticket-to-PR triggers, AI pre-review before human review, merge queues, and Langfuse/OTel spend tracking.
- **Main bottleneck:** Pull request flood and architectural drift -> enforce deterministic architectural linters, small vertical slices, and upstream plan review.

### Large Enterprise and Regulated Orgs (150+ Engineers)
- **Typology:** High-volume **Fleet Factory** (framework migrations, CVE patching, compliance fixes) + heavily gated **PR Factory**; Dark Factory only in isolated internal/prototyping islands.
- **Stack:** VPC/zero-data-retention model endpoints, egress-locked sandboxes, policy-as-code (OPA, SAST/DAST, SBOM gates), hermetic builds, Digital Twins for legacy/third-party dependencies, immutable audit trails (prompts, diffs, traces, approvals), and a dedicated Platform / Harness Engineering team.
- **Main bottleneck:** Compliance auditability, missing context in legacy monorepos, and source-control/CI throughput (e.g., merge queues breaking under 10x PR volume).

**Note:** Enterprises almost always underestimate the non-AI bottlenecks—flaky CI, slow staging environments, and unowned legacy APIs break a software factory long before model intelligence does.

## Rollout Sequence

1. **Harden the repo first:** Fast tests, strict types, 1–2 architectural lint rules, and a short `AGENTS.md` built strictly from observed agent mistakes.
2. **Ship one Fleet loop:** Automate one boring, deterministic workload (dependency bumps, flaky tests, or lint migrations) in a sandboxed CI job -> measure merge rate and cost per merged PR.
3. **Add two-tier review:** Place a cross-model critic/security agent ahead of human reviewers so humans focus on architecture and domain invariants.
4. **Shift upstream to specs and holdouts:** Standardise short specs before implementation, and move critical E2E tests into a holdout suite the coding agent cannot modify.

## Implementation Pitfalls

Moving a factory from whiteboard diagram to working scripts surfaces a recurring set of failure modes in the outer harness rather than the model:

- **No-progress detection gets fooled by noisy output:** Hashing raw test logs breaks when runners print timestamps or durations -> hash repository state (including nested untracked files via `git status --porcelain -uall -z` with symlink containment) plus the boolean gate outcome instead.
- **Unscoped diffs bypass size limits:** Checking only `git diff` against a moving `HEAD` misses newly created directories and resets to zero if an agent commits inside the worktree -> diff against a pinned base commit SHA and count untracked files explicitly.
- **Local-to-CI gate drift causes noisy retries:** Version mismatches between local linters and pre-commit hooks, inverted hook order (formatting before lint autofix), or missing type stubs pass locally and fail in CI -> keep local check targets aligned with CI hook versions and order.
- **Workflow permissions and advisory checks leak easily:** Granting `security-events: write` at the workflow top level exposes it to untrusted PR test jobs -> keep top-level permissions read-only and scope write permissions strictly to SARIF-uploading jobs. Place `continue-on-error` on advisory steps rather than entire jobs so non-blocking audits remain visible without failing PR status checks.
- **Mocked loop tests miss real CLI contracts:** Unit tests with stubbed agents verify circuit breakers cleanly, but real agent CLIs vary in stdin vs. flag handling, sandbox write paths, and exit codes -> record truncated agent error and summary snippets in every loop run receipt so non-zero exits and clean zero-diff runs are immediately diagnosable.
- **Same-repo holdout suites can still be bypassed via test-runner config:** Restoring `tests/holdout/` from the base branch in CI is not enough if a PR adds a root `conftest.py`, edits `pytest.ini`, or autoloads a plugin -> run holdouts with `--noconftest`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, an immutable config inside `tests/holdout/`, and fail-closed base-branch fetches. For high-stakes apps (auth, payments), keep holdouts in a separate private companion repo checked out read-only via a deploy key.
- **Pre-commit secret checks are no-ops in CI, and update cooldowns miss brand-new packages:** Local `gitleaks` pre-commit hooks only scan staged files -> pair them with server-side secret and IaC misconfiguration scanning in CI (e.g., Trivy `vuln,misconfig,secret`). Dependabot cooldowns guard upgrades only -> add a package-age cutoff (such as `uv` `exclude-newer`) so agents cannot pull freshly published typosquatted packages.
- **Review budget should track PR risk rather than diff volume:** Line-by-line review breaks down at agent PR volume -> classify PRs deterministically (`LOW`, `MEDIUM`, `HIGH`) from touched paths and blast radius, triggering protected-path tripwires (`.github/workflows/`, `tests/holdout/`), a mini threat-check, and targeted comprehension checks only on high-risk or architecture-changing PRs. Keep a concise architecture map and ADR index synced so catching up after weeks away takes minutes.

## References

1. [StrongDM Software Factory](https://factory.strongdm.ai/)
2. [Harness Engineering — Birgitta Böckeler, Martin Fowler](https://martinfowler.com/articles/harness-engineering.html)
3. [Harness Engineering — OpenAI](https://openai.com/index/harness-engineering/)
4. [The Five Levels: from Spicy Autocomplete to the Software Factory — Dan Shapiro](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/)
5. [Building Effective Agents — Anthropic Engineering](https://www.anthropic.com/research/building-effective-agents)

## Related Topics

[[Software Factories]], [[Agentic SDLC]], [[Harness Engineering]], [[Loop Engineering]], [[Building an Agent Harness from Scratch]], [[Build to Delete]], [[Local Coding Agent Runtime Security and Sandboxing]], [[Research-Plan-Implement Loop]], [[Plan Annotation Cycle]], [[Evaluating AGENTS.md - Are Repository-Level Context Files Helpful for Coding Agents]], [[Code Navigation Graphs]], [[MCP Protocol]], [[Langfuse]]

#### Tags
#software_factories #agentic_ai #sdlc #harness_engineering #loop_engineering #platform_engineering
