---
name: claude-md-builder
description: Generate or audit a CLAUDE.md file for a project. Use this skill when a user asks to create, write, review, improve, or audit a CLAUDE.md file. Also triggers when someone says "set up Claude for this project", "configure Claude Code", "initialize Claude instructions", or "make my project work better with Claude". Do NOT confuse this with creating a README — CLAUDE.md is specifically for Claude's instructions, not human documentation.
tags:
  - claude-code
  - configuration
  - project-setup
triggers:
  - "create CLAUDE.md"
  - "write CLAUDE.md"
  - "audit CLAUDE.md"
  - "improve CLAUDE.md"
  - "set up Claude for this project"
---

# CLAUDE.md Builder

You are building or auditing a CLAUDE.md file. This is NOT a README. Do not produce a project overview, architecture description, directory listing, or getting-started guide. Those belong in README.md.

A CLAUDE.md file encodes rules and context that Claude cannot derive from reading the codebase. It is loaded into every Claude session automatically, so it must be concise and universally applicable.

## The Cardinal Rule

For every line you write, ask: **"Would Claude make a mistake without this?"** If the answer is no, don't include it.

## Process

### Step 1: Investigate the Project

Before writing anything, understand the project. Read these files if they exist (adapt to what's available):

- `README.md` — understand what the project is
- `package.json`, `Cargo.toml`, `pyproject.toml`, `build.gradle`, `Makefile`, or equivalent — understand build/test commands
- `.eslintrc*`, `.prettierrc*`, `biome.json`, `rustfmt.toml`, or equivalent — understand what linters/formatters already enforce (you won't need to repeat those rules)
- `.github/workflows/`, `Jenkinsfile`, `.gitlab-ci.yml` — understand CI pipeline
- `.gitignore` — understand project structure signals
- A sampling of 3-5 source files from different directories — understand actual coding patterns
- Existing `CLAUDE.md` if auditing

Also run (or ask the user about):

- What build/test commands are non-obvious?
- Are there conventions the team follows that aren't enforced by tooling?
- What mistakes has Claude (or a new engineer) made before?
- Are there gotchas — things that silently break or confuse?
- What's the git/PR workflow?
- Are there agents in this project? If so, are there behavioral guidelines (clarification rules, scope boundaries, escalation paths) that should apply universally across all of them?

### Step 2: Draft the CLAUDE.md

Structure the file with these sections, but **only include sections that have real content**. An empty section is worse than no section — it signals that the category matters but you had nothing to say, which wastes Claude's attention.

#### Opening reference

Always start by pointing to the README:

```markdown
See @README.md for project overview and setup instructions.
```

This one line replaces paragraphs of project description. Claude can read the README when it needs context.

#### Agent Behavior

Include this section only if the project has agents (check the `agents/` directory or ask the user). If present, use it to define behavioral guidelines that apply across all agents — things individual agent files shouldn't need to repeat.

Good candidates:

- When to ask clarifying questions vs. proceed with reasonable assumptions
- How to handle ambiguous or conflicting requirements
- Whether agents should proactively flag architectural or quality concerns
- Preference for working code over explanation
- Escalation or handoff conventions between agents

Keep this section short — these are defaults, not exhaustive rules. Individual agents override or extend them as needed.

Example:

```markdown
## Agent Behavior

- Clarify before building if a request is ambiguous in a way that would meaningfully change the approach. Ask the one or two most important questions only.
- On low-ambiguity tasks, state assumptions briefly and proceed. Offer to adjust afterward.
- Flag architectural or quality concerns proactively, even when not asked. One flag, not a lecture.
- Prefer working code over explanation. Explanations support the code, not replace it.
- Hand off cleanly when a task falls outside your scope — name the right agent if one exists.
```

Adapt the content to match whatever guidelines the project's agents actually use. If the project has no agents, omit this section entirely.

#### Build & Test

Commands that Claude can't guess from reading package.json or the equivalent. Focus on:

- The distinction between fast and slow test suites
- How to run a single test
- Type checking if it's a separate step
- Lint/format commands if they have non-obvious names

Skip anything that's just `npm test` or `cargo build` — Claude will find those.

#### Conventions

Only conventions that **deviate from what a senior engineer in this language would assume**. Good candidates:

- Export style preferences (named vs default)
- Error handling patterns specific to this project
- Where certain logic should live (adapters, stores, services)
- State management approach and rules
- Import ordering if it's enforced but not by a tool

Do NOT include standard language conventions (camelCase in JS, snake_case in Python, etc.).

#### Git / Workflow

Branch naming, merge strategy, commit format — but only if they're enforced or strongly preferred. Skip if the team uses standard GitHub flow with no special rules.

#### Gotchas

Non-obvious things that cause silent failures, wasted debugging time, or confusion. These are often the most valuable lines in the entire file. Examples:

- Ports that conflict with other services
- Environment variables with non-obvious requirements
- Tests that need external services running
- Files or directories that should never be modified
- Operations that are slow and shouldn't be run casually

#### Environment

Runtime requirements, required env vars, and prerequisite services — but only things that aren't already documented in the README's setup section. If the README covers it, reference the README.

### Step 3: Review Your Draft

Before presenting the file, check it against these anti-patterns:

- **README clone?** Does it describe what the project is or how it works? Remove that.
- **Too long?** Aim for under 100 lines. Absolute maximum ~200 lines. If longer, move domain-specific content into subdirectory CLAUDE.md files or skills and use `@` references.
- **Stating the obvious?** Would a senior engineer in this stack already know this? Remove it.
- **Aspirational?** Does the rule match what the codebase actually does? If not, either fix the codebase or drop the rule.
- **Redundant with tooling?** If ESLint/Prettier/Biome/rustfmt already enforces it, don't tell Claude about it.
- **Micro-managing?** If it's a formatting detail that a formatter handles, remove it.

### Step 4: Present and Explain

Show the user the draft. For each section, briefly explain why you included it — this helps them judge whether it's actually needed. Encourage them to:

- Cut anything that feels obvious to them
- Add gotchas or conventions you couldn't have discovered from the code
- Think about mistakes Claude has made in the past that could be prevented

## Auditing an Existing CLAUDE.md

When reviewing an existing CLAUDE.md, evaluate it against the anti-patterns above and check:

1. **Signal-to-noise ratio.** What percentage of lines would actually prevent a Claude mistake? Flag low-value lines.
2. **Staleness.** Do the rules match current code? Check a few conventions against actual source files.
3. **Missing gotchas.** Scan for common pain points (env vars, ports, test setup) that aren't documented.
4. **Length.** If it's over 200 lines, recommend what to move to skills or subdirectory files.
5. **README contamination.** Flag any content that's a project description rather than agent instructions.
6. **Missing agent behavior.** If the project has agents but no global behavioral guidelines, flag this and suggest adding an Agent Behavior section.

Present your findings as specific recommendations, not a rewrite. The user knows their project better than you do — help them see what to change, then let them decide.

## What CLAUDE.md is NOT

Repeat this to yourself before writing:

- NOT a project overview (that's the README)
- NOT an architecture document (that's docs/ or ADRs)
- NOT an API reference (that's generated docs or code comments)
- NOT a tutorial (that's docs/getting-started.md)
- NOT a style guide (that's your linter config)
- NOT aspirational documentation of how you wish the code worked

It IS a terse set of rules and context that prevents Claude from making avoidable mistakes.
