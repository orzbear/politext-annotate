"""Explicit initialization and local operations."""
from __future__ import annotations

import argparse
import getpass
from copy import deepcopy

from sqlalchemy import select

from political_annotator.db import Project, User, database, migrate
from political_annotator.ingest import import_records, map_records
from political_annotator.security import hash_password
from political_annotator.services import publish
from political_annotator.study import DEFAULT
from political_annotator.worker import tick, watch


def main() -> None:
    parser = argparse.ArgumentParser(description="Political Text Annotator")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Apply explicit database migrations")
    user = commands.add_parser("create-user", help="Create an account; prompts securely for password")
    user.add_argument("username")
    user.add_argument("--admin", action="store_true")
    user.add_argument("--password-stdin", action="store_true",
                      help="Read the password and confirmation from standard input")
    reset = commands.add_parser("reset-password")
    reset.add_argument("username")
    worker = commands.add_parser("worker")
    worker.add_argument("--once", action="store_true")
    demo = commands.add_parser("demo", help="Load two synthetic datasets and a published example study")
    demo.add_argument("--owner", required=True)
    args = parser.parse_args()
    engine, factory = database()
    if args.command == "init":
        migrate(engine)
        print("Database schema initialized. Create your administrator with pta create-user owner --admin.")
    elif args.command in {"create-user", "reset-password"}:
        if args.password_stdin:
            import sys

            password = sys.stdin.readline().rstrip("\r\n")
            confirmation = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("Password (12+ characters): ")
            confirmation = getpass.getpass("Repeat password: ")
        if len(password) < 12:
            parser.error("Password must have at least 12 characters")
        if confirmation != password:
            parser.error("Passwords differ")
        with factory.begin() as session:
            name = args.username.strip().lower()
            if not name or len(name) > 100:
                parser.error("Username must have 1–100 characters")
            existing = session.scalar(select(User).where(User.username == name))
            if args.command == "create-user":
                if existing:
                    parser.error("Username already exists")
                session.add(User(username=name, password=hash_password(password, 12), admin=args.admin))
            else:
                if not existing:
                    parser.error("Unknown username")
                from sqlalchemy import delete

                from political_annotator.db import Login
                existing.password = hash_password(password, 12)
                existing.failures, existing.locked_until = 0, 0
                session.execute(delete(Login).where(Login.user_id == existing.id))
        print("Account updated.")
    elif args.command == "worker":
        if args.once:
            tick(factory)
        else:
            watch(factory)
    elif args.command == "demo":
        with factory.begin() as session:
            owner = session.scalar(select(User).where(User.username == args.owner.lower()))
            if not owner:
                parser.error("Create the owner account first")
            if session.scalar(select(Project).where(Project.owner_id == owner.id,
                                                    Project.name == "Synthetic council speeches")):
                print("Sample projects are already loaded.")
                return
            for name, texts in [
                ("Synthetic council speeches", ["We should increase the frequency of local buses.", "Thank you for joining the meeting.", "The proposed budget prioritises affordable housing.", "I congratulate the school choir on its performance.", "Water conservation needs a long-term investment plan.", "The council must publish its spending decisions."]),
                ("Synthetic campaign messages", ["Our campaign proposes more cycling paths.", "Meet our volunteers this Saturday.", "We support a transparent planning process.", "Thank you to everyone who attended.", "Local schools need better access to libraries.", "Today we celebrate our community festival."])
            ]:
                project = Project(name=name, owner_id=owner.id, draft=deepcopy(DEFAULT))
                session.add(project)
                session.flush()
                rows, errors = map_records([{"id": f"demo-{i+1}", "text": text, "source": "synthetic"} for i, text in enumerate(texts)], "text", "id")
                assert not errors
                import_records(session, project.id, name, rows, {"synthetic": True})
                publish(session, project, owner.id)
        print("Two synthetic projects created. Open Data to create development and held-out selections.")


if __name__ == "__main__":
    main()
