# Baseline audit

Baseline commit: `125d8f22162f84a71eb5b3b66bf2378bc4ea7219` (`main`). The original checkout contains 96 files, 15,192,011 bytes, and 2,287 counted implementation lines across 20 source/config candidates. The project is a guarded RHEL 9 single-server lab, not a production or fleet platform.

On Windows, the baseline Python test file ran 16 cases with 7 errors because Linux absolute configuration paths were checked with native Windows `Path` semantics. Shell commands could not start because the available `bash.exe` delegates to WSL and host policy denies its service. Target validation and status were blocked. These are environment-specific results; no RHEL failure is asserted.

See [full audit](../docs/engineering-audit.md) and [`test_results.json`](test_results.json).
