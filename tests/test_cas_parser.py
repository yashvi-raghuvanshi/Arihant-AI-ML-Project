"""CAS parser tests use casparser-style dicts (no PDF, no personal data)."""
import sys
import types
from datetime import date
from decimal import Decimal

import pytest

from app.parsers.cas_parser import (NOT_CAS_MSG, WRONG_PASSWORD_MSG, classify_scheme,
                                    parse_cas_dict, parse_cas_file)
from app.parsers.errors import LedgerError

ISIN = "INF000000001"


def txn(d, typ, units=None, amount=None, nav=None):
    return {"date": d, "description": "x", "type": typ, "units": units, "amount": amount, "nav": nav}


def scheme(name="XYZ Nifty 50 Index Fund - Direct Growth", isin=ISIN, amfi="100001", stype="EQUITY",
           open_=0, close=0, txns=(), value=None, vdate=date(2024, 6, 28)):
    return {"scheme": name, "isin": isin, "amfi": amfi, "type": stype, "open": open_, "close": close,
            "valuation": {"date": vdate, "nav": Decimal("130"), "value": value}, "transactions": list(txns)}


def cas(*folios, cas_type="DETAILED"):
    return {"cas_type": cas_type, "statement_period": {"from": "2024-01-01", "to": "2024-06-30"},
            "investor_info": {"name": "Jane Doe", "email": "jane@example.com", "mobile": "9999999999"},
            "folios": [{"folio": f"FOLIO{i}", "PAN": "ABCDE1234F", "schemes": list(f)}
                       for i, f in enumerate(folios, 1)]}


def good_scheme():
    return scheme(close=58.419, value=Decimal("7594.47"), txns=[
        txn(date(2024, 1, 5), "PURCHASE_SIP", Decimal("50.000"), Decimal("5000"), Decimal("100")),
        txn("2024-02-05", "PURCHASE_SIP", 47.619, 5000, 105),
        txn("2024-02-05", "STAMP_DUTY_TAX", None, Decimal("0.25")),
        txn("2024-03-10", "REDEMPTION", -40.0, -6000, 150),
        txn("2024-03-10", "STT_TAX", None, 0.30),
        txn("2024-04-01", "DIVIDEND_REINVESTMENT", 0.8, 100, 125),
    ])


def test_detailed_cas_hand_worked():
    out = parse_cas_dict(cas([good_scheme()]))
    assert out.statement_type == "DETAILED" and out.warnings == []
    assert out.as_of_date == date(2024, 6, 28)
    h = out.holdings[0]
    assert h.asset_id == ISIN and h.quantity == pytest.approx(58.419)
    assert h.value == pytest.approx(7594.47)
    assert h.xirr_available is True and h.supported is True
    # FIFO: lot1 50u @5000, lot2 47.619u @5000, reinvest 0.8u @0. Sell 40 from lot1 -> 6000 left.
    assert h.cost == pytest.approx(6000.0)
    types_ = [(t.txn_type, t.amount, t.charges) for t in out.transactions]
    assert types_ == [("BUY", 5000.0, 0.0), ("BUY", 5000.0, 0.0),   # stamp duty NOT added
                      ("SELL", 6000.0, 0.30),                       # STT folded into charges
                      ("BONUS", 0.0, 0.0)]
    assert {t.source for t in out.transactions} == {"CAS"}
    assert out.assets[ISIN].kind == "MF" and out.assets[ISIN].amfi_code == "100001"


def test_unit_mismatch_keeps_holding_but_no_xirr():
    s = scheme(close=99.0, value=1000, txns=[txn("2024-01-05", "PURCHASE", 50.0, 5000, 100)])
    out = parse_cas_dict(cas([s]))
    h = out.holdings[0]
    assert h.xirr_available is False and "do not match closing units" in h.xirr_reason
    assert h.cost is None and h.quantity == 99.0
    assert any("do not match" in w for w in out.warnings)


def test_opening_balance_skips_xirr_with_reason():
    s = scheme(open_=10.0, close=60.0, value=1000, txns=[txn("2024-01-05", "PURCHASE", 50.0, 5000, 100)])
    h = parse_cas_dict(cas([s])).holdings[0]
    assert h.xirr_available is False and "Opening balance of 10.000 units" in h.xirr_reason
    assert h.cost is None


def test_summary_cas_holdings_only():
    out = parse_cas_dict(cas([scheme(close=50.0, value=6500)], cas_type="SUMMARY"))
    assert out.statement_type == "SUMMARY" and out.transactions == []
    h = out.holdings[0]
    assert h.xirr_available is False and "Summary CAS" in h.xirr_reason
    assert out.warnings[0].startswith("This is a summary CAS")


def test_no_transactions_anywhere_is_treated_as_summary():
    assert parse_cas_dict(cas([scheme(close=5.0, value=1)])).statement_type == "SUMMARY"


def test_non_equity_marked_unsupported():
    debt = scheme("ABC Liquid Fund", isin="INF000000002", amfi="2", stype="DEBT", close=1.0, value=100)
    etf = scheme("ABC Nifty 50 ETF", isin="INF000000003", amfi="3", close=1.0, value=100)
    hyb = scheme("ABC Balanced Advantage Fund", isin="INF000000004", amfi="4", close=1.0, value=100)
    out = parse_cas_dict(cas([debt, etf, hyb], cas_type="SUMMARY"))
    assert [h.supported for h in out.holdings] == [False, False, False]
    assert all("excluded from risk metrics" in h.reason for h in out.holdings)


