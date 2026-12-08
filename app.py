
import io, re, zipfile, time
from datetime import datetime, timezone
from urllib.parse import urlparse
import requests
import pandas as pd
import numpy as np
import streamlit as st

st.set_page_config(page_title="NSE Research Lab", page_icon="📊", layout="wide")
st.title("NSE Research Lab")
st.caption("Educational market-data analysis • NIFTY 50 + NSE 500 • Historical validation")

st.info(
    "This is an educational research tool, not a trading signal service. "
    "It does not recommend stocks to buy or sell, predict tomorrow's prices, or guarantee outcomes. "
    "Use simulated/historical analysis only."
)

REQUIRED_HINTS = {
    "symbol": ["symbol", "ticker", "security", "security name", "symbol name"],
    "date": ["date", "trade date", "timestamp", "bizdt"],
    "open": ["open", "open price", "open_price"],
    "high": ["high", "high price", "high_price"],
    "low": ["low", "low price", "low_price"],
    "close": ["close", "close price", "close_price", "last price", "ltp"],
    "prev_close": ["prev close", "previous close", "prev_close", "previous closing price"],
    "volume": ["volume", "total traded quantity", "tottrdqty", "traded qty", "quantity"],
    "delivery_qty": ["delivery quantity", "deliverable quantity", "delivery_qty", "deliv_qty"],
    "delivery_pct": ["delivery percentage", "delivery_pct", "deliv_per", "deliverable percent"],
    "sector": ["sector", "industry"],
}

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s).strip().lower()).strip()

def find_col(columns, aliases):
    ncols = {c: norm(c) for c in columns}
    for alias in aliases:
        a = norm(alias)
        for c, nc in ncols.items():
            if nc == a or a in nc:
                return c
    return None

