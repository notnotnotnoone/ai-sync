# Project instructions

Build a small, inspectable local synchronization utility. Read README.md and
CLAUDE.md for supported scope and commands. Preserve user settings and personal
data before optimizing convenience.

- Never use desktop control, injected keyboard/mouse automation or SendKeys.
- Never run mutation commands against real agent homes as a test. Use temporary
  directories with `--home` and `--user-home`.
- Default to preview. Keep apply explicit, snapshots byte-exact, and restore
  guarded against later user edits. Fail before writing on ambiguous input.
- Never change model, sandbox or permission preferences during synchronization.
- Keep `skills/`, `backups/`, personal prompts and logs untracked. Imported
  third-party skills are runtime content, not project source.
- Add regression coverage for preservation/recovery changes. Run pytest, ruff
  check/format and a wheel build before claiming completion.
- Keep updates warm, clear and concise. Do not call a beta production-proven
  without live integration evidence.
