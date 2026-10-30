# Contributing

Use Python 3.11 or newer and install `.[dev]` in a virtual environment.

Before opening a change, run the test, lint, format and build commands in the
README. Regression tests must use temporary hub and agent homes. Never run apply,
watch, restore or harvest against a contributor's actual settings to verify code.

For adapters, include synthetic fixtures for stdio and remote transport, unrelated
fields, disabled state and a second sync producing no changes. Refuse unsupported
conversion instead of silently losing fields. Never change model or permission
preferences as a side effect of synchronization.

Keep documentation aligned with what was tested. Do not claim live vendor
compatibility solely because a JSON/TOML fixture passes. Do not bundle personal
skills, snapshots, logs or third-party plugin files. Report security issues using
the guidance in SECURITY.md.
