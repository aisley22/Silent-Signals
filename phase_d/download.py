"""Dataset download script (stub).

Nothing imports this module and no test run calls it from other code. The
download function is not implemented because no dataset source has been
approved (Phase D-A dataset approval sequence, step 2, has not occurred).
"""

import sys

_CONFIRM_FLAG = "--confirm-download"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if _CONFIRM_FLAG not in args:
        print(
            f"Refusing to run: {_CONFIRM_FLAG} is required.",
            file=sys.stderr,
        )
        return 2
    print(
        "No approved source: no dataset source has been approved yet "
        "(Phase D-A dataset approval sequence step 2 has not occurred). "
        "Nothing was downloaded.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
