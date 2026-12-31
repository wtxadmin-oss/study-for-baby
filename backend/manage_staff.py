"""Run only on the operator-controlled independent personal pilot server.

This command never connects implicitly to a default database and never reads
or prints existing credentials. Issue a fresh account to replace a revoked one.
"""
import argparse
import json
import os
from uuid import UUID

from store import PostgreSQL
import staff_identity


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-independent-pilot",action="store_true",
        help="Confirm STUDY_DATABASE_URL is the independent personal pilot, not an employer or live E database.")
    cmd=parser.add_subparsers(dest="command",required=True)
    issue=cmd.add_parser("issue")
    issue.add_argument("role",choices=("editor","reviewer"))
    issue.add_argument("alias")
    cmd.add_parser("list")
    revoke=cmd.add_parser("revoke")
    revoke.add_argument("id",type=UUID)
    args=parser.parse_args()
    if not (args.confirm_independent_pilot and os.getenv("STUDY_DATABASE_URL") and
            os.getenv("STUDY_PILOT_MODE")=="1" and staff_identity.enabled() and
            os.getenv("STUDY_REQUIRE_REVIEW")=="1"):
        parser.error("Set explicit independent pilot DSN, named-staff mode, required review and confirmation.")
    db=PostgreSQL()
    if args.command=="issue":
        result=staff_identity.issue(db,args.role,args.alias)
    elif args.command=="list":
        result=staff_identity.list_accounts(db)
    else:
        result=staff_identity.revoke(db,args.id)
        if result is None:
            parser.error("Staff account not found.")
    print(json.dumps(result,default=str,ensure_ascii=False))


if __name__=="__main__":
    main()
