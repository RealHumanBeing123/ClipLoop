import sys

if len(sys.argv) > 1 and sys.argv[1] in {"make", "info", "-h", "--help"}:
    from .cli import main
    sys.exit(main())
from .ui import run
sys.exit(run())
