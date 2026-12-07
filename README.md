# LedgerLens AI — simple MVP

A beginner-friendly first version of LedgerLens AI using Python, FastAPI, PostgreSQL, HTML and CSS. The pages are rendered by FastAPI with Jinja templates, so there is no frontend JavaScript.

## Included
- Register and sign in
- Create an SME or accounting-firm workspace
- Add invoices
- Record one or more payments against an invoice
- See paid, partial, unpaid and overpaid balances
- Keep totals in their original currency

## Not included yet
AI document reading, statement uploads, bank connections, accounting-firm client management, audit history, reports and production security. We will add these in later milestones.

## Setup (Windows / VS Code)

Create the PostgreSQL database once:

```sql
CREATE DATABASE ledgerlens_db;
```

Open this project folder in VS Code. In the terminal:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and put in your PostgreSQL password and a long secret key.

```env
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/ledgerlens_db
SECRET_KEY=use-a-long-random-secret-here
```

Start the app:

```powershell
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000

Health check: http://127.0.0.1:8000/health

## Try it

1. Register an account.
2. Add an invoice. Example: INV-001, Supplier A, NGN 500000.
3. Record a payment of NGN 200000.
4. Record another payment of NGN 150000.
5. The dashboard should show NGN 350000 paid and NGN 150000 outstanding.

## Notes

This is a local learning MVP, not ready for real customer financial data. Before production, we need database migrations, CSRF protection, stricter validation and permissions, secure cookie settings, backups, monitoring and a security review. Do not upload `.env` or real financial records to GitHub.
