# Antigravity Local Customization Rules

These rules apply to this workspace and project.

## 📝 Vault Note Authoring

- **Mandatory Skill Check:** Before creating, editing, or rewriting any Obsidian vault note, always read and follow the `obsidian-notes` skill (`.skills/skills/obsidian-notes/obsidian-notes/SKILL.md`).
- **Voice & Style:** Write direct, concise working notes like an ML engineer explaining a topic at a whiteboard—no filler, no stiff essay phrasing, no repetitive "not X, but Y" AI cadence.
- **Atomic Notes & No-Orphan-Jargon:** Follow hub-and-spoke granularity. Every domain-specific term, style, or named reference introduced in a note must either be defined briefly inline or `[[wikilink]]`ed to an atomic concept note. When a topic introduces 3+ reusable named concepts (e.g., styles, material families, patterns), create dedicated atomic spoke notes under a topic subfolder rather than bundling them into one monolith.

## ☕ Coffee Logging Workflow

- **Ask for Missing Fields on the Spot:** Whenever the user adds or logs a new coffee (`Coffee/Logs/`), inspect the provided photos/notes against `Templates/Coffee Profile Template.md` and immediately ask directly about any missing core or optional fields (tasted date, bag weight, rest days, roast style, numeric `/10` rating, would rebuy, funk 1–5, note accuracy 1–5, acidity/mouthfeel, milk verdict, dial-in difficulty, winning method, tasted with, one-line verdict) so the user can fill them in on the spot rather than forgetting later. Omit any optional fields the user skips.

## 📊 Linear & GitHub Workflow Alignment

- **Linear Task Creation:** Every time the user asks to add something to the todo/tasks list, the agent must immediately check and ensure a corresponding issue is created in Linear (if not already present).
- **Linear Task Enrichment:** When brainstorming a task or creating a new note/ADR, the agent must update the corresponding Linear task description with details on what is to be achieved, how, and provide links to the relevant decision logs/ADR files in the workspace.
- **GitHub PR Linking:** When a new Pull Request is opened, the agent must ensure it links to and updates the corresponding Linear issue so the PR status is tracked directly within Linear.
- **Default Assignee:** All newly created or updated tasks in Linear must be assigned to the user by default, unless explicitly specified otherwise.
