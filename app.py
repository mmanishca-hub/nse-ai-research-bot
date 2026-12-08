import io
import time
from datetime import date, datetime, timedelta

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="NSE Market Pattern Research", page_icon="📊", layout="wide")
st.title("NSE Market Pattern Research")
st.caption("Educational historical analysis • NSE cash-market bhavcopy • No buy/sell calls or tomorrow predictions")

BASE = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{date}.csv"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
    "Accept": "text/csv,application/csv,text/plain,*/*",
    "Referer": "https://www.nseindia.com/",
}

ALIASES = {
    "symbol": ["symbol", "ticker", "tckrsymb"],
    "series": ["series", "sctysrs"],
    "date": ["date1", "date", "traddt", "tradedate"],
    "prev_close": ["prevclose", "prev_close", "prvsclsgpric"],
    "open": ["openprice", "open_price", "opnpric", "open"],
    "high": ["highprice", "high_price", "hghpric", "high"],
    "low": ["lowprice", "low_price", "lwpric", "low"],
    "close": ["closeprice", "close_price", "clspric", "close"],
    "volume": ["ttltrdqty", "ttltradgvol", "totaltradedquantity", "volume"],
    "delivery_qty": ["delivqty", "dlvryqty", "deliveryquantity"],
    "delivery_pct": ["delivper", "dlyqtto", "deliverypercentage"],
}


def norm_col(value):
    return "".join(ch.lower() for ch in str(value).strip() if ch.isalnum())


def parse_csv(raw: bytes) -> pd.DataFrame:
    last_error = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
        try:
            df = pd.read_csv(io.BytesIO(raw), encoding=encoding, skipinitialspace=True)
            cols = {norm_col(c) for c in df.columns}
            if any(x in cols for x in ALIASES["symbol"]) and any(x in cols for x in ALIASES["close"]):
                return df
        except Exception as exc:
            last_error = exc
    raise ValueError(f"Could not parse a recognised NSE price CSV. {last_error or ''}")


def locate_col(df, logical):
    by_norm = {norm_col(c): c for c in df.columns}
    for alias in ALIASES[logical]:
        if alias in by_norm:
            return by_norm[alias]
    return None


