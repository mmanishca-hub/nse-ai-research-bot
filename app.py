import io, time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
URLS = [
    "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
           "Accept": "text/csv,*/*", "Referer": "https://www.niftyindices.com/"}

st.set_page_config(page_title="NSE 500 Opening Breakout Scanner", page_icon="📊", layout="wide")
st.title("NSE 500 — 54-Week High/Low + First 5-Minute Scanner")
st.caption("Educational market-data research • Confirmed opening-candle checks • Transparent data coverage")
st.warning("This is an educational research tool, not a recommendation or prediction. Signals can fail; data may be delayed or incomplete.")

@st.cache_data(ttl=86400, show_spinner=False)
def get_universe():
    failures = []
    for url in URLS:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            r.raise_for_status()
            f = pd.read_csv(io.BytesIO(r.content))
            cols = {str(c).strip().lower(): c for c in f.columns}
            sym = cols.get("symbol")
            name = cols.get("company name") or cols.get("companyname")
            if not sym:
                raise ValueError("CSV has no Symbol column")
            out = pd.DataFrame({"Symbol": f[sym].astype(str).str.strip().str.upper(),
                                "Company": f[name].astype(str).str.strip() if name else ""})
            out = out[out.Symbol.str.match(r"^[A-Z0-9&.-]+$", na=False)].drop_duplicates("Symbol")
            if len(out) < 400:
                raise ValueError(f"Only {len(out)} constituents returned")
            return out.reset_index(drop=True), url
        except Exception as e:
            failures.append(f"{url}: {e}")
    raise RuntimeError("Official Nifty 500 constituent CSV unavailable. " + " | ".join(failures))

@st.cache_data(ttl=300, show_spinner=False)
def download_batch(symbols, interval, period):
    return yf.download([s + ".NS" for s in symbols], period=period, interval=interval,
                       group_by="ticker", auto_adjust=False, actions=False, threads=True,
                       progress=False, prepost=False, timeout=25, multi_level_index=True)

def ticker_frame(batch, ticker):
    if batch is None or batch.empty:
        return pd.DataFrame()
    if not isinstance(batch.columns, pd.MultiIndex):
        return batch.copy() if len(batch.columns) and len(batch) else pd.DataFrame()
    for level in range(batch.columns.nlevels):
        vals = [str(v).upper() for v in batch.columns.get_level_values(level).unique()]
        if ticker.upper() in vals:
            try:
                z = batch.xs(ticker, axis=1, level=level, drop_level=True)
                if isinstance(z.columns, pd.MultiIndex):
                    z.columns = z.columns.get_level_values(-1)
                return z
            except Exception:
                pass
    return pd.DataFrame()

def normalize(df):
    if df.empty:
        return df
    x = df.copy()
    x.columns = [str(c).lower().replace(" ", "_") for c in x.columns]
    ix = pd.to_datetime(x.index, errors="coerce")
    valid = ~ix.isna()
    x = x.loc[valid].copy()
    ix = pd.DatetimeIndex(ix[valid])
    if ix.tz is None:
        ix = ix.tz_localize("UTC")
    x.index = ix.tz_convert(IST)
    for c in ["open", "high", "low", "close", "volume"]:
        if c in x:
            x[c] = pd.to_numeric(x[c], errors="coerce")
    return x.sort_index()

def completed_54w(daily):
    z = daily[["high", "low"]].dropna().copy()
    if z.empty:
        return None, None, 0
    z.index = z.index.tz_localize(None).normalize()
    weeks = z.resample("W-FRI", label="right", closed="right").agg({"high":"max","low":"min"}).dropna()
    today = datetime.now(IST).date()
    this_friday = (pd.Timestamp(today) + pd.offsets.Week(weekday=4)).date()
    weeks = weeks[weeks.index.date < this_friday].tail(54)
    if len(weeks) < 54:
        return None, None, len(weeks)
    return float(weeks.high.max()), float(weeks.low.min()), len(weeks)

