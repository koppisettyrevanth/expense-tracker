import csv
import io
import json
from datetime import date
from decimal import Decimal

import pytest

from app import Budget, Expense, User, create_app, db


def test_wsgi_exposes_pythonanywhere_entrypoint():
    from wsgi import app as flask_app, application

    assert application is flask_app


def test_public_homepage_and_installable_app_shell(client):
    homepage = client.get("/")
    assert homepage.status_code == 200
    assert b"Create your private account" in homepage.data
    assert b"aria-label=\"Privacy features\"" in homepage.data

    manifest_response = client.get("/static/manifest.webmanifest")
    manifest = json.loads(manifest_response.get_data(as_text=True))
    assert manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"
    assert client.get("/static/icon.svg").status_code == 200

    service_worker = client.get("/service-worker.js")
    assert service_worker.status_code == 200
    assert service_worker.headers["Service-Worker-Allowed"] == "/"
    assert "url.pathname.startsWith(\"/static/\")" in service_worker.get_data(as_text=True)

    setup_account(client)
    client.post("/logout")
    returning_user_home = client.get("/")
    assert b"Sign in to your account" in returning_user_home.data


@pytest.fixture()
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key-not-for-production",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.sqlite3'}",
            "WTF_CSRF_ENABLED": False,
        }
    )
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def setup_account(client, password="secure-test-password"):
    return client.post(
        "/setup",
        data={"password": password, "confirm_password": password},
        follow_redirects=True,
    )


def sign_in(client, password="secure-test-password"):
    return client.post("/login", data={"password": password}, follow_redirects=True)


def test_first_run_setup_hashes_password_and_disables_signup(client, app):
    static_css = client.get("/static/style.css")
    assert static_css.status_code == 200

    response = setup_account(client)

    assert response.status_code == 200
    assert b"Your money, at a glance." in response.data
    with app.app_context():
        account = db.session.get(User, 1)
        assert account is not None
        assert account.password_hash != "secure-test-password"
    second_setup = client.get("/setup")
    assert second_setup.status_code == 302
    assert second_setup.headers["Location"].endswith("/dashboard")


def test_setup_requires_a_strong_enough_password(client, app):
    response = client.post(
        "/setup",
        data={"password": "short", "confirm_password": "short"},
    )

    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(User, 1) is None


def test_csrf_rejects_state_changes_without_a_token(client, app):
    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        "/setup",
        data={"password": "secure-test-password", "confirm_password": "secure-test-password"},
    )

    assert response.status_code == 400


def test_production_setup_requires_owner_token(client, app):
    app.config["SPENDWISE_ENVIRONMENT"] = "production"
    app.config["SPENDWISE_SETUP_TOKEN"] = "private-owner-setup-code"
    setup_data = {
        "password": "secure-test-password",
        "confirm_password": "secure-test-password",
    }

    rejected = client.post("/setup", data=setup_data)
    assert b"owner setup code is invalid" in rejected.data

    setup_data["setup_token"] = "private-owner-setup-code"
    accepted = client.post("/setup", data=setup_data, follow_redirects=True)
    assert accepted.status_code == 200
    assert b"Your money, at a glance." in accepted.data


def test_login_logout_and_private_routes(client):
    setup_account(client)
    client.post("/logout", follow_redirects=True)

    assert client.get("/dashboard").status_code == 302
    assert sign_in(client).status_code == 200
    assert client.get("/dashboard").status_code == 200
    client.post("/logout")
    assert client.get("/expenses").status_code == 302


def test_expense_crud_and_category_filter(client, app):
    setup_account(client)
    response = client.post(
        "/expenses/new",
        data={
            "amount": "18.50",
            "occurred_on": "2026-12-01",
            "category": "Food & dining",
            "merchant": "Market",
            "description": "Weekly groceries",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Market" in response.data

    filtered = client.get("/expenses?category=Transport")
    assert b"Market" not in filtered.data
    with app.app_context():
        expense = db.session.scalar(db.select(Expense))
        expense_id = expense.id
        assert expense.amount == Decimal("18.50")
    edited = client.post(
        f"/expenses/{expense_id}/edit",
        data={
            "amount": "20.00",
            "occurred_on": "2026-12-01",
            "category": "Food & dining",
            "merchant": "Market",
            "description": "",
        },
        follow_redirects=True,
    )
    assert b"$20.00" in edited.data
    deleted = client.post(f"/expenses/{expense_id}/delete", follow_redirects=True)
    assert b"No transactions found" in deleted.data
    with app.app_context():
        assert db.session.scalar(db.select(Expense)) is None


def test_budget_upsert_and_dashboard_over_budget_indicator(client, app):
    setup_account(client)
    client.post(
        "/budgets",
        data={"month": date.today().strftime("%Y-%m"), "category": "Food & dining", "amount": "10"},
    )
    client.post(
        "/expenses/new",
        data={
            "amount": "12.25",
            "occurred_on": date.today().isoformat(),
            "category": "Food & dining",
            "merchant": "Cafe",
            "description": "",
        },
    )

    dashboard = client.get("/dashboard")
    assert b"Over by $2.25" in dashboard.data
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(Budget.id))) == 1


def test_csv_export_is_private_and_neutralizes_spreadsheet_formulas(client, app):
    setup_account(client)
    client.post(
        "/expenses/new",
        data={
            "amount": "3.25",
            "occurred_on": date.today().isoformat(),
            "category": "Other",
            "merchant": "=1+1",
            "description": "@SUM(A1:A2)",
        },
    )
    client.post("/logout")
    assert client.get("/expenses/export.csv").status_code == 302
    sign_in(client)
    response = client.get("/expenses/export.csv")

    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[1][1] == "'=1+1"
    assert rows[1][4] == "'@SUM(A1:A2)"
    assert response.headers["Cache-Control"] == "no-store"


def test_production_requires_configured_secret(monkeypatch):
    monkeypatch.setenv("SPENDWISE_ENV", "production")
    monkeypatch.delenv("SPENDWISE_SECRET_KEY", raising=False)

    with pytest.raises(RuntimeError, match="SPENDWISE_SECRET_KEY"):
        create_app({"TESTING": True})


def test_production_requires_configured_setup_token(monkeypatch):
    monkeypatch.setenv("SPENDWISE_ENV", "production")
    monkeypatch.setenv("SPENDWISE_SECRET_KEY", "production-secret-for-test")
    monkeypatch.delenv("SPENDWISE_SETUP_TOKEN", raising=False)

    with pytest.raises(RuntimeError, match="SPENDWISE_SETUP_TOKEN"):
        create_app({"TESTING": True})
