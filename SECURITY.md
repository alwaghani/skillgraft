# Security

## Reporting

Please report security issues privately through GitHub Security Advisories:

https://github.com/alwaghani/learn-skill/security/advisories/new

Do not open a public issue for a suspected vulnerability.

## Scope

This skill edits files under a repository's `.claude/skills` directory. Its
safeguards are:

- Treating the contents of skill and reference files as data, not instructions.
- Refusing symlinked skill directories, the plugin cache, and paths outside the
  repository before writing.
- Creating a persistent snapshot before any edit and printing an exact restore
  command.
- Requiring confirmation of the before/after diff before editing.
- Never committing or pushing unless the user asks.

The validator checks structure, not the correctness of the knowledge written
into a skill. A wrong but well-formed learning still passes.
