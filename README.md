# GBP Bulk Upload Tool

A Streamlit Cloud application for bulk creation, update, and management of Google Business Profile (GBP) listings across multiple client accounts. Built for ecommerce-focused digital agencies.

## Features

- **File Upload** — Drag-and-drop CSV/XLSX with messy, inconsistent client data
- **AI Transformation** — BiFrost / Pattern AI Agent integration for intelligent data normalization
- **Manual Column Mapping** — Fallback UI for mapping raw columns to GBP fields
- **Validation Engine** — Pydantic-based validation with phone, address, category, and URL checks
- **Category Matching** — Fuzzy search against Google's GBP category taxonomy
- **Multi-Account Support** — Agency model with OAuth2 for managing multiple client accounts
- **Batch Push** — Rate-limited batch create/update to GBP API with progress tracking
- **Photo Validation** — URL reachability, dimensions, and format checks
- **Template Generator** — Downloadable CSV/XLSX templates with example data and hints
- **Audit Logging** — Downloadable JSON/CSV logs of all API operations

## Quick Start

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Configuration

### Google OAuth2 (required for GBP API access)

Create `.streamlit/secrets.toml`:

```toml
[google_oauth]
client_id = "YOUR_CLIENT_ID"
client_secret = "YOUR_CLIENT_SECRET"
redirect_uri = "https://your-app.streamlit.app/"
```

### Google Cloud APIs to Enable

- Business Profile APIs (v1)
- Google Address Validation API
- Maps JavaScript API (for category search)

### BiFrost AI (optional)

Configure on the Authentication page in the app, or set in secrets:

```toml
[bifrost]
api_key = "YOUR_BIFROST_API_KEY"
endpoint_url = "https://api.bifrost.example.com/transform"
```

## Project Structure

```
├── app.py                        # Main Streamlit entry point
├── pages/
│   ├── 1_Authentication.py       # OAuth2 flow & account selection
│   ├── 2_Upload_Transform.py     # File upload & AI/manual transformation
│   ├── 3_Validate_Review.py      # Validation dashboard & inline editing
│   └── 4_Push_to_GBP.py         # Batch push with progress tracking
├── core/
│   ├── auth.py                   # OAuth2 token management
│   ├── gbp_client.py             # GBP API wrapper (CRUD, batch, rate limiting)
│   ├── transformer.py            # BiFrost integration + manual mapping
│   ├── validator.py              # Pydantic models & validation engine
│   ├── categories.py             # Category taxonomy & fuzzy matching
│   └── photo_handler.py          # Photo URL validation & upload
├── utils/
│   ├── data_utils.py             # CSV/XLSX parsing & DataFrame helpers
│   ├── phone_utils.py            # Phone parsing & E.164 formatting
│   ├── address_utils.py          # Address splitting & validation
│   └── template_gen.py           # CSV/XLSX template generation
├── .streamlit/config.toml        # Streamlit theme & settings
├── requirements.txt
└── README.md
```

## Workflow

1. **Authenticate** — Connect Google account with GBP manager access
2. **Upload & Transform** — Upload client file, transform via AI or manual mapping
3. **Validate & Review** — Review validation results, fix errors inline
4. **Push to GBP** — Batch push validated listings with real-time progress

## Deployment

Deploy to Streamlit Cloud:

1. Push this repo to GitHub
2. Connect to [Streamlit Cloud](https://streamlit.io/cloud)
3. Set secrets in the Streamlit Cloud dashboard
4. App auto-deploys from the main branch