def analyse(sym, company, d_raw, i_raw, near_pct, vol_mult, baseline_n):
    d, intr = normalize(d_raw), normalize(i_raw)
    required = {"open","high","low","close","volume"}
    if d.empty or intr.empty or not required.issubset(d.columns) or not required.issubset(intr.columns):
        return None, "Missing daily/intraday OHLCV"
    d = d.dropna(subset=["high","low","close"])
    intr = intr.dropna(subset=["open","high","low","close","volume"]).copy()
    intr["session_date"] = [t.date() for t in intr.index]
    intr["clock"] = [t.time().replace(tzinfo=None) for t in intr.index]
    firsts = intr[intr.clock == dtime(9,15)].copy()
    if firsts.empty:
        return None, "No 09:15 candle in available intraday data"
    bar = firsts.iloc[-1]
    session = firsts.index[-1].date()
    now = datetime.now(IST)
    if session == now.date() and now.time() < dtime(9,20):
        return None, "First 5-minute candle not closed yet"
    prior = d[[t.date() < session for t in d.index]]
    if prior.empty:
        return None, "Previous daily session unavailable"
    prev = prior.iloc[-1]
    pdh, pdl = float(prev.high), float(prev.low)
    h54, l54, weeks = completed_54w(d)
    if h54 is None:
        return None, f"Only {weeks}/54 completed weeks available"
    near_h = pdh >= h54 * (1 - near_pct/100)
    near_l = pdl <= l54 * (1 + near_pct/100)
    hist_open = firsts[firsts.session_date < session].tail(baseline_n)
    hv = hist_open.volume.dropna()
    avgv = float(hv.mean()) if len(hv) >= max(5, baseline_n//2) else None
    curv = float(bar.volume)
    ratio = curv/avgv if avgv and avgv > 0 else None
    vol_ok = ratio is not None and ratio >= vol_mult
    buy = near_h and float(bar.close) > pdh and vol_ok
    sell = near_l and float(bar.close) < pdl and vol_ok
    sig = "BUY breakout" if buy else "SELL breakdown" if sell else (
        "Above PDH — volume unconfirmed" if near_h and float(bar.close)>pdh else
        "Below PDL — volume unconfirmed" if near_l and float(bar.close)<pdl else "No confirmed signal")
    return {
        "Symbol":sym, "Company":company, "Session":str(session), "Previous session":str(prior.index[-1].date()),
        "54W High":h54, "54W Low":l54, "Yesterday High":pdh, "Yesterday Low":pdl,
        "Near 54W High":"Yes" if near_h else "No", "Near 54W Low":"Yes" if near_l else "No",
        "First 5m Open":float(bar.open), "First 5m High":float(bar.high), "First 5m Low":float(bar.low),
        "First 5m Close":float(bar.close), "First 5m Volume":curv,
        f"Avg 09:15 volume ({len(hv)} sessions)":avgv, "Opening volume ratio":ratio,
        "Volume confirmed":"Yes" if vol_ok else "No", "Signal":sig
    }, None

with st.sidebar:
    st.header("Scanner settings")
    near_pct = st.slider("Yesterday level proximity to 54W extreme (%)", 0.1, 5.0, 1.0, 0.1)
    vol_mult = st.slider("Opening volume multiple", 1.0, 5.0, 1.5, 0.1)
    baseline_n = st.slider("Prior 09:15 candles for volume average", 5, 40, 20)
    batch_n = st.select_slider("Batch size", options=[10,20,25,40,50], value=25)
    scope = st.radio("Universe", ["All Nifty 500", "First 100 (test)"])
    run = st.button("Run / refresh scanner", type="primary", use_container_width=True)

st.markdown("**BUY rule:** yesterday’s high is within the selected percentage of the completed 54-week high, the first 5-minute candle closes above yesterday’s high, and its volume is at least the selected multiple of the average 09:15 candle volume from prior sessions. SELL is the mirrored rule near the 54-week low.")

if run:
    try:
        universe, universe_url = get_universe()
        if scope.startswith("First"):
            universe = universe.head(100)
        symbols = universe.Symbol.tolist()
        names = dict(zip(universe.Symbol, universe.Company))
        rows, issues = [], []
        bar = st.progress(0)
        status = st.empty()
        n_batches = (len(symbols)+batch_n-1)//batch_n
        for bi, start in enumerate(range(0,len(symbols),batch_n),1):
            group = symbols[start:start+batch_n]
            status.write(f"Downloading batch {bi}/{n_batches}: {len(group)} symbols")
            daily_batch = download_batch(tuple(group), "1d", "2y")
            intra_batch = download_batch(tuple(group), "5m", "60d")
            for s in group:
                d = ticker_frame(daily_batch,s+".NS")
                i = ticker_frame(intra_batch,s+".NS")
                result, issue = analyse(s,names.get(s,""),d,i,near_pct,vol_mult,baseline_n)
                if result: rows.append(result)
                elif issue: issues.append({"Symbol":s,"Issue":issue})
            bar.progress(bi/n_batches)
            time.sleep(0.15)
        bar.empty(); status.empty()
        st.session_state.scan_df = pd.DataFrame(rows)
        st.session_state.scan_issues = pd.DataFrame(issues)
        st.session_state.scan_time = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
        st.session_state.scan_meta = {"universe_url":universe_url,"requested":len(universe)}
    except Exception as e:
        st.error(f"Scanner error: {e}")
        st.info("Check internet access and package installation. The public data provider may temporarily rate-limit requests.")

if "scan_df" in st.session_state:
    df = st.session_state.scan_df.copy()
    issues = st.session_state.scan_issues.copy()
    meta = st.session_state.scan_meta
    st.caption(f"Last scan: {st.session_state.scan_time} • Requested constituents: {meta['requested']} • Constituent source: {meta['universe_url']}")
    if df.empty:
        st.warning("No symbols passed the data checks. This does not mean there were zero signals; review Data quality.")
    else:
        sigs = df[df.Signal.isin(["BUY breakout","SELL breakdown"])]
        a,b,c,d = st.columns(4)
        a.metric("Stocks analysed",len(df))
        b.metric("Near 54W high",(df["Near 54W High"]=="Yes").sum())
        c.metric("Near 54W low",(df["Near 54W Low"]=="Yes").sum())
        d.metric("Confirmed signals",len(sigs))
        st.subheader("Confirmed first-5-minute signals")
        if sigs.empty: st.info("No stock met all selected conditions in the latest available opening session.")
        else:
            st.dataframe(sigs.sort_values("Opening volume ratio",ascending=False),use_container_width=True,hide_index=True)
            st.download_button("Download confirmed signals",sigs.to_csv(index=False).encode(), "nse500_signals.csv","text/csv")
        t1,t2,t3 = st.tabs(["All analysed stocks","54-week proximity","Data quality"])
        with t1:
            st.dataframe(df.sort_values("Opening volume ratio",ascending=False,na_position="last"),use_container_width=True,hide_index=True)
            st.download_button("Download full scan",df.to_csv(index=False).encode(),"nse500_full_scan.csv","text/csv")
        with t2:
            st.dataframe(df[(df["Near 54W High"]=="Yes")|(df["Near 54W Low"]=="Yes")],use_container_width=True,hide_index=True)
        with t3:
            st.write(f"Symbols with coverage/data issues: {len(issues)}")
            if not issues.empty:
                st.dataframe(issues,use_container_width=True,hide_index=True)
                st.download_button("Download data-quality report",issues.to_csv(index=False).encode(),"nse500_data_quality.csv","text/csv")
    st.info("Coverage: daily history is requested for 2 years to calculate 54 completed weeks. Five-minute history is requested for 60 days; opening-volume averages use only prior 09:15 candles within that available window. Public Yahoo Finance data is not exchange-grade real-time data.")
else:
    st.info("Choose scan scope and settings, then click Run / refresh scanner.")

st.divider()
st.markdown("**Method:** Current Nifty 500 constituents from Nifty Indices/NSE published CSV; OHLCV from Yahoo Finance through yfinance. Current incomplete week is excluded from 54-week extremes. Previous-day levels use the last daily session strictly before the opening-candle date. Volume is compared with prior 09:15 five-minute candles for the same stock.")
st.caption("Remaining limitations: public data can be delayed, missing, adjusted, rate-limited or unavailable for some symbols. Current constituents do not recreate historical index membership. No tick-level order flow, corporate-action reconstruction, guaranteed live alerts or guaranteed full coverage. For dependable real-time scanning, a licensed exchange data feed or broker API is required.")
