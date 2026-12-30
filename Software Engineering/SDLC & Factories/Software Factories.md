Created: 2026-12-28 22:23
#note

A **Software Factory** is an industrialised software delivery setup built on standardised blueprints, constrained environments, automated assembly, and repeatable verification gates. The term has been recycled four times since the late 1960s, each time moving one more part of software delivery out of manual craft and into an automated pipeline. With autonomous coding agents, the boundary shifts again: implementation and iteration move inside the factory itself, turning source code into a generated artefact rather than something humans write line by line.

In this vault's progression—[[Harness Engineering]] (`agent = model + harness`), [[Loop Engineering]] (`prompt -> context -> harness -> loop`), and [[Agentic SDLC]]—the software factory is the organisational production line that wires specs, agent loops, test environments, and release gates together.

## Four Eras of the Software Factory

Each wave kept the manufacturing metaphor and automated a different bottleneck:

| Era | What Was Automated | Key References |
| :--- | :--- | :--- |
| **Industrial (1970s–1990s)** | Human workflows, process metrics, library reuse, division of labour | Hitachi, Toshiba, NEC; **Michael Cusumano** (*Japan's Software Factories*, 1991) |
| **Model-driven (2000s)** | Boilerplate generation via DSLs, patterns, and software product lines | **Jack Greenfield & Keith Short** (Microsoft, 2004) |
| **DevSecOps (2010s–early 2020s)** | CI/CD pipelines, hardened containers, golden paths, compliance-as-code | **U.S. DoD Platform One** (Iron Bank), **Kessel Run**, internal developer platforms |
| **Agentic (2025–2026+)** | Code authoring, test iteration, and behavioural verification via coding agents | **Stripe Minions**, **OpenAI** zero-manual-code harnesses, **StrongDM** (`Attractor`) |

Across all four eras, the mechanics are consistent: normalised work intake, opinionated golden paths that limit variance, automated build/security gates, and production feedback looping back into the pipeline.

## What AI Coding Agents Change

Pre-AI factories automated building, testing, securing, and deploying human-written code. Coding agents pull authoring and debugging into the loop, which shifts the bottleneck upstream to specs and downstream to verification.

```mermaid
graph LR
    Spec[Specs & ADRs] --> Loop[Sandboxed Agent Loop]
    Loop --> Gate[Types, Linters & Unit Tests]
    Gate -->|Fail| Loop
    Gate -->|Pass| Twin[Digital Twin & Holdout Scenarios]
    Twin -->|Regression| Loop
    Twin -->|Satisfied| Ship[PR or Release]
```

- **Specs become the source of truth:** Human engineers move "on the loop" -> writing unambiguous specs, invariants, and acceptance criteria (the same shift tracked in [[Research-Plan-Implement Loop]] and [[Plan Annotation Cycle]]). In StrongDM's [`strongdm/attractor`](https://github.com/strongdm/attractor), the repo contains only Markdown specifications (NLSpecs); running a coding agent against them produces the implementation.
- **Verification replaces diff review:** Human code review does not scale to agent PR volume (the verification tax in [[Agentic SDLC]]). Most production factories rely on hermetic builds, strict types, AST checks, and staging sandboxes; [StrongDM's Dark Factory](https://factory.strongdm.ai/) pushes this further with three mechanisms:
  - **Holdout scenarios:** End-to-end tests stored outside the agent's read/write scope so it cannot reward-hack by weakening tests to get a green build.
  - **Digital Twin Universe (DTU):** Simulated clones of external dependencies (Okta, Slack, Jira, Google Workspace) -> agents run high-volume integration tests without hitting live APIs or rate limits.
  - **Layered deterministic + probabilistic gates:** Types, architectural linters, and hermetic builds catch objective errors; cross-model critic agents or LLM judges score behavioural satisfaction across trajectories.
- **The Dark Factory extreme:** Placed at Level 5 in [Dan Shapiro's five-level taxonomy](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/) and popularised by [StrongDM](https://factory.strongdm.ai/) in early 2026. Two strict rules: no code written by humans, no code reviewed by humans. Source code is treated as an opaque, disposable build output (aligned with [[Build to Delete]]), and high daily token spend per engineer is treated as an expected operating input.

**Note:** Much of the Dark Factory discourse is early and partly manifesto. StrongDM's setup works for tightly scoped infrastructure where behavioural oracles and digital twins are feasible; generalising "zero human code review" to messy, long-lived product codebases with weak test oracles is still unproven.

## Emerging Factory Typologies

In practice, teams sit on a spectrum based on blast radius and how trustworthy their verification harness is:

| Typology | Autonomy | Primary Gate | Examples |
| :--- | :--- | :--- | :--- |
| **Fleet / Maintenance** | Bounded, high-volume tasks | Types, AST checks, CI suites | Dependency bumps, dead-flag removal, migrations (Stripe Minions, Uber, Amazon) |
| **PR / Release** | Autonomous PR drafting | Deterministic harness + critic agent + human merge | Scoped features, service endpoints, bug fixes (core [[Agentic SDLC]] pattern) |
| **Dark Factory** | Spec-to-deploy, no human diff review | Holdout scenarios, DTU, trajectory judges | Internal tooling, prototypes, StrongDM-style spec-owned systems |

## Failure Modes and Trade-Offs

- **Comprehension debt:** Shipping code nobody read works until a novel production outage hits outside the test scenarios.
- **Architectural drift:** Agents optimise greedily for passing the current scenario -> duplication and boundary violations pile up unless enforced by deterministic architectural linters and periodic garbage-collection agents (see [[Harness Engineering]]).
- **Indirect prompt injection:** Factories ingest untrusted issues, logs, and dependencies via [[MCP Protocol]] -> without OS/container sandboxing and secret brokering ([[Local Coding Agent Runtime Security and Sandboxing]]), a poisoned input can hijack the pipeline.
- **Runaway loop costs:** Unbounded agent loops burn token budgets on unsolvable errors -> requires hard iteration caps, no-progress detection, and cost ceilings ([[Loop Engineering]]).
- **Digital Twin drift:** Simulated clones of third-party services (Okta, Slack, Jira) gradually diverge from the real APIs -> agents get green builds against stale fakes while breaking in production.
- **Garbage specs in, passing bugs out:** Underspecified requirements turn into plausible code that passes every written test while breaking unstated business invariants.

## Significance

The useful takeaway from software factories is practical, not ideological: even if most teams never adopt a zero-review Dark Factory, the underlying primitives—holdout scenarios, digital twins for external dependencies, deterministic architectural linters, and spec-first intake—directly solve the verification bottleneck of the [[Agentic SDLC]]. As code generation gets cheaper, the engineering moat moves into the quality of the specs and the strength of the harness that can say *no*.

## References

1. [StrongDM Software Factory](https://factory.strongdm.ai/)
2. [strongdm/attractor (NLSpec repository)](https://github.com/strongdm/attractor)
3. [The Five Levels: from Spicy Autocomplete to the Software Factory — Dan Shapiro](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/)
4. [Harness Engineering — Birgitta Böckeler, Martin Fowler](https://martinfowler.com/articles/harness-engineering.html)
5. [Harness Engineering — OpenAI](https://openai.com/index/harness-engineering/)
6. [Repo One (Platform One) — U.S. DoD DevSecOps Software Factory](https://repo1.dso.mil/)
7. Michael A. Cusumano, *Japan's Software Factories: A Challenge to U.S. Management* (1991)
8. Jack Greenfield & Keith Short, *Software Factories: Assembling Applications with Patterns, Models, Frameworks, and Tools* (2004)

## Related Topics

[[Building a Software Factory]], [[Agentic SDLC]], [[Harness Engineering]], [[Loop Engineering]], [[Build to Delete]], [[HarnessX (Harness Foundry)]], [[Research-Plan-Implement Loop]], [[Plan Annotation Cycle]], [[Multi-Agent Systems]], [[Local Coding Agent Runtime Security and Sandboxing]], [[Secure SDLC]], [[MCP Protocol]], [[Context Constraints for AI Agents]], [[Prompts as Infrastructure]]

#### Tags
#software_factories #dark_factory #agentic_ai #sdlc #harness_engineering #loop_engineering
