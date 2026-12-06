# SmartMart AI — Supermarket Decision Intelligence & Multi-Tenant Analytics Platform

SmartMart AI (v3.0.0 — Portable Enterprise Edition) is a full-stack retail analytics, inventory intelligence, and machine learning platform built with **FastAPI**, **React 19**, **PostgreSQL (Supabase) / SQLite**, and **5 automated ML engines**. It adapts to any uploaded supermarket CSV dataset via regex-based schema mapping, isolates every registered user's store data in a multi-tenant architecture, and embeds **SmartBot v2**, a data-aware conversational assistant that answers store queries with live SQL metrics and in-chat charts.

---

## Table of Contents

1. [System Design & Architecture Diagram](#system-design--architecture-diagram)
2. [Complete Technology Stack & Why Each Is Used](#complete-technology-stack--why-each-is-used)
3. [Every Feature Explained: Purpose, Mechanics & Exact Math](#every-feature-explained-purpose-mechanics--exact-math)
   - [1. Multi-Tenant Authentication, Security & Google OAuth 2.0](#1-multi-tenant-authentication-security--google-oauth-20)
   - [2. Home Landing Portal & Feature Spotlight](#2-home-landing-portal--feature-spotlight)
   - [3. Universal CSV Data Setup, Auto-Mapping & Entity Synthesis](#3-universal-csv-data-setup-auto-mapping--entity-synthesis)
   - [4. Executive AI Dashboard](#4-executive-ai-dashboard)
   - [5. Inventory Management (Low Stock, Perishable Expiry & Dead Stock / Slow-Mover Handling)](#5-inventory-management-low-stock-perishable-expiry--dead-stock--slow-mover-handling)
   - [6. Sales Insights & Transaction Analytics](#6-sales-insights--transaction-analytics)
   - [7. Sales Heatmap, Payment Breakdown & Category Profit Margins](#7-sales-heatmap-payment-breakdown--category-profit-margins)
   - [8. Customer Analytics, RFM Segmentation, Demographics & Retention](#8-customer-analytics-rfm-segmentation-demographics--retention)
   - [9. Supplier & Logistics Hub](#9-supplier--logistics-hub)
   - [10. Machine Learning Demand Forecasting](#10-machine-learning-demand-forecasting)
   - [11. AI Product Recommendations (Market Basket Analysis)](#11-ai-product-recommendations-market-basket-analysis)
   - [12. Dynamic AI Pricing & Dead-Stock Clearance Engine](#12-dynamic-ai-pricing--dead-stock-clearance-engine)
   - [13. Anomaly & Fraud Detection](#13-anomaly--fraud-detection)
   - [14. SmartBot v2 — Conversational AI Store Copilot](#14-smartbot-v2--conversational-ai-store-copilot)
   - [15. Dynamic Feature Flags, Source Inspector & Glassmorphic UI System](#15-dynamic-feature-flags-source-inspector--glassmorphic-ui-system)
4. [Algorithms Deep-Dive: What They Do & Why They Were Chosen](#algorithms-deep-dive-what-they-do--why-they-were-chosen)
5. [Database Schema & Multi-Tenant Isolation](#database-schema--multi-tenant-isolation)
6. [REST API Reference](#rest-api-reference)
7. [Project Structure](#project-structure)
8. [Local Setup & Deployment Guide](#local-setup--deployment-guide)
9. [Environment Variables Reference](#environment-variables-reference)
10. [Automated Testing](#automated-testing)

---

## System Design & Architecture Diagram

SmartMart AI follows a decoupled multi-tenant client-server architecture with dual database persistence, isolated per-user ML artifact storage, and external OAuth/Email integrations.

```mermaid
flowchart TB
    subgraph Client["Frontend SPA (React 19 + Vite 8 + Recharts — Vercel)"]
        UI["12 Modular Panels\n(Home, Data Setup, Dashboard, Inventory, Sales,\nCustomers, Suppliers, Forecast, MBA, Pricing, Heatmap, Anomalies)"]
        AuthUI["AuthModal & AuthContext\n(Login, Register, Google OAuth, Linking,\nProfile, Password Reset)"]
        SharedUI["Global Utilities\n(Sidebar Feature Locks, SourceButton,\nThemeDialog, ChatBot, ErrorBoundary)"]
        APIClient["services/api.js\n(45s Timeout AbortController,\nBearer Session / X-Guest-ID Headers)"]
    end

    subgraph External["External Services"]
        Google["Google OAuth 2.0 + OIDC\n(accounts.google.com / oauth2.googleapis.com)"]
        EmailSvc["Email Delivery (Optional)\n(Resend API / SMTP TLS)"]
    end

    subgraph Backend["Backend API Server (FastAPI + Uvicorn — Render)"]
        Middleware["CORSMiddleware + Health Check (/api/health)"]
        AuthDep["auth.py Dependency\n(SHA-256 Token Lookup, GuestUser, Gmail Canonicalizer)"]

        subgraph Routers["Modular REST Routers (/api/*)"]
            RAuth["/api/auth/*\n(PKCE OAuth, Register, Login,\nRate Limiter, Account Linking, Reset)"]
            RUpload["/api/upload/*\n(Preview, Import, Entity Synthesis,\nDemo Seed, Reset, Sample CSVs)"]
            RCore["/api/inventory, /api/sales,\n/api/customers, /api/suppliers"]
            RML["/api/forecast, /api/recommendations,\n/api/anomalies, /api/pricing, /api/ml/retrain"]
            RBot["/api/chat\n(SmartBot v2 NLP + scope_sql Isolation)"]
        end

        UploadHandler["upload_handler.py\n(Regex Fuzzy Column Mapper,\nCurrency Cleaner, Feature Flag Calculator)"]
    end

    subgraph ML["Machine Learning Pipeline (project/ml_models/)"]
        Orchestrator["train_all.py --user-id <uid>"]
        DataLoader["data_loader.py\n(PG -> SQLite -> CSV Fallback)"]
        M1["demand_forecast.py\n(Holt-Winters -> SARIMAX -> Seasonal Naive)"]
        M2["customer_segmentation.py\n(RFM + StandardScaler + K-Means)"]
        M3["recommender.py\n(Apriori Itemset Mining)"]
        M4["anomaly_detection.py\n(7d Rolling + Isolation Forest)"]
        M5["dynamic_pricing.py\n(Velocity + Coverage + Expiry Rules)"]
        JoblibStore[("Per-User Model Store\nml_models/saved/<user_id>/*.joblib")]
    end

    subgraph Storage["Persistence Layer"]
        PrimaryDB[("Primary Relational DB\nSupabase PostgreSQL (PgBouncer NullPool)\nor SQLite (WAL Mode)")]
        StateDB[("Upload State Store\nupload_state.db (SQLite)\npending_uploads + per-user app_state")]
    end

    UI --> APIClient
    AuthUI --> APIClient
    SharedUI --> APIClient
    APIClient -- "HTTPS REST + Bearer Token" --> Middleware
    Middleware --> AuthDep --> Routers

    AuthUI -- "OAuth 2.0 Authorization Code + PKCE" --> Google
    RAuth -- "Code Exchange + JWKS/TokenInfo Verify" --> Google
    RAuth -- "Password Reset Link" --> EmailSvc

    RUpload --> UploadHandler
    RUpload -- "Subprocess Train" --> Orchestrator
    RML -- "Reads Artifacts / Retrain" --> JoblibStore
    Orchestrator --> DataLoader --> PrimaryDB
    Orchestrator --> M1 & M2 & M3 & M4 & M5 --> JoblibStore

    RAuth & RCore & RBot & RUpload -- "SQLAlchemy ORM / Parameterized SQL\nScoped by user_id" --> PrimaryDB
    RUpload & RAuth -- "Feature Flags & Mapping Metadata" --> StateDB
```

### End-to-End Request & Data Flow

```
1. Visitor opens app  ──▶ Assigned ephemeral guest ID (X-Guest-ID) OR signs in via Email / Google PKCE.
2. Empty initial state ─▶ Dashboard starts clean (has_data: false); locked modules show required CSV columns on hover.
3. Data ingestion     ──▶ User clicks "Generate Demo Data" OR uploads custom CSVs in Data Setup.
4. Schema mapping     ──▶ upload_handler.py auto-matches columns via regex, strips currency symbols, synthesizes missing entities.
5. Atomic DB write    ──▶ Scoped strictly to user_id with composite primary keys (user_id, entity_id).
6. Auto ML training   ──▶ When sales >= 10 rows, train_all.py runs in subprocess and writes 5 .joblib artifacts under saved/<user_id>/.
7. Live intelligence  ──▶ All 11 analytics panels + SmartBot v2 query user-isolated tables and per-user .joblib models.
```

---

## Complete Technology Stack & Why Each Is Used

### Frontend Stack (`project/frontend`)
| Technology | Version | Purpose & Why It Is Used |
|---|---|---|
| **React** | `^19.1.0` | Component-based SPA framework managing complex multi-panel state, React Contexts (`AuthContext`, `ColumnMappingContext`), and error boundaries. |
| **Vite** | `^8.0.4` | Next-generation ES module bundler and dev server providing instant HMR locally and optimized static bundles (`dist/`) for Vercel. |
| **@vitejs/plugin-react** | `^6.0.1` | Official Vite plugin enabling Fast Refresh and JSX compilation. |
| **Recharts** | `^3.8.1` | Declarative React charting library built on SVG; renders area/line revenue trajectories, category bar/pie charts, RFM scatter plots, forecast charts, and in-chat mini visualizations. |
| **CSS3 (Custom Glassmorphic Design System)** | Native | Custom dark theme (`index.css`) with CSS variables, backdrop blur glass panels, responsive grids, animated loaders, and zero third-party UI CSS overhead. |
| **Fetch API + AbortController** | Native | Lightweight HTTP client (`services/api.js`) with 45-second timeout protection (accommodating cloud cold starts), content-type validation, and automatic auth/guest header injection. |

### Backend Stack (`project/backend`)
| Technology | Version | Purpose & Why It Is Used |
|---|---|---|
| **Python** | `3.10+` | Unified runtime sharing code cleanly between FastAPI endpoints, Pandas ETL pipelines, and Scikit-learn/Statsmodels ML scripts. |
| **FastAPI** | `>=0.115.0` | High-performance ASGI web framework with automatic Pydantic request validation, dependency injection (`Depends(get_db)`, `get_current_user`), and built-in OpenAPI/Swagger docs. |
| **Uvicorn (`[standard]`)** | `>=0.32.0` | Lightning-fast ASGI server running FastAPI in production on Render and locally with hot reload. |
| **SQLAlchemy** | `>=2.0.0` | ORM and dialect-agnostic SQL toolkit supporting both PostgreSQL (Supabase) and SQLite seamlessly, with parameterized queries (`text(...)`) preventing SQL injection. |
| **psycopg (`[binary]`) & psycopg2-binary** | `>=3.1.0` / `>=2.9.9` | PostgreSQL drivers. `psycopg` v3 is preferred for Supabase PgBouncer Transaction Pooler (port `6543`) because it supports `prepare_threshold=None` alongside `NullPool`. |
| **python-multipart** | `>=0.0.9` | Enables FastAPI `UploadFile` and `Form(...)` parsing for CSV file uploads. |
| **python-dotenv** | `>=1.0.0` | Loads environment configuration (`DATABASE_URL`, Google OAuth keys, SMTP/Resend secrets) from `.env`. |
| **google-auth** | `>=2.20.0` | Cryptographically verifies Google OIDC ID tokens (`verify_oauth2_token`) against Google's public certificates, issuer, audience, expiry, and clock skew. |
| **httpx & requests** | `>=0.25.0` / `>=2.30.0` | Async HTTP client for Google OAuth code-to-token exchange and Resend API delivery, plus transport session for `google-auth`. |
| **pytest & pytest-asyncio** | `>=8.0.0` / `>=0.23.0` | Automated unit and integration testing framework validating OAuth PKCE, canonical Gmail uniqueness, multi-tenant isolation, and auth edge cases. |

### Machine Learning & Data Processing Stack (`project/ml_models` & `project/data`)
| Technology | Version | Purpose & Why It Is Used |
|---|---|---|
| **Pandas** | `>=2.0.0` | Vectorized CSV parsing, currency/date cleaning, entity extraction, time-series reindexing, and RFM group aggregations. |
| **NumPy** | `>=1.24.0` | Numerical array computation, clamping negative forecasts (`np.maximum`), variance calculation, and `NaN` sanitization. |
| **scikit-learn** | `>=1.3.0` | Powers `StandardScaler` + `KMeans` customer clustering and `IsolationForest` daily sales anomaly detection. |
| **statsmodels** | `>=0.14.0` | Statistical time-series modeling via `ExponentialSmoothing` (Holt-Winters) and `SARIMAX` for 30-day category demand forecasts. |
| **joblib** | `>=1.3.0` | Fast binary serialization (`.joblib`) persisting trained per-user ML models and precomputed results on disk for sub-millisecond API inference. |

### Infrastructure & Deployment
| Platform / Component | Purpose |
|---|---|
| **Vercel** (`project/frontend/vercel.json`) | Hosts the static Vite/React SPA with SPA routing rewrites (`/(.*) -> /index.html`). |
| **Render** (`render.yaml`) | Builds Python backend (`pip install -r backend/requirements.txt && python ml_models/train_all.py`) and serves Uvicorn on `$PORT`. |
| **Supabase PostgreSQL / SQLite WAL** | Cloud multi-tenant PostgreSQL database (via Transaction Pooler) in production; automatic fallback to local SQLite (`PRAGMA journal_mode=WAL`) when `DATABASE_URL` is unset. |

---

## Every Feature Explained: Purpose, Mechanics & Exact Math

### 1. Multi-Tenant Authentication, Security & Google OAuth 2.0

- **Use & Why Needed:** Protects each store's proprietary sales, supplier, and customer data in complete isolation (`user_id` scoping across every table and ML model directory) while allowing frictionless sign-up via either Email/Password or Google.
- **How It Works:**
  - **Guest Isolation:** Unauthenticated visitors receive a client-generated `guest_<id>` identifier (`X-Guest-ID` / `Bearer guest_...`) so they can explore or upload data without colliding with registered accounts.
  - **Canonical Gmail Uniqueness (`auth.py` -> `normalize_email`):** Enforces strictly **one account per Gmail identity**. For `gmail.com` and `googlemail.com`, strips `+aliases` and removes all `.` characters in the local part (e.g., `John.Doe+store@googlemail.com` $\rightarrow$ `johndoe@gmail.com`).
  - **Email & Password Auth (`/api/auth/register`, `/api/auth/login`):**
    - Validates RFC-style email syntax ($\le 254$ chars, valid domain/TLD), non-empty password ($6\text{--}128$ chars, cannot equal email), and display name.
    - Hashes passwords with **PBKDF2-HMAC-SHA256** (`120,000` iterations, unique 128-bit random salt per user) and verifies via constant-time `hmac.compare_digest` to prevent timing side-channel attacks. Legacy SHA-256 hashes are automatically upgraded to PBKDF2 on successful login.
  - **Google OAuth 2.0 Authorization Code + PKCE (RFC 7636) (`/api/auth/google/url`, `/api/auth/google/callback`):**
    - Generates a 64-byte `code_verifier`, computes $S256$ `code_challenge` = $\text{Base64URL}(\text{SHA256}(\text{verifier}))$, a single-use `state` CSRF token, and an OpenID Connect `nonce`.
    - Validates origin (`frontend_origin`) against an allowlist (`FRONTEND_URL`, `CORS_ORIGINS`, `localhost`, matching Vercel preview URLs) to prevent open-redirect attacks while supporting both local and deployed environments.
    - Exchanges the authorization `code` server-side and cryptographically verifies the Google `id_token` (signature, issuer, audience, expiry with 60s clock-skew tolerance, `nonce`, and `email_verified=True`).
    - **4-Case Account Resolution:**
      1. **Existing Google-linked `sub`:** Logs in immediately, refreshes avatar/timestamp, restores user feature flags.
      2. **New Email:** Atomically registers `User` + `OAuthAccount` (`provider_user_id = sub`).
      3. **Existing Email without Google Link:**
         - *Passwordless legacy account (`password_hash is None`):* Automatically links `OAuthAccount` and signs in.
         - *Password-protected account:* Issues a 10-minute single-use `AccountLinkingTicket` (`linking_required`) requiring explicit password verification via `POST /api/auth/google/link` to prevent account pre-hijacking.
      4. **Mismatched Google `sub`:** Rejects with `identity_mismatch` if the email is already bound to a different Google identity.
  - **Session Security & Rate Limiting:**
    - Generates 256-bit random session tokens (`secrets.token_hex(32)`), stores only their **SHA-256 hash** in `user_sessions` (30-day TTL), and cleans expired sessions.
    - Thread-safe brute-force lockout: locks after **5 failed attempts** per canonical email or **15 failed attempts** per client IP (`X-Forwarded-For` aware) for **60 seconds** (`HTTP 429`).
  - **Production Account Management:**
    - Profile name updates (`PATCH /api/auth/profile`), password change / setting a password for Google accounts (`POST /api/auth/change-password`), revoke all sessions (`POST /api/auth/logout-all`), and single-use SHA-256 hashed password reset tokens (`POST /api/auth/forgot-password` + `POST /api/auth/reset-password`, 15-minute TTL) via Resend or SMTP.

---

### 2. Home Landing Portal & Feature Spotlight

- **What This Feature Does:** Displays the live store status strip (`Products`, `Customers`, `Sales Records`, `Inventory SKUs`), an interactive 12-card **Feature Spotlight** carousel (with auto-play, pause-on-hover, previous/next arrows, `[• • •]` jump dots, and live vs. blueprint preview mockups), a 12-feature grid, a 3-step workflow guide, and quick-action CTAs (`Generate Demo Data`, `Upload Your CSV`, `Open Executive Dashboard`).
- **Use & Why Needed:** Serves as the starting entry point on every visit (`HomePage.jsx`), letting store operators immediately see whether data is active or in clean standby mode, inspect platform capabilities, and launch any module in 1 click.
- **How It Works:** Polls `/api/upload/status` for live `has_data` and `table_counts`, renders clean blueprint placeholders when `has_data` is false (so visitors never mistake empty state for live store data), and unlocks navigation to analytics panels once data is loaded.

---

### 3. Universal CSV Data Setup, Auto-Mapping & Entity Synthesis

- **Use & Why Needed:** Real-world POS systems export wildly different column names (`InvoiceNo`, `Qty`, `UnitPrice`, `MRP`, `₹1,250.00`, `(45.00)`). Requiring a rigid template would block adoption.
- **How It Works (`upload_handler.py` & `routes/upload.py`):**
  1. **CSV Preview (`/api/upload/preview`):** Stores uploaded file bytes in `upload_state.db` (`pending_uploads`, 1-hour TTL, scoped by `user_id`), parses top 100 rows for preview, and runs `detect_column_mapping` + `detect_file_type`.
  2. **Regex Fuzzy Column Matching:** Normalizes headers (`re.sub(r"[^a-z0-9]", "", col.lower())`) and matches against 20+ alias patterns per internal field across 5 entity types (`sales`, `products`, `customers`, `inventory`, `suppliers`).
  3. **Currency & Numeric Sanitization (`clean_numeric_series`):** Converts parenthesized accounting negatives `(12.34)` $\rightarrow$ `-12.34`, strips currency markers (`₹`, `$`, `€`, `£`, `Rs`, `INR`, `USD`, commas, `%`), and coerces safely.
  4. **Automatic Entity Synthesis:** If a user uploads **only `sales.csv`**, the importer automatically reverse-engineers:
     - `products` (deriving default wholesale `cost` if absent),
     - `inventory` (generating initial `current_stock`, `max_stock`, `reorder_point`, and warehouse aisle bins),
     - `suppliers` (extracting unique vendors from product brands/suppliers), and
     - `customers` (from unique `customer_id` records).
  5. **Auto-Retraining:** When imported `sales >= 10` rows for a user, automatically spawns `train_all.py --user-id <uid>` to build all 5 ML models for that account.
  6. **1-Click Built-in Demo Dataset & Sample Downloads:** Loads the 5 Indian retail CSVs (`project/data/*.csv`) into the user's isolated space or lets users inspect/download raw sample CSVs (`SampleDataModal.jsx`).

---

### 4. Executive AI Dashboard

- **What This Feature Does:** Renders 6 store-wide KPI cards (`Total Revenue`, `Total Profit` with margin %, `Customers`, `Transactions` with basket count & average basket value, `Low Stock Alerts`, and `Top Category`), a **60-Day Daily Revenue Area Sparkline**, a **Monthly Revenue Bar Chart** with interactive hover highlights, a **Top 10 Products** leaderboard table, and a **Low Stock Alerts** grid (up to 12 urgent SKUs showing current stock vs. reorder point and dynamic CSV column explanations).
- **Use & Why Needed:** Gives store leadership an instant real-time financial and operational health snapshot on a single screen without digging through individual operational tabs.
- **Exact Math & Basis (`DashboardOverview.jsx` & `routes/ml.py` -> `/api/dashboard/summary`):**
  - **Total Revenue:** $\sum \text{sales.total price}$
  - **Total Wholesale Cost:** $\sum (\text{quantity} \times \text{COALESCE}(\text{cost},\ \text{price} \times 0.55,\ \text{unit price} \times 0.55,\ 0))$
    *(When wholesale `cost` is missing from uploaded CSVs, SmartMart assumes a 55% COGS baseline = 45% retail markup.)*
  - **Total Gross Profit:** $\text{Total Revenue} - \text{Total Cost}$
  - **Gross Profit Margin %:** $\frac{\text{Total Profit}}{\text{Total Revenue}} \times 100$
  - **Total Transactions & Baskets:** $\text{COUNT}(\text{sales})$ and $\text{COUNT}(\text{DISTINCT basket id})$
  - **Average Transaction Value (ATV):** $\text{AVG}(\text{sales.total price})$
  - **Average Basket Value (ABV):** $\frac{\text{Total Revenue}}{\text{Total Baskets}}$
  - **Low Stock Alerts:** $\text{COUNT}(*)$ where $\text{current stock} \le \text{reorder point}$
  - **Top Category:** $\arg\max_{\text{category}} \sum \text{sales.total price}$

---

### 5. Inventory Management (Low Stock, Perishable Expiry & Dead Stock / Slow-Mover Handling)

- **What This Feature Does:** Provides 4 KPI cards (`Total Products`, `Low Stock`, `Expiring Soon`, `Categories`) plus an **Add Product** modal (`+ New Product` with name, category, unit, price, wholesale cost, supplier, shelf life, initial stock, and reorder point), **Stock by Category** bar chart, **Product Distribution** donut chart, **Expiring Soon** perishable alert grid (showing days remaining or expired days), **Low Stock Alerts** cards with **1-click Restock** buttons, and a paginated **Master Product Directory** (`50` items/page) with debounced search (`300ms`), category filter dropdown, color-coded stock progress bars, `Low`/`OK` status badges, and warehouse aisle locations.
- **Use & Why Needed:** Inventory ties up working capital. Holding too little causes **stockouts** (lost revenue); holding too much or failing to rotate stock creates **spoilage** and **dead stock** (unsold capital sitting on shelves).
- **Sub-Features, Math & Decision Basis (`routes/inventory.py`, `InventoryPanel.jsx`, `dynamic_pricing.py`, `chatbot.py`):**

  1. **Stock Fill Percentage & Visual Status Color (`InventoryPanel.jsx`):**

```math
\text{Stock Fill \%} = \text{clamp}\left(\text{round}\left(\frac{\text{current stock}}{\max(1,\ \text{max stock})} \times 100\right),\ 0,\ 100\right)
```

     - **Red (Critical / Low):** `current_stock <= reorder_point`
     - **Amber (Warning Buffer):** `reorder_point < current_stock <= 1.5 * reorder_point`
     - **Green (Healthy):** `current_stock > 1.5 * reorder_point`

  2. **Low-Stock Alerts & 1-Click Restocking (`/api/inventory/low-stock`, `/api/inventory/restock/{product_id}`):**
     - **Trigger Condition:** `current_stock <= reorder_point`
     - **Deficit Basis:** $\text{Shortage} = \text{reorder point} - \text{current stock}$
     - **Restock Cap Math:** Adds `+50` units (default) capped at warehouse shelf capacity:

```math
\text{new stock} = \min(\text{max stock},\ \text{current stock} + \text{quantity})
```

       and updates `last_restock_date` to today's date.

  3. **Perishable Expiry Monitoring (`/api/inventory/expiring-soon`):**
     - **Basis:** Combines each product's `shelf_life_days` (`products` table) with its `last_restock_date` (`inventory` table).
     - **Exact Math:**

```math
\text{Days Since Restock} = \text{CurrentDate} - \text{last restock date}
```

```math
\text{Days Remaining} = \text{shelf life days} - \text{Days Since Restock}
```

     - **Filter Window:** Surfaces items where $-30 < \text{Days Remaining} \le 7$ days (in SmartBot's `expiring` query: $\le 14$ days).
     - **Classification:** Items with $\text{Days Remaining} < 0$ are flagged red as **Expired** (`-|days|d`); items $0\text{--}7$ days are flagged amber as **Expiring Soon** for immediate clearance discounting or FIFO shelf rotation.

  4. **Dead Stock, Slow-Moving & Overstocked Capital Identification (`dynamic_pricing.py` & `chatbot.py`):**
     - **Use:** Detects stagnant/slow-moving inventory ("dead stock") that sits unsold in the warehouse or risks expiring before selling through, so managers can liquidate it via clearance markdowns and free up cash flow and shelf space.
     - **How Dead Stock / Stagnant & Overstocked Inventory Is Calculated (Multi-Factor Basis):**
       1. **Average Daily Sales Velocity ($\bar{v}$):**

```math
\bar{v} = \frac{\sum \text{quantity sold}}{\max(1,\ t_{\max} - t_{\min}\ \text{in days})}
```

       2. **30-Day Recent Velocity ($Q_{30}$):** Sum of units sold in the latest 30-day window ($t \ge t_{\max} - 30\text{ days}$).
       3. **Days of Stock Coverage (Run-Out / Stagnation Horizon):**

```math
\text{Days of Stock} = \begin{cases} \dfrac{\text{current stock}}{\bar{v}}, & \text{if } \bar{v} > 0 \\ 999 \text{ (stagnant / zero movement)}, & \text{if } \bar{v} = 0 \end{cases}
```

       4. **Dead-Stock / Overstock Clearance Trigger Rules:**
          - **Overstocked + Slowing Demand Trigger:**

```math
\text{current stock} > 3 \times \text{reorder point} \quad \text{AND} \quad Q_{30} < 15 \times \bar{v}
```

            Calculates a progressive markdown percentage between **5% and 20%**:

```math
\text{discount} = \min\left(0.20,\ \max\left(0.05,\ \left(\frac{\text{current stock}}{\max(1,\ 3 \times \text{reorder point})} - 1\right) \times 0.10\right)\right)
```

          - **Perishable Dead-Stock Risk Trigger:**

```math
\text{shelf life days} \le 7 \quad \text{AND} \quad \text{Days of Stock} > 14
```

            Applies an immediate **15% clearance markdown** ($\text{Suggested Price} = 0.85 \times \text{current price}$) because current stock will outlast shelf life at current velocity.
          - **Slowest Sellers Ranking (`worst_sellers` in SmartBot):** Ranks SKUs ascending by $\sum \text{total price}$ and $\sum \text{quantity}$ (`ORDER BY revenue ASC`) to surface lowest-velocity products per time period.

  5. **Stock by Category & Product Catalog Creation (`/api/inventory/by-category`, `POST /api/inventory`):**
     - Aggregates `COUNT(*)`, `SUM(current_stock)`, `ROUND(AVG(current_stock), 1)`, and `low_stock_count` per category.
     - Auto-generates sequential SKU IDs (`P0001`, `P0002`, ...) and links supplier foreign keys when adding new products.

---

### 6. Sales Insights & Transaction Analytics

- **What This Feature Does:** Displays 4 KPI cards (`Total Revenue`, `Transactions`, `Avg Daily Revenue`, `Top Product`), an interactive **Revenue Trend Line Chart** with a **Daily / Monthly** view toggle, a **Best Selling Products** top-15 leaderboard (showing rank, category badge, quantity sold, and revenue), and a **Revenue by Category** donut chart.
- **Use & Why Needed:** Tracks cash flow velocity, identifies hero products driving the bulk of revenue, and breaks down department-level sales contributions.
- **Exact Math & Basis (`SalesInsightsPanel.jsx` & `routes/sales.py`):**
  - **Average Daily Revenue:** Computed as $\frac{\sum \text{daily revenue}}{\text{number of active sales days}}$.
  - **Daily & Monthly Revenue (`/api/sales/revenue`):** Groups `sales` by `SUBSTR(timestamp, 1, 10)` (day) and `SUBSTR(timestamp, 1, 7)` (month), computing `SUM(total_price)`, `COUNT(*)` transactions, and `SUM(quantity)` units.
  - **Best Sellers (`/api/sales/best-sellers`):** Ranks top 20 products descending by `SUM(total_price)` alongside `SUM(quantity)` and `COUNT(sale_id)`.
  - **Sales by Category (`/api/sales/by-category`):** Aggregates revenue, units, transaction count, and average line-item value (`AVG(total_price)`) per category.

---

### 7. Sales Heatmap, Payment Breakdown & Category Profit Margins

- **What This Feature Does:** Displays 4 KPI cards (`Total Profit`, `Overall Margin %`, `Payment Methods`, `Peak Hours` window), a **7-Day × 24-Hour Sales Volume Heatmap Grid** (with hover tooltips showing exact hour/day sales counts and a 5-step color intensity legend), a **Payment Methods** donut chart, a **Profit Margin by Category** bar chart, and a detailed category financial breakdown table.
- **Use & Why Needed:** Enables data-driven cashier shift scheduling, checkout lane planning, payment-processor fee optimization, and category P&L auditing.
- **Exact Math & Basis (`routes/sales.py` & `SalesHeatmapPanel.jsx`):**
  - **7 $\times$ 24 Hourly Footfall Heatmap (`/api/sales/hourly-heatmap`):**
    - Extracts `day_of_week` ($0\text{--}6$, Sun–Sat) and `hour` ($0\text{--}23$) dialect-safely (`EXTRACT(DOW/HOUR ...)` on PostgreSQL; `strftime('%w'/'%H', ...)` on SQLite).
    - Normalizes cell intensity as $\text{intensity} = \frac{\text{cell sales count}}{\max(\text{all cells})}$, mapping across 6 color tiers ($>0.8$, $>0.6$, $>0.4$, $>0.2$, $>0.05$, $\le 0.05$).
    - Identifies the peak 3-hour rush window centered on $\arg\max_h \sum_{\text{day}} \text{sales count}(d, h)$.
  - **Payment Method Breakdown (`/api/sales/payment-breakdown`):** Groups by `payment_method` (UPI, Credit Card, Debit Card, Cash, Digital Wallet) to report transaction count, total revenue, and average ticket size (`AVG(total_price)`).
  - **Category Profit Margin Analysis (`/api/sales/profit-margins`):**

```math
\text{Category Cost} = \sum \left(\text{quantity} \times \text{COALESCE}(\text{cost},\ \text{price} \times 0.55,\ \text{unit price} \times 0.55,\ 0)\right)
```

```math
\text{Category Profit} = \sum \text{total price} - \text{Category Cost}
```

```math
\text{Margin \%} = \frac{\text{Category Profit}}{\text{Category Revenue}} \times 100
```

---

### 8. Customer Analytics, RFM Segmentation, Demographics & Retention

- **What This Feature Does:** Displays 5 behavioral segment KPI cards (`Champions`, `Loyal`, `Potential`, `At Risk`, `Lost`), a **Customer Segments** donut chart, a 3D **RFM Scatter Plot** (X = Frequency, Y = Monetary spend, bubble size `ZAxis` = Recency, color-coded by segment), **Age Distribution** bar chart, **Membership Tiers** donut chart, **Monthly Active Customers (Retention)** line chart, a **Top Customers** directory table, **1-click Export CSV** download (`customers_export.csv`), and an **+ Add Customer** modal (first/last name, age, gender, tier, email).
- **Use & Why Needed:** Acquiring new shoppers costs more than retaining existing ones. Dividing customers into behavioral segments allows targeted loyalty rewards for VIPs and automated win-back offers before high-value shoppers churn.
- **Exact Math & Basis (`CustomerAnalyticsPanel.jsx`, `customer_segmentation.py` & `routes/customers.py`):**
  - **RFM Extraction:** Computed from `sales` using `reference_date = max(sales.date)`:
    - **Recency ($R$):** $(t_{\text{ref}} - t_{\text{last purchase}})$ in days (lower = more recent).
    - **Frequency ($F$):** $\text{COUNT}(\text{DISTINCT sale id})$ per customer.
    - **Monetary ($M$):** $\sum \text{total price}$ per customer.
  - **K-Means Behavioral Clustering:** Scales $(R, F, M)$ with `StandardScaler` ($\mu = 0, \sigma = 1$), fits `KMeans(n_clusters=min(5, n_samples), random_state=42, n_init=10)`, sorts clusters descending by average monetary value, and assigns labels: `Champions`, `Loyal Customers`, `Potential`, `At Risk`, and `Lost`.
  - **Demographic Buckets (`/api/customers/demographics`):** Groups shoppers into age cohorts (`18-24`, `25-34`, `35-44`, `45-54`, `55-64`, `65+`, `Unknown`), gender distribution, membership tier hierarchy (`Platinum`, `Gold`, `Silver`, `Bronze`), and preferred store sections.
  - **Monthly Active Customer Retention (`/api/customers/retention`):** Tracks `COUNT(DISTINCT customer_id)`, `COUNT(DISTINCT basket_id)`, and `SUM(total_price)` per calendar month.
  - **CSV Export (`/api/customers/export`):** Streams the user's isolated customer directory as `customers_export.csv`.

---

### 9. Supplier & Logistics Hub

- **What This Feature Does:** Displays 4 procurement KPI cards (`Total Suppliers`, `Avg Reliability %`, `Products Supplied`, `Avg Lead Time` in days), a horizontal **Revenue Generated by Supplier** bar chart, a **Products Supplied** bar chart per vendor, and a **Supplier Performance Scoreboard** table showing contact email, color-coded lead-time badges (`<= 3d` green, `4–5d` amber, `> 5d` red), visual reliability progress bars (`>= 90%` green, `>= 85%` amber, `< 85%` red), categories covered, revenue generated, and units sold.
- **Use & Why Needed:** Prevents single-vendor dependency, tracks delivery delays (lead time), and pairs revenue contribution with vendor reliability to strengthen contract negotiations.
- **Exact Math & Basis (`SupplierPanel.jsx` & `routes/suppliers.py`):**
  - **Normalized Reliability (`normRel`):** Accepts either `0.0–1.0` decimals or `0–100` percentages (`score > 1 ? score / 100 : score`) before computing store-wide `Avg Reliability %`.
  - **Catalog Coverage (`/api/suppliers`):** Left-joins `suppliers` with `products` on `supplier_id` to report `products_supplied`, `lead_time_days`, and `reliability_score` (ordered descending by reliability).
  - **Vendor Revenue Performance (`/api/suppliers/performance`):** 3-table join (`suppliers` $\rightarrow$ `products` $\rightarrow$ `sales`) calculating `products_supplied`, `categories_covered`, `total_revenue_generated`, and `total_units_sold` per vendor.

---

### 10. Machine Learning Demand Forecasting

- **What This Feature Does:** Lets managers switch between product categories via color-coded **Category Tabs** to view a combined **Actual vs. 30-Day Predicted Demand Line Chart** (solid cyan line for up to 90 days of historical actuals seamlessly joined to a dashed amber 30-day prediction line), a scrollable **30-Day Daily Forecast Table**, and a **Model Summary** card showing the active algorithm (`HOLT WINTERS`, `SARIMAX`, or `SEASONAL NAIVE`), forecast horizon, category count, and historical window length.
- **Use & Why Needed:** Supermarket demand fluctuates strongly by day of week (weekend grocery rushes) and overall trend. Predicting 30-day category demand lets procurement schedule replenishment before stockouts occur.
- **Exact Pipeline (`DemandForecastPanel.jsx`, `demand_forecast.py` & `routes/ml.py`):**
  1. Aggregates daily `quantity` per category and reindexes onto a continuous calendar grid (`freq="D"`), filling zero-sale gaps with `0` so time-series seasonality remains aligned.
  2. Runs a **3-tier cascading model selection strategy** for 30 future days (`steps=30`), clamping predictions at $\ge 0$:
     - **Tier 1 (Primary, $n \ge 14$ days):** `Holt-Winters Exponential Smoothing` (`trend="add"`, `seasonal="add"`, `seasonal_periods=7`, `initialization_method="estimated"`).
     - **Tier 2 (Fallback, $n \ge 14$ days):** `SARIMAX` with `order=(1, 1, 1)` and `seasonal_order=(1, 0, 1, 7)`.
     - **Tier 3 (Sparse-data Fallback):** `Seasonal Naive` repeating the last 7-day cycle plus variance-scaled Gaussian noise ($\mathcal{N}(0, 0.15 \cdot \sigma_{30d})$).

---

### 11. AI Product Recommendations (Market Basket Analysis)

- **What This Feature Does:** Displays 4 KPI cards (`Restock Suggestions`, `Price Increase` count, `Price Decrease` count, `Association Rules` count), a **Product Suggestions** list showing co-purchased items with category badges and Lift multipliers, an **Association Rules (`If Buys -> Then Buys`)** table showing Confidence % and Lift scores, and an actionable **Dynamic Pricing Suggestions** table filtering only non-`Hold` price adjustments with rationale and confidence progress bars.
- **Use & Why Needed:** Discovers hidden item affinities ("customers who buy Item A also buy Item B") to power end-cap shelf placement, cross-selling suggestions, and promotional combo bundles.
- **Exact Math & Basis (`RecommendationsPanel.jsx`, `recommender.py` & `routes/ml.py`):**
  - **3-Tier Basket Construction (`build_baskets`):** Groups line items by `basket_id` ($\ge 2$ items); if absent, falls back to `(customer_id, date)` or 15-minute checkout timestamp windows (`floor("15min")`).
  - **Dynamic Support Thresholds:**
    - Minimum item frequency: $\max(2,\ \lfloor 0.005 \times N_{\text{baskets}} \rfloor)$
    - Minimum pair frequency: $\max(1,\ \lfloor 0.0008 \times N_{\text{baskets}} \rfloor)$
    - Minimum rule confidence: $0.03$ ($3\%$)
  - **Association Metrics:**

```math
\text{Support}(A \rightarrow B) = \frac{\text{count}(A \cap B)}{N_{\text{baskets}}}
```

```math
\text{Confidence}(A \rightarrow B) = \frac{\text{count}(A \cap B)}{\text{count}(A)}
```

```math
\text{Lift}(A \rightarrow B) = \frac{\text{Confidence}(A \rightarrow B)}{\text{count}(B) / N_{\text{baskets}}}
```

  - Rules are sorted descending by **Lift** (values $> 1.0$ confirm positive co-purchase affinity beyond random chance).

---

### 12. Dynamic AI Pricing & Dead-Stock Clearance Engine

- **What This Feature Does:** Displays 4 KPI cards (`Price Increases`, `Price Decreases`, `Hold / No Change`, `Avg Change %`), a **Price Change Distribution** bar chart bucketing SKUs into 7 percentage-delta ranges (`< -10%`, `-10% to -5%`, `-5% to 0%`, `0%`, `0% to +5%`, `+5% to +10%`, `> +10%`), interactive filter tabs (`All`, `Increase`, `Decrease`, `Hold`), and an **Algorithmic Pricing Workbench** table showing current price, suggested price, % delta badge, action tag, plain-English reason, stock count, days of stock left, and confidence bar.
- **Use & Why Needed:** Static pricing leaves margin on the table during high-demand/low-stock shortages and lets overstocked/perishable goods turn into dead stock.
- **Exact Decision Rules & Math (`DynamicPricingPanel.jsx` & `dynamic_pricing.py`):**
  - Computes 30-day recent demand ($Q_{30}$), historical average daily velocity ($\bar{v}$), and `days_remaining = current_stock / avg_daily`:
    1. **Scarcity Markup (`Increase`, +5% to +15%, confidence `0.80`):**
       When $\text{stock} \le \text{reorder point}$ and $Q_{30} > 20 \cdot \bar{v}$:

```math
\text{increase} = \min\left(0.15,\ \max\left(0.05,\ 1 - \frac{\text{stock}}{\max(1,\ \text{reorder point})}\right)\right)
```
    2. **Stockout-Imminent Premium (`Increase`, +12%, confidence `0.85`):**
       When $\text{days remaining} < 7$ and $Q_{30} > 25 \cdot \bar{v}$ $\implies$ $\text{price} \times 1.12$.
    3. **Dead-Stock / Overstock Clearance (`Decrease`, -5% to -20%, confidence `0.75`):**
       When $\text{stock} > 3 \cdot \text{reorder point}$ and $Q_{30} < 15 \cdot \bar{v}$:

```math
\text{decrease} = \min\left(0.20,\ \max\left(0.05,\ \left(\frac{\text{stock}}{\max(1,\ 3 \cdot \text{reorder point})} - 1\right) \times 0.10\right)\right)
```
    4. **Perishable Expiry Clearance (`Decrease`, -15%, confidence `0.70`):**
       When $\text{shelf life days} \le 7$ and $\text{days remaining} > 14$ $\implies$ $\text{price} \times 0.85$.
    5. **Equilibrium (`Hold`, 0%, confidence `0.50`):** Otherwise holds current price.
  - Suggestions are sorted by $|\text{price change pct}|$ descending.

---

### 13. Anomaly & Fraud Detection

- **What This Feature Does:** Displays 4 KPI cards (`Total Anomalies`, `Sales Spikes`, `Sales Drops`, active `Model`), a **Sales Timeline with Detected Anomalies** line chart highlighting outlier days with red dots (`ReferenceDot`) across the last 60 days, and an **Anomaly Details** forensic audit table listing date, Spike/Drop badge, High/Medium severity badge, actual sales, 7-day rolling average, signed rupee deviation, and transaction count.
- **Use & Why Needed:** Catches POS register crashes, power/network outages (sudden drops), cashier scanning errors, bulk wholesale sweeps, or viral surges (sudden spikes) that distort averages.
- **Exact Math & Features (`AnomaliesPanel.jsx` & `anomaly_detection.py`):**
  - Aggregates daily metrics: `total_sales`, `total_quantity`, `num_transactions`, `unique_products`, plus 7-day rolling baseline:

```math
\text{7d avg sales}_t = \frac{1}{\min(7, t)} \sum_{i=\max(1, t-6)}^{t} \text{total sales}_i
```

```math
\text{sales deviation}_t = \text{total sales}_t - \text{7d avg sales}_t
```

  - Fits `IsolationForest(contamination=0.05, random_state=42, n_estimators=100)` across `[total_sales, total_quantity, num_transactions, sales_deviation, unique_products]` (minimum 5 days required; falls back to `contamination='auto'` if needed).
  - **Classification:** `anomaly_score == -1` flags an outlier as **Spike** ($\text{sales deviation} > 0$) or **Drop** ($\le 0$), with severity **High** if $|\text{sales deviation}| > \text{median}(|\text{deviations}|)$, else **Medium**.

---

### 14. SmartBot v2 — Conversational AI Store Copilot

- **What This Feature Does:** Provides an always-accessible floating chat drawer (`ChatBot.jsx`) where managers type natural-language store questions, click suggested follow-up prompt pills, and receive formatted text/markdown comparison tables plus embedded interactive Recharts (Line, Bar, Pie) directly inside chat bubbles.
- **Use & Why Needed:** Lets store managers ask questions in plain English ("compare Dairy vs Bakery", "which items need restocking?", "revenue last month") and receive immediate SQL-backed metrics and interactive charts without navigating menus.
- **How It Works (`routes/chatbot.py` & `ChatBot.jsx`):**
  - **Weighted Intent Scoring (`score_intent`):** Scores 25+ intents (revenue, monthly trends, best/worst sellers, low stock, expiring items, margins, supplier performance, peak hours, payment breakdown, RFM segments, category comparisons, product search) using regex patterns (`+3.0`), multi-word phrase matches (`+2.0 + 0.5 * words`), and token overlap (`+0.5 * overlap`) scaled by intent weight.
  - **Temporal NLP Extraction (`extract_time_filter`):** Resolves natural phrases like `"today"`, `"yesterday"`, `"last 7 days"`, `"this month"`, `"last month"`, or specific month names relative to the dataset's actual date range (`MAX(timestamp)`).
  - **Fuzzy Entity & Category Resolution:** Uses `difflib.SequenceMatcher` (threshold `>= 0.6`, substring boost `0.85`) to match misspelled product or category names.
  - **Multi-Tenant SQL Rewriting (`scope_sql`):** Automatically wraps every `FROM` / `JOIN` reference to `sales`, `products`, `customers`, `inventory`, and `suppliers` into `(SELECT * FROM <table> WHERE user_id = :_bot_uid)` so SmartBot can never leak another user's data.
  - **Context Memory & LRU Eviction:** Maintains up to `100` active sessions with a `30`-minute TTL (`_SESSION_TTL = 1800s`), supporting follow-up refinements and returning structured `chart` payloads rendered with Recharts inside chat bubbles.

---

### 15. Dynamic Feature Flags, Source Inspector & Glassmorphic UI System

- **What This Feature Does:** Dynamically locks/unlocks sidebar modules with hover requirement popovers, attaches clickable **Source Inspector (`i`)** buttons to every KPI card and chart across all panels, and renders consistent glassmorphic alert/confirmation modals and crash-isolated error boundaries.
- **Dynamic Feature Flags (`upload_handler.py` & `LockedFeaturePopover.jsx`):** Automatically activates or locks sidebar panels based on which tables and columns exist (`sales >= 10` rows for ML forecast/recommendations/anomalies; `customers` or `customer_id` for customer analytics; etc.). Hovering over any locked item explains the exact CSV file and columns required.
- **Source Transparency (`SourceButton.jsx` & `constants/sources.js`):** Every KPI card and chart has an inspectable source badge showing its plain-English meaning, exact mathematical formula, database columns (dynamically resolved to the user's uploaded CSV column names via `ColumnMappingContext.jsx`), and retail use case.
- **Custom Theme Dialogs & Error Boundaries (`ThemeDialog.jsx`, `ErrorBoundary.jsx`):** Replaces browser `alert`/`confirm` popups with keyboard-accessible glassmorphic modals (`Enter` / `Escape`) and isolates panel crashes cleanly.

---

## Algorithms Deep-Dive: What They Do & Why They Were Chosen

| Module / Domain | Algorithm / Technique | What It Does | Why It Was Chosen |
|---|---|---|---|
| **Demand Forecasting** | **Holt-Winters Exponential Smoothing** + **SARIMAX `(1,1,1)(1,0,1,7)`** + **Seasonal Naive** | Decomposes daily sales into level, additive linear trend, and 7-day weekly seasonality to forecast 30 days per category. | Grocery shopping follows strong 7-day weekend/weekday cycles. Holt-Winters fits fast on small/medium daily series (`>=14` days) without GPU overhead; SARIMAX and Seasonal Naive guarantee graceful degradation on irregular or sparse CSV uploads. |
| **Customer Segmentation** | **RFM Scoring** + **StandardScaler** + **K-Means ($k=5$)** | Maps purchase logs into Recency, Frequency, and Monetary space, standardizes scales, and partitions customers into 5 behavioral clusters. | Standardizing prevents large rupee totals from overpowering frequency/recency distances; K-Means runs in milliseconds on thousands of shoppers and adapts automatically if `n_samples < 5`. |
| **Recommendations** | **Apriori-Style Frequent Itemset & Association Rule Mining** | Counts single-item and 2-itemset basket co-occurrences to derive Support, Confidence, and Lift rules. | Produces deterministic, explainable retail rules ("Buy A $\rightarrow$ Promote B with 3.2x Lift") directly usable by store merchandisers, even when `basket_id` must be inferred from `(customer_id, date)` or 15-minute windows. |
| **Anomaly Detection** | **7-Day Rolling Baseline** + **Isolation Forest (`n_estimators=100`, `contamination=0.05`)** | Builds random binary decision trees that isolate outlier days with shorter average path lengths across 5 daily volume/revenue features. | Unsupervised (requires no labeled fraud dataset), handles non-linear multi-feature outliers (e.g., high revenue with unusually few products), and pairs cleanly with rolling 7-day deviation to distinguish Spikes from Drops. |
| **Dynamic Pricing** | **Velocity & Inventory-Coverage Heuristic Engine** | Evaluates 30-day demand velocity, stock coverage days, reorder thresholds, and shelf life to suggest Increase / Decrease / Hold actions. | Transparent, auditable rules prevent dangerous ML price swings (e.g., discounting scarce staples or overpricing expiring perishables) and explain every price recommendation in plain English. |
| **SmartBot v2 NLP** | **Weighted Intent Scoring** + **Regex Temporal Parser** + **Ratcliff/Obershelp (`SequenceMatcher`)** | Classifies user intent, extracts date ranges, fuzzy-matches product/category names, and runs user-isolated SQL queries. | Deterministic, zero-latency, zero external LLM API cost, zero hallucinated figures — every number comes straight from live SQL on the user's isolated store tables. |
| **CSV Schema Mapper** | **Regex Pattern Matching on Normalized Headers** | Strips punctuation/casing and tests column names against 20+ industry aliases per field. | Handles heterogeneous real-world POS exports without requiring users to rename CSV headers before uploading. |
| **Authentication & Security** | **PBKDF2-HMAC-SHA256 (120k rounds)** + **OAuth 2.0 PKCE (S256)** + **SHA-256 Session Hashing** | Protects passwords against rainbow/brute-force attacks, prevents authorization code interception, and protects session tokens if DB snapshots leak. | Industry-standard cryptographic primitives available natively in Python's stdlib (`hashlib`, `hmac`, `secrets`) with zero fragile dependencies. |

---

## Database Schema & Multi-Tenant Isolation

Every operational data table uses a **composite primary key `(user_id, <entity_id>)`** and indexed `user_id` queries so User A can never access, mutate, or reset User B's data.

| Table | Primary Key | Key Columns & Purpose |
|---|---|---|
| `users` | `id` | `email` (unique), `canonical_email` (indexed Gmail canonical ID), `name`, `auth_provider` (`email` / `google`), `password_hash` (PBKDF2 or `NULL`), `avatar_url`, `created_at`, `last_login_at`, `state_data` (JSON). |
| `user_sessions` | `token` | SHA-256 hash of 256-bit bearer token, `user_id` (FK), `created_at`, `expires_at` (30-day TTL). |
| `oauth_accounts` | `id` | `user_id` (FK), `provider` (`google`), `provider_user_id` (Google `sub`, unique constraint `uq_provider_user_id`), `email`, `email_verified`. |
| `oauth_states` | `state` | Single-use PKCE `code_verifier`, OIDC `nonce`, `redirect_uri`, `dest`, `frontend_url`, `expires_at` (10-min TTL). |
| `account_linking_tickets` | `ticket` | Single-use linking ticket for Case 3b (`user_id`, `provider_user_id`, `email`, `avatar_url`, `expires_at`). |
| `password_reset_tokens` | `token_hash` | SHA-256 hashed single-use reset token, `user_id` (FK), `expires_at` (15-min TTL), `used_at`. |
| `products` | `(user_id, product_id)` | `name`, `category`, `price`, `cost`, `supplier`, `supplier_id`, `shelf_life_days`, `unit`. |
| `inventory` | `(user_id, product_id)` | `current_stock`, `max_stock`, `reorder_point`, `last_restock_date`, `warehouse_location`. |
| `sales` | `(user_id, sale_id)` | `basket_id`, `product_id`, `customer_id`, `quantity`, `unit_price`, `discount`, `total_price`, `timestamp`, `payment_method`. |
| `customers` | `(user_id, customer_id)` | `first_name`, `last_name`, `age`, `gender`, `membership_tier`, `email`, `phone`, `zip_code`, `loyalty_points`, `preferred_section`, `join_date`. |
| `suppliers` | `(user_id, supplier_id)` | `name`, `contact_email`, `lead_time_days`, `reliability_score`. |

In addition, `upload_state.db` persists `pending_uploads` (1-hour TTL) and user-scoped `app_state` (`feature_flags:<user_id>`, `mapping_info:<user_id>`).

---

## REST API Reference

| Group | Method & Endpoint | Description |
|---|---|---|
| **Health** | `GET /` & `GET /api/health` | Root API banner and live DB connectivity check. |
| **Auth** | `POST /api/auth/register` | Register Email/Password account with canonical Gmail check & validation. |
| | `POST /api/auth/login` | Authenticate with rate limiting, legacy hash upgrade & state restoration. |
| | `POST /api/auth/check-email` | Check whether an email/canonical Gmail already exists. |
| | `GET /api/auth/google/config-status` | Return whether Google OAuth credentials are configured and active redirect URI. |
| | `GET /api/auth/google/url` & `GET /api/auth/google` | Generate/redirect to Google OAuth 2.0 PKCE URL (`prompt=select_account`). |
| | `GET /api/auth/google/callback` | Verify Google OAuth code + ID token, resolve account (Cases 1–4), issue session. |
| | `POST /api/auth/google` | Direct Google ID Token verification endpoint (GIS / mobile clients). |
| | `POST /api/auth/google/link` | Explicitly link Google `sub` to an existing password account via ticket + password. |
| | `GET /api/auth/me` | Validate Bearer session token and return user profile + `has_password`. |
| | `PATCH /api/auth/profile` & `POST /api/auth/profile` | Update authenticated user's display name. |
| | `POST /api/auth/change-password` | Change password or set an initial password on a Google-only account. |
| | `POST /api/auth/forgot-password` & `POST /api/auth/reset-password` | Send single-use reset token (if Resend/SMTP configured) and update password. |
| | `POST /api/auth/save-state` | Persist user UI state JSON in `users.state_data`. |
| | `POST /api/auth/logout` & `POST /api/auth/logout-all` | Terminate current session or revoke all active sessions across devices. |
| **Upload & Data** | `GET /api/upload/status` | Per-user feature flags, dialect-safe table row counts, and column metadata. |
| | `POST /api/upload/preview` | Upload CSV, detect file type, and auto-map columns via regex. |
| | `POST /api/upload/import` | Import mapped CSV into user-isolated tables, synthesize missing entities, train ML. |
| | `POST /api/upload/load-demo` | Seed built-in Indian supermarket dataset into isolated user space & train models. |
| | `POST /api/upload/reset` | Clear all data and ML artifacts strictly for the current user. |
| | `GET /api/upload/sample-datasets` & `.../download` | Preview metadata and download the 5 built-in sample CSVs. |
| **Dashboard & ML** | `GET /api/dashboard/summary` | Executive KPIs (revenue, cost, profit, margin %, baskets, low-stock count). |
| | `GET /api/forecast` & `GET /api/forecast/{category}` | 30-day Holt-Winters / SARIMAX demand forecasts per category. |
| | `GET /api/recommendations` | Apriori basket association rules (Support, Confidence, Lift) & suggestions. |
| | `GET /api/anomalies` | Isolation Forest anomalous sales days (spikes, drops, 7-day deviation). |
| | `GET /api/pricing` | Dynamic pricing & dead-stock/perishable clearance suggestions. |
| | `POST /api/ml/retrain` | Retrain all 5 ML models for the authenticated user. |
| **Operations** | `GET /api/inventory`, `/all`, `/low-stock`, `/by-category`, `/expiring-soon`, `/categories` | Paginated inventory, low-stock alerts, category summaries, and perishable expiry alerts. |
| | `POST /api/inventory` & `POST /api/inventory/restock/{product_id}` | Add new SKU or restock existing inventory (capped at `max_stock`). |
| | `GET /api/sales`, `/revenue`, `/best-sellers`, `/by-category`, `/hourly-heatmap`, `/payment-breakdown`, `/profit-margins` | Sales transactions, daily/monthly series, rankings, 7x24 heatmap, tender split, and margins. |
| | `GET /api/customers`, `/export`, `/segments`, `/segments/all`, `/top`, `/demographics`, `/retention`, `POST /api/customers` | Paginated customers, CSV download, K-Means RFM segments, demographics, and retention. |
| | `GET /api/suppliers`, `/performance`, `/{supplier_id}` | Supplier directory, lead times, reliability scores, and vendor revenue contribution. |
| **SmartBot v2** | `POST /api/chat` | Conversational NLP query returning formatted answers, lists, tables, and Recharts payloads. |

---

## Project Structure

```text
Project 1 Supermarket AI/
├── README.md
├── render.yaml                              # Render web service build & start configuration
└── project/
    ├── backend/
    │   ├── main.py                          # FastAPI entry point, CORS, /api/health, router mounts
    │   ├── database.py                      # PG (Supabase Pooler) / SQLite WAL engine & ORM models
    │   ├── auth.py                          # Bearer SHA-256 lookup, GuestUser, canonical Gmail normalization
    │   ├── migrate_db.py                    # Standalone table creation + migration runner
    │   ├── migrate_multitenant.py           # Multi-tenant PK & auth column auto-migration (PG + SQLite)
    │   ├── upload_handler.py                # Regex column mapper, currency cleaner, entity synthesizer
    │   ├── upload_store.py                  # SQLite upload_state.db store (uploads, flags, mappings)
    │   ├── requirements.txt                 # Python backend & ML dependencies
    │   ├── .env.example                     # Backend environment variable template
    │   ├── routes/
    │   │   ├── auth_routes.py               # Email/Password, Google OAuth PKCE, linking, reset, profile
    │   │   ├── upload.py                    # CSV preview/import, demo loader, reset, status
    │   │   ├── inventory.py                 # Stock, low-stock, expiry monitoring, add & restock
    │   │   ├── sales.py                     # Revenue, best sellers, 7x24 heatmap, payments, margins
    │   │   ├── customers.py                 # Customer CRUD, CSV export, RFM segments, demographics
    │   │   ├── suppliers.py                 # Vendor metrics & performance scorecards
    │   │   ├── ml.py                        # Forecast, recommendations, anomalies, pricing, KPI summary
    │   │   └── chatbot.py                   # SmartBot v2 NLP engine + scope_sql tenant isolation
    │   └── tests/
    │       ├── test_auth_google.py          # PKCE, OAuth Cases 1-4, linking, rate limits, reset tests
    │       └── test_user_isolation.py       # Canonical Gmail uniqueness & strict multi-tenant tests
    ├── ml_models/
    │   ├── data_loader.py                   # PG -> SQLite -> CSV user-scoped data loader
    │   ├── demand_forecast.py               # Holt-Winters + SARIMAX + Seasonal Naive forecaster
    │   ├── customer_segmentation.py         # RFM extraction + StandardScaler + K-Means
    │   ├── recommender.py                   # Apriori market basket association rule miner
    │   ├── anomaly_detection.py             # 7-day rolling features + Isolation Forest
    │   ├── dynamic_pricing.py               # Demand velocity, stock coverage & clearance pricing
    │   ├── train_all.py                     # Master training orchestrator (--user-id scoped)
    │   └── saved/                           # Per-user serialized .joblib model artifacts
    ├── data/
    │   ├── generate_data.py                 # Synthetic Indian supermarket dataset generator
    │   ├── products.csv                     # 250+ products across 15 categories
    │   ├── customers.csv                    # 2,000 loyalty customer profiles
    │   ├── sales.csv                        # 50,000 retail checkout rows
    │   ├── inventory.csv                    # Warehouse stock levels & reorder thresholds
    │   └── suppliers.csv                    # 15+ wholesale suppliers with lead times & scores
    └── frontend/
        ├── index.html                       # HTML5 entry + Google Identity Services script
        ├── package.json                     # React 19, Vite 8, Recharts 3.8
        ├── vite.config.js                   # Local dev proxy (/api -> http://localhost:8000)
        ├── vercel.json                      # Vercel SPA rewrite rules
        ├── .env.example                     # Frontend environment variable template
        └── src/
            ├── App.jsx                      # Layout shell, panel router, auth state sync
            ├── index.css                    # Custom dark glassmorphic UI design system
            ├── services/api.js              # Timeout-protected fetch client & auth endpoints
            ├── context/
            │   ├── AuthContext.jsx          # Session persistence, OAuth callback & reset handling
            │   └── ColumnMappingContext.jsx # Dynamic CSV column display resolution
            ├── constants/
            │   ├── colors.js                # Chart and category color palettes
            │   ├── featureRequirements.js   # Locked feature column requirements
            │   └── sources.js               # Formula, column & business-case metadata
            └── components/
                ├── AuthModal.jsx            # Login, Register, Google OAuth, Linking, Reset & Account Settings
                ├── HomePage.jsx             # Landing portal, auth bar, feature spotlight carousel
                ├── Sidebar.jsx              # Navigation with dynamic feature lock popovers
                ├── DataSetupPanel.jsx       # CSV upload, mapping confirmation, demo data & reset
                ├── DashboardOverview.jsx    # Executive KPIs, revenue charts & alerts
                ├── InventoryPanel.jsx       # Stock levels, low-stock & expiry monitoring, restock
                ├── SalesInsightsPanel.jsx   # Revenue trends, best sellers & category shares
                ├── SalesHeatmapPanel.jsx    # 7x24 heatmap, payment breakdown & profit margins
                ├── CustomerAnalyticsPanel.jsx # RFM clusters, scatter matrix, demographics & retention
                ├── SupplierPanel.jsx        # Supplier scorecards, lead times & revenue attribution
                ├── DemandForecastPanel.jsx  # 30-day category forecast curves & tables
                ├── RecommendationsPanel.jsx # Apriori co-purchase rules & bundle suggestions
                ├── DynamicPricingPanel.jsx  # Markup / clearance markdown suggestions & rationale
                ├── AnomaliesPanel.jsx       # Anomaly timeline & audit table
                ├── ChatBot.jsx              # Floating SmartBot v2 with inline Recharts
                ├── SampleDataModal.jsx      # Sample CSV preview & download dialog
                ├── SourceButton.jsx         # Formula & column audit popover
                ├── LockedFeaturePopover.jsx # Hover guide for locked sidebar modules
                ├── ThemeDialog.jsx          # Glassmorphic alert/confirm modal
                └── ErrorBoundary.jsx        # Graceful component crash recovery
```

---

## Local Setup & Deployment Guide

### 1. Backend Setup
```bash
cd project/backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

*(Optional)* Generate sample CSV datasets and pre-train default models:
```bash
python ../data/generate_data.py
python ../ml_models/train_all.py
```

Run schema migrations and start FastAPI:
```bash
python migrate_db.py
uvicorn main:app --reload --port 8000
```
API docs are available at `http://localhost:8000/docs`.

### 2. Frontend Setup
Open a separate terminal:
```bash
cd project/frontend
npm install
cp .env.example .env
npm run dev
```
Open **`http://localhost:5173`** (Vite proxies `/api/*` requests to `http://localhost:8000`).

### 3. Production Deployment (Vercel + Render + Supabase)
- **Backend (Render via `render.yaml`):**
  - Build command: `pip install -r backend/requirements.txt && python ml_models/train_all.py`
  - Start command: `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT`
  - Set `DATABASE_URL` (Supabase Transaction Pooler URI on port `6543`), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` (`https://<your-render-app>.onrender.com/api/auth/google/callback`), `FRONTEND_URL` (`https://<your-vercel-app>.vercel.app`), and `CORS_ORIGINS`.
- **Frontend (Vercel):**
  - Root directory: `project/frontend`
  - Set `VITE_API_BASE_URL=https://<your-render-app>.onrender.com/api` and `VITE_API_KEY` matching `SMARTMART_API_KEY`.

---

## Environment Variables Reference

### Backend (`project/backend/.env`)
| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | *(empty — uses SQLite)* | PostgreSQL connection string (Supabase Transaction Pooler port `6543` supported). |
| `SMARTMART_API_KEY` | `dev-key` | Header key (`X-API-Key`) for admin/maintenance endpoints. |
| `CORS_ORIGINS` | `*` | Allowed frontend origins (comma-separated URLs or `*`). |
| `GOOGLE_CLIENT_ID` | *(empty)* | Google Cloud Console OAuth 2.0 Web Client ID. |
| `GOOGLE_CLIENT_SECRET` | *(empty)* | Google Cloud Console OAuth 2.0 Client Secret. |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/auth/google/callback` | Exact Authorized Redirect URI configured in Google Cloud Console. |
| `FRONTEND_URL` | `http://localhost:5173` | Fallback frontend URL for post-OAuth and reset-password redirects. |
| `RESEND_API_KEY` | *(empty)* | Optional Resend API key for password-reset email delivery. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | *(empty / 587)* | Optional SMTP TLS credentials if using SMTP instead of Resend. |
| `EMAIL_FROM` | `no-reply@smartmart.ai` | Sender address for password-reset emails. |

### Frontend (`project/frontend/.env`)
| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | `/api` | Backend `/api` base URL (leave blank locally to use Vite proxy). |
| `VITE_API_KEY` | `dev-key` | Must match `SMARTMART_API_KEY` on the backend. |
| `VITE_GOOGLE_CLIENT_ID` | *(empty)* | Optional Google Web Client ID for Google Identity Services SDK. |

---

## Automated Testing

Run the backend unit and integration test suite (`27` tests covering Google OAuth PKCE, all 4 account resolution cases, replay defense, canonical Gmail uniqueness, multi-tenant data isolation, rate limiting, password reset, and session persistence):

```bash
cd project/backend
pytest -v
```

Verify the frontend production bundle:

```bash
cd project/frontend
npm run build
```