def standardize(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for logical in ALIASES:
        col = locate_col(df, logical)
        out[logical] = df[col] if col is not None else pd.NA
    if out["symbol"].isna().all() or out["close"].isna().all():
        raise ValueError(f"Missing Symbol or Close columns. Found headers: {', '.join(map(str, df.columns))}")
    out["symbol"] = out["symbol"].astype(str).str.strip().str.upper()
    out["series"] = out["series"].astype(str).str.strip().str.upper()
    if out["date"].notna().any():
        out["date"] = pd.to_datetime(out["date"], errors="coerce", dayfirst=True)
    for col in ("prev_close", "open", "high", "low", "close", "volume", "delivery_qty", "delivery_pct"):
        out[col] = pd.to_numeric(out[col].astype(str).str.replace(",", "", regex=False), errors="coerce")
    out = out[out["symbol"].notna() & out["close"].gt(0)].copy()
    if out["series"].notna().any():
        out = out[out["series"].isin(["EQ", "BE", "SM", "ST", "BZ", "GB"]) | out["series"].eq("NAN")]
    if out["date"].notna().any():
        out["date"] = out["date"].dt.date
    return out


@st.cache_data(ttl=1800, show_spinner=False)
def download_one(day_text: str):
    url = BASE.format(date=day_text)
    response = requests.get(url, headers=HEADERS, timeout=20)
    if response.status_code != 200 or not response.content or len(response.content) < 100:
        return None, f"HTTP {response.status_code}"
    try:
        raw = parse_csv(response.content)
        frame = standardize(raw)
        # NSE full bhavcopy uses DATE1. Verify requested date when present.
        actual_dates = sorted(set(x for x in frame["date"].dropna().tolist()))
        requested = datetime.strptime(day_text, "%d%m%Y").date()
        if actual_dates and requested not in actual_dates:
            return None, f"Date mismatch: requested {requested}, file contains {actual_dates[:3]}"
        if not actual_dates:
            return None, "No trade date column/date values found"
        frame["source_date"] = requested
        return frame, "OK"
    except Exception as exc:
        return None, str(exc)


def fetch_history(calendar_days: int):
    rows = []
    logs = []
    today = date.today()
    checked = 0
    progress = st.progress(0)
    status = st.empty()
    # Search backwards; holidays/weekends simply return unavailable.
    for offset in range(calendar_days):
        day = today - timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        checked += 1
        day_text = day.strftime("%d%m%Y")
        status.write(f"Checking NSE archive: {day.isoformat()} ({checked} weekday checks)")
        frame, message = download_one(day_text)
        if frame is not None:
            rows.append(frame)
            logs.append({"Requested date": day.isoformat(), "Result": "Downloaded", "Rows": len(frame)})
        else:
            logs.append({"Requested date": day.isoformat(), "Result": message, "Rows": 0})
        progress.progress(min(1.0, (offset + 1) / calendar_days))
        # Be polite to the public archive.
        time.sleep(0.12)
    status.empty()
    progress.empty()
    if not rows:
        raise RuntimeError("No valid NSE bhavcopy files were downloaded. NSE may be blocking automated requests, or the archive may not have the requested dates. Try uploading NSE CSV files instead.")
    hist = pd.concat(rows, ignore_index=True)
    hist = hist.drop_duplicates(subset=["source_date", "symbol"], keep="last")
    hist = hist.sort_values(["symbol", "source_date"]).reset_index(drop=True)
    return hist, pd.DataFrame(logs)


def add_metrics(hist: pd.DataFrame) -> pd.DataFrame:
    x = hist.copy()
    x["daily_return_pct"] = ((x["close"] / x["prev_close"]) - 1) * 100
    x.loc[~x["prev_close"].gt(0), "daily_return_pct"] = pd.NA
    x["volume_avg20"] = x.groupby("symbol")["volume"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).mean())
    x["volume_ratio"] = x["volume"] / x["volume_avg20"].replace(0, pd.NA)
    x["delivery_avg20"] = x.groupby("symbol")["delivery_pct"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).mean())
    x["delivery_vs_avg"] = x["delivery_pct"] - x["delivery_avg20"]
    x["next_return_pct"] = x.groupby("symbol")["close"].shift(-1).div(x["close"]).sub(1).mul(100)
    x["next_date"] = x.groupby("symbol")["source_date"].shift(-1)
    return x


def historical_cohort_stats(metrics: pd.DataFrame, direction: str, today_row_count: int = 0):
    """Measure next-session follow-through with a transparent volume fallback."""
    h = metrics[metrics["next_return_pct"].notna()].copy()
    if direction == "Gainer":
        h = h[h["daily_return_pct"] >= 2.0]
        continuation = h["next_return_pct"] > 0
    else:
        h = h[h["daily_return_pct"] <= -2.0]
        continuation = h["next_return_pct"] < 0

    # Prefer elevated-volume analogues, but don't make the whole cohort disappear
    # when volume history is unavailable or too sparse.
    volume_available = h["volume_ratio"].notna().sum()
    used_volume_filter = False
    if volume_available >= 5:
        with_volume = h[h["volume_ratio"] >= 1.5]
        if len(with_volume) >= 5:
            h = with_volume
            used_volume_filter = True
            continuation = h["next_return_pct"] > 0 if direction == "Gainer" else h["next_return_pct"] < 0

    if h.empty:
        return {"historical_examples": 0, "continuation_pct": None,
                "mean_next_return_pct": None, "median_next_return_pct": None,
                "volume_filter_used": used_volume_filter, "eligible_move_examples": 0}
    return {
        "historical_examples": int(len(h)),
        "continuation_pct": float(continuation.mean() * 100),
        "mean_next_return_pct": float(h["next_return_pct"].mean()),
        "median_next_return_pct": float(h["next_return_pct"].median()),
        "volume_filter_used": used_volume_filter,
        "eligible_move_examples": int(len(h)),
    }


