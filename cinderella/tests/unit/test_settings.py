import sys

import pytest

from cinderella.datatypes import AfterProcessedAction, StatementType
from cinderella.settings import RawStatementProcessSettings


def make_settings(**kwargs) -> RawStatementProcessSettings:
    return RawStatementProcessSettings(StatementType.creditcard, **kwargs)


class TestGetPassword:
    def test_plain(self):
        assert make_settings(password="secret").get_password() == "secret"

    def test_empty_by_default(self):
        assert make_settings().get_password() == ""

    def test_env(self, monkeypatch):
        monkeypatch.setenv("CINDERELLA_TEST_PASSWORD", "from-env")

        settings = make_settings(password_env="CINDERELLA_TEST_PASSWORD")
        assert settings.get_password() == "from-env"

    def test_env_missing(self, monkeypatch):
        monkeypatch.delenv("CINDERELLA_TEST_PASSWORD", raising=False)

        settings = make_settings(password_env="CINDERELLA_TEST_PASSWORD")
        with pytest.raises(ValueError, match="CINDERELLA_TEST_PASSWORD"):
            settings.get_password()

    def test_command_first_line(self):
        command = f"{sys.executable} -c \"print('from-command'); print('login: me')\""

        settings = make_settings(password_command=command)
        assert settings.get_password() == "from-command"

    def test_command_failure(self):
        command = f'{sys.executable} -c "raise SystemExit(2)"'

        with pytest.raises(ValueError, match="status 2"):
            make_settings(password_command=command).get_password()

    def test_command_not_found(self):
        settings = make_settings(password_command="cinderella-no-such-command")

        with pytest.raises(ValueError, match="can not run"):
            settings.get_password()

    def test_only_one_source(self):
        settings = make_settings(password="secret", password_env="SOME_VAR")

        with pytest.raises(ValueError, match="only one"):
            settings.get_password()


def test_from_dict_without_password():
    success, settings = RawStatementProcessSettings.from_dict(
        {"statement_type": "creditcard", "password_command": "pass show bank/ctbc"}
    )

    assert success
    assert settings.password == ""
    assert settings.after_processed == AfterProcessedAction.move
