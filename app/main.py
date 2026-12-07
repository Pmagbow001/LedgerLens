
import os
from datetime import date
from decimal import Decimal

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, Depends
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pwdlib import PasswordHash
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app.database import Base, engine, get_db
from app.models import User, Organization, Invoice, Payment, PaymentAudit

load_dotenv()
Base.metadata.create_all(bind=engine)

app = FastAPI(title="LedgerLens AI")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY", "change-this-secret-before-use"),
    https_only=False,
)

templates = Jinja2Templates(directory="app/templates")
passwords = PasswordHash.recommended()


def current_user(request, db):
    user_id = request.session.get("user_id")
    return db.get(User, user_id) if user_id else None


def page(req, name, **data):
    data["request"] = req
    return templates.TemplateResponse(
        request=req, name=name, context=data
    )


@app.get("/health")
def health():
    return {"status": "running", "app": "LedgerLens AI"}


@app.get("/")
def home(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db):
        return RedirectResponse("/dashboard", status_code=303)
    return page(request, "login.html", error=None)


@app.get("/register")
def register_page(request: Request):
    return page(request, "register.html", error=None)


@app.post("/register")
def register(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    business: str = Form(...),
    account_type: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.lower().strip()

    if db.scalar(select(User).where(User.email == email)):
        return page(request, "register.html", error="Email already registered.")

    if len(password) < 8:
        return page(request, "register.html", error="Password must be at least 8 characters.")

    org = Organization(name=business, account_type=account_type)
    db.add(org)
    db.flush()

    user = User(
        name=name,
        email=email,
        password=passwords.hash(password),
        organization_id=org.id,
    )

    db.add(user)
    db.commit()

    request.session["user_id"] = user.id
    return RedirectResponse("/dashboard", status_code=303)


@app.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.email == email.lower().strip()))

    if not user or not passwords.verify(password, user.password):
        return page(request, "login.html", error="Email or password is incorrect.")

    request.session["user_id"] = user.id
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    invoices = db.scalars(
        select(Invoice).where(Invoice.organization_id == user.organization_id)
    ).all()

    summary = []

    for invoice in invoices:
        paid = db.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0))
            .where(
                Payment.invoice_id == invoice.id,
                Payment.is_reversed == False,
            )
        )

        paid = Decimal(str(paid or 0))
        balance = invoice.amount - paid

        status = (
            "Unpaid" if paid == 0
            else "Partial" if balance > 0
            else "Paid" if balance == 0
            else "Overpaid"
        )

        summary.append({
            "invoice": invoice,
            "paid": paid,
            "balance": balance,
            "status": status,
        })

        latest_change = (
            select(func.max(PaymentAudit.created_at))
            .where(PaymentAudit.payment_id == Payment.id)
            .scalar_subquery()
        )

        payment_number = func.row_number().over(
            partition_by=Payment.invoice_id,
            order_by=Payment.id
        )

        payments = db.execute(
            select(Payment, Invoice.number, payment_number)
            .join(Invoice)
            .where(Invoice.organization_id == user.organization_id)
            .order_by(
                Invoice.number,
                latest_change.desc().nullslast(),
                Payment.paid_on.desc(),
            )
        ).all()
    
    return page(
    request,
    "dashboard.html",
    user=user,
    invoices=summary,
    invoice_count=len(invoices),
    payments=payments,
)


