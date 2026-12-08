from __future__ import annotations

import csv
import hmac
import io
import os
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from functools import wraps

from flask import (
    Flask,
    Response,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from wtforms import (
    DateField,
    DecimalField,
    PasswordField,
    SelectField,
    SelectChoice,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

db = SQLAlchemy()
csrf = CSRFProtect()

CATEGORIES = [
    "Food & dining",
    "Transport",
    "Shopping",
    "Bills & utilities",
    "Health",
    "Entertainment",
    "Travel",
    "Home",
    "Education",
    "Other",
]
OVERALL_CATEGORY = "All categories"


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    occurred_on = db.Column(db.Date, nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, index=True)
    merchant = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(240), nullable=False, default="")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class Budget(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    month = db.Column(db.String(7), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    __table_args__ = (
        db.UniqueConstraint("month", "category", name="uq_budget_month_category"),
    )


class ExpenseForm(FlaskForm):
    amount = DecimalField(
        "Amount",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0.01"), max=Decimal("9999999999.99"))],
    )
    occurred_on = DateField("Date", validators=[DataRequired()], default=date.today)
    category = SelectField(
        "Category",
        choices=[SelectChoice(category, category) for category in CATEGORIES],
        validators=[DataRequired()],
    )
    merchant = StringField(
        "Merchant",
        validators=[DataRequired(), Length(max=100)],
    )
    description = TextAreaField("Note", validators=[Optional(), Length(max=240)])
    submit = SubmitField("Save expense")


class BudgetForm(FlaskForm):
    month = StringField(
        "Month",
        validators=[DataRequired(), Length(min=7, max=7)],
        default=lambda: date.today().strftime("%Y-%m"),
    )
    category = SelectField(
        "Budget category",
        choices=[SelectChoice(OVERALL_CATEGORY, OVERALL_CATEGORY)]
        + [SelectChoice(category, category) for category in CATEGORIES],
        validators=[DataRequired()],
    )
    amount = DecimalField(
        "Monthly limit",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0.01"), max=Decimal("9999999999.99"))],
    )
    submit = SubmitField("Save budget")

    def validate_month(self, field):
        try:
            datetime.strptime(field.data, "%Y-%m")
        except (TypeError, ValueError):
            raise ValidationError("Choose a valid month.")


class SetupForm(FlaskForm):
    setup_token = StringField(
        "Owner setup code",
        validators=[Optional(), Length(max=128)],
    )
    password = PasswordField(
        "Create a password",
        validators=[DataRequired(), Length(min=10, max=128)],
    )
    confirm_password = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create my account")


class LoginForm(FlaskForm):
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign in")


def create_app(test_config=None):
    project_root = os.path.dirname(os.path.abspath(__file__))
    if os.name == "nt":
        drive_separator = project_root.find(":\\")
        if drive_separator > 0:
            project_root = project_root[drive_separator - 1 :]
    app = Flask(__name__, instance_relative_config=True, root_path=project_root)
    environment = os.environ.get("SPENDWISE_ENV", "development").lower()
    secret_key = os.environ.get("SPENDWISE_SECRET_KEY")
    setup_token = os.environ.get("SPENDWISE_SETUP_TOKEN")
    if environment == "production":
        if not secret_key:
            raise RuntimeError("SPENDWISE_SECRET_KEY must be set in production.")
        if not setup_token:
            raise RuntimeError("SPENDWISE_SETUP_TOKEN must be set in production.")

    app.config.from_mapping(
        SECRET_KEY=secret_key or secrets.token_hex(32),
        SPENDWISE_ENVIRONMENT=environment,
        SPENDWISE_SETUP_TOKEN=setup_token,
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "SPENDWISE_DATABASE_URL", "sqlite:///spendwise.sqlite3"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=environment == "production",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14,
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    csrf.init_app(app)

    @app.before_request
    def load_user():
        g.user = db.session.get(User, 1) if session.get("user_id") == 1 else None

    def login_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                flash("Sign in to continue.", "info")
                return redirect(url_for("login"))
            return view(**kwargs)

        return wrapped_view

    @app.context_processor
    def inject_template_values():
        return {
            "categories": CATEGORIES,
            "current_month": date.today().strftime("%Y-%m"),
            "today": date.today(),
        }

    @app.get("/")
    def index():
        if g.user is not None:
            return redirect(url_for("dashboard"))
        return render_template(
            "home.html",
            setup_required=db.session.get(User, 1) is None,
        )

    @app.get("/service-worker.js")
    def service_worker():
        response = send_from_directory(
            app.static_folder,
            "service-worker.js",
            mimetype="application/javascript",
        )
        response.headers["Service-Worker-Allowed"] = "/"
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if db.session.get(User, 1) is not None:
            return redirect(url_for("login") if g.user is None else url_for("dashboard"))
        form = SetupForm()
        if form.validate_on_submit():
            if app.config["SPENDWISE_ENVIRONMENT"] == "production" and not hmac.compare_digest(
                form.setup_token.data or "", app.config["SPENDWISE_SETUP_TOKEN"]
            ):
                flash("The owner setup code is invalid.", "error")
                return render_template("setup.html", form=form)
            db.session.add(
                User(id=1, password_hash=generate_password_hash(form.password.data))
            )
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Your account is already set up. Please sign in.", "info")
                return redirect(url_for("login"))
            session.clear()
            session["user_id"] = 1
            session.permanent = True
            flash("Your private account is ready. Welcome to SpendWise.", "success")
            return redirect(url_for("dashboard"))
        return render_template("setup.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if db.session.get(User, 1) is None:
            return redirect(url_for("setup"))
        if g.user is not None:
            return redirect(url_for("dashboard"))
        form = LoginForm()
        if form.validate_on_submit():
            user = db.session.get(User, 1)
            if user and check_password_hash(user.password_hash, form.password.data):
                session.clear()
                session["user_id"] = 1
                session.permanent = True
                return redirect(url_for("dashboard"))
            flash("That password didn’t match. Try again.", "error")
        return render_template("login.html", form=form)

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        flash("You’re signed out. Your data stays on this device.", "info")
        return redirect(url_for("login"))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        today = date.today()
        month = today.strftime("%Y-%m")
        month_start = today.replace(day=1)
        month_expenses = db.session.scalars(
            select(Expense)
            .where(Expense.occurred_on >= month_start, Expense.occurred_on <= today)
            .order_by(Expense.occurred_on.desc(), Expense.id.desc())
        ).all()
        month_total = sum((expense.amount for expense in month_expenses), Decimal("0.00"))

        six_months = []
        cursor = today.replace(day=1)
        for _ in range(5, -1, -1):
            year = cursor.year
            month_number = cursor.month - _
            while month_number < 1:
                year -= 1
                month_number += 12
            six_months.append((year, month_number))
        trend = []
        for year, month_number in six_months:
            start = date(year, month_number, 1)
            end = date(year + (month_number == 12), month_number % 12 + 1, 1)
            total = db.session.scalar(
                select(func.coalesce(func.sum(Expense.amount), 0)).where(
                    Expense.occurred_on >= start, Expense.occurred_on < end
                )
            )
            trend.append(
                {
                    "label": start.strftime("%b"),
                    "month": start.strftime("%Y-%m"),
                    "total": Decimal(total),
                }
            )
        max_trend = max((item["total"] for item in trend), default=Decimal("0"))
        for item in trend:
            item["width"] = (
                max(4, int(item["total"] / max_trend * 100)) if max_trend else 0
            )

        category_rows = db.session.execute(
            select(Expense.category, func.sum(Expense.amount).label("total"))
            .where(Expense.occurred_on >= month_start, Expense.occurred_on <= today)
            .group_by(Expense.category)
            .order_by(func.sum(Expense.amount).desc())
        ).all()
        category_total = sum((Decimal(row.total) for row in category_rows), Decimal("0"))
        categories_summary = [
            {
                "name": row.category,
                "total": Decimal(row.total),
                "width": int(Decimal(row.total) / category_total * 100)
                if category_total
                else 0,
            }
            for row in category_rows
        ]
        budgets = db.session.scalars(
            select(Budget).where(Budget.month == month).order_by(Budget.category)
        ).all()
        budget_summary = []
        for budget in budgets:
            spent = sum(
                (
                    expense.amount
                    for expense in month_expenses
                    if budget.category == OVERALL_CATEGORY
                    or expense.category == budget.category
                ),
                Decimal("0.00"),
            )
            percentage = int(spent / budget.amount * 100) if budget.amount else 0
            budget_summary.append(
                {
                    "budget": budget,
                    "spent": spent,
                    "percentage": percentage,
                    "width": min(percentage, 100),
                    "over": spent > budget.amount,
                }
            )
        recent = db.session.scalars(
            select(Expense).order_by(Expense.occurred_on.desc(), Expense.id.desc()).limit(5)
        ).all()
        return render_template(
            "dashboard.html",
            month_total=month_total,
            expense_count=len(month_expenses),
            trend=trend,
            categories_summary=categories_summary,
            budgets=budget_summary,
            recent=recent,
        )

    @app.route("/expenses", methods=["GET"])
    @login_required
    def expenses():
        query = select(Expense)
        search = request.args.get("q", "").strip()[:100]
        category = request.args.get("category", "")
        start = request.args.get("start", "")
        end = request.args.get("end", "")
        if search:
            query = query.where(
                or_(
                    Expense.merchant.ilike(f"%{search}%"),
                    Expense.description.ilike(f"%{search}%"),
                )
            )
        if category in CATEGORIES:
            query = query.where(Expense.category == category)
        if start:
            try:
                query = query.where(Expense.occurred_on >= date.fromisoformat(start))
            except ValueError:
                flash("The start date wasn’t valid, so it was ignored.", "error")
        if end:
            try:
                query = query.where(Expense.occurred_on <= date.fromisoformat(end))
            except ValueError:
                flash("The end date wasn’t valid, so it was ignored.", "error")
        records = db.session.scalars(
            query.order_by(Expense.occurred_on.desc(), Expense.id.desc())
        ).all()
        return render_template(
            "expenses.html",
            expenses=records,
            search=search,
            selected_category=category if category in CATEGORIES else "",
            start=start,
            end=end,
        )

    @app.route("/expenses/new", methods=["GET", "POST"])
    @login_required
    def new_expense():
        form = ExpenseForm()
        if form.validate_on_submit():
            expense = Expense(
                amount=form.amount.data,
                occurred_on=form.occurred_on.data,
                category=form.category.data,
                merchant=form.merchant.data.strip(),
                description=(form.description.data or "").strip(),
            )
            db.session.add(expense)
            db.session.commit()
            flash("Expense added.", "success")
            return redirect(url_for("expenses"))
        return render_template("expense_form.html", form=form, title="Add an expense")

    @app.route("/expenses/<int:expense_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_expense(expense_id):
        expense = db.get_or_404(Expense, expense_id)
        form = ExpenseForm(obj=expense)
        if form.validate_on_submit():
            expense.amount = form.amount.data
            expense.occurred_on = form.occurred_on.data
            expense.category = form.category.data
            expense.merchant = form.merchant.data.strip()
            expense.description = (form.description.data or "").strip()
            db.session.commit()
            flash("Expense updated.", "success")
            return redirect(url_for("expenses"))
        return render_template(
            "expense_form.html", form=form, title="Edit expense", expense=expense
        )

    @app.post("/expenses/<int:expense_id>/delete")
    @login_required
    def delete_expense(expense_id):
        expense = db.get_or_404(Expense, expense_id)
        db.session.delete(expense)
        db.session.commit()
        flash("Expense deleted.", "success")
        return redirect(url_for("expenses"))

    @app.route("/budgets", methods=["GET", "POST"])
    @login_required
    def budgets():
        form = BudgetForm()
        if form.validate_on_submit():
            existing = db.session.scalar(
                select(Budget).where(
                    Budget.month == form.month.data,
                    Budget.category == form.category.data,
                )
            )
            if existing:
                existing.amount = form.amount.data
                flash("Budget updated.", "success")
            else:
                db.session.add(
                    Budget(
                        month=form.month.data,
                        category=form.category.data,
                        amount=form.amount.data,
                    )
                )
                flash("Budget added.", "success")
            db.session.commit()
            return redirect(url_for("budgets"))
        all_budgets = db.session.scalars(
            select(Budget).order_by(Budget.month.desc(), Budget.category)
        ).all()
        return render_template("budgets.html", form=form, budgets=all_budgets)

    @app.post("/budgets/<int:budget_id>/delete")
    @login_required
    def delete_budget(budget_id):
        budget = db.get_or_404(Budget, budget_id)
        db.session.delete(budget)
        db.session.commit()
        flash("Budget deleted.", "success")
        return redirect(url_for("budgets"))

    @app.get("/expenses/export.csv")
    @login_required
    def export_expenses():
        records = db.session.scalars(
            select(Expense).order_by(Expense.occurred_on.desc(), Expense.id.desc())
        ).all()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["Date", "Merchant", "Category", "Amount", "Note"])
        for expense in records:
            values = [
                expense.occurred_on.isoformat(),
                expense.merchant,
                expense.category,
                f"{expense.amount:.2f}",
                expense.description,
            ]
            writer.writerow(
                [
                    "'"
                    + value
                    if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@"))
                    or value.startswith(("\t", "\r"))
                    else value
                    for value in values
                ]
            )
        response = make_response(
            Response(output.getvalue(), mimetype="text/csv; charset=utf-8")
        )
        response.headers["Content-Disposition"] = "attachment; filename=spendwise-expenses.csv"
        response.headers["Cache-Control"] = "no-store"
        return response

    with app.app_context():
        db.create_all()

    return app


app = create_app()
