from __future__ import annotations

import sys
from io import StringIO

from political_annotator.cli import main
from political_annotator.db import User, database, migrate


def test_create_user_reads_password_from_stdin_without_echo(tmp_path, monkeypatch, capsys) -> None:
    engine, factory = database(f"sqlite:///{tmp_path / 'cli.db'}")
    migrate(engine)
    monkeypatch.setenv("PTA_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.setenv("PTA_SECRET", "test-secret-with-at-least-32-characters")
    monkeypatch.setattr(sys, "argv", ["pta", "create-user", "owner", "--admin", "--password-stdin"])
    monkeypatch.setattr(sys, "stdin", StringIO("long-test-password\nlong-test-password\n"))

    main()

    with factory() as session:
        owner = session.query(User).filter_by(username="owner").one()
        assert owner.admin
        assert owner.password != "long-test-password"
    assert "Account updated." in capsys.readouterr().out
    engine.dispose()


def test_create_user_rejects_short_stdin_password(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'short.db'}"
    engine, _ = database(database_url)
    migrate(engine)
    monkeypatch.setenv("PTA_DATABASE_URL", database_url)
    monkeypatch.setenv("PTA_SECRET", "test-secret-with-at-least-32-characters")
    monkeypatch.setattr(sys, "argv", ["pta", "create-user", "owner", "--password-stdin"])
    monkeypatch.setattr(sys, "stdin", StringIO("short\nshort\n"))

    try:
        main()
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("Short password should be rejected")
    engine.dispose()