def add_technical_research(metrics: pd.DataFrame) -> pd.DataFrame:
    """Daily-bar technical context. POC is explicitly a proxy, not true order flow."""
    x = metrics.sort_values(["symbol", "source_date"]).copy()
    grouped = x.groupby("symbol", group_keys=False)
    x["snr_support_20d"] = grouped["low"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).min())
    x["snr_resistance_20d"] = grouped["high"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).max())
    x["distance_support_pct"] = (x["close"] / x["snr_support_20d"] - 1) * 100
    x["distance_resistance_pct"] = (x["snr_resistance_20d"] / x["close"] - 1) * 100

    high_2ago = grouped["high"].shift(2)
    low_2ago = grouped["low"].shift(2)
    x["fvg"] = "None detected"
    x.loc[x["low"].gt(high_2ago) & high_2ago.notna(), "fvg"] = "Bullish FVG"
    x.loc[x["high"].lt(low_2ago) & low_2ago.notna(), "fvg"] = "Bearish FVG"

    prior_swing_high = grouped["high"].transform(lambda s: s.shift(1).rolling(10, min_periods=5).max())
    prior_swing_low = grouped["low"].transform(lambda s: s.shift(1).rolling(10, min_periods=5).min())
    x["smc_structure"] = "No 10-session break"
    x.loc[x["close"].gt(prior_swing_high) & prior_swing_high.notna(), "smc_structure"] = "Bullish BOS candidate"
    x.loc[x["close"].lt(prior_swing_low) & prior_swing_low.notna(), "smc_structure"] = "Bearish BOS candidate"

    typical = (x["high"] + x["low"] + x["close"]) / 3
    x["typical_price_volume"] = typical * x["volume"].fillna(0)
    x["orderflow_poc_proxy_20d"] = x.groupby("symbol")["typical_price_volume"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).sum()) / x.groupby("symbol")["volume"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).sum()).replace(0, pd.NA)
    x["close_vs_poc_proxy_pct"] = (x["close"] / x["orderflow_poc_proxy_20d"] - 1) * 100
    return x


def build_technical_watch(metrics: pd.DataFrame, latest_date):
    """Build the technical table defensively, including after Streamlit code updates.

    Older Streamlit sessions can retain a metrics DataFrame created before the
    technical columns existed. Recalculate those columns here instead of
    raising a KeyError when the page renders.
    """
    required = {
        "snr_support_20d", "snr_resistance_20d",
        "distance_support_pct", "distance_resistance_pct",
        "fvg", "smc_structure", "orderflow_poc_proxy_20d",
        "close_vs_poc_proxy_pct",
    }
    if not required.issubset(set(metrics.columns)):
        metrics = add_technical_research(metrics)

    latest = metrics[metrics["source_date"] == latest_date].copy()
    if latest.empty:
        return pd.DataFrame()
    out = pd.DataFrame({
        "Symbol": latest["symbol"],
        "Close": latest["close"],
        "SNR support (20D)": latest["snr_support_20d"],
        "SNR resistance (20D)": latest["snr_resistance_20d"],
        "Distance to support %": latest["distance_support_pct"],
        "Distance to resistance %": latest["distance_resistance_pct"],
        "FVG context": latest["fvg"],
        "SMC structure": latest["smc_structure"],
        "Orderflow POC proxy (20D)": latest["orderflow_poc_proxy_20d"],
        "Close vs POC proxy %": latest["close_vs_poc_proxy_pct"],
        "Volume / 20D avg": latest["volume_ratio"],
    })
    out = out.replace([float("inf"), float("-inf")], pd.NA)
    return out



