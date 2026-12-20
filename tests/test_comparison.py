"""Held-out comparison against hand-calculated paired absolute errors."""

import numpy as np
import pandas as pd
import pytest

from marketpulse.modeling.comparison import compare_held_out


@pytest.fixture
def predictions() -> pd.DataFrame:
    examples = [
        # asset, cutoff time, actual return, and sentiment/price Ridge returns
        ("HKEX", "0700", "HKD", "2026-12-14T23:30:00Z", 0.0100, 0.0090, 0.0060),
        ("HKEX", "9988", "HKD", "2026-12-14T23:30:00Z", -0.0020, 0.0000, -0.0010),
        ("KRX", "005930", "KRW", "2026-12-17T00:30:00+01:00", 0.0040, 0.0010, 0.0070),
    ]
    rows = [
        {
            "exchange": exchange,
            "ticker": ticker,
            "currency": currency,
            "cutoff_utc": cutoff,
            "target_utc": pd.Timestamp(cutoff) + pd.offsets.Hour(),
            "split": "test",
            "actual_return": actual,
            "predicted_return": value,
            "model": model,
        }
        for exchange, ticker, currency, cutoff, actual, sentiment, price in examples
        for model, value in (
            ("sentiment_ridge", sentiment),
            ("price_ridge", price),
            ("persistence", 0),
        )
    ]
    return pd.DataFrame(rows)


def test_compares_the_same_rows_overall_and_by_exchange(predictions):
    validation = predictions.iloc[[0]].assign(split="validation", predicted_return=np.nan)
    data = pd.concat([validation, predictions], ignore_index=True).sample(frac=1, random_state=25)

    result = compare_held_out(data)

    assert len(result) == 6
    overall = result.loc[result["scope"].eq("overall")].set_index("baseline")
    ridge = overall.loc["price_ridge"]
    assert ridge.n == 3
    assert ridge.model_mae_bps == pytest.approx((10 + 20 + 30) / 3)
    assert ridge.baseline_mae_bps == pytest.approx((40 + 10 + 30) / 3)
    assert ridge.mae_delta_bps == pytest.approx(-20 / 3)
    assert (ridge.wins, ridge.ties, ridge.losses) == (1, 1, 1)
    assert ridge.start_date_utc == "2026-12-14"
    assert ridge.end_date_utc == "2026-12-16"
    assert ridge.distinct_cutoff_days_utc == 2
    persistence = overall.loc["persistence"]
    assert persistence.mae_delta_bps == pytest.approx((10 + 20 + 30 - 100 - 20 - 40) / 3)
    assert (persistence.wins, persistence.ties, persistence.losses) == (2, 1, 0)

    by_market = result.loc[result["scope"].eq("exchange") & result["baseline"].eq("price_ridge")]
    assert by_market.set_index("exchange")["n"].to_dict() == {"HKEX": 2, "KRX": 1}
    assert by_market.set_index("exchange")["distinct_cutoff_days_utc"].to_dict() == {
        "HKEX": 1,
        "KRX": 1,
    }


def test_only_validation_produces_an_empty_report_with_headers(predictions):
    empty = compare_held_out(predictions.assign(split="validation"))
    assert empty.empty
    assert list(empty.columns) == list(compare_held_out(predictions).columns)


def test_rejects_missing_pair(predictions):
    with pytest.raises(ValueError, match="exact same"):
        compare_held_out(predictions.iloc[1:])


def test_rejects_missing_model(predictions):
    with pytest.raises(ValueError, match="both baseline"):
        compare_held_out(predictions.loc[predictions["model"].ne("persistence")])


def test_rejects_duplicate_model_and_cutoff(predictions):
    duplicate = predictions.iloc[[0]].assign(target_utc=pd.Timestamp("2026-12-16T00:00:00Z"))
    with pytest.raises(ValueError, match="Duplicate"):
        compare_held_out(pd.concat([predictions, duplicate]))


def test_rejects_mismatched_target(predictions):
    predictions.loc[0, "target_utc"] = pd.Timestamp("2026-12-17T02:00:00Z")
    with pytest.raises(ValueError, match="exact same"):
        compare_held_out(predictions)


def test_rejects_disagreeing_actual_return(predictions):
    predictions.loc[0, "actual_return"] = 0.011
    with pytest.raises(ValueError, match="disagree"):
        compare_held_out(predictions)


@pytest.mark.parametrize(
    ("column", "value"), [("actual_return", np.nan), ("predicted_return", np.inf)]
)
def test_rejects_nonfinite_values(predictions, column, value):
    predictions.loc[0, column] = value
    with pytest.raises(ValueError, match="must be finite"):
        compare_held_out(predictions)
