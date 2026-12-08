# NSE Market Pattern Research

Educational Streamlit dashboard for NSE cash-market historical research.

## Features
- Attempts to download NSE `sec_bhavdata_full_DDMMYYYY.csv` daily reports.
- Verifies the trade date contained in each report.
- Supports manual upload of multiple official Full Bhavcopy CSV files.
- Displays descriptive top gainers and losers for the latest verified session.
- Calculates volume versus prior 20-session average and delivery activity where available.
- Tests historical next-session continuation for prior sessions with >=2% moves and >=1.5x relative volume.
- Exports analysed history to CSV.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud
1. Upload `app.py`, `requirements.txt`, and `README.md` to the GitHub repository root.
2. In Streamlit Community Cloud, select the repository, branch, and `app.py` as the main file.
3. Deploy. A new GitHub commit triggers redeployment.

## Important
This is a research/learning dashboard, not investment advice. It does not issue buy/sell calls or forecast tomorrow's individual stock moves. Automatic NSE retrieval may fail due to exchange-side access controls; manual CSV upload is provided as a fallback. For robust historical tests, use at least 60-120 verified trading sessions.
