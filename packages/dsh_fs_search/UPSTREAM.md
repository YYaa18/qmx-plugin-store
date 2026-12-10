# Upstream attribution

This QMX plugin is a compatibility port of the model-facing `glob` and `grep` tools from:

- Package: `@deepseek-ai/dsh-tool-fs-search`
- Version: `0.2.3-alpha.4`
- Repository: https://github.com/deepseek-ai/deepseek-harness
- Path: `packages/fs/tool-fs-search`
- Pinned commit: `da0d9842537f4ce472691d53ad9467eaa5a0b0a8`
- License: MIT

The QMX adapter preserves the upstream tool names, argument shapes, hidden-file behavior, VCS exclusion, modification-time glob ordering, grep result grouping, and inline caps. It uses a dependency-free Python implementation so the plugin can run inside QMX Tier-1 Seatbelt without bundling Node or ripgrep. It does not execute upstream TypeScript verbatim.
