# Fairfax Finance

A private, single-household USD ledger built with Streamlit and SQLite. Start with a dated balance for each asset and debt, then import cash flow and compare progress toward a savings goal.

## Run locally

Use Python 3.11 or newer. From a virtual environment in the repository directory:

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` and set a long, unique household password. The example contains only empty credentials. For Community Cloud, paste the TOML into the app's **Settings → Secrets** and choose private viewer access. Keep credentials, statement exports, and database backups outside source control. The login gates every ledger page and sync action. Run hosted instances over HTTPS.

## Storage

The default database is `data/ledger.sqlite3`. Set `ledger.database_path` to a private path on persistent storage. SQLite is an unencrypted file. Protect it with OS permissions and encrypted storage. Back up the file with the app stopped. Community Cloud local files can disappear on restart or redeployment. Use local or persistent-volume hosting for the authoritative ledger.

## Bring in accounts

- **YNAB.** Set a personal access token and one explicit USD plan UUID in the secrets. Use Connections → Find YNAB plans to see the names and exact IDs available to your token, then save the desired plan_id in Secrets and click Sync YNAB. A full refresh replaces that plan's stored transaction history atomically and records today's account balances. Splits use their component categories. Transfers between linked accounts are skipped. English Ready to Assign inflows count as income, categorized refunds reduce spending, and uncategorized activity appears for review. The importer assumes the standard English starting balance and reconciliation payee names. Review unusual payees and category conventions against YNAB. Use one plan per database.
- **Schwab.** Supply an already-authorized OAuth bearer access token for Accounts and Trading under schwab.access_token. The app reads account liquidation values using the accounts endpoint. Optionally set app_key, app_secret, and refresh_token under [schwab]. Sync exchanges these credentials for access when the access token is absent or rejected with 401. Obtain the tokens by completing Schwab OAuth authorization for your registered Accounts and Trading app. When the refresh grant expires, authorize again and update Secrets. Access and refresh tokens are distinct from the developer app key and secret.
- **Retirement, loans, and physical assets.** Enter a dated value under Accounts & valuations, using the same name for later snapshots. Enter debt as negative. Saving the same account and date replaces that valuation. Historical statement balances can be entered this way.
- **Overlapping accounts.** On-budget YNAB accounts are included by default. New tracking accounts start included. Previously saved coverage choices are preserved. Use the coverage selector to choose one representation of each real account before interpreting net worth. Coverage affects new snapshots. Saved snapshots retain the reviewed balances.

## Snapshots and projections

Sync YNAB in the sidebar once after upgrading to classify existing accounts. Cash contains on-budget accounts and their signed debts. Assets contains tracking accounts, Schwab and manual valuations. Review account coverage for duplicate representations of an account.

Configure the Supabase session pooler in `supabase.database_url`. Saving creates the private schema `fairfax_finance` and its snapshots table using the configured database role. Leave this schema outside Supabase's exposed API schemas. The local SQLite working ledger remains separate. Saving freezes account values, labels and valuation dates together. An identical save of the same scope on the same day reuses the existing record. Save a full household snapshot for a combined historical total.

Historical Data supports account trends, scope totals, comparisons and reopening individual saves. Model can start from current or archived balances. Adjust the historical monthly surplus estimate and choose which balances receive stochastic returns. The forecast uses fixed nominal cash flows and annualized volatility. It excludes taxes, fees and inflation.
