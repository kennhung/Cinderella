from __future__ import annotations
from dataclasses import dataclass, field
from cinderella.datatypes import AfterProcessedAction, StatementType
from typing import Dict
from dacite.core import from_dict
from dacite.config import Config
from enum import Enum
from pprint import pformat
import json
import os
import shlex
import subprocess


LOG_NAME = "Cinderella"


@dataclass
class SettingsBase:
    @classmethod
    def from_file(cls, path: str):
        with open(path) as fp:
            content = json.load(fp)
        return cls.from_dict(content)

    @classmethod
    def from_dict(cls, config: dict):
        try:
            settings = from_dict(
                data_class=cls, data=config, config=Config(cast=[Enum])
            )
        except Exception as e:
            return False, "{}: {}".format(__name__, e)

        return True, settings

    def __str__(self) -> str:
        return pformat(self, indent=2, compact=True, sort_dicts=True)


@dataclass
class RawStatementProcessSettings(SettingsBase):
    statement_type: StatementType
    password: str = ""
    after_processed: AfterProcessedAction = AfterProcessedAction.move
    # Alternatives to keeping the password in the config file; set at most one.
    # password_env names an environment variable holding the password.
    password_env: str = ""
    # password_command is run without a shell, and the first line it prints is
    # the password, e.g. "pass show bank/ctbc".
    password_command: str = ""

    def get_password(self) -> str:
        sources = [self.password, self.password_env, self.password_command]
        if sum(bool(source) for source in sources) > 1:
            raise ValueError(
                "Set only one of password, password_env and password_command"
            )

        if self.password_env:
            if self.password_env not in os.environ:
                raise ValueError(
                    f"Environment variable {self.password_env} is not set"
                )
            return os.environ[self.password_env]

        if self.password_command:
            try:
                result = subprocess.run(
                    shlex.split(self.password_command),
                    stdout=subprocess.PIPE,
                    text=True,
                )
            except OSError as e:
                raise ValueError(f"password_command can not run: {e}") from e
            if result.returncode != 0:
                raise ValueError(
                    f"password_command exited with status {result.returncode}"
                )
            lines = result.stdout.splitlines()
            return lines[0] if lines else ""

        return self.password


@dataclass
class StatementSettings(SettingsBase):
    raw_statement_folder: str
    ready_statement_folder: str
    backup_statement_folder: str
    raw_statement_processing: dict[str, list[RawStatementProcessSettings]] = field(
        default_factory=dict
    )


@dataclass
class BeancountSettings(SettingsBase):
    output_beanfiles_folder: str
    ignored_beanfiles_folder: str
    overwrite_beanfiles_folder: str


@dataclass
class LedgerProcessingSettings(SettingsBase):
    transfer_matching_days: int = 1
    # Entries are "<category>.<source>" (e.g. "bank.easycard", "creditcard.next"),
    # or "<source>" to cover every category of that source.
    # drop transactions matching no mapping instead of using default accounts
    skip_unmatched_sources: list[str] = field(default_factory=list)
    # dedup against predefined beans by (date, account, amount) instead of title
    dedup_by_account_sources: list[str] = field(default_factory=list)

    @staticmethod
    def source_enabled(
        sources: list[str], category: StatementType, source: str
    ) -> bool:
        return source in sources or f"{category.name}.{source}" in sources


@dataclass
class AccountCommodity(SettingsBase):
    currency: str
    # value of one unit of `currency` in the statement currency
    price: str | int = "1"


@dataclass
class CinderellaSettings(SettingsBase):
    statement_settings: StatementSettings
    beancount_settings: BeancountSettings
    ledger_processing_settings: LedgerProcessingSettings
    default_accounts: Dict
    mappings: Dict
    # accounts held in a non-operating commodity, e.g.
    # {"Assets:Points:NPoint": {"currency": "P_NEXT", "price": "1"}}
    account_commodities: Dict[str, AccountCommodity] = field(default_factory=dict)

    def get_mapping(self, source_name: str):
        return self.mappings.get(source_name, {})