def build_research_watchlist(metrics: pd.DataFrame, latest_date):
    """Create descriptive candidates for further study, not tomorrow forecasts."""
    latest = metrics[metrics["source_date"] == latest_date].copy()
    latest = latest[latest["daily_return_pct"].notna()].copy()
    historical = metrics[metrics["source_date"] < latest_date].copy()
    results = []

    for _, row in latest.iterrows():
        change = row.get("daily_return_pct")
        if pd.isna(change) or abs(float(change)) < 1.0:
            continue
        direction = "Bullish-pattern study" if change > 0 else "Bearish-pattern study"
        sign = 1 if change > 0 else -1
        volume_ratio = row.get("volume_ratio")
        delivery_diff = row.get("delivery_vs_avg")

        # Compare this stock only with its own earlier sessions exhibiting a
        # similar directional move and elevated relative volume.
        prior = historical[historical["symbol"] == row["symbol"]].copy()
        prior = prior[prior["next_return_pct"].notna()]
        prior = prior[(prior["daily_return_pct"] * sign >= 1.0)]
        if pd.notna(volume_ratio) and volume_ratio >= 1.2:
            prior = prior[prior["volume_ratio"] >= 1.2]
        prior = prior[prior["daily_return_pct"].abs() >= 1.0]
        examples = int(len(prior))
        if examples:
            same_direction = (prior["next_return_pct"] * sign > 0)
            follow_through = float(same_direction.mean() * 100)
            median_next = float(prior["next_return_pct"].median())
        else:
            follow_through = None
            median_next = None

        momentum_points = min(abs(float(change)) / 5.0, 1.0) * 25
        volume_points = min(max(float(volume_ratio) - 1.0, 0.0) / 2.0, 1.0) * 25 if pd.notna(volume_ratio) else 0
        delivery_points = min(max(sign * float(delivery_diff), 0.0) / 10.0, 1.0) * 15 if pd.notna(delivery_diff) else 0
        history_points = (follow_through * 0.35) if examples >= 5 else 0
        score = round(momentum_points + volume_points + delivery_points + history_points, 1)

        if examples < 5:
            confidence = "Low — limited analogues"
        elif examples < 15:
            confidence = "Moderate — small sample"
        else:
            confidence = "Better sample — still not predictive"

        results.append({
            "Symbol": row["symbol"],
            "Study group": direction,
            "Change %": round(float(change), 2),
            "Volume / 20D avg": round(float(volume_ratio), 2) if pd.notna(volume_ratio) else None,
            "Delivery vs 20D avg (pp)": round(float(delivery_diff), 2) if pd.notna(delivery_diff) else None,
            "Historical examples": examples,
            "Same-direction next-session frequency %": round(follow_through, 1) if follow_through is not None else None,
            "Median next-session return %": round(median_next, 2) if median_next is not None else None,
            "Research score / 100": score,
            "Data confidence": confidence,
        })

    watch = pd.DataFrame(results)
    if watch.empty:
        return watch, watch
    bullish = watch[watch["Study group"] == "Bullish-pattern study"].sort_values(
        ["Research score / 100", "Historical examples"], ascending=False
    ).head(10)
    bearish = watch[watch["Study group"] == "Bearish-pattern study"].sort_values(
        ["Research score / 100", "Historical examples"], ascending=False
    ).head(10)
    return bullish.reset_index(drop=True), bearish.reset_index(drop=True)


def render_tables(metrics: pd.DataFrame):
    latest_date = max(metrics["source_date"])
    latest = metrics[metrics["source_date"] == latest_date].copy()
    latest = latest[latest["daily_return_pct"].notna()]
    gainers = latest.nlargest(20, "daily_return_pct")
    losers = latest.nsmallest(20, "daily_return_pct")
    cols = ["symbol", "close", "daily_return_pct", "volume", "volume_ratio", "delivery_pct", "delivery_vs_avg"]
    rename = {"symbol": "Symbol", "close": "Close", "daily_return_pct": "Change %", "volume": "Volume", "volume_ratio": "Volume / 20D avg", "delivery_pct": "Delivery %", "delivery_vs_avg": "Delivery vs 20D avg (pp)"}
    return latest_date, gainers[cols].rename(columns=rename), losers[cols].rename(columns=rename), latest


st.warning("This app is for learning and historical research. It does not identify stocks to buy/sell, forecast tomorrow's prices, or guarantee results.")

with st.sidebar:
    st.header("Data settings")
    source_mode = st.radio("Data source", ["Try automatic NSE archive", "Upload NSE CSV files"], index=0)
    lookback = st.slider("Historical lookback (calendar days)", 30, 180, 90, 15)
    uploaded = st.file_uploader("Upload one or more sec_bhavdata_full CSV files", type=["csv"], accept_multiple_files=True) if source_mode.startswith("Upload") else None
    run = st.button("Load data and analyse", type="primary", use_container_width=True)

