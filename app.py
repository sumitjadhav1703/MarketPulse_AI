"""MarketPulse research dashboard. Reads local artifacts without calling providers."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketpulse.reporting import (
    COMPARISON_NOTE,
    COMPARISON_TITLE,
    MODEL_NAMES,
    RANKS,
    SOURCE_NAMES,
    comparison_display,
    forecast_display,
    held_out,
    metrics_display,
    rank,
    read_table,
    run_label,
)
from marketpulse.storage import read_json

ACCENT = "#197684"
SERIES = ("#304863", "#197684", "#aa573c")


def market_rows(table: pd.DataFrame, exchange: str, ticker: str | None = None) -> pd.DataFrame:
    if table.empty:
        return table
    mask = table["exchange"].eq(exchange)
    if ticker is not None:
        mask &= table["ticker"].eq(ticker)
    return table.loc[mask]


def chart(figure: go.Figure, y_title: str = "", *, height: int = 310) -> None:
    figure.update_layout(
        template="simple_white",
        height=height,
        margin={"l": 10, "r": 24, "t": 16, "b": 14},
        font={"family": "system-ui, sans-serif", "color": "#192c44"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.01},
        yaxis={"title": y_title, "gridcolor": "#e1e9f0", "showgrid": True},
        hovermode="x unified",
    )
    st.plotly_chart(figure, width="stretch", theme=None, config={"displaylogo": False})


def display_ranking(forecasts: pd.DataFrame, criterion: str) -> None:
    if forecasts.empty:
        st.info("No eligible next-bar forecasts for this exchange. See Source coverage below.")
        return
    ranked = rank(forecasts, criterion)
    st.dataframe(
        forecast_display(ranked),
        hide_index=True,
        width="stretch",
        column_order=[
            "Ticker",
            "Asset",
            RANKS[criterion] if criterion != "direction" else "Direction",
            *[
                name
                for name in (
                    "Last close",
                    "Next close forecast",
                    "Currency",
                    "Forecast return",
                    "Direction",
                    "Social mentions",
                    "Social sentiment",
                    "Position",
                    "Support",
                    "Resistance",
                    "Coverage",
                )
                if name != (RANKS[criterion] if criterion != "direction" else "Direction")
            ],
        ],
        column_config={
            "Forecast return": st.column_config.NumberColumn(format="percent"),
            "Social sentiment": st.column_config.NumberColumn(format="%.3f"),
            "Last close": st.column_config.NumberColumn(format="%.2f"),
            "Next close forecast": st.column_config.NumberColumn(format="%.2f"),
            "Support": st.column_config.NumberColumn(format="%.2f"),
            "Resistance": st.column_config.NumberColumn(format="%.2f"),
        },
    )


def display_asset(
    ticker: str,
    forecasts: pd.DataFrame,
    historical: pd.DataFrame,
    news: pd.DataFrame,
    coverage: pd.DataFrame,
) -> None:
    if not forecasts.empty:
        st.text(f"{forecasts.iloc[0].get('asset_name', ticker)} · {ticker}")
    if forecasts.empty or pd.isna(forecasts.iloc[0].get("predicted_price")):
        st.info(f"No eligible next-bar forecast for {ticker} at this run’s cutoff.")
    else:
        observed = forecasts.iloc[0]
        st.caption(
            f"Last completed bar {observed['cutoff_utc']} · Forecast target "
            f"{observed['target_utc']} · "
            f"{MODEL_NAMES.get(observed.get('model'), observed.get('model', 'Unknown model'))}"
        )

    source_rows = []
    social = (
        coverage[coverage["source"].isin(SOURCE_NAMES)]
        if (not coverage.empty and "source" in coverage)
        else coverage
    )
    for item in social.to_dict("records"):
        source = item["source"]
        score = forecasts.iloc[0].get(f"{source}_sentiment") if not forecasts.empty else None
        source_rows.append(
            {
                "Source": SOURCE_NAMES.get(source, source),
                "Items in window": item.get("count"),
                "Window sentiment": score,
                "Coverage": item.get("status"),
            }
        )
    if source_rows:
        st.dataframe(pd.DataFrame(source_rows), hide_index=True, width="stretch")
    if not historical.empty and {"cutoff_utc", "social_mentions", "social_sentiment"} <= set(
        historical
    ):
        times = pd.to_datetime(historical["cutoff_utc"], format="mixed", utc=True, errors="coerce")
        figure = go.Figure()
        figure.add_trace(
            go.Bar(
                x=times, y=historical["social_mentions"], name="Mentions", marker_color="#b7d6dc"
            )
        )
        figure.add_trace(
            go.Scatter(
                x=times,
                y=historical["social_sentiment"],
                name="Social sentiment",
                mode="lines+markers",
                yaxis="y2",
                connectgaps=False,
                line={"color": ACCENT, "width": 2},
                marker={"size": 4},
            )
        )
        figure.update_layout(
            yaxis2={
                "range": [-1, 1],
                "title": "Sentiment",
                "overlaying": "y",
                "side": "right",
                "showgrid": False,
            }
        )
        st.markdown("#### Social history")
        chart(figure, "Mentions per cutoff")

    st.markdown("#### Recent asset news")
    if news.empty:
        st.caption("No dated, relevant articles for this ticker in the run.")
        return
    fields = {
        "title": "Title",
        "published_at_utc": "Published (UTC)",
        "score": "Sentiment",
        "url": "Source",
    }
    news = news.reindex(columns=fields).sort_values("published_at_utc", ascending=False).copy()

    def safe_link(value: object) -> str | None:
        try:
            parsed = urlsplit(str(value))
            if parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username:
                return str(value)
        except ValueError:
            pass
        return None

    news["url"] = news["url"].map(safe_link)
    st.dataframe(
        news.rename(columns=fields),
        hide_index=True,
        width="stretch",
        column_config={"Source": st.column_config.LinkColumn(display_text="Open article")},
    )


def display_evaluation(
    metrics: pd.DataFrame,
    comparison: pd.DataFrame,
    predictions: pd.DataFrame,
    folds: pd.DataFrame,
    exchange: str,
    ticker: str,
) -> None:
    st.subheader("Out-of-sample performance")
    st.caption(
        "The held-out period uses identical observations for all models. Lower error is better."
    )
    held = held_out(metrics, exchange)
    if held.empty:
        st.info("This exchange has no held-out estimates in the run.")
    else:
        table = metrics_display(held)
        st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            column_config={
                column: st.column_config.NumberColumn(format="percent")
                for column in ("Return MAE", "Return RMSE", "Direction accuracy")
            },
        )
        figure = go.Figure(go.Bar(x=table["Model"], y=table["Return MAE"], marker_color=ACCENT))
        figure.update_yaxes(tickformat=".2%")
        chart(figure, "Held-out return MAE", height=240)

    paired = comparison_display(comparison, exchange)
    if not paired.empty:
        st.markdown(f"#### {COMPARISON_TITLE}")
        st.caption(COMPARISON_NOTE)
        st.dataframe(
            paired,
            hide_index=True,
            width="stretch",
            column_config={
                column: st.column_config.NumberColumn(format="%.2f")
                for column in ("Sentiment MAE (bps)", "Baseline MAE (bps)", "MAE delta (bps)")
            },
        )

    if not predictions.empty:
        test = predictions.loc[predictions["split"].eq("test")].copy()
        if not test.empty:
            test["target_utc"] = pd.to_datetime(test["target_utc"], format="mixed", utc=True)
            test = test.sort_values("target_utc")
            observed = test.drop_duplicates("target_utc")
            currency = observed["currency"].iloc[0]
            st.markdown(f"#### Observed and predicted prices · {ticker}")
            st.caption("Only targets with observed prices from the held-out period are shown.")
            figure = go.Figure(
                go.Scatter(
                    x=observed["target_utc"],
                    y=observed["actual_price"],
                    mode="lines+markers",
                    name="Observed",
                    line={"color": "#182d44", "width": 3},
                )
            )
            for color, model in zip(SERIES, MODEL_NAMES, strict=True):
                records = test.loc[test["model"].eq(model)]
                if not records.empty:
                    figure.add_scatter(
                        x=records["target_utc"],
                        y=records["predicted_price"],
                        mode="lines",
                        name=MODEL_NAMES[model],
                        line={"color": color, "dash": "dot"},
                    )
            chart(figure, f"Price ({currency})")

    if not folds.empty:
        st.markdown("#### Evaluation periods")
        fields = {
            "split": "Split",
            "fold": "Fold",
            "train_start_utc": "Train start (UTC)",
            "train_end_utc": "Train end (UTC)",
            "eval_start_utc": "Evaluation start (UTC)",
            "eval_end_utc": "Evaluation end (UTC)",
            "train_n": "Train rows",
            "eval_n": "Evaluation rows",
            "purged_n": "Purged rows",
        }
        st.dataframe(
            folds.reindex(columns=fields).rename(columns=fields), hide_index=True, width="stretch"
        )


def main() -> None:
    st.set_page_config(page_title="MarketPulse AI", layout="wide")
    st.markdown(
        """<style>
        .block-container {max-width: 86rem; padding-top: 2.6rem; padding-bottom: 3rem}
        [data-testid="stMarkdownContainer"] h1 {letter-spacing: -0.035em}
        </style>""",
        unsafe_allow_html=True,
    )
    st.title("MarketPulse AI")
    run_dir = Path(os.environ.get("MARKETPULSE_RUN_DIR", "artifacts/replay"))
    try:
        manifest = read_json(run_dir / "manifest.json")
    except (OSError, ValueError):
        st.info("No run is available. Generate one with `marketpulse run --mode replay`.")
        return

    status = run_label(manifest)
    if (
        manifest.get("data_origin") == "live"
        and manifest.get("mode") != "prices"
        and ("source_restrictions" not in manifest or not manifest.get("price_source"))
    ):
        st.warning(status)
        st.info("Generate a current live run to review forecasts and download outputs.")
        return
    if manifest.get("data_origin") == "synthetic" or manifest.get("status") not in {
        "complete",
        "completed",
    }:
        st.warning(status)
    else:
        st.success(status)
    st.caption(
        f"As of {manifest.get('as_of_utc', 'unknown')} · "
        f"Collection since {manifest.get('window_start_utc', 'unknown')} · "
        f"Forecast interval {manifest.get('price_interval', '1h')}"
    )

    st.subheader("Asset ranking")
    if manifest.get("data_origin") == "live" and manifest.get("source_restrictions"):
        st.caption("Social coverage is unavailable in this run. See Source coverage for details.")
    else:
        st.caption("Social mentions and sentiment summarize the 10-day collection window.")
    exchange_field, criterion_field = st.columns(2)
    exchange = exchange_field.selectbox("Exchange", ("HKEX", "KRX"))
    criterion = criterion_field.selectbox("Rank by", tuple(RANKS), format_func=RANKS.__getitem__)
    forecasts = market_rows(read_table(run_dir, "forecasts.csv"), exchange)
    coverage = market_rows(read_table(run_dir, "coverage.csv"), exchange)
    display_ranking(forecasts, criterion)
    for filename, label, mime in (
        ("forecasts.csv", "Download forecasts CSV", "text/csv"),
        ("forecasts.json", "Download forecasts JSON", "application/json"),
    ):
        artifact = run_dir / filename
        if artifact.is_file():
            st.download_button(label, artifact.read_bytes(), file_name=filename, mime=mime)

    ranked = rank(forecasts, criterion)
    tickers = list(
        dict.fromkeys(
            [
                *ranked.get("ticker", pd.Series(dtype=str)).dropna(),
                *coverage.get("ticker", pd.Series(dtype=str)).sort_values().dropna(),
            ]
        )
    )
    ticker = st.selectbox("Inspect ticker", tickers, index=0 if tickers else None)
    asset_tab, evaluation_tab, coverage_tab = st.tabs(
        ("Asset details", "Model evaluation", "Source coverage")
    )
    with asset_tab:
        if ticker is not None:
            display_asset(
                ticker,
                market_rows(forecasts, exchange, ticker),
                market_rows(read_table(run_dir, "history.csv"), exchange, ticker),
                market_rows(read_table(run_dir, "news.csv"), exchange, ticker),
                market_rows(coverage, exchange, ticker),
            )
        else:
            st.info("This run did not record assets for the selected exchange.")

    with evaluation_tab:
        display_evaluation(
            read_table(run_dir, "metrics.csv"),
            read_table(run_dir, "held_out_comparison.csv"),
            market_rows(read_table(run_dir, "evaluated_predictions.csv"), exchange, ticker)
            if ticker is not None
            else pd.DataFrame(),
            read_table(run_dir, "folds.csv"),
            exchange,
            ticker or "",
        )

    with coverage_tab:
        st.subheader("Source coverage")
        if coverage.empty:
            st.info("The run did not produce source coverage records.")
        else:
            st.dataframe(coverage, hide_index=True, width="stretch")


if __name__ == "__main__":
    main()