def standardize(df, source_name):
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    mapping = {}
    for target, aliases in REQUIRED_HINTS.items():
        col = find_col(df.columns, aliases)
        if col is not None:
            mapping[col] = target
    out = df.rename(columns=mapping)
    if "symbol" not in out.columns or "close" not in out.columns:
        raise ValueError("Could not identify at least Symbol and Close columns. Check the file's headers.")
    if "date" not in out.columns:
        out["date"] = pd.NaT
    out["date"] = pd.to_datetime(out["date"], errors="coerce", dayfirst=True)
    for c in ["open","high","low","close","prev_close","volume","delivery_qty","delivery_pct"]:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c].astype(str).str.replace(",","", regex=False).str.replace("%","", regex=False), errors="coerce")
    if "prev_close" not in out.columns:
        out["prev_close"] = np.nan
    if "volume" not in out.columns:
        out["volume"] = np.nan
    if "delivery_pct" not in out.columns and {"delivery_qty","volume"}.issubset(out.columns):
        out["delivery_pct"] = np.where(out["volume"] > 0, out["delivery_qty"] / out["volume"] * 100, np.nan)
    if "sector" not in out.columns:
        out["sector"] = "Not supplied"
    out["source_file"] = source_name
    out["ingested_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out["symbol"] = out["symbol"].astype(str).str.strip().str.upper()
    out = out[out["symbol"].ne("") & out["close"].notna()]
    return out

def read_any_bytes(name, data):
    low=name.lower()
    frames=[]
    if low.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.lower().endswith((".csv",".txt")):
                    try:
                        frames.append((n, pd.read_csv(z.open(n), low_memory=False)))
                    except Exception:
                        continue
    elif low.endswith((".xlsx",".xls")):
        xls=pd.ExcelFile(io.BytesIO(data))
        for sh in xls.sheet_names:
            frames.append((f"{name}:{sh}", pd.read_excel(xls, sheet_name=sh)))
    else:
        try:
            frames.append((name,pd.read_csv(io.BytesIO(data), low_memory=False)))
        except Exception:
            frames.append((name,pd.read_csv(io.BytesIO(data), sep=None, engine="python", low_memory=False)))
    return frames

def fetch_url(url):
    p=urlparse(url)
    if p.scheme not in ("http","https") or not p.netloc:
        raise ValueError("Enter a complete http:// or https:// URL.")
    headers={"User-Agent":"Mozilla/5.0 (compatible; NSEResearchLab/1.0)","Accept":"text/csv,application/zip,application/octet-stream,*/*"}
    r=requests.get(url, headers=headers, timeout=25)
    r.raise_for_status()
    ctype=r.headers.get("content-type","").lower()
    if "text/html" in ctype and not url.lower().split("?")[0].endswith((".csv",".zip")):
        raise ValueError("This URL returned a webpage, not a data file. Open the NSE report page, download its CSV/ZIP, then upload it below.")
    name=urlparse(url).path.split("/")[-1] or "download.csv"
    if not name.lower().endswith((".csv",".zip",".xlsx",".xls",".txt")):
        name += ".csv"
    return name, r.content, r.headers.get("last-modified","Not provided"), r.url

def score_rows(df):
    x=df.copy()
    x["return_pct"]=np.where(x["prev_close"].notna() & (x["prev_close"]!=0),
                              (x["close"]/x["prev_close"]-1)*100, np.nan)
    x["range_pct"]=np.where(x.get("low",pd.Series(index=x.index,dtype=float)).notna() &
                             (x.get("low",pd.Series(index=x.index,dtype=float))!=0),
                             (x.get("high",pd.Series(index=x.index,dtype=float))-x.get("low",pd.Series(index=x.index,dtype=float)))/
                             x.get("low",pd.Series(index=x.index,dtype=float))*100, np.nan)
    x["close_position"]=np.where(x.get("high",pd.Series(index=x.index,dtype=float))>
                                  x.get("low",pd.Series(index=x.index,dtype=float)),
                                  (x["close"]-x.get("low",pd.Series(index=x.index,dtype=float)))/
                                  (x.get("high",pd.Series(index=x.index,dtype=float))-x.get("low",pd.Series(index=x.index,dtype=float))),np.nan)
    # Transparent descriptive score; not predictive.
    x["descriptive_score"]=50.0
    x["descriptive_score"] += x["return_pct"].fillna(0).clip(-5,5)*4
    x["descriptive_score"] += (x["close_position"].fillna(.5)-.5)*16
    if "delivery_pct" in x:
        x["descriptive_score"] += ((x["delivery_pct"].clip(0,100)-50)/50).fillna(0)*5
    x["descriptive_score"]=x["descriptive_score"].clip(0,100).round(1)
    x["historical_label"]=np.select([x["descriptive_score"]>=60,x["descriptive_score"]<=40],
                                    ["Bullish-like historical profile","Bearish-like historical profile"],
                                    default="Mixed / neutral historical profile")
    return x

st.sidebar.header("Data input")
url=st.sidebar.text_input("NSE downloadable report URL", placeholder="Paste a direct CSV or ZIP download link")
fetch=st.sidebar.button("Fetch URL data", use_container_width=True)
uploaded=st.sidebar.file_uploader("Or upload NSE files", type=["csv","txt","zip","xlsx","xls"], accept_multiple_files=True)
universe=st.sidebar.multiselect("Universe labels to include", ["NIFTY 50","NSE 500"], default=["NIFTY 50","NSE 500"])
st.sidebar.caption("The tool analyses only the securities present in the files you provide. It does not assume that a file contains the complete index universe.")

if "raw_frames" not in st.session_state:
    st.session_state.raw_frames=[]
if "fetch_log" not in st.session_state:
    st.session_state.fetch_log=[]

if fetch:
    if not url.strip():
        st.sidebar.error("Paste a direct downloadable report URL first.")
    else:
        try:
            name, content, modified, final_url=fetch_url(url.strip())
            parsed=read_any_bytes(name,content)
            st.session_state.raw_frames.extend(parsed)
            st.session_state.fetch_log.append({"source":final_url,"server_last_modified":modified,"retrieved_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),"status":"Downloaded"})
            st.sidebar.success(f"Downloaded {name}")
        except Exception as e:
            st.sidebar.error(str(e))

if uploaded:
    existing={n for n,_ in st.session_state.raw_frames}
    for f in uploaded:
        if f.name not in existing:
            try:
                st.session_state.raw_frames.extend(read_any_bytes(f.name,f.getvalue()))
                st.session_state.fetch_log.append({"source":f.name,"server_last_modified":"Upload metadata unavailable","retrieved_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),"status":"Uploaded"})
            except Exception as e:
                st.sidebar.error(f"{f.name}: {e}")

if st.sidebar.button("Clear loaded data", use_container_width=True):
    st.session_state.raw_frames=[]
    st.session_state.fetch_log=[]
    st.rerun()

if not st.session_state.raw_frames:
    st.markdown("### Start by providing NSE data")
    st.write("Paste a **direct CSV/ZIP download URL** or upload the NSE downloaded files. A general NSE webpage is not necessarily a downloadable dataset.")
    st.markdown("**Useful NSE source pages**")
    st.markdown("- [NSE All Reports](https://www.nseindia.com/all-reports)")
    st.markdown("- [NSE Historical Price and Volume Data](https://www.nseindia.com/market-data/historical-equity-market-data)")
    st.markdown("- [NSE Derivatives Reports](https://www.nseindia.com/all-reports-derivatives)")
    st.warning("A static NSE webpage, login-protected report, or browser-blocked endpoint may not be fetchable. Download the report from NSE and upload the CSV/ZIP instead.")
    st.stop()

normalized=[]
errors=[]
for name, frame in st.session_state.raw_frames:
    try:
        normalized.append(standardize(frame,name))
    except Exception as e:
        errors.append(f"{name}: {e}")
if errors:
    with st.expander("Files that need column mapping", expanded=True):
        for e in errors: st.write("• "+e)
if not normalized:
    st.error("No usable data was found. Please check the uploaded report headers.")
    st.stop()

data=pd.concat(normalized, ignore_index=True)
if "date" in data and data["date"].notna().any():
    data=data.sort_values(["symbol","date"])
latest_date=data["date"].max()
if pd.isna(latest_date):
    st.warning("No usable trading date was detected. Historical validation will be unavailable until date columns are mapped.")
else:
    st.caption(f"Latest date detected in supplied data: {latest_date.date()} • Rows loaded: {len(data):,} • Retrieved: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

# Basic universe classification from explicit membership if present; never infer membership from symbol names.
if "universe" in data.columns:
    data["universe"]=data["universe"].astype(str).str.upper()
elif "nifty50_member" in data.columns:
    data["universe"]=np.where(data["nifty50_member"].astype(str).str.lower().isin(["1","true","yes","y"]),"NIFTY 50","NSE 500 / other")
else:
    data["universe"]="Membership not supplied"

scored=score_rows(data)
if "universe" in scored.columns and universe:
    # Keep unknown membership visible rather than falsely claiming index membership.
    pass

st.subheader("Data quality and provenance")
q1,q2,q3,q4=st.columns(4)
q1.metric("Rows loaded",f"{len(scored):,}")
q2.metric("Unique symbols",f"{scored.symbol.nunique():,}")
q3.metric("Rows with dates",f"{scored.date.notna().sum():,}")
q4.metric("Rows with volume",f"{scored.volume.notna().sum():,}")
missing=pd.DataFrame({"Field":["Date","Open","High","Low","Close","Previous close","Volume","Delivery %","Sector"],
"Missing rows":[scored[c].isna().sum() if c in scored else len(scored) for c in ["date","open","high","low","close","prev_close","volume","delivery_pct","sector"]]})
st.dataframe(missing,use_container_width=True,hide_index=True)

st.subheader("Historical market profile explorer")
if latest_date is not pd.NaT and scored["date"].notna().any():
    dates=sorted(scored["date"].dropna().dt.date.unique())
    chosen=st.selectbox("Select a historical session to inspect",dates,index=len(dates)-1)
    day=scored[scored["date"].dt.date==chosen].copy()
else:
    day=scored.copy()
day=day.sort_values("descriptive_score",ascending=False)
bull=day[day.descriptive_score>=60].head(10)
bear=day[day.descriptive_score<=40].sort_values("descriptive_score").head(10)
left,right=st.columns(2)
with left:
    st.markdown("#### Bullish-like historical profiles")
    st.caption("Descriptive characteristics on the selected historical date; not a forecast.")
    st.dataframe(bull[["symbol","close","return_pct","volume","delivery_pct","descriptive_score","historical_label"]].rename(columns={"symbol":"Symbol","close":"Close","return_pct":"Daily change %","volume":"Volume","delivery_pct":"Delivery %","descriptive_score":"Profile score","historical_label":"Classification"}),use_container_width=True,hide_index=True)
with right:
    st.markdown("#### Bearish-like historical profiles")
    st.caption("Descriptive characteristics on the selected historical date; not a forecast.")
    st.dataframe(bear[["symbol","close","return_pct","volume","delivery_pct","descriptive_score","historical_label"]].rename(columns={"symbol":"Symbol","close":"Close","return_pct":"Daily change %","volume":"Volume","delivery_pct":"Delivery %","descriptive_score":"Profile score","historical_label":"Classification"}),use_container_width=True,hide_index=True)

st.subheader("Historical validation")
st.write("Validation checks whether the descriptive profile on one session was followed by a positive or negative return on the next available session for the same symbol. It is a historical diagnostic, not a guarantee of future performance.")
if scored["date"].notna().any() and scored["date"].nunique()>1:
    hist=scored.dropna(subset=["date","close"]).sort_values(["symbol","date"]).copy()
    hist["next_close"]=hist.groupby("symbol")["close"].shift(-1)
    hist["next_date"]=hist.groupby("symbol")["date"].shift(-1)
    hist["next_return_pct"]=(hist["next_close"]/hist["close"]-1)*100
    valid=hist.dropna(subset=["next_return_pct"])
    valid=valid[valid["next_date"]>valid["date"]]
    if len(valid):
        valid["profile"]=np.select([valid.descriptive_score>=60,valid.descriptive_score<=40],["Bullish-like","Bearish-like"],default="Neutral")
        valid["direction_correct"]=np.where(valid.profile=="Bullish-like",valid.next_return_pct>0,
                                      np.where(valid.profile=="Bearish-like",valid.next_return_pct<0,np.nan))
        active=valid[valid.profile!="Neutral"].copy()
        if len(active):
            accuracy=float(active.direction_correct.astype(float).mean()*100)
            a,b,c=st.columns(3)
            a.metric("Evaluated historical observations",f"{len(active):,}")
            b.metric("Directional agreement",f"{accuracy:.1f}%")
            c.metric("Sessions covered",f"{valid.date.nunique():,}")
            st.caption("No transaction costs, survivorship-bias correction, corporate-action adjustment or out-of-sample guarantee is included. Treat this as a first-pass diagnostic.")
            st.dataframe(active[["date","symbol","profile","descriptive_score","next_date","next_return_pct","direction_correct"]].tail(200),use_container_width=True,hide_index=True)
        else:
            st.warning("No bullish-like or bearish-like historical observations met the profile thresholds.")
    else:
        st.warning("Not enough sequential observations per symbol to validate.")
else:
    st.warning("Upload multiple dated sessions for each symbol to calculate historical validation. One-day bhavcopy data cannot establish predictive accuracy.")

st.subheader("Source and retrieval log")
if st.session_state.fetch_log:
    st.dataframe(pd.DataFrame(st.session_state.fetch_log),use_container_width=True,hide_index=True)
else:
    st.write("No URL retrieval log yet; uploaded file names and ingestion timestamps are recorded in each row.")
st.subheader("Full analysis table")
st.dataframe(scored.sort_values(["date","descriptive_score"],ascending=[False,False]),use_container_width=True,hide_index=True)
csv=scored.to_csv(index=False).encode("utf-8")
st.download_button("Download analysed data (CSV)",csv,"nse_research_analysis.csv","text/csv")
