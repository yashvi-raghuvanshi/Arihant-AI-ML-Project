from ui.lib.fmt import inr, num, pct, pts


def test_indian_digit_grouping():
    assert inr(1234567.8) == "\u20b912,34,568"
    assert inr(100000) == "\u20b91,00,000" and inr(999) == "\u20b9999" and inr(0) == "\u20b90"
    assert inr(-45210) == "-\u20b945,210" and inr(None) == "n/a"
    assert inr(12345678) == "\u20b91,23,45,678"


def test_percent_and_points():
    assert pct(0.1234) == "12.3%" and pct(-0.05, 1, signed=True) == "-5.0%" and pct(None) == "n/a"
    assert pts(0.0234) == "+2.3 pts" and pts(-0.01) == "-1.0 pts" and num(1.2345) == "1.23"