def test_index_fund_is_equity():
    assert classify_scheme("XYZ Nifty 50 Index Fund - Direct Growth", "EQUITY") == (True, None)
    assert classify_scheme("XYZ Flexi Cap Fund", None) == (True, None)


def test_same_scheme_in_two_folios_is_merged():
    a = scheme(close=10.0, value=1300, txns=[txn("2024-01-05", "PURCHASE", 10.0, 1000, 100)])
    b = scheme(close=5.0, value=650, txns=[txn("2024-02-05", "PURCHASE", 5.0, 500, 100)])
    out = parse_cas_dict(cas([a], [b]))
    assert len(out.holdings) == 1
    h = out.holdings[0]
    assert h.quantity == 15.0 and h.value == pytest.approx(1950.0) and h.cost == pytest.approx(1500.0)
    assert len(out.transactions) == 2


def test_fully_redeemed_scheme_has_transactions_but_no_holding():
    s = scheme(close=0.0, txns=[txn("2024-01-05", "PURCHASE", 10.0, 1000, 100),
                                txn("2024-02-05", "REDEMPTION", -10.0, -1200, 120)])
    out = parse_cas_dict(cas([s]))
    assert [h.quantity for h in out.holdings] == [0.0] and out.holdings[0].xirr_available is True
    assert len(out.transactions) == 2 and ISIN in out.assets


def test_amfi_fallback_and_unmappable_scheme():
    out = parse_cas_dict(cas([
        scheme(isin=None, amfi="777", close=1.0, value=10),
        scheme(name="Mystery Fund", isin=None, amfi=None, close=1.0, value=10)], cas_type="SUMMARY"))
    assert [h.asset_id for h in out.holdings] == ["AMFI:777"]
    assert any("Mystery Fund" in w and "skipped" in w for w in out.warnings)


def test_dividend_payout_with_tds():
    s = scheme(close=10.0, value=1300, txns=[
        txn("2024-01-05", "PURCHASE", 10.0, 1000, 100),
        txn("2024-03-01", "DIVIDEND_PAYOUT", None, 50),
        txn("2024-03-01", "TDS_TAX", None, 5)])
    out = parse_cas_dict(cas([s]))
    div = [t for t in out.transactions if t.txn_type == "DIVIDEND"][0]
    assert div.amount == 50.0 and div.charges == 5.0 and div.quantity is None


def test_orphan_tax_line_warns():
    s = scheme(close=10.0, value=1300, txns=[
        txn("2024-01-05", "PURCHASE", 10.0, 1000, 100), txn("2024-03-01", "STT_TAX", None, 1)])
    assert any("had no matching transaction" in w for w in parse_cas_dict(cas([s])).warnings)


def test_unknown_entry_warns_and_breaks_reconciliation():
    s = scheme(close=10.0, value=1300, txns=[
        txn("2024-01-05", "PURCHASE", 10.0, 1000, 100), txn("2024-02-01", "MISC", 1.0, 0, 0)])
    out = parse_cas_dict(cas([s]))
    assert any("ignored a MISC" in w for w in out.warnings)
    assert out.holdings[0].xirr_available is False


def test_no_personal_data_survives():
    out = parse_cas_dict(cas([good_scheme()]))
    blob = repr(out)
    for secret in ("ABCDE1234F", "jane@example.com", "9999999999", "Jane Doe", "FOLIO1"):
        assert secret not in blob


def test_not_a_cas_dict():
    with pytest.raises(LedgerError) as exc:
        parse_cas_dict({"something": "else"})
    assert exc.value.message == NOT_CAS_MSG


# ------------------------------------------------- file entry point (casparser faked)

def _fake_casparser(monkey_result=None, raises=None):
    mod = types.ModuleType("casparser")

    def read_cas_pdf(path, password, output="dict"):
        if raises:
            raise raises
        return monkey_result

    mod.read_cas_pdf = read_cas_pdf
    sys.modules["casparser"] = mod


def _pdf(tmp_path, name="cas.pdf", body=b"%PDF-1.4 fake"):
    p = tmp_path / name
    p.write_bytes(body)
    return p


def test_wrong_password_message_and_file_deleted(tmp_path):
    class IncorrectPasswordError(Exception):
        pass
    _fake_casparser(raises=IncorrectPasswordError("secret-password-text"))
    p = _pdf(tmp_path)
    with pytest.raises(LedgerError) as exc:
        parse_cas_file(p, "secret-password-text", delete_after=True)
    assert exc.value.message == WRONG_PASSWORD_MSG
    assert "secret-password-text" not in repr(exc.value.to_dict())
    assert not p.exists()


def test_unrecognised_pdf_message(tmp_path):
    class CASParseError(Exception):
        pass
    _fake_casparser(raises=CASParseError("boom"))
    with pytest.raises(LedgerError) as exc:
        parse_cas_file(_pdf(tmp_path), "x")
    assert exc.value.message == NOT_CAS_MSG


def test_non_pdf_file_rejected_before_casparser(tmp_path):
    _fake_casparser(monkey_result={})
    with pytest.raises(LedgerError) as exc:
        parse_cas_file(_pdf(tmp_path, body=b"hello"), "x")
    assert exc.value.message == NOT_CAS_MSG


def test_parse_cas_file_success_deletes_raw_file(tmp_path):
    _fake_casparser(monkey_result=cas([good_scheme()]))
    p = _pdf(tmp_path)
    out = parse_cas_file(p, "pw", delete_after=True)
    assert out.holdings[0].quantity == pytest.approx(58.419)
    assert not p.exists()
