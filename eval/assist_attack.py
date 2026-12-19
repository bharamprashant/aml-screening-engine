"""Thin runner: the attack test lives in nexus/assist_attack.py so the host can show its results on /ui/assist."""
from nexus.assist_attack import *   # noqa: F401,F403
from nexus.assist_attack import run

if __name__ == "__main__":
    import runpy
    runpy.run_module("nexus.assist_attack", run_name="__main__")
