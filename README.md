# Stadi Soka-Ticket System

## Stadium Ticketing System with TOTP Authentication, Buyback, and Wallet

### Features
- 🔐 TOTP-based ticket authentication (no screenshot fraud)
- 👥 Group bundles (3 or 5 seats with discounts)
- 💰 Integrated wallet with 2% withdrawal fee
- 🔄 Platform buyback (90% single, 80% group)
- 🗺️ Interactive seat map with real-time availability
- 🎲 Random seat mode (<30 seconds purchase)
- 🚪 Offline gate validation with re-entry support
- 📊 Admin analytics dashboard with Chart.js
- 💳 M-Pesa integration with callback rollback

### Installation

```bash
git clone <repo-url>
cd stadi_soka_ticket
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_data.py
python app.py