import pandas as pd

from chanback.backtrader_bollinger.optimize import choose_best_params, split_bars


def _multi_year_bars() -> pd.DataFrame:
    rows = []
    for i, ts in enumerate(pd.date_range("2015-01-02", "2024-03-31", freq="B", tz="UTC")):
        close = 100 + i * 0.03 + (i % 20) * 0.02
        rows.append(
            {
                "symbol": "TSLA",
                "ts": ts,
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 10000 + (i % 5) * 1000,
            }
        )
    return pd.DataFrame(rows)


def test_split_bars_uses_fixed_train_validation_test_forward_dates():
    splits = split_bars(_multi_year_bars())

    assert splits["train"]["ts"].min().year == 2015
    assert splits["validation"]["ts"].min().year == 2020
    assert splits["test"]["ts"].min().year == 2022
    assert splits["forward"]["ts"].min().year == 2024


def test_choose_best_params_uses_validation_and_constraints():
    rows = [
        {
            "params_id": "overfit",
            "validation_sharpe": 3.0,
            "validation_excess_return": 0.2,
            "validation_max_drawdown": -0.60,
            "validation_trade_count": 10,
            "validation_turnover": 3,
        },
        {
            "params_id": "thin",
            "validation_sharpe": 2.5,
            "validation_excess_return": 0.1,
            "validation_max_drawdown": -0.10,
            "validation_trade_count": 1,
            "validation_turnover": 1,
        },
        {
            "params_id": "robust",
            "validation_sharpe": 1.2,
            "validation_excess_return": 0.08,
            "validation_max_drawdown": -0.12,
            "validation_trade_count": 8,
            "validation_turnover": 2,
        },
    ]

    best = choose_best_params(rows, constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20})

    assert best["params_id"] == "robust"
    assert best["passes_constraints"] is True
