# Tomato Smartfarm AIX-PBL

Research prototype: benchmark comparison, three research models, literature-based management support, and optional Gemini chat.

All service_use_allowed flags remain false. Research outputs are not validated real-farm yield predictions or disease diagnoses. Actual farm data is never sent to Gemini.

## Run
Python 3.12: pip install -r requirements.txt, then streamlit run app.py.

## Streamlit Community Cloud
Repository: Kchanhyuk/tomato-smartfarm-pbl; branch: main; main file: app.py; Python: 3.12.

Set these only in server Secrets, never in GitHub files:
```toml
GEMINI_API_KEY = "REPLACE_IN_SERVER_SECRETS_ONLY"
GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_ENABLED = true
GEMINI_FREE_TIER_CONFIRMED = true
GEMINI_SHARED_BUDGET_ENABLED = true
```
Without an API key, local consultation and research pages remain available. Existing consent, source-use and free-call restrictions apply. No automatic paid fallback.

Notebook saved outputs were removed in this deployment copy. The original research project remains untouched. Some audit tests require original private snapshots not included here. Source attribution and scope limitations are retained in the application; inclusion does not grant new licenses to third-party works.
