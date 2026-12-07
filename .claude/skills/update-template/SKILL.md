---
name: update-template
description: Bring this project up to date with the Copier template it was generated from. Applies what changed in the template since the recorded commit, resolves conflicts, and runs the gate. User-invoked only.
argument-hint: "[template ref: a tag, a commit, or HEAD; default is the latest tag]"
disable-model-invocation: true
---

Update template: $ARGUMENTS

`.copier-answers.yml` records where the template lives (`_src_path`) and the
commit this project was last rendered from (`_commit`). Copier clones the
template to a temporary directory, renders both the recorded and the new
version, and applies the difference on top of this project's own edits.
Never edit `.copier-answers.yml` by hand.

1. Preconditions; stop if any fails. The tree is clean. On `dev`, cut
   `dev-template-update`; on a `dev-*` branch, stay. Note `_commit` so the
   summary can say what the project moved from.
2. Update. `uvx copier update --defaults`, adding `--vcs-ref=$ARGUMENTS`
   when a ref was given. Without one Copier takes the template's latest
   version tag; `HEAD` takes the untagged tip.
3. If the update fails because the recorded commit no longer exists (the
   template's history was rewritten), say so and fall back to
   `uvx copier recopy --defaults --overwrite` with the same `--vcs-ref`.
   A recopy renders from scratch and overwrites every templated file, so
   restore the project's own work before anything else: `git restore` what
   it reverted under `src/`, `tests/`, `docs/`, `crates/`, and `README.md`,
   and delete sample files it recreated that the project had removed. In
   `pyproject.toml` keep the project's metadata, version, and dependencies
   and take the template's tool configuration.
4. Conflicts. `git status`, then search for `<<<<<<<` markers and `*.rej`
   files. The template wins for tooling (`.claude/`, `CLAUDE.md`,
   `noxfile.py`, `.pre-commit-config.yaml`, workflows, tool tables in
   `pyproject.toml`); the project wins for its own code, tests,
   dependencies, and prose. A conflict that is neither is the user's call:
   show both sides and ask.
5. Gate. `uv sync`, then `uv run nox`. A failure caused by a stricter
   template rule is fixed in the project's code, not by loosening the rule.
6. Summarize by file what the template changed, what conflicted and how it
   was settled, and the old and new template commits. Offer to commit as
   `chore: update template to <ref>` and to open a pull request against
   `dev`; do neither without a yes.
