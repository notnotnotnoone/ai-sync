# Security and data handling

AI Sync has no telemetry, hosted service, model calls or automatic updates. It
does not execute MCP commands. Agent clients can execute the configured commands
later, and imported skills may include executable scripts.

Treat the runtime hub and all snapshots as private: both can contain tokens,
server URLs, environment values, local paths and personal instructions. Terminal
previews show target paths and operation counts, not a content diff. They are not
a credential scanner. The repository ignores personal runtime directories and
ships only synthetic examples. Check staged files before every public push.

The CLI does not synchronize security policies. Changes require `--apply` and
are backed up before replacement. A local lock serializes this tool's writers;
it cannot coordinate with every external editor or protect against another
process running as the same OS user. Replacements are atomic per file, not
crash-atomic across a batch. Close competing writers during applies and restores.

Do not post real configs or backup manifests in public issues. For a vulnerability,
use the repository's private security reporting feature when it is available.
Until a public repository and private reporting channel exist, keep findings
local and share a redacted reproduction directly with the maintainer. No security
contact address or response-time commitment has been established for this beta.
