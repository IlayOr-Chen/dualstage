"""Allow launching DualStage via `python -m dualstage`."""

from .app import main

if __name__ == "__main__":
    raise SystemExit(main())
