from datetime import date
from decimal import Decimal

import pytest
from beancount.core.amount import Amount

from cinderella.beanlayer import BeanCountAPI
from cinderella.classifier import AccountClassifier
from cinderella.datatypes import Transactions, StatementType
from cinderella.settings import CinderellaSettings


def make_settings(**overrides) -> CinderellaSettings:
    config = {
        "statement_settings": {
            "raw_statement_folder": "",
            "ready_statement_folder": "",
            "backup_statement_folder": "",
        },
        "beancount_settings": {
            "output_beanfiles_folder": "",
            "ignored_beanfiles_folder": "",
            "overwrite_beanfiles_folder": "",
        },
        "ledger_processing_settings": {},
        "default_accounts": {"expenses": "Expenses:Other"},
        "mappings": {"next": {"Assets:Points:NPoint": ["點數折抵"]}},
    }
    config.update(overrides)
    ok, settings = CinderellaSettings.from_dict(config)
    assert ok, settings
    return settings


def make_transactions(narration: str, number: str) -> Transactions:
    api = BeanCountAPI()
    transactions = Transactions(StatementType.bank, "next")
    posting = api.make_simple_posting("Assets:Bank:TW:NEXT:Main", Decimal(number), "TWD")
    transactions.append(api.make_transaction(date(2026, 9, 6), narration, [posting]))
    return transactions


class TestAccountCommodities:
    @pytest.mark.parametrize(
        "price, expected_units, expected_price",
        [
            ("1", Decimal("-2189"), Decimal("1")),
            (1, Decimal("-2189"), Decimal("1")),
            ("0.5", Decimal("-4378"), Decimal("0.5")),
        ],
    )
    def test_converts_to_account_commodity(self, price, expected_units, expected_price):
        settings = make_settings(
            account_commodities={
                "Assets:Points:NPoint": {"currency": "P_NEXT", "price": price}
            }
        )
        transactions = make_transactions("點數折抵∙現金回饋", "2189")

        AccountClassifier(settings).classify_account(transactions)

        posting = transactions[0].postings[1]
        assert posting.account == "Assets:Points:NPoint"
        assert posting.units == Amount(expected_units, "P_NEXT")
        assert posting.price == Amount(expected_price, "TWD")

    def test_without_setting_keeps_statement_currency(self):
        transactions = make_transactions("點數折抵∙現金回饋", "2189")

        AccountClassifier(make_settings()).classify_account(transactions)

        posting = transactions[0].postings[1]
        assert posting.units == Amount(Decimal("-2189"), "TWD")
        assert posting.price is None

    def test_other_accounts_unaffected(self):
        settings = make_settings(
            account_commodities={
                "Assets:Points:NPoint": {"currency": "P_NEXT", "price": "1"}
            }
        )
        transactions = make_transactions("咖啡", "-100")

        AccountClassifier(settings).classify_account(transactions)

        posting = transactions[0].postings[1]
        assert posting.account == "Expenses:Other"
        assert posting.units == Amount(Decimal("100"), "TWD")
        assert posting.price is None
