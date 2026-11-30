import sys

from nexus.ui import run

if __name__ == "__main__":
    try:
        run()
    except Exception:
        import traceback

        from nexus import core, paths
        (paths.LOGS / "crash.log").write_text(traceback.format_exc(), encoding="utf-8")
        core.log("critical error - see logs/crash.log")
        raise
    sys.exit(0)
