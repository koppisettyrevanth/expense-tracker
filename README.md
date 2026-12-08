# SpendWise

A calm, private personal-finance tracker built with Flask and SQLite. Record everyday spending, keep category budgets in view, and understand your month without connecting a bank account or sending financial data to a service.

## What it does

- **One private account:** first-run password setup, secure password hashing, sign-in/out, and no public registration or role system.
- **Expense management:** add, edit, and delete transactions with amount, date, category, merchant, and an optional note.
- **Budgets:** create monthly overall or category-specific limits. The overview shows progress and calls out overspending.
- **At-a-glance dashboard:** current-month totals, transaction count, six-month trend, category breakdown, budget check-in, and recent activity.
- **Searchable history:** search merchant/notes and filter by category and date range.
- **CSV export:** download transaction history in a spreadsheet-friendly format. Formula-leading text is neutralized during export.
- **Responsive website and installable app:** a public product homepage and a private finance workspace, with a Progressive Web App install option on supported browsers.
- **Privacy-first app shell:** only static interface assets are cached for installation; account pages and financial records are always requested from the server and are not stored by the service worker.

SpendWise is intentionally single-user. Its SQLite database is local to the application unless you configure a different database URL. It has no bank integrations, telemetry, or multi-user roles. The installed app requires an internet connection to access your account.

## Run locally

Requires Python 3.10 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:SPENDWISE_SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
python -m flask --app app run --debug
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). On first run, create a password of at least 10 characters. The database is created in the ignored `instance` directory. Back it up securely if you need to preserve your records; never commit the database or backups.

For a Unix-like shell:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export SPENDWISE_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m flask --app app run --debug
```

The development secret is generated automatically when `SPENDWISE_SECRET_KEY` is unset, but sessions will be invalidated if the application restarts. Set a stable random secret in your local environment for a persistent sign-in.

## Production

Use a persistent, private database and set a long, unique `SPENDWISE_SECRET_KEY` and `SPENDWISE_SETUP_TOKEN` through your deployment environment. Set `SPENDWISE_ENV=production`; application startup fails if either secret is missing, and secure session cookies are enabled. The setup code is required to create the first account, preventing a stranger from claiming a fresh public deployment. Do not put secrets in source control.

Install dependencies and serve the WSGI entry point with a production server, for example:

```sh
SPENDWISE_ENV=production SPENDWISE_SECRET_KEY='your-secret-from-a-secret-manager' SPENDWISE_SETUP_TOKEN='your-private-first-run-code' gunicorn wsgi:app
```

Configure HTTPS at the serving layer. Gunicorn is not installed on Windows; use a WSGI server supported by your production host.

### Deploying on PythonAnywhere

PythonAnywhere offers a public `yourusername.pythonanywhere.com` address. Create/sign in to an account, then:

1. Open a Bash console, clone this public repository, create a virtual environment using a Python version supported by your account, and install `requirements.txt`.
2. In the Web tab, add a **Manual configuration** web app using the same Python version and select the virtual environment.
3. In the PythonAnywhere WSGI configuration file (outside this repository), add the project directory to `sys.path`, set `SPENDWISE_ENV=production`, and set the following values **in that private WSGI file** before importing the app:

   ```python
   import os
   os.environ["SPENDWISE_ENV"] = "production"
   os.environ["SPENDWISE_SECRET_KEY"] = "generate-and-enter-a-private-random-secret"
   os.environ["SPENDWISE_SETUP_TOKEN"] = "generate-and-enter-a-separate-private-setup-code"
   os.environ["SPENDWISE_DATABASE_URL"] = "sqlite:////home/YOUR_USERNAME/expense-tracker/instance/spendwise.sqlite3"
   ```

   Keep that WSGI file private; never commit real values. The absolute SQLite path keeps the database on your persistent account storage.
4. Import `application` from `wsgi` in the PythonAnywhere WSGI file, save it, and reload the web app.
5. Visit your public HTTPS address and create the account using the private setup code. The deployed database starts empty; local passwords and records are not copied.

Optional configuration:

| Variable | Default | Description |
|---|---|---|
| `SPENDWISE_ENV` | `development` | Use `production` to enable secure cookies and require a secret. |
| `SPENDWISE_SECRET_KEY` | Random per process | Flask session and CSRF signing key. Keep it stable and secret. |
| `SPENDWISE_SETUP_TOKEN` | Unset | Required in production; protects first-run account setup. |
| `SPENDWISE_DATABASE_URL` | `sqlite:///spendwise.sqlite3` | SQLAlchemy database URL. SQLite data is stored under `instance/`. |

## Run tests

```sh
python -m pytest
```

Tests use isolated temporary SQLite databases and never access personal finance data.

## Privacy and security notes

- Passwords are stored as Werkzeug-generated password hashes, never as plaintext.
- Flask-WTF protects state-changing forms with CSRF tokens.
- Production first-run setup requires a private owner code configured as `SPENDWISE_SETUP_TOKEN`.
- Session cookies are HTTP-only and `SameSite=Lax`; production cookies are also `Secure`.
- Input is validated server-side, including positive monetary amounts, bounded text, dates, and predefined categories.
- First-run setup creates exactly one account; it is disabled after setup. There are no roles or public signup.
- Keep `instance/`, `.env` files, SQLite files, and backups private. The included `.gitignore` excludes them.

SpendWise is a personal record-keeping tool, not financial, tax, or investment advice.
