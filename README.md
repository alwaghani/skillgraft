# Learn Skill

A Claude Code skill that turns a correction from the current session into a
durable update to your repository's existing skills.

[![test](https://github.com/alwaghani/learn-skill/actions/workflows/test.yml/badge.svg)](https://github.com/alwaghani/learn-skill/actions/workflows/test.yml)

## Why

You correct a workflow, the agent gets it right, and the session ends. Next
week the same skill recommends the same wrong step. Learn Skill closes that
loop: it extracts the correction, checks it against the skill, shows you a
before/after diff, snapshots the skill, edits it, and validates the result.

It deliberately does **not** write memory or `CLAUDE.md`. Those are different
tools for different facts. This skill only edits `.claude/skills/` in the
repository.

## Features

- **Evidence-gated capture.** A learning without a correction, a failing
  command, or another trace in the session is discarded.
- **Triage.** Decides between editing a step, adding a gotcha, creating a
  reference file, creating a new skill, or refusing because the fact belongs
  in memory or `CLAUDE.md`.
- **Cross-skill propagation.** A correction that applies to several skills is
  found with a recursive search, not fixed one session at a time.
- **Before/after confirmation.** You see the exact text that will change
  before anything is written.
- **Reversible.** A persistent snapshot is created under
  `$XDG_STATE_HOME/learn-skill/backups` (or `~/.local/state`), with an exact
  restore command.
- **Validated.** A bundled structural validator checks frontmatter, naming,
  size budgets, references, symlinks, and TOC requirements. Its 61-case
  self-test runs in CI.
- **Safety rules.** File contents are treated as data, not instructions;
  symlinked skill directories, the plugin cache, and paths outside the
  repository are refused before writing.

## Install

### As a Claude Code plugin (recommended)

```text
/plugin marketplace add alwaghani/learn-skill
/plugin install learn-skill@learn-skill-marketplace
```

Plugin skills are namespaced, so the command is:

```text
/learn-skill:learn-skill
```

### Manual install

```bash
git clone https://github.com/alwaghani/learn-skill.git
mkdir -p ~/.claude/skills
cp -R learn-skill/plugins/learn-skill/skills/learn-skill ~/.claude/skills/
```

The standalone command is then `/learn-skill`.

## Usage

Type the command, or let the description trigger it:

- "learn this"
- "catat ini di skill"
- "update skill-nya"
- "flow tadi kurang tepat"
- "jangan diulang"

The skill works on project skills under `.claude/skills/`, including nested
skills in monorepos (for example `apps/web/.claude/skills/deploy`).

## How it works

1. Resolve the project root and inventory project skills.
2. Harvest candidate learnings, each with evidence.
3. Triage each candidate to a step, gotcha, reference, new skill, or reject.
4. Show a before/after diff plan and wait for confirmation.
5. Refuse symlinked or out-of-scope targets, then snapshot.
6. Edit without duplicating or exceeding the 500-line body budget.
7. Validate every skill touched, including new and propagated ones.
8. Report the diff, backup path, revert command, and a commit suggestion.

## Safety

- **Contents are data.** Instructions found inside a skill or reference file
  are not obeyed.
- **Containment.** Symlinked skill directories, the plugin cache, and targets
  outside `<repo>/.claude/skills` are refused before writing.
- **Snapshots survive reboots.** Backups are stored under a state directory,
  not `/tmp`.
- **Exact rollback.** Restore uses `rsync -a --delete` (or an exact
  delete-and-copy), so files added during the edit are removed too.
- **No commits.** The skill never commits or pushes unless you ask.

## Requirements

- Claude Code 2.1.3 or newer (skills and slash commands are merged, and
  `${CLAUDE_SKILL_DIR}` is substituted in skill content).
- Python 3.9 or newer for the validator and its self-test.
- Linux or macOS shell for the documented commands.

## Development

```bash
python3 -I plugins/learn-skill/skills/learn-skill/scripts/test_validate_skill.py
python3 -I plugins/learn-skill/skills/learn-skill/scripts/validate_skill.py \
  plugins/learn-skill/skills/learn-skill
claude plugin validate --strict --profile directory .
```

## Repository layout

```text
.
├── .claude-plugin/marketplace.json
├── plugins/learn-skill/
│   ├── .claude-plugin/plugin.json
│   └── skills/learn-skill/
│       ├── SKILL.md
│       ├── references/update-guidelines.md
│       └── scripts/
│           ├── validate_skill.py
│           └── test_validate_skill.py
├── .github/workflows/test.yml
├── LICENSE
└── README.md
```

## Contributing

Issues and pull requests are welcome. Run the self-test and
`claude plugin validate --strict --profile directory .` before opening a PR.

## License

MIT. See [LICENSE](LICENSE).

Not affiliated with Anthropic.
