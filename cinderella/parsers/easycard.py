import pandas as pd
from datetime import datetime
from decimal import Decimal

from cinderella.datatypes import Transactions, StatementType
from cinderella.parsers.base import StatementParser


class EasyCard(StatementParser):
    """
    EasyCard (悠遊卡) transaction history.

    Merchants on EasyCard are too diverse to classify reliably, so every
    transaction that matches no mapping is skipped instead of falling back to
    the default expense account. Hand-written entries are matched by
    (date, account, amount) since their narrations rarely match the statement.
    """

    identifier = "easycard"
    TOP_UP = "加值"

    def __init__(self):
        super().__init__()
        self.default_source_accounts = {
            StatementType.bank: "Assets:EasyCard:NYCU",
        }

    def _read_statement(self, filepath: str) -> pd.DataFrame:
        # exported files may be comma- or tab-separated
        df = pd.read_csv(
            filepath, encoding="utf8", sep=None, engine="python", thousands=","
        )
        df.columns = df.columns.str.strip()
        return df

    def _parse_card_statement(self, records: pd.DataFrame) -> Transactions:
        raise NotImplementedError

    def _parse_bank_statement(self, records: pd.DataFrame) -> Transactions:
        category = StatementType.bank
        transactions = Transactions(category, self.identifier)
        transactions.skip_unmatched = True
        # EasyCard spending is usually hand-written with custom narrations
        transactions.dedup_by_account = True

        for _, record in records.iterrows():
            if pd.isna(record["交易金額"]):
                raise RuntimeError(
                    f"Can not parse {self.identifier} {category.name} statement {record}"
                )

            amount = Decimal(str(record["交易金額"]))
            # zero-amount records, e.g. tapping out of a bus or transfer discounts
            if amount == 0:
                continue

            date = datetime.strptime(str(record["交易時間"]).strip(), "%Y-%m-%d %H:%M:%S")
            location = str(record["交易場所"]).strip()
            provider = (
                str(record["服務業者"]).strip() if pd.notna(record["服務業者"]) else ""
            )

            if record["交易類別"] == self.TOP_UP:
                title = f"NYCU 悠遊卡{self.TOP_UP}"
                payee = None
                price = amount
            else:
                title = location
                payee = provider or None
                price = -amount

            account = self.default_source_accounts[category]
            posting = self.beancount_api.make_simple_posting(account, price, "TWD")
            transaction = self.beancount_api.make_transaction(
                date, title, [posting], payee=payee, meta={"c_source": "bank.easycard"}
            )

            comment = location if record["交易類別"] == self.TOP_UP else provider
            if comment and comment != title:
                self.beancount_api.add_transaction_comment(transaction, comment)

            transactions.append(transaction)

        return transactions
