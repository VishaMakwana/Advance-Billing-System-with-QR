import secrets
import time
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.http import require_POST

from .forms import (
    CustomerForm,
    InvoiceForm,
    InvoiceItemFormSet,
    PasswordResetOTPForm,
    PasswordResetRequestForm,
    ProfileForm,
    ProductForm,
    RegisterForm,
)
from .models import Customer, Invoice, InvoiceItem, PasswordResetOTP, Product, Profile

PASSWORD_RESET_OTP_SESSION_KEY = "password_reset_otp"
PASSWORD_RESET_USER_SESSION_KEY = "password_reset_user_id"
OTP_TTL_SECONDS = 600
OTP_RESEND_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS = 4


def register(request):
    if request.user.is_authenticated:
        return redirect_by_role(request.user)

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save(commit=False)
            user.set_password(form.cleaned_data["password"])
            user.save()
            Profile.objects.create(user=user, role=form.cleaned_data["role"])

        messages.success(request, "Your account is ready. Please log in.")
        return redirect("login")

    return render(request, "Accounts/register.html", {"form": form})


def custom_login(request):
    if request.user.is_authenticated:
        return redirect_by_role(request.user)

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            return redirect_by_role(user)
        messages.error(request, "Invalid username or password.")

    return render(request, "Accounts/login.html")


def admin_login(request):
    return _role_login(request, "admin")


def distributor_login(request):
    return _role_login(request, "distributor")


def _role_login(request, portal):
    if request.user.is_authenticated:
        return redirect_by_role(request.user)

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            allowed = _is_admin(user) if portal == "admin" else _is_distributor(user)
            if allowed:
                login(request, user)
                return redirect_by_role(user)
        messages.error(request, "Invalid username or password.")

    portal_details = {
        "admin": {
            "title": "Admin sign in",
            "description": "Manage users and oversee billing operations.",
            "letter": "A",
            "route_name": "admin_login",
        },
        "distributor": {
            "title": "Distributor sign in",
            "description": "Access your invoices and business workspace.",
            "letter": "D",
            "route_name": "distributor_login",
        },
    }[portal]
    return render(
        request,
        "Accounts/role_login.html",
        {
            **portal_details,
            "portal": portal,
        },
    )


def password_reset_request(request):
    if request.method == "GET" and request.GET.get("change") == "1":
        _delete_password_reset_otp(request)
        request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)

    PasswordResetOTP.objects.filter(expires_at__lte=timezone.now()).delete()
    state = _get_active_otp_state(request)
    if request.method == "POST":
        form = PasswordResetRequestForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"].strip().lower()
            user = User.objects.filter(email__iexact=email, is_active=True).first()
            if state and state.email != email:
                state.delete()
                state = None
            if (
                state
                and (timezone.now() - state.sent_at).total_seconds() < OTP_RESEND_SECONDS
            ):
                remaining = OTP_RESEND_SECONDS - int(
                    (timezone.now() - state.sent_at).total_seconds()
                )
                messages.info(request, f"Please wait {remaining} seconds before requesting another code.")
            elif state and state.send_count >= OTP_MAX_SENDS:
                messages.error(request, "You have reached the code resend limit. Request a new code later.")
            else:
                _send_password_reset_otp(request, email, user, state)
                messages.info(
                    request,
                    "If an account exists for that email, a verification code has been sent.",
                )
            return redirect("password_reset")
    else:
        form = PasswordResetRequestForm()

    state = _get_active_otp_state(request)
    return render(
        request,
        "Accounts/password_reset_form.html",
        {
            "form": form,
            "otp_form": PasswordResetOTPForm(),
            "otp_sent": bool(state),
            "email": state.email if state else "",
            "resend_wait": (
                max(
                    0,
                    OTP_RESEND_SECONDS
                    - int((timezone.now() - state.sent_at).total_seconds()),
                )
                if state
                else 0
            ),
        },
    )


def password_reset_verify(request):
    if request.method != "POST":
        return redirect("password_reset")

    state = _get_active_otp_state(request)
    if not state:
        messages.error(request, "Your code expired. Request a new one.")
        return redirect("password_reset")
    if state.attempts >= OTP_MAX_ATTEMPTS:
        _delete_password_reset_otp(request, state)
        messages.error(request, "Too many incorrect attempts. Request a new code.")
        return redirect("password_reset")

    form = PasswordResetOTPForm(request.POST)
    valid_code = (
        form.is_valid()
        and state.otp_digest
        and constant_time_compare(
            state.otp_digest,
            _otp_digest(form.cleaned_data["otp"]),
        )
    )
    if not valid_code:
        state.attempts += 1
        state.save(update_fields=["attempts"])
        if state.attempts >= OTP_MAX_ATTEMPTS:
            _delete_password_reset_otp(request, state)
            messages.error(request, "Too many incorrect attempts. Request a new code.")
            return redirect("password_reset")
        messages.error(request, "That code is invalid. Check it and try again.")
        return redirect("password_reset")

    user = User.objects.filter(
        pk=state.user_id,
        email__iexact=state.email,
        is_active=True,
    ).first()
    if user is None:
        messages.error(request, "That code is invalid. Request a new code.")
        _delete_password_reset_otp(request, state)
        return redirect("password_reset")

    _delete_password_reset_otp(request, state)
    request.session[PASSWORD_RESET_USER_SESSION_KEY] = {
        "user_id": user.pk,
        "expires_at": time.time() + OTP_TTL_SECONDS,
    }
    request.session.set_expiry(OTP_TTL_SECONDS)
    return redirect("password_reset_new_password")


