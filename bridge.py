"""Single local request from the macOS panel. No network listener."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from limitnap.engine import StateError, run

if __name__ == "__main__":
    os.umask(0o077)
    try:
        command = json.load(sys.stdin) if len(sys.argv) == 1 else {"op": sys.argv[1]}
        print(json.dumps(run(command), ensure_ascii=False, allow_nan=False))
    except StateError as e:
        print(json.dumps({"error": str(e)}))
    except Exception:
        print('{"error":"operation-failed"}')
        sys.exit(1)
