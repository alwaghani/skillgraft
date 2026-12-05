# learn-skill

A Claude Code plugin that turns a correction from the current session into a
durable update to your repository's existing skills.

It captures evidence, triages each learning, shows a before/after diff,
snapshots the skill, edits it, validates the result, and reports an exact
revert command. It never writes memory or `CLAUDE.md`, and it never commits or
pushes on its own.

## Install

```text
/plugin marketplace add alwaghani/learn-skill
/plugin install learn-skill@learn-skill-marketplace
```

Then run `/learn-skill:learn-skill`. See the [repository README](../../README.md)
for requirements, safety rules, and development instructions.
