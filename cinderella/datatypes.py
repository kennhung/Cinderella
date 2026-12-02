from enum import Enum


class StatementType(Enum):
    invalid = "invalid"
    ignored = "ignored"
    custom = "custom"
    bank = "bank"
    creditcard = "creditcard"
    receipt = "receipt"
    stock = "stock"


class Transactions(list):
    def __init__(self, category=StatementType.custom, source: str = ""):
        self.category: StatementType = category
        self.source: str = source
        # drop transactions that match no mapping instead of using default accounts
        self.skip_unmatched: bool = False
        # dedup against predefined beans by (date, account, amount) instead of title
        self.dedup_by_account: bool = False
        super().__init__()


class AfterProcessedAction(Enum):
    keep = "keep"
    move = "move"
    delete = "delete"
