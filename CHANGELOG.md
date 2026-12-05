# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## 2.0.0 - 2026-12-05

### Changed

- Renamed the project from learn-skill to Skillgraft. This is a breaking
  change: the repository, plugin name, skill name, command namespace,
  marketplace name, snapshot directory, and install paths all changed.
- The plugin command is now `/skillgraft:skillgraft`; a manual install exposes
  `/skillgraft`.

### Migration

- Replace `/plugin marketplace add alwaghani/learn-skill` with
  `/plugin marketplace add alwaghani/skillgraft`.
- Replace `/plugin install learn-skill@learn-skill-marketplace` with
  `/plugin install skillgraft@skillgraft-marketplace`.
- Old repository URLs redirect, but update remotes and clone URLs.

## 1.0.0 - 2026-12-05

### Added

- Initial public release.
- Session-to-skill workflow: evidence-gated capture, triage, cross-skill
  propagation, before/after confirmation, persistent snapshot, exact rollback,
  validation, and reporting.
- Structural validator for Agent Skills, with symlink and path containment
  checks, frontmatter parsing, reference extraction, and size budgets.
- 61-case self-test, run in CI across Python 3.9 through 3.13.
- Claude Code plugin and marketplace manifests.
- MIT license.
