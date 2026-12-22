<div align="center">

# 🛒 Zolt

### How much does your basket cost, and which branch sells it cheapest?

**Every Israeli supermarket chain that publishes prices · branch against branch · updated nightly**

**[▶ Live demo: zolt-five.vercel.app](https://zolt-five.vercel.app)**

[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-5-646CFF?logo=vite&logoColor=white)](https://vitejs.dev/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind-v4-06B6D4?logo=tailwindcss&logoColor=white)](https://tailwindcss.com/)
[![TiDB](https://img.shields.io/badge/TiDB_Cloud-MySQL_compatible-E30C34?logo=tidb&logoColor=white)](https://www.pingcap.com/tidb-cloud/)
[![CI](https://github.com/weaam-mishleb/Zolt/actions/workflows/tests.yml/badge.svg)](https://github.com/weaam-mishleb/Zolt/actions/workflows/tests.yml)
[![Tests](https://img.shields.io/badge/unit%20tests-674%20passing-3FB950)](#-testing)
[![Test Plan](https://img.shields.io/badge/test%20plan-10%2F10-3FB950)](#-testing)

A full-stack, **RTL Hebrew** web app that prices a shopping basket across
**30 chains · 2,388 branches · 263 cities · 239K products · 8.8M prices**,
sourced from the price files Israeli retailers must publish under the Food Act.

</div>

---

## 📸 Screenshots

| The cheapest basket, as a shelf tag | Every branch in the city, ranked |
|:---:|:---:|
| ![The cheapest basket in Tel Aviv](docs/screenshots/results.jpg) | ![Branch ranking with chain logos](docs/screenshots/ranking.jpg) |
| **Cheaper equivalents, one tap to swap** | **Every product, every branch** |
| ![Cheaper substitutes](docs/screenshots/substitutes.jpg) | ![Per-product price matrix](docs/screenshots/matrix.jpg) |

| **Every chain, then city, then branch** | **One branch: its prices, your basket's total** |
| ![All chains](docs/screenshots/chains.jpg) | ![A branch page with the basket priced there](docs/screenshots/store.jpg) |

<p align="center">
  <img src="docs/screenshots/mobile.jpg" alt="Zolt on a phone: the result tag, the ranking and the fixed basket bar" width="320"><br>
  <sub>On a phone the basket lives in a fixed bottom bar that opens into a sheet.</sub>
</p>

---

## ✨ What it does

1. **Build a basket.** Search in Hebrew (autocomplete), browse "what people buy this week"
   shelves by category, or **scan a barcode** with the phone camera.
2. **Pick a city.** A searchable combobox over all 263 cities with live branches.
3. **Compare.** Zolt prices the basket in every live branch in that city
   (`Σ price × quantity`, with **promotions applied**), and shows:
   - **the winner as a yellow shelf tag**: chain logo, branch, total, and how much less it is than the national average;
   - **a ranking of every branch**, with how much more each one costs and which items it is missing;
   - **cheaper equivalents**: for each item, a product that costs at least 15% less per liter, kg or unit
     *in the winning branch*, with a one-tap swap that keeps the quantity and re-runs the comparison;
   - **a per-product matrix** across the cheapest branches, and the itemised receipt at the winner.
4. **Or start from your own branch.** Pick a chain from the list of all 29, then the city, then the
   branch (a city with one branch goes straight to it). The branch page searches **only what that
   branch sells, at its prices**, and totals the basket there line by line, marking anything it
   does not stock. It is the same basket and the same pricing as the comparison, so both always
   agree, and one tap compares it across the branch's city. Every branch has its own address
   (`/store/827`) to bookmark or share.
5. **Save it.** Sign in (email, Google or Apple) to save and reload baskets.

**New since the first version**
- 30 chains instead of 3, with real chain logos (and a designed wordmark where a chain has none).
- **Price history**: every night the ETL records each product's min/max price per chain, *only when it changes*,
  laying the ground for a "was this sale really a sale?" check.
- **Cheaper substitutes** (`POST /basket/substitutes`).
- **Browse by chain**: all chains, city, branch, then search and price the basket at that branch.
- A redesign around the Israeli **shelf price tag**: royal blue and tag yellow, a fixed basket bar on mobile,
  branch names cleaned up to how shoppers say them ("אריאל א'", not "אריאל א' - סופר ספיר* ת.").
- A loading state shaped like the result, which explains a cold server instead of showing an empty box.

---

## 🧠 Engineering deep-dives

### 1. An ETL that streams **millions of rows in ~90 MB of RAM**
The original loader used **pandas** and peaked at **337 MB** RSS. We rewrote the reader around the
**stdlib `csv` module** — pure streaming, no DataFrames — which:
- dropped peak memory **337 MB → 90 MB** (under a strict 100 MB budget) while loading **~3.4M
  upserts / 4.3M rows**,
- forward-fills the *grouped* feed format (chain/store identity columns appear only on each
  store-block's header row) row-by-row, carrying state across chunk boundaries,
- skips malformed lines gracefully and batch-**upserts in groups of 1,000** via
  `INSERT … ON DUPLICATE KEY UPDATE` (idempotent re-runs).

```text
osher_ad --full · 85 MB file · 385,333 prices · peak RSS 90 MB · 24 s
```

### 2. Fuzzy, name-based price matching
Chains use **different barcodes/PLUs and different wordings** for the same item, so strict
barcode/exact-name matching dropped competing chains. The comparison engine instead:
- extracts the **first 2–3 prominent words** of each basket item (skipping sizes, units &
  stop-words: `קוקה קולה שישיה 1.5 ליטר → [קוקה, קולה]`),
- matches overlapping products with MySQL **`MATCH() AGAINST()`** (boolean, prefix) on a
  `FULLTEXT` index, with a `LIKE` fallback (the only path on TiDB, which has no `FULLTEXT`),
- picks the **cheapest matching product per store** to represent each item — so a competing chain
  can finally appear *and win*.

### 3. Cross-chain city normalization
Some chains ship city **names** (with variants), others numeric **CBS locality codes**
(`5000 → תל אביב`). [`etl/cities.py`](etl/cities.py) maps codes → names, unifies
spelling/spacing/dash variants, and falls back to deriving the city from the store name — so all
30 chains share one canonical city and the per-city comparison actually works.

### 4. The WebKit RTL **sticky-scroll** fix
Wide RTL tables glitched on Safari/WebKit when dragging the horizontal scrollbar. The fix pins the
product column on each `<th>/<td>` (solid background, `z-20/30`) and forces each pinned cell onto
its **own GPU layer** with `transform: translateZ(0)` (`transform-gpu` + `will-change-transform`)
— so the column never drops during scroll.

### 5. Smart **10-branch cap**
Big cities returned 30+ branches. Results are capped to the 10 most relevant — the **cheapest
branch of each chain first** (guaranteeing a mix), then the next-cheapest — with the overall winner
always kept and ranked first.

### 6. A nightly ETL that fits a **free-tier database**
TiDB Cloud Starter caps the memory of a single query (error `8176`). A naive
`UPDATE … JOIN` over 8.8M prices dies there. So every heavy write is **sliced** (500 products
or branches at a time), and the nightly load runs as a **GitHub Actions matrix**, one job per chain,
at most two in parallel ([`etl-matrix.yml`](.github/workflows/etl-matrix.yml), 00:00 UTC).
- Each run stamps `stores.last_seen_at` for every branch the chain published; the app only compares
  **live** branches, so a closed store drops out on its own.
- A failed chain is retried automatically ([`etl-retry.yml`](.github/workflows/etl-retry.yml)) on the
  same commit, and an outcome gate fails the run loudly instead of half-loading silently.

### 7. **Change-only price history**
[`Loader.record_price_history`](etl/loader.py) writes one row per *(product, chain, day)* with the
min/max price and how many branches carry it, **only when min or max changed** since the last row.
A same-day rerun overwrites rather than duplicates. History is per chain, not per branch, so it
stays small (a few hundred thousand rows a year instead of billions) and a failure there is a
warning, never a failed price load.

### 8. One pricing engine for the city and for a single branch
The branch page does not have a second, simpler price lookup. `POST /basket/store` runs the same
`compare_basket` as the city comparison: exact product, then same name under another barcode,
then strict brand-and-size fuzzy matching, then promotions. A `store_id` narrows the price query
from `s.city = :city` to `s.id = :sid`. In-branch search starts from that branch's own price rows
(`idx_price_store`), so it can never offer something the branch does not sell, and it needs no
`FULLTEXT`. Chain ids that share a name (one retailer publishing under two ids) are merged into
one entry in the chain list.

### 9. **Cheaper substitutes** that really are the same thing
[`services/substitutes.py`](backend/app/services/substitutes.py) normalises the messy `unit_qty`
field (גרם/גרמים/קילוגרם, מ"ל/ליטר, יחידות) into one family per product, takes candidates that share
the item's first meaningful words (`משקה סויה…`), keeps only those within 0.5×–2× of the original
size, and suggests one only if it is **≥15% cheaper per unit**. Prices come from the **winning
branch itself**, and only products that branch sells are offered, so a swap never breaks the
"complete basket" the shopper was just shown. Three bounded queries, cached for 10 minutes.

---

## 🏗️ Architecture

A classic **3-tier monolith**:

```
┌──────────────────────┐     HTTP/JSON     ┌──────────────────────┐     SQL      ┌───────────────────┐
│ Frontend (React)     │  ───────────────▶ │  Backend (FastAPI)   │ ──────────▶  │ TiDB Cloud        │
│ Vite · Tailwind RTL  │  ◀─────────────── │  pooled SQLAlchemy   │ ◀──────────  │ (MySQL-compatible)│
│ Vercel               │                   │  Render              │              │ stores · products │
└──────────────────────┘                   └──────────┬───────────┘              │ prices · promos   │
                                                      │ /admin: dispatch         │ price_history     │
                                                      ▼                          └─────────▲─────────┘
                                         ┌────────────────────────────┐   sliced upserts   │
                                         │ GitHub Actions ETL matrix  │ ───────────────────┘
                                         │ nightly 00:00 UTC, 1 job / │
                                         │ chain · Kaggle price files │
                                         └────────────────────────────┘
```

| Tier | Technology |
|------|------------|
| **Frontend** | React 18 · Vite 5 · Tailwind CSS v4 · full RTL · IBM Plex Sans Hebrew, Karantina, Barlow Semi Condensed · lucide-react · on **Vercel** |
| **Backend** | Python · FastAPI · SQLAlchemy (QueuePool) · PyMySQL · PyJWT · bcrypt · Google/Apple ID tokens · on **Render** |
| **Database** | **TiDB Cloud Starter** in production, MySQL 8.0 in Docker locally (`utf8mb4`, unique upsert keys) |
| **ETL** | stdlib `csv` streaming · Kaggle dataset · sliced upserts · **GitHub Actions** matrix, nightly |

---

## ⚡ Getting started

> **Prerequisites:** Docker Desktop · Node ≥ 18 · Python ≥ 3.11

### Fast path (Makefile)

```bash
cp .env.example .env      # adjust secrets if you like
make setup                # venv + Python deps + npm install
make run                  # MySQL (Docker) + FastAPI + Vite, together
make etl-full             # one-time: load the full catalog into MySQL
```

- **App:** http://localhost:5173 · **API docs:** http://127.0.0.1:8000/docs · **Admin:** http://localhost:5173/admin
- Dev admin login: `admin` / `Zolt!Admin2026`

### Manual path

```bash
# 1) Database
docker compose up -d

# 2) Backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --reload        # http://127.0.0.1:8000

# 3) Load data (once)
pip install -r etl/requirements.txt
python -m etl.run --full                      # or `python -m etl.run` for the lighter snapshot

# 4) Frontend
cd frontend && npm install && npm run dev     # http://localhost:5173
```

### ☁️ Deploy to production

**[→ DEPLOYMENT.md](DEPLOYMENT.md)** — Vercel (frontend) · Render (FastAPI) · TiDB Cloud or Railway (MySQL),
with a ready [`render.yaml`](render.yaml) blueprint, [`frontend/vercel.json`](frontend/vercel.json)
SPA config, a `python -m scripts.init_db` schema helper, and a step-by-step checklist.

---

## 🔌 API

| Method & path | Description |
|---------------|-------------|
| `GET /products/search?q=&limit=` | Product search / autocomplete (FULLTEXT + LIKE fallback) |
| `GET /products/{id}/family?city=` | The product's other flavors and sizes, and similar products |
| `GET /stores?city=&chain=` | List branches, filterable by city / chain |
| `GET /stores/cities` | Distinct cities (for the combobox) |
| `GET /stores/chains` | Every chain with live branches, with branch and city counts |
| `GET /stores/chains/{chain_id}/branches` | A chain's live branches, by city |
| `GET /stores/{id}` · `GET /stores/{id}/products?q=` | One branch, and search over what it sells with its prices |
| `POST /basket/store` | The basket priced at one branch: per-line prices, missing items, promotions, total |
| `POST /basket/compare` | Compare a basket → ranked branches, winner, missing items, **applied promotions** |
| `POST /basket/summary` | Basket summary: estimated national-average cost (FR-3.6) |
| `POST /basket/substitutes` | Cheaper equivalents per item, per liter / kg / unit, optionally priced at one branch (`store_id`) |
| `GET /discovery` · `GET /discovery/{slug}` | "What people buy this week" shelves, by category |
| `POST /auth/register` · `POST /auth/login` · `POST /auth/oauth/{provider}` · `GET /auth/me` · `DELETE /auth/me` | Shopper accounts: email + password, or a Google / Apple ID token → JWT. Deleting removes the account and its saved carts |
| `GET /carts` · `POST /carts` · `GET /carts/{id}` · `DELETE /carts/{id}` | 🔒 Saved baskets |
| `POST /admin/login` | Admin login (bcrypt) → JWT (24h) |
| `POST /admin/etl/run` | 🔒 Dispatch the ETL to GitHub Actions (`workflow_dispatch`); in-process fallback in dev |
| `GET /admin/etl/status` · `GET /admin/scheduler` | 🔒 Live ETL progress % (from `etl_jobs`) / scheduler state |
| `GET /health` | Liveness + DB connectivity |

---

## 🗄️ Database schema

- **`stores`** — one row per branch. Natural key `(chain_id, sub_chain_id, store_code)`; indexed by `city`.
- **`products`** — keyed by barcode: `UNIQUE(barcode)` + `FULLTEXT(name)` (search & fuzzy match).
- **`prices`** — FKs to products & stores, with the **critical** `UNIQUE(product_id, store_id)` that
  powers the ETL's idempotent upserts.
- **`promotions`** / **`promotion_items`** — each chain's promotions and the products they cover.
- **`price_history`** — `PK(product_id, chain_id, observed_on)`: min/max price and branch count, written only on change.
- **`users`** / **`saved_carts`** — shopper accounts and their baskets. **`etl_jobs`** — run log and live progress.

Live dataset (Dec 2026): **8.8M prices · 239K products · 2,388 branches in 263 cities · 30 chains ·
1.76M promotions covering 7.1M product links.**

---

## 🧪 Testing

```bash
make test                          # 674 backend unit tests
python -m scripts.run_test_plan    # the 10 documented Test-Plan cases (TC-1...TC-10)
```

- **674** unit tests (comparison ranking, promotion rule engine, promo-format adapters, twin-store dedup, fuzzy tokenization, money rounding, city normalization, price history, substitutes, browse by chain, auth and saved carts, API validation).
- **CI gate** — [`tests.yml`](.github/workflows/tests.yml) runs ruff + the unit suite +
  the frontend build on every push/PR to `main`, so a broken commit is caught before
  Render/Vercel auto-deploy it.
- **Full test documentation** — every test, what it verifies, SRS traceability and latest
  verified results (incl. the measured **89 MB** ETL peak): **[docs/TESTING.md](docs/TESTING.md)**.
- **10/10** Test-Plan cases — incl. negative-quantity rejection (`400`), upsert-without-duplicate,
  malformed-row skipping, graceful no-stores response, JWT auth, and the **<100 MB ETL** budget.

---

## 📁 Project Structure

```
Zolt/
├── docker-compose.yml          # MySQL 8.0 for local development
├── Makefile                    # setup / run / stop / etl / test
├── db/init/                    # 01_schema … 09_price_history: schema, applied in order
├── backend/app/                # FastAPI: routers, services (comparison, promotions, substitutes), auth
├── etl/                        # csv-streaming ETL, city normalization, price history, promotions
├── .github/workflows/          # tests, nightly ETL matrix, automatic retry
├── frontend/src/               # React app: PriceTag, StoreRanking, Substitutes, ComparisonTable, pages/ (chains, branch)
├── frontend/public/chains/     # chain logos
├── scripts/                    # debug + Test-Plan runner
├── docs/screenshots/           # README images
├── secrets/                    # kaggle.json (git-ignored)
└── archive/                    # local Kaggle dataset (git-ignored)
```

---

<div align="center">

Built with care — from a memory-tuned ETL to a shelf-tag RTL UI. 🛒💛

</div>
