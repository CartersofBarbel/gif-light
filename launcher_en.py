"""English entry point. The language remains English if the EXE is renamed."""
from launcher import launch

if __name__ == "__main__":
    raise SystemExit(launch("en"))