def password_reset_resend(request):
    if request.method != "POST":
        return redirect("password_reset")

    state = _get_active_otp_state(request)
    if not state:
        messages.error(request, "Your code expired. Request a new one.")
        return redirect("password_reset")

    elapsed = (timezone.now() - state.sent_at).total_seconds()
    if elapsed < OTP_RESEND_SECONDS:
        remaining = OTP_RESEND_SECONDS - int(elapsed)
        messages.info(request, f"Please wait {remaining} seconds before requesting another code.")
        return redirect("password_reset")
    if state.send_count >= OTP_MAX_SENDS:
        messages.error(request, "You have reached the code resend limit. Request a new code later.")
        return redirect("password_reset")

    user = User.objects.filter(pk=state.user_id, is_active=True).first()
    _send_password_reset_otp(request, state.email, user, state)
    messages.info(
        request,
        "If an account exists for that email, a new verification code has been sent.",
    )
    return redirect("password_reset")


def password_reset_new_password(request):
    reset_state = request.session.get(PASSWORD_RESET_USER_SESSION_KEY)
    if not reset_state or reset_state["expires_at"] <= time.time():
        request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
        messages.error(request, "Your verification expired. Request a new code.")
        return redirect("password_reset")

    user = User.objects.filter(pk=reset_state["user_id"], is_active=True).first()
    if user is None:
        request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
        messages.error(request, "Your verification expired. Request a new code.")
        return redirect("password_reset")

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
        messages.success(request, "Your password was reset. Please sign in.")
        return redirect("login")

    return render(
        request,
        "Accounts/password_reset_password.html",
        {"form": form},
    )


def _otp_digest(code):
    return salted_hmac("accounts.password_reset_otp", code).hexdigest()


def _get_active_otp_state(request):
    state_id = request.session.get(PASSWORD_RESET_OTP_SESSION_KEY)
    if not state_id:
        return None

    try:
        state_id = UUID(str(state_id))
    except (TypeError, ValueError):
        _delete_password_reset_otp(request)
        return None

    state = PasswordResetOTP.objects.filter(pk=state_id).first()
    if state and state.expires_at > timezone.now():
        return state
    _delete_password_reset_otp(request, state)
    return None


def _delete_password_reset_otp(request, state=None):
    if state is None:
        state_id = request.session.get(PASSWORD_RESET_OTP_SESSION_KEY)
        try:
            state_id = UUID(str(state_id))
        except (TypeError, ValueError):
            state_id = None
        if state_id is not None:
            PasswordResetOTP.objects.filter(pk=state_id).delete()
    else:
        state.delete()
    request.session.pop(PASSWORD_RESET_OTP_SESSION_KEY, None)


def _send_password_reset_otp(request, email, user, previous_state=None):
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = timezone.now()
    defaults = {
        "email": email,
        "user": user,
        "otp_digest": _otp_digest(code) if user else "",
        "sent_at": now,
        "expires_at": now + timedelta(seconds=OTP_TTL_SECONDS),
        "attempts": 0,
        "send_count": previous_state.send_count + 1 if previous_state else 1,
    }
    if previous_state:
        for field, value in defaults.items():
            setattr(previous_state, field, value)
        previous_state.save()
        state = previous_state
    else:
        state = PasswordResetOTP.objects.create(**defaults)

    request.session[PASSWORD_RESET_OTP_SESSION_KEY] = str(state.pk)
    request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
    request.session.set_expiry(OTP_TTL_SECONDS)

    if user:
        send_mail(
            subject="Your Billwise password reset code",
            message=(
                f"Your Billwise password reset code is {code}.\n\n"
                "It expires in 10 minutes. Do not share this code with anyone."
            ),
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )


def redirect_by_role(user):
    if _is_admin(user):
        return redirect("admin_dashboard")
    if _is_customer(user):
        return redirect("customer_dashboard")
    return redirect("distributor_dashboard")


@login_required
def admin_dashboard(request):
    if not _is_admin(request.user):
        return redirect_by_role(request.user)
    return render(request, "Accounts/admin_dashboard.html")


@login_required
def customer_dashboard(request):
    if not _is_customer(request.user):
        return redirect_by_role(request.user)
    return render(request, "Accounts/customer_dashboard.html")


