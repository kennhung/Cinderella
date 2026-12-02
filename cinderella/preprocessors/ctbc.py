import csv
import logging
import os
import re
from pathlib import Path

import pdfplumber

from cinderella.preprocessors.base import ProcessorBase, ProcessedResult
from cinderella.datatypes import AfterProcessedAction, StatementType
from cinderella.settings import LOG_NAME, RawStatementProcessSettings

logger = logging.getLogger(LOG_NAME)

# pdfminer (used by pdfplumber) is very chatty about the statement's fonts
logging.getLogger("pdfminer").setLevel(logging.ERROR)

DATE = re.compile(r"\d{4}/\d{2}/\d{2}")
AMOUNT = re.compile(r"[\d,]+\.\d{2}")
COUNTRY = re.compile(r"[A-Z]{2}")

# Columns of the Visa debit card table, in PDF points. The Chinese headers and
# merchant names are embedded as images, so columns are told apart by position:
# dates by their left edge, right-aligned amounts by their right edge.
TXN_DATE_X0 = (95, 125)
POST_DATE_X0 = (160, 190)
DESC_X = (215, 300)
SPEND_X1 = (300, 380)
DEPOSIT_X1 = (380, 435)
COUNTRY_X1 = (435, 470)
FOREIGN_AMOUNT_X1 = (470, 530)
FOREIGN_DATE_X0 = 530
CARD_NO_X1 = 100

LINE_TOLERANCE = 2

CSV_COLUMNS = [
    "交易日",
    "入帳日",
    "摘要",
    "支出",
    "存入",
    "消費地",
    "消費地金額",
    "外幣折算日",
]


def _within(value: float, bounds: tuple) -> bool:
    return bounds[0] <= value < bounds[1]


def _group_lines(words: list[dict]) -> list[list[dict]]:
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(lines[-1][0]["top"] - word["top"]) <= LINE_TOLERANCE:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _is_card_row(line: list[dict]) -> bool:
    has_txn_date = any(
        DATE.fullmatch(w["text"]) and _within(w["x0"], TXN_DATE_X0) for w in line
    )
    has_post_date = any(
        DATE.fullmatch(w["text"]) and _within(w["x0"], POST_DATE_X0) for w in line
    )
    return has_txn_date and has_post_date


def parse_card_rows(words: list[dict]) -> list[dict]:
    """
    Turn the words of one statement page (pdfplumber's extract_words) into card
    transactions. A row is a line that starts with both a transaction date and
    a posting date; the bank account section has only one date per line.
    Chinese text is not in the PDF as text, so 摘要 keeps only its ASCII part.
    """
    rows = []
    for line in _group_lines(words):
        if not _is_card_row(line):
            continue

        row = {column: "" for column in CSV_COLUMNS}
        description = []
        for word in line:
            text, x0, x1 = word["text"], word["x0"], word["x1"]
            if DATE.fullmatch(text) and _within(x0, TXN_DATE_X0):
                row["交易日"] = text
            elif DATE.fullmatch(text) and _within(x0, POST_DATE_X0):
                row["入帳日"] = text
            elif DATE.fullmatch(text) and x0 >= FOREIGN_DATE_X0:
                row["外幣折算日"] = text
            elif AMOUNT.fullmatch(text) and _within(x1, SPEND_X1):
                row["支出"] = text.replace(",", "")
            elif AMOUNT.fullmatch(text) and _within(x1, DEPOSIT_X1):
                row["存入"] = text.replace(",", "")
            elif AMOUNT.fullmatch(text) and _within(x1, FOREIGN_AMOUNT_X1):
                row["消費地金額"] = text.replace(",", "")
            elif COUNTRY.fullmatch(text) and _within(x1, COUNTRY_X1):
                row["消費地"] = text
            elif x0 >= DESC_X[0] and x1 <= DESC_X[1]:
                description.append(text)
            elif x1 <= CARD_NO_X1:
                continue  # card number, only printed on the first row
            else:
                raise ValueError(f"Unexpected word {text!r} at x={x0:.0f}-{x1:.0f}")

        row["摘要"] = " ".join(description)
        if bool(row["支出"]) == bool(row["存入"]):
            raise ValueError(
                f"Expected exactly one of 支出/存入: {' '.join(w['text'] for w in line)}"
            )
        # Foreign transaction fees are the only rows without 消費地; leave them out
        if not row["消費地"]:
            continue
        rows.append(row)

    return rows


def _statement_period(first_page_text: str) -> tuple[str, str] | None:
    match = re.search(rf"({DATE.pattern})\s+({DATE.pattern})", first_page_text)
    if not match:
        return None
    return match.group(1), match.group(2)


class CTBC(ProcessorBase):
    """
    Convert the Visa debit card part of CTBC's PDF e-statement into the CSV
    format read by the CTBC parser. The PDF is used because CTBC's CSV export
    has no transaction date, only the posting date.
    """

    source_name = "ctbc"

    def process(self, file: Path) -> ProcessedResult:
        # CSVs (ours, or CTBC's own export) share the folder; leave them alone
        if file.suffix.lower() != ".pdf":
            return ProcessedResult(True, "")

        # An e-statement covers both bank and card, so the file name carries no type
        settings = self.settings_by_type.get(
            StatementType.creditcard,
            RawStatementProcessSettings(
                StatementType.creditcard, "", AfterProcessedAction.move
            ),
        )
        result = self.process_creditcard(file, settings)
        if result.success:
            self.post_process(file, settings)
        return result

    def process_creditcard(
        self, file: Path, settings: RawStatementProcessSettings
    ) -> ProcessedResult:
        try:
            password = settings.get_password()
        except ValueError as e:
            return ProcessedResult(False, f"{file}: can not get password, {e}")

        try:
            with pdfplumber.open(file, password=password) as pdf:
                period = _statement_period(pdf.pages[0].extract_text() or "")
                rows = []
                for page in pdf.pages:
                    rows.extend(parse_card_rows(page.extract_words()))
        except ValueError as e:
            return ProcessedResult(False, f"{file}: unrecognized layout, {e}")
        except Exception as e:
            # pdfplumber wraps a wrong or missing password in its own exception
            return ProcessedResult(
                False, f"{file}: can not open PDF ({type(e).__name__}: {e})"
            )

        if not period:
            return ProcessedResult(False, f"{file}: statement period not found")
        if not rows:
            return ProcessedResult(False, f"{file}: no card transactions found")

        output_dir = Path(
            self.output_dir, StatementType.creditcard.value, type(self).source_name
        )
        os.makedirs(output_dir, exist_ok=True)
        period_end = period[1].replace("/", "")
        output_file = output_dir / f"{period_end[:6]}.csv"
        if output_file.exists():
            logger.warning(f"Replace {output_file} with {file.name}")

        with open(output_file, "w", newline="", encoding="utf8") as fp:
            # The parser skips two lines of preamble, as in CTBC's CSV export
            fp.write("中國信託 Visa 簽帳卡消費明細\n")
            fp.write(f"帳單期間 {period[0]} - {period[1]}\n")
            writer = csv.DictWriter(fp, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

        print(f"preprocessor[{self.source_name}]: output to {output_file}")
        return ProcessedResult(True, "")

    def process_bank(
        self, file: Path, settings: RawStatementProcessSettings
    ) -> ProcessedResult:
        return ProcessedResult(
            False, f"{file} not supported by {type(self).source_name}"
        )

    def process_receipt(
        self, file: Path, settings: RawStatementProcessSettings
    ) -> ProcessedResult:
        return ProcessedResult(
            False, f"{file} not supported by {type(self).source_name}"
        )
