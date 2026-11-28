from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from app.parsers.csv_parser import get_template_csv, parse_ledger_bytes, parse_ledger_file
from app.parsers.errors import LedgerError

FIX = Path(__file__).parent / "fixtures"
HEADER = "txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n"


def parse_text(text: str, name: str = "x.csv"):
    return parse_ledger_bytes(text.encode("utf-8"), name)


# ---------------------------------------------------------------- good file

def test_good_file_holdings_and_fifo():
    ledger = parse_ledger_file(FIX / "good_ledger.csv")
    assert ledger.warnings == []
    assert len(ledger.transactions) == 8
    h = {x.asset_id: x for x in ledger.holdings}
    # INFY: 10@1500+20, 10@1600+20, bonus 10. Sell 15 FIFO -> 5 of lot 2 + bonus remain.
    infy = h["INE009A01021"]
    assert infy.symbol == "INFY" and infy.exchange == "NSE"  # lowercase input was uppercased
    assert infy.quantity == 15
    assert infy.cost == pytest.approx(8010.0)
    # TCS: 5 @ 3,200.50 (comma stripped) then 5 split shares at zero cost
    assert h["INE467B01029"].quantity == 10
    assert h["INE467B01029"].cost == pytest.approx(16002.5)
    # BSE code with ISIN
    rel = h["INE002A01018"]
    assert rel.exchange == "BSE" and rel.quantity == 2 and rel.cost == pytest.approx(5010.0)


def test_processed_by_date_not_file_order():
    ledger = parse_ledger_file(FIX / "good_ledger.csv")
    dates = [t.txn_date for t in ledger.transactions]
    assert dates == sorted(dates)


def test_template_parses_cleanly():
    ledger = parse_text(get_template_csv())
    assert ledger.warnings == []
    assert ledger.holdings[0].quantity == 6
    assert ledger.holdings[0].cost == pytest.approx(9015.0)  # 15025 less 4/10 of it


# ------------------------------------------------------------ 6 bad files

@pytest.mark.parametrize("fname, message", [
    ("bad_missing_column.csv", "Column txn_type is missing. Download the template."),
    ("bad_price.csv", "Row 7: price must be a number above 0."),
    ("bad_oversell.csv", "Row 4: selling 15 INFY but only 10 held on that date."),
    ("bad_future_date.csv", "Row 3: txn_date cannot be in the future."),
    ("bad_txn_type.csv", "Row 2: txn_type must be one of BUY, SELL, DIVIDEND, BONUS, SPLIT."),
    ("bad_date_format.csv", "Row 3: txn_date must be a real date in YYYY-MM-DD format."),
])
def test_bad_files_give_clear_errors(fname, message):
    with pytest.raises(LedgerError) as exc:
        parse_ledger_file(FIX / fname)
    assert exc.value.message == message


def test_error_dict_shape():
    with pytest.raises(LedgerError) as exc:
        parse_ledger_file(FIX / "bad_price.csv")
    assert exc.value.to_dict() == {
        "error": "bad_price", "row": 7, "message": "Row 7: price must be a number above 0."}


# ---------------------------------------------------------- other behaviour

def test_exact_duplicate_warns_and_keeps_both():
    row = "2024-01-01,INFY,NSE,,BUY,10,1500,0,\n"
    ledger = parse_text(HEADER + row + row)
    assert ledger.warnings == ["Row 3 is an exact duplicate of row 2. Both were kept."]
    assert ledger.holdings[0].quantity == 20


def test_same_day_buy_processed_before_sell():
    text = HEADER + "2024-01-01,INFY,NSE,,SELL,5,1600,0,\n2024-01-01,INFY,NSE,,BUY,5,1500,0,\n"
    ledger = parse_text(text)  # would be an oversell if file order were used
    assert [h.quantity for h in ledger.holdings] == [0.0]  # closed position kept


def test_sell_with_nothing_held():
    with pytest.raises(LedgerError) as exc:
        parse_text(HEADER + "2024-01-01,INFY,NSE,,SELL,5,1600,0,\n")
    assert exc.value.message == "Row 2: selling 5 INFY but only 0 held on that date."


def test_charges_added_to_buy_cost():
    ledger = parse_text(HEADER + "2024-01-01,INFY,NSE,,BUY,10,100,50,\n")
    assert ledger.holdings[0].cost == pytest.approx(1050.0)
    assert ledger.transactions[0].amount == pytest.approx(1000.0)


def test_dividend_without_holding_warns():
    ledger = parse_text(HEADER + "2024-01-01,INFY,NSE,,DIVIDEND,,,,100\n")
    assert ledger.warnings == ["Row 2: dividend on INFY but no shares were held on that date."]


def test_dividend_needs_amount():
    with pytest.raises(LedgerError) as exc:
        parse_text(HEADER + "2024-01-01,INFY,NSE,,DIVIDEND,,,,\n")
    assert exc.value.message == "Row 2: amount must be a number above 0 for a DIVIDEND."