@login_required
def distributor_dashboard(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")
    invoices = Invoice.objects.filter(user=request.user)
    return render(
        request,
        "Accounts/distributor_dashboard.html",
        {"invoice_count": invoices.count(), "recent_invoices": invoices[:3]},
    )


@login_required
def distributor_profile(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")
    profile, _ = Profile.objects.get_or_create(user=request.user)
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile was updated.")
        return redirect("distributor_profile")
    return render(
        request,
        "Accounts/distributor_profile.html",
        {"profile": profile, "form": form},
    )


@login_required
def invoice_list(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")
    invoices = Invoice.objects.filter(user=request.user)
    return render(request, "Accounts/invoices.html", {"invoices": invoices})


@login_required
def customer_create(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")
    form = CustomerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        customer = form.save(commit=False)
        customer.user = request.user
        customer.save()
        messages.success(request, "Customer added successfully.")
        return redirect("customer_create")
    return render(request, "Accounts/customer_form.html", {"form": form})


@login_required
def customer_edit(request, customer_id):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    customer = get_object_or_404(Customer, pk=customer_id, user=request.user)
    form = CustomerForm(request.POST or None, instance=customer)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Customer updated successfully.")
        return redirect("customers")
    return render(
        request,
        "Accounts/customer_form.html",
        {"form": form, "is_edit": True},
    )


@login_required
@require_POST
def customer_delete(request, customer_id):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    customer = get_object_or_404(Customer, pk=customer_id, user=request.user)
    customer.delete()
    messages.success(request, "Customer deleted successfully.")
    return redirect("customers")


@login_required
def customer_list(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    query = request.GET.get("q", "").strip()
    customers = Customer.objects.filter(user=request.user)
    if query:
        customers = customers.filter(
            Q(name__icontains=query)
            | Q(email__icontains=query)
            | Q(phone__icontains=query)
            | Q(address__icontains=query)
        )
    return render(
        request,
        "Accounts/customers.html",
        {"customers": customers, "query": query},
    )


@login_required
def invoice_create(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")
    form = InvoiceForm(request.POST or None, user=request.user)
    item_formset = InvoiceItemFormSet(
        request.POST or None,
        user=request.user,
        prefix="items",
    )
    if request.method == "POST" and form.is_valid() and item_formset.is_valid():
        items = [
            item
            for item in item_formset.cleaned_data
            if item and not item.get("DELETE")
        ]
        invoice_amount = sum(
            (item["amount"] for item in items),
            Decimal("0.00"),
        )
        with transaction.atomic():
            invoice = form.save(commit=False)
            invoice.user = request.user
            customer = form.cleaned_data["customer"]
            invoice.customer = customer
            invoice.customer_name = customer.name
            invoice.customer_email = customer.email
            invoice.amount = invoice_amount
            invoice.save()
            for item in items:
                product = item["product"]
                InvoiceItem.objects.create(
                    invoice=invoice,
                    product=product,
                    product_name=product.name,
                    quantity=item["quantity"],
                    unit_price=product.price,
                    gst_rate=product.gst_rate,
                    discount_rate=item["discount_rate"],
                )
        messages.success(request, f"Invoice #{invoice.pk} created successfully.")
        return redirect("invoices")
    product_data = {
        str(product.pk): {
            "price": str(product.price),
            "gst_rate": str(product.gst_rate),
        }
        for product in Product.objects.filter(user=request.user)
    }
    return render(
        request,
        "Accounts/invoice_form.html",
        {
            "form": form,
            "item_formset": item_formset,
            "product_data": product_data,
        },
    )


@login_required
def product_create(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    form = ProductForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        product.user = request.user
        product.save()
        messages.success(request, "Product added successfully.")
        return redirect("product_create")
    return render(request, "Accounts/product_form.html", {"form": form})


@login_required
def product_edit(request, product_id):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    product = get_object_or_404(Product, pk=product_id, user=request.user)
    form = ProductForm(request.POST or None, instance=product)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Product updated successfully.")
        return redirect("products")
    return render(
        request,
        "Accounts/product_form.html",
        {"form": form, "is_edit": True},
    )


@login_required
@require_POST
def product_delete(request, product_id):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    product = get_object_or_404(Product, pk=product_id, user=request.user)
    product.delete()
    messages.success(request, "Product deleted successfully.")
    return redirect("products")


@login_required
def product_list(request):
    if _is_admin(request.user):
        return redirect("admin_dashboard")
    if _is_customer(request.user):
        return redirect("customer_dashboard")

    query = request.GET.get("q", "").strip()
    products = Product.objects.filter(user=request.user)
    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(category__icontains=query)
            | Q(sku__icontains=query)
            | Q(description__icontains=query)
        )
    page_obj = Paginator(products, 10).get_page(request.GET.get("page"))
    return render(
        request,
        "Accounts/products.html",
        {"products": page_obj, "page_obj": page_obj, "query": query},
    )


def _is_admin(user):
    return user.is_superuser or (
        hasattr(user, "profile") and user.profile.role == "ADMIN"
    )


def _is_customer(user):
    return hasattr(user, "profile") and user.profile.role == "CUSTOMER"


def _is_distributor(user):
    return not _is_admin(user) and not _is_customer(user)


def custom_logout(request):
    logout(request)
    return redirect("login")
