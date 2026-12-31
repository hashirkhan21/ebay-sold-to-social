import sys

from . import demo

USAGE = "usage: python -m ebaysocial demo"

if __name__ == "__main__":
    if sys.argv[1:] == ["demo"]:
        print("wrote", demo.main())
    else:
        sys.exit(USAGE)
