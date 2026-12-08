# NSE Research Lab — deployment package

This is a Streamlit educational research dashboard for NSE data files.

## What it does
- Accepts a direct downloadable CSV/ZIP/XLS/XLSX URL or uploaded NSE reports.
- Reads common CSV/ZIP/Excel formats and attempts to identify common NSE column names.
- Records source filename/URL, retrieval timestamp, and server Last-Modified metadata when available.
- Displays data-quality gaps and descriptive historical profiles.
- Runs a basic historical directional-agreement diagnostic when multiple dated sessions are supplied.
- Supports a combined NIFTY 50 + NSE 500 workflow, but it does not invent index membership. Include membership fields in your data if you want precise classification.

## Important limitations
- This is not a predictive AI model and does not recommend securities to buy or sell.
- The profile score is a transparent descriptive heuristic, not a trained model or validated forecast.
- It does not guarantee tomorrow's direction.
- NSE may block automated downloads, require cookies, change report formats, or serve HTML pages instead of direct files. In that case download the CSV/ZIP from NSE and upload it.
- The dashboard does not assume that an uploaded file contains all NIFTY 50/NSE 500 constituents.
- Historical validation is a simple first-pass check. It does not adjust for transaction costs, corporate actions, survivorship bias, or out-of-sample model selection.

## Run locally
1. Install Python 3.10+.
2. Open a terminal in this folder.
3. Run:
   ```bash
   pip install -r requirements.txt
   streamlit run app.py
   ```
4. Open the local address printed by Streamlit, usually http://localhost:8501.

## Deploy as a website
1. Create a private GitHub repository and upload `app.py` and `requirements.txt`.
2. In Streamlit Community Cloud, create an app from that repository and select `app.py`.
3. Deploy. Streamlit will provide a web URL.
4. Do not upload private credentials or sensitive files to a public repository.

## Recommended NSE input reports
- CM-UDiFF Common Bhavcopy Final (ZIP): daily price and volume data.
- Full Bhavcopy and Security Deliverable data: price/volume and deliverable fields where provided.
- Security-wise Delivery Positions: delivery details if available as a separate report.
- F&O bhavcopy/reports: optional derivatives context; not available for every security.

Use official NSE pages to obtain the reports:
- https://www.nseindia.com/all-reports
- https://www.nseindia.com/market-data/historical-equity-market-data
- https://www.nseindia.com/all-reports-derivatives

Always check the report date and actual headers. NSE report layouts can change.