def test_nse_and_bse_with_same_isin_merge():
    text = (HEADER + "2024-01-01,INFY,NSE,INE009A01021,BUY,5,1500,0,\n"
                     "2024-01-02,500209,BSE,INE009A01021,BUY,5,1500,0,\n")
    ledger = parse_text(text)
    assert len(ledger.holdings) == 1
    assert ledger.holdings[0].quantity == 10
    assert ledger.holdings[0].exchange == "NSE"  # NSE listing preferred


def test_conflicting_isin_rejected():
    text = (HEADER + "2024-01-01,INFY,NSE,INE009A01021,BUY,5,1500,0,\n"
                     "2024-01-02,INFY,NSE,INE467B01029,BUY,5,1500,0,\n")
    with pytest.raises(LedgerError) as exc:
        parse_text(text)
    assert exc.value.error == "conflicting_isin" and exc.value.row == 3


def test_invalid_isin_and_exchange():
    with pytest.raises(LedgerError) as exc:
        parse_text(HEADER + "2024-01-01,INFY,NSE,XYZ,BUY,5,1500,0,\n")
    assert exc.value.message == "Row 2: isin is not a valid 12-character ISIN."
    with pytest.raises(LedgerError) as exc:
        parse_text(HEADER + "2024-01-01,INFY,MCX,,BUY,5,1500,0,\n")
    assert exc.value.message == "Row 2: exchange must be NSE or BSE."


def test_numbers_reject_junk():
    for bad in ("abc", "nan", "inf", "1_0", "-5", "0"):
        with pytest.raises(LedgerError) as exc:
            parse_text(HEADER + f"2024-01-01,INFY,NSE,,BUY,{bad},1500,0,\n")
        assert exc.value.message == "Row 2: quantity must be a number above 0."


def test_negative_charges_rejected():
    with pytest.raises(LedgerError) as exc:
        parse_text(HEADER + "2024-01-01,INFY,NSE,,BUY,1,100,-5,\n")
    assert exc.value.message == "Row 2: charges must be a number of 0 or more."


def test_blank_lines_ignored_but_row_numbers_keep_position():
    text = HEADER + "2024-01-01,INFY,NSE,,BUY,1,100,0,\n,,,,,,,,\n2024-01-02,INFY,NSE,,BUY,1,0,0,\n"
    with pytest.raises(LedgerError) as exc:
        parse_text(text)
    assert exc.value.row == 4


def test_header_case_and_bom_tolerated():
    text = "\ufeffTXN_DATE,Symbol,Exchange,ISIN,TXN_TYPE,Quantity,Price,Charges,Amount\n" \
           "2024-01-01,INFY,NSE,,BUY,1,100,0,\n"
    assert parse_ledger_bytes(text.encode("utf-8"), "x.csv").holdings[0].quantity == 1


def test_unsupported_extension():
    with pytest.raises(LedgerError) as exc:
        parse_ledger_bytes(b"x", "ledger.pdf")
    assert exc.value.message == "Unsupported file type. Upload a .csv or .xlsx file."


def test_empty_file_and_header_only():
    for payload in (b"", HEADER.encode()):
        with pytest.raises(LedgerError) as exc:
            parse_ledger_bytes(payload, "x.csv")
        assert exc.value.message == "The file has no transactions."


# ------------------------------------------------------------------- limits

def test_row_limit():
    text = HEADER + "2024-01-01,INFY,NSE,,BUY,1,100,0,\n" * 5001
    with pytest.raises(LedgerError) as exc:
        parse_text(text)
    assert exc.value.message == "File has more than 5,000 rows."


def test_exactly_5000_rows_ok():
    text = HEADER + "2024-01-01,INFY,NSE,,BUY,1,100,0,\n" * 5000
    assert len(parse_text(text).transactions) == 5000


def test_size_limit():
    with pytest.raises(LedgerError) as exc:
        parse_ledger_bytes(b"a" * (5 * 1024 * 1024 + 1), "x.csv")
    assert exc.value.message == "File is larger than 5 MB."


# ------------------------------------------------------------------- Excel

def test_xlsx_same_headers(tmp_path):
    df = pd.DataFrame({
        "txn_date": [date(2024, 1, 1), date(2024, 2, 1)],
        "symbol": ["INFY", "INFY"], "exchange": ["NSE", "NSE"], "isin": ["", ""],
        "txn_type": ["BUY", "SELL"], "quantity": [10, 4], "price": [1500.5, 1800],
        "charges": [20, 15], "amount": ["", ""],
    })
    path = tmp_path / "ledger.xlsx"
    df.to_excel(path, index=False)
    ledger = parse_ledger_file(path)
    assert ledger.holdings[0].quantity == 6
    assert ledger.holdings[0].cost == pytest.approx(9015.0)


# ------------------------------------------------------------ raw-file delete

def test_delete_after_removes_file_on_success_and_on_error(tmp_path):
    ok = tmp_path / "ok.csv"
    ok.write_text(HEADER + "2024-01-01,INFY,NSE,,BUY,1,100,0,\n")
    parse_ledger_file(ok, delete_after=True)
    assert not ok.exists()

    bad = tmp_path / "bad.csv"
    bad.write_text(HEADER + "2024-01-01,INFY,NSE,,BUY,1,0,0,\n")
    with pytest.raises(LedgerError):
        parse_ledger_file(bad, delete_after=True)
    assert not bad.exists()
