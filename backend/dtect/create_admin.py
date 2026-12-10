"""Provision an administrator from a terminal on the D-TECT host."""
from argparse import ArgumentParser
from getpass import getpass

from dtect.storage import workflow


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--superadmin", action="store_true", help="Provision or reset T07254")
    options = parser.parse_args()
    account = workflow.SUPERADMIN_ID if options.superadmin else input("Administrator ID: ")
    role = "superadmin" if options.superadmin else "admin"
    password = getpass(f"Temporary password ({workflow.PASSWORD_MIN} or more characters): ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    workflow.initialize()
    try:
        account = workflow.set_account("local setup", account, role, password, bootstrap=True, temporary_password=True)
    except (ValueError, PermissionError) as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Provisioned {role} {workflow.account_id(account).upper() if options.superadmin else account}")


if __name__ == "__main__":
    main()
