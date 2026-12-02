from datetime import date
from decimal import Decimal

import pytest

from beancount.core import convert
from beancount.core.amount import Amount

from cinderella.classifier import AccountClassifier
from cinderella.datatypes import StatementType
from cinderella.parsers.ctbc import CTBC as CTBCParser
from cinderella.preprocessors.ctbc import CSV_COLUMNS, parse_card_rows
from cinderella.settings import CinderellaSettings


def make_classifier_settings() -> CinderellaSettings:
    ok, settings = CinderellaSettings.from_dict(
        {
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
            "mappings": {},
        }
    )
    assert ok, settings
    return settings


def word(text, x0, x1, top=100.0):
    return {"text": text, "x0": x0, "x1": x1, "top": top}


# Column positions of the CTBC e-statement layout; all values are made up
def card_line(top, *extra, txn="2025/03/02", post="2025/03/05"):
    return [word(txn, 108, 147, top), word(post, 172, 211, top), *extra]


class TestParseCardRows:
    def test_foreign_spend(self):
        words = card_line(
            100,
            word("ACME", 241, 262, 100),
            word("*", 273, 276, 100),
            word("1,234.00", 320, 349, 100),
            word("US", 448, 459, 100),
            word("40.00", 495, 519, 100),
            word("2025/03/04", 540, 578, 100),
        )

        assert parse_card_rows(words) == [
            {
                "交易日": "2025/03/02",
                "入帳日": "2025/03/05",
                "摘要": "ACME *",
                "支出": "1234.00",
                "存入": "",
                "消費地": "US",
                "消費地金額": "40.00",
                "外幣折算日": "2025/03/04",
            }
        ]

    def test_deposit_and_card_number(self):
        words = [word("1234**5678*", 37, 85, 100.5)] + card_line(
            100,
            word("CASH", 245, 262, 100),
            word("BACK", 264, 280, 100),
            word("20.00", 400, 420, 100),
            word("TW", 446, 459, 100),
            word("20.00", 499, 519, 100),
        )

        (row,) = parse_card_rows(words)
        assert row["支出"] == ""
        assert row["存入"] == "20.00"
        assert row["摘要"] == "CASH BACK"

    def test_chinese_only_description_is_empty(self):
        words = card_line(100, word("100.00", 325, 349, 100), word("TW", 446, 459, 100))

        (row,) = parse_card_rows(words)
        assert row["摘要"] == ""
        assert set(row) == set(CSV_COLUMNS)

    def test_keeps_foreign_transaction_fee(self):
        # The CSV keeps every row of the statement; the parser skips fees.
        # Fee rows have no 消費地 but share the foreign row's 外幣折算日
        words = card_line(
            100,
            word("ACME", 241, 262, 100),
            word("300.00", 325, 349, 100),
            word("US", 448, 459, 100),
            word("10.00", 495, 519, 100),
            word("2025/03/04", 540, 578, 100),
        ) + card_line(
            111,
            word("5.00", 329, 349, 111),
            word("5.00", 499, 519, 111),
            word("2025/03/04", 540, 578, 111),
        )

        rows = parse_card_rows(words)
        assert [(r["支出"], r["消費地"]) for r in rows] == [("300.00", "US"), ("5.00", "")]

    def test_skips_bank_and_period_lines(self):
        words = [
            # bank account section: one date per line
            word("2025/03/10", 128, 167, 300),
            word("TRANSFER", 243, 280, 300),
            word("5,000.00", 337, 371, 300),
        ] + card_line(100, word("72.00", 329, 349, 100), word("TW", 446, 459, 100))

        assert len(parse_card_rows(words)) == 1

    def test_rows_split_by_line(self):
        words = card_line(
            100, word("50.00", 329, 349, 100), word("TW", 446, 459, 100)
        ) + card_line(
            111, word("60.00", 329, 349, 111), word("TW", 446, 459, 111), txn="2025/03/01"
        )

        rows = parse_card_rows(words)
        assert [r["交易日"] for r in rows] == ["2025/03/02", "2025/03/01"]

    def test_unknown_column_raises(self):
        words = card_line(100, word("72.00", 329, 349, 100), word("??", 600, 610, 100))

        with pytest.raises(ValueError):
            parse_card_rows(words)

    def test_missing_amount_raises(self):
        with pytest.raises(ValueError):
            parse_card_rows(card_line(100, word("TW", 446, 459, 100)))


class TestCTBCCardParser:
    @pytest.fixture
    def statement(self, tmp_path):
        path = tmp_path / "creditcard" / "ctbc" / "202503.csv"
        path.parent.mkdir(parents=True)
        path.write_text(
            "中國信託 Visa 簽帳卡消費明細\n"
            "帳單期間 2025/02/20 - 2025/03/19\n"
            + ",".join(CSV_COLUMNS)
            + "\n"
            "2025/03/01,2025/03/05,,100.00,,TW,100.00,\n"
            "2025/03/02,2025/03/06,ACME*,300.00,,US,10.00,2025/03/04\n"
            # foreign transaction fee: no 消費地
            "2025/03/02,2025/03/06,,5.00,,,5.00,2025/03/04\n"
            "2025/03/03,2025/03/07,CASH BACK,,20.00,TW,20.00,\n",
            encoding="utf8",
        )
        return path

    def test_parse(self, statement):
        transactions = CTBCParser().parse(StatementType.creditcard, str(statement))

        local, foreign, cashback = transactions
        assert local.narration == "VISA 簽帳卡消費"
        assert local.date.isoformat() == "2025-03-01"
        # beancount metadata only takes dates; a datetime prints as invalid syntax
        assert type(local.meta["post_date"]) is date
        assert local.meta["post_date"].isoformat() == "2025-03-05"
        assert local.postings[0].units.number == Decimal("-100.00")

        assert foreign.narration == "ACME*"
        assert foreign.postings[0].units.number == Decimal("-300.00")
        assert foreign.postings[0].meta["foreign_currency"] == "USD"
        assert Decimal(foreign.postings[0].meta["foreign_price"]) == Decimal("10.00")

        assert cashback.narration == "CASH BACK"
        assert cashback.postings[0].units.number == Decimal("20.00")

    def test_balanced_after_classifying(self, statement):
        transactions = CTBCParser().parse(StatementType.creditcard, str(statement))
        AccountClassifier(make_classifier_settings()).classify_account(transactions)

        for transaction in transactions:
            weights = [convert.get_weight(p) for p in transaction.postings]
            assert {w.currency for w in weights} == {"TWD"}
            assert abs(sum(w.number for w in weights)) < Decimal("0.01"), transaction

        local, foreign, cashback = transactions
        assert local.postings[1].units.number == Decimal("100.00")
        assert foreign.postings[1].units == Amount(Decimal("10.00"), "USD")
        assert cashback.postings[1].units.number == Decimal("-20.00")

    def test_pdf_is_left_to_preprocessor(self, tmp_path):
        pdf = tmp_path / "creditcard" / "ctbc.pdf"
        pdf.parent.mkdir()
        pdf.write_bytes(b"%PDF-1.7")

        assert len(CTBCParser().parse(StatementType.creditcard, str(pdf))) == 0
