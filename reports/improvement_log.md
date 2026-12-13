# Improvement log

- `fix: accept POSIX absolute configuration paths` — allow Linux target paths to validate from a Windows test host; add a regression test.
- `fix: bound subprocess runtime` — default command timeout 180 seconds; timeout is recorded as failure/exit 124.
- `fix: classify unavailable Bash as blocked` — probe `bash --version`; skip shell execution when the runtime cannot start and continue Python tests.
- `ci: add portable quality workflow` — compile and run Python tests, Bash syntax checks, and portable non-root shell tests on Ubuntu.
- `docs: record verified audit evidence` — document the actual Windows/Linux-runtime limitations, scorecard, gaps, and benchmark caveats.

No privileged host change or destructive operation was executed.
