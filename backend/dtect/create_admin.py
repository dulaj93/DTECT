"""Create the first administrator from a terminal on the D-TECT host."""
from getpass import getpass

from dtect.storage import workflow


def main() -> None:
    account = input("Administrator ID: ").strip().lower()
    password = getpass(f"Temporary password ({workflow.PASSWORD_MIN} or more characters): ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    workflow.initialize()
    try:
        workflow.set_account("local setup", account, "admin", password, bootstrap=True, temporary_password=True)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Created administrator {account}")


if __name__ == "__main__":
    main()
