"""Entry point for the windowed PyInstaller executable."""

if __name__ == "__main__":
    import os
    import sys
    from multiprocessing import freeze_support

    freeze_support()
    # A Windows GUI process has no console. Some dependencies expect ordinary streams.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    from mediaagent.interfaces.desktop import main

    raise SystemExit(main())