@app.get("/invoices/new")
def invoice_form(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    return page(request, "invoice.html", error=None)


@app.post("/invoices/new")
def add_invoice(
    request: Request,
    number: str = Form(...),
    supplier: str = Form(...),
    due_date: date = Form(...),
    currency: str = Form(...),
    amount: Decimal = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    if amount <= 0:
        return page(request, "invoice.html", error="Amount must be greater than zero.")

    duplicate = db.scalar(
        select(Invoice).where(
            Invoice.organization_id == user.organization_id,
            Invoice.number == number,
        )
    )

    if duplicate:
        return page(request, "invoice.html", error="That invoice number already exists.")

    invoice = Invoice(
        organization_id=user.organization_id,
        number=number,
        supplier=supplier,
        due_date=due_date,
        currency=currency.upper(),
        amount=amount,
    )

    db.add(invoice)
    db.commit()

    return RedirectResponse("/dashboard", status_code=303)


@app.get("/payments/new")
def payment_form(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    invoices = db.scalars(
        select(Invoice).where(Invoice.organization_id == user.organization_id)
    ).all()

    return page(request, "payment.html", invoices=invoices, error=None)


@app.post("/payments/new")
def add_payment(
    request: Request,
    invoice_id: int = Form(...),
    amount: Decimal = Form(...),
    paid_on: date = Form(...),
    reference: str = Form(""),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    invoice = db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == user.organization_id,
        )
    )

    invoices = db.scalars(
        select(Invoice).where(Invoice.organization_id == user.organization_id)
    ).all()

    if not invoice:
        return page(request, "payment.html", invoices=invoices, error="Choose a valid invoice.")

    if amount <= 0:
        return page(request, "payment.html", invoices=invoices, error="Amount must be greater than zero.")

    payment = Payment(
        invoice_id=invoice.id,
        amount=amount,
        paid_on=paid_on,
        reference=reference or None,
    )

    db.add(payment)
    db.commit()

    return RedirectResponse("/dashboard", status_code=303)


@app.get("/payments/{payment_id}")
def payment_details(
    payment_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    payment = db.scalar(
        select(Payment)
        .join(Invoice)
        .where(
            Payment.id == payment_id,
            Invoice.organization_id == user.organization_id,
        )
    )

    if not payment:
        return RedirectResponse("/dashboard", status_code=303)

    invoice = db.get(Invoice, payment.invoice_id)

    audits = db.scalars(
        select(PaymentAudit)
        .where(PaymentAudit.payment_id == payment.id)
        .order_by(PaymentAudit.created_at.desc())
    ).all()

    return page(
        request,
        "payment_detail.html",
        payment=payment,
        invoice=invoice,
        audits=audits,
    )


@app.get("/payments/{payment_id}/edit")
def edit_payment_form(
    payment_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    payment = db.scalar(
        select(Payment)
        .join(Invoice)
        .where(
            Payment.id == payment_id,
            Invoice.organization_id == user.organization_id,
        )
    )

    if not payment or payment.is_reversed:
        return RedirectResponse("/dashboard", status_code=303)

    return page(request, "payment_edit.html", payment=payment, error=None)


@app.post("/payments/{payment_id}/edit")
def edit_payment(
    payment_id: int,
    request: Request,
    amount: Decimal = Form(...),
    paid_on: date = Form(...),
    reference: str = Form(""),
    reason: str = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    payment = db.scalar(
        select(Payment)
        .join(Invoice)
        .where(
            Payment.id == payment_id,
            Invoice.organization_id == user.organization_id,
        )
    )

    if not payment or payment.is_reversed:
        return RedirectResponse("/dashboard", status_code=303)

    if amount <= 0 or not reason.strip():
        return page(
            request,
            "payment_edit.html",
            payment=payment,
            error="Enter a valid amount and correction reason.",
        )

    audit = PaymentAudit(
        payment_id=payment.id,
        organization_id=user.organization_id,
        user_id=user.id,
        action="edited",
        old_amount=payment.amount,
        new_amount=amount,
        old_paid_on=payment.paid_on,
        new_paid_on=paid_on,
        old_reference=payment.reference,
        new_reference=reference or None,
        reason=reason.strip(),
    )

    db.add(audit)

    payment.amount = amount
    payment.paid_on = paid_on
    payment.reference = reference or None

    db.commit()

    return RedirectResponse(f"/payments/{payment.id}", status_code=303)


@app.post("/payments/{payment_id}/reverse")
def reverse_payment(
    payment_id: int,
    request: Request,
    reason: str = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)

    if not user:
        return RedirectResponse("/", status_code=303)

    payment = db.scalar(
        select(Payment)
        .join(Invoice)
        .where(
            Payment.id == payment_id,
            Invoice.organization_id == user.organization_id,
        )
    )

    if not payment or payment.is_reversed:
        return RedirectResponse("/dashboard", status_code=303)

    if not reason.strip():
        return RedirectResponse(f"/payments/{payment.id}", status_code=303)

    audit = PaymentAudit(
        payment_id=payment.id,
        organization_id=user.organization_id,
        user_id=user.id,
        action="reversed",
        old_amount=payment.amount,
        new_amount=payment.amount,
        old_paid_on=payment.paid_on,
        new_paid_on=payment.paid_on,
        old_reference=payment.reference,
        new_reference=payment.reference,
        reason=reason.strip(),
    )

    db.add(audit)
    payment.is_reversed = True
    db.commit()

    return RedirectResponse(f"/payments/{payment.id}", status_code=303)