if run:
    try:
        if source_mode.startswith("Upload"):
            if not uploaded:
                st.error("Upload at least one NSE Full Bhavcopy CSV file.")
                st.stop()
            frames = []
            for file in uploaded:
                raw = parse_csv(file.getvalue())
                f = standardize(raw)
                if f["date"].notna().any():
                    f["source_date"] = f["date"]
                else:
                    st.warning(f"Skipped {file.name}: trade date not found in the file.")
                    continue
                frames.append(f)
            if not frames:
                st.error("None of the uploaded files contained a usable trade date.")
                st.stop()
            history = pd.concat(frames, ignore_index=True)
            download_log = pd.DataFrame({"Result": ["Uploaded file" for _ in uploaded]})
        else:
            with st.spinner("Checking NSE archive and downloading available daily reports..."):
                history, download_log = fetch_history(lookback)
        metrics = add_technical_research(add_metrics(history))
        latest_date, gainers, losers, latest = render_tables(metrics)
        st.session_state["nse_metrics"] = metrics
        st.session_state["nse_gainers"] = gainers
        st.session_state["nse_losers"] = losers
        st.session_state["nse_latest_date"] = latest_date
        st.session_state["nse_log"] = download_log
        st.success(f"Analysis completed. Latest verified trading date in the data: {latest_date}. Records: {len(history):,}; symbols: {history['symbol'].nunique():,}.")
    except Exception as exc:
        st.error(f"Could not complete analysis: {exc}")
        st.info("If automatic retrieval is blocked, download NSE's 'Full Bhavcopy and Security Deliverable data' CSV from the official All Reports page and upload the CSV files here.")

