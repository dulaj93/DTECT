"""Write the daily recovery copy without starting D-TECT or connecting the bench."""
import sqlite3

from dtect.storage import backups, workflow


def main() -> None:
    try:
        workflow.initialize()
        print(backups.daily())
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
