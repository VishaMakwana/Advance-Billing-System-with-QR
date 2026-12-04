from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.forms.formsets import BaseFormSet, formset_factory

from .models import Customer, Invoice, Product


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "sku", "description", "price", "stock", "gst_rate"]
        labels = {
            "sku": "SKU (optional)",
            "gst_rate": "GST rate (%)",
        }
        help_texts = {
            "price": "Enter a selling price greater than zero.",
            "stock": "Use 0 for an item that is currently out of stock.",
            "gst_rate": "Enter a percentage from 0 to 100.",
        }
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. Organic Green Tea"}
            ),
            "category": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. Beverages"}
            ),
            "sku": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. TEA-001"}
            ),
            "description": forms.Textarea(
                attrs={"class": "form-control", "placeholder": "Product details (optional)", "rows": 4}
            ),
            "price": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01", "placeholder": "0.00"}
            ),
            "stock": forms.NumberInput(
                attrs={"class": "form-control", "min": "0", "step": "1", "placeholder": "0"}
            ),
            "gst_rate": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": "0",
                    "max": "100",
                    "step": "0.01",
                    "placeholder": "e.g. 5.00",
                }
            ),
        }


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "email", "phone", "address"]
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Customer or business name"}
            ),
            "email": forms.EmailInput(
                attrs={"class": "form-control", "placeholder": "name@example.com", "autocomplete": "email"}
            ),
            "phone": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Phone number", "autocomplete": "tel"}
            ),
            "address": forms.Textarea(
                attrs={"class": "form-control", "placeholder": "Street, city, and postal code", "rows": 3}
            ),
        }


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email"]
        widgets = {
            "first_name": forms.TextInput(attrs={"class": "form-control", "autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"class": "form-control", "autocomplete": "family-name"}),
            "username": forms.TextInput(attrs={"class": "form-control", "autocomplete": "username"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError("An account with this email address already exists.")
        return email


class RegisterForm(forms.ModelForm):
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "First name", "autocomplete": "given-name"}
        ),
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Last name", "autocomplete": "family-name"}
        ),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "you@example.com", "autocomplete": "email"}
        )
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "At least 8 characters", "autocomplete": "new-password"}
        )
    )
    confirm_password = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Repeat your password", "autocomplete": "new-password"}
        ),
    )
    role = forms.ChoiceField(
        choices=[("DISTRIBUTOR", "Distributor"), ("CUSTOMER", "Customer")],
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text="Choose Distributor to create invoices or Customer to access the customer dashboard.",
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email"]
        widgets = {
            "username": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Choose a username", "autocomplete": "username"}
            ),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address already exists.")
        return email

    def clean_password(self):
        password = self.cleaned_data["password"]
        candidate_user = User(
            username=self.cleaned_data.get("username", ""),
            email=self.cleaned_data.get("email", ""),
        )
        validate_password(password, user=candidate_user)
        return password

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password", self.data.get("password"))
        confirm_password = cleaned_data.get("confirm_password", self.data.get("confirm_password"))
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "The passwords do not match.")
        return cleaned_data


def calculate_invoice_item_total(price, quantity, gst_rate, discount_rate):
    discounted_subtotal = price * quantity * (Decimal("100") - discount_rate) / Decimal("100")
    total = discounted_subtotal * (Decimal("1") + gst_rate / Decimal("100"))
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class InvoiceForm(forms.ModelForm):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.none(),
        empty_label="Select a customer",
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text="Choose a customer from your customer list.",
    )
    description = forms.CharField(
        max_length=500,
        widget=forms.Textarea(
            attrs={"class": "form-control", "placeholder": "What is this invoice for?", "rows": 3}
        ),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(user=user)
        self.fields["product"].queryset = Product.objects.filter(user=user)

    class Meta:
        model = Invoice
        fields = ["customer", "description", "due_date"]
        widgets = {
            "due_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(user=user)


class InvoiceItemForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(),
        empty_label="Select a product",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    quantity = forms.IntegerField(
        min_value=1,
        initial=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "1", "step": "1"}),
    )
    discount_rate = forms.DecimalField(
        label="Discount (%)",
        min_value=Decimal("0.00"),
        max_value=Decimal("100.00"),
        initial=Decimal("0.00"),
        help_text="Applied to the item price before GST.",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": "0",
                "max": "100",
                "step": "0.01",
            }
        ),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(user=user)

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get("product")
        quantity = cleaned_data.get("quantity")
        discount_rate = cleaned_data.get("discount_rate")
        if product and quantity and discount_rate is not None:
            cleaned_data["amount"] = calculate_invoice_item_total(
                product.price,
                quantity,
                product.gst_rate,
                discount_rate,
            )
        return cleaned_data


class InvoiceItemFormSetBase(BaseFormSet):
    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs["user"] = self.user
        return kwargs

    def clean(self):
        super().clean()
        total = Decimal("0.00")
        item_count = 0
        for form in self.forms:
            if self.can_delete and self._should_delete_form(form):
                continue
            if form.errors:
                return
            if form.cleaned_data.get("product"):
                item_count += 1
                total += form.cleaned_data["amount"]
        if item_count == 0:
            raise ValidationError("Add at least one product to the invoice.")
        if total <= 0:
            raise ValidationError("The invoice total must be greater than zero.")
        if total > Decimal("99999999.99"):
            raise ValidationError("The invoice total exceeds the allowed amount.")


InvoiceItemFormSet = formset_factory(
    InvoiceItemForm,
    formset=InvoiceItemFormSetBase,
    extra=1,
    can_delete=True,
)


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "you@example.com",
                "autocomplete": "email",
            }
        )
    )


class PasswordResetOTPForm(forms.Form):
    otp = forms.RegexField(
        regex=r"\A\d{6}\Z",
        error_messages={"invalid": "Enter the 6-digit code sent to your email."},
        widget=forms.TextInput(
            attrs={
                "class": "form-control otp-input",
                "placeholder": "000000",
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "maxlength": "6",
                "pattern": "[0-9]{6}",
            }
        ),
    )