if "nse_metrics" in st.session_state:
    metrics = st.session_state["nse_metrics"]
    latest_date = st.session_state["nse_latest_date"]
    gainers = st.session_state["nse_gainers"]
    losers = st.session_state["nse_losers"]
    latest = metrics[metrics["source_date"] == latest_date].copy()

    st.subheader(f"Market snapshot — {latest_date}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Securities in file", f"{latest['symbol'].nunique():,}")
    c2.metric("Advancers", f"{(latest['daily_return_pct'] > 0).sum():,}")
    c3.metric("Decliners", f"{(latest['daily_return_pct'] < 0).sum():,}")
    c4.metric("Unchanged", f"{(latest['daily_return_pct'] == 0).sum():,}")

    left, right = st.columns(2)
    with left:
        st.markdown("#### Top gainers (descriptive, not recommendations)")
        st.dataframe(gainers, use_container_width=True, hide_index=True)
    with right:
        st.markdown("#### Top losers (descriptive, not recommendations)")
        st.dataframe(losers, use_container_width=True, hide_index=True)

    st.subheader("Next-session research watchlist")
    st.caption("Descriptive candidates for further study based on the latest session. These are not forecasts or buy/sell recommendations. Research score is a transparent sorting aid, not a probability of success.")
    bullish_watch, bearish_watch = build_research_watchlist(metrics, latest_date)
    watch_left, watch_right = st.columns(2)
    with watch_left:
        st.markdown("#### Bullish-pattern candidates")
        if bullish_watch.empty:
            st.info("No bullish-pattern candidates met the screening conditions in this dataset.")
        else:
            st.dataframe(bullish_watch, use_container_width=True, hide_index=True)
    with watch_right:
        st.markdown("#### Bearish-pattern candidates")
        if bearish_watch.empty:
            st.info("No bearish-pattern candidates met the screening conditions in this dataset.")
        else:
            st.dataframe(bearish_watch, use_container_width=True, hide_index=True)
    st.caption("The historical frequency is calculated from earlier sessions for the same symbol. A small sample is unreliable; missing volume or delivery data reduces the score. Check company announcements and broader market conditions separately.")

    st.subheader("Historical gainer–loser cohort study")
    st.write("Compares earlier sessions with moves of at least 2% against the next available session for each symbol. Elevated volume is applied when enough valid volume observations exist; otherwise the app reports the broader price-move cohort so the study does not silently return an empty result.")
    a, b = st.columns(2)
    for col, direction in ((a, "Gainer"), (b, "Loser")):
        stats = historical_cohort_stats(metrics, direction, len(gainers if direction == "Gainer" else losers))
        with col:
            st.markdown(f"**Historical {direction.lower()} cohort**")
            if stats["historical_examples"] == 0:
                st.info("Not enough matching historical examples in the downloaded data.")
            else:
                st.metric("Historical examples", f"{stats['historical_examples']:,}")
                st.metric("Same-direction next-session frequency", f"{stats['continuation_pct']:.1f}%")
                st.metric("Average next-session return", f"{stats['mean_next_return_pct']:+.2f}%")
                st.caption(f"Median next-session return: {stats['median_next_return_pct']:+.2f}%. Volume filter used: {'Yes' if stats.get('volume_filter_used') else 'No / insufficient volume history'}")

    st.subheader("Technical research scanner — SNR, FVG, SMC & Order Flow")
    st.caption("Daily-bar context for further study. SNR uses prior 20-session highs/lows; FVG uses a three-candle gap test; SMC flags a close beyond the prior 10-session range. True volume-profile POC/order flow requires intraday trade or volume-at-price data, so this screen shows a clearly labelled 20-session typical-price × volume proxy instead.")
    tech = build_technical_watch(metrics, latest_date)
    if tech.empty:
        st.info("No technical rows are available for the latest session.")
    else:
        t1, t2, t3, t4 = st.tabs(["SNR levels", "FVG", "SMC structure", "Order Flow / POC proxy"])
        with t1:
            st.dataframe(tech[["Symbol", "Close", "SNR support (20D)", "SNR resistance (20D)", "Distance to support %", "Distance to resistance %"]], use_container_width=True, hide_index=True)
        with t2:
            st.dataframe(tech[tech["FVG context"] != "None detected"][["Symbol", "Close", "FVG context"]], use_container_width=True, hide_index=True)
        with t3:
            st.dataframe(tech[tech["SMC structure"] != "No 10-session break"][["Symbol", "Close", "SMC structure"]], use_container_width=True, hide_index=True)
        with t4:
            st.dataframe(tech[["Symbol", "Close", "Orderflow POC proxy (20D)", "Close vs POC proxy %", "Volume / 20D avg"]], use_container_width=True, hide_index=True)
        st.download_button("Download technical research scan CSV", tech.to_csv(index=False).encode("utf-8"), file_name="nse_technical_research_scan.csv", mime="text/csv")

    st.subheader("Data quality and coverage")
    sessions = metrics["source_date"].nunique()
    st.write(f"Verified trading sessions in dataset: **{sessions}**. For a meaningful 20-session volume baseline and a more stable historical cohort study, collect at least 60–120 trading sessions. FVG/SMC/SNR flags from daily bars are simplified context, not intraday execution signals. A small sample can produce unstable results.")
    st.dataframe(st.session_state.get("nse_log", pd.DataFrame()), use_container_width=True, hide_index=True)
    st.download_button("Download analysed history as CSV", metrics.to_csv(index=False).encode("utf-8"), file_name="nse_historical_pattern_study.csv", mime="text/csv")
else:
    st.info("Choose automatic NSE retrieval or upload daily NSE Full Bhavcopy CSV files, then click 'Load data and analyse'.")

st.divider()
st.markdown("**Data source:** NSE India — [All Reports](https://www.nseindia.com/all-reports) and [Historical Reports](https://www.nseindia.com/static/resources/historical-reports-capital-market-daily-monthly-archives). The app uses the full bhavcopy price and delivery fields when available. Sector classification is not inferred from bhavcopy and is therefore not fabricated.")
st.caption("Limitations: NSE may block automated downloads; archive availability varies by date. This version uses the full bhavcopy CSV format. If NSE changes its schema or blocks requests, upload the official CSV manually. It does not include corporate-action adjustments or transaction costs.")
