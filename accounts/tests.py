import re
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .forms import RegisterForm
from .models import Customer, Invoice, InvoiceItem, PasswordResetOTP, Product, Profile


class RegisterFormTests(TestCase):
    def registration_data(self, **overrides):
        data = {
            "first_name": "Maya",
            "last_name": "Patel",
            "username": "maya",
            "email": "maya@example.com",
            "role": "DISTRIBUTOR",
            "password": "S9!ample-Long-Password",
            "confirm_password": "S9!ample-Long-Password",
        }
        data.update(overrides)
        return data

    def test_registration_saves_user_and_profile_and_shows_login_success(self):
        response = self.client.post(reverse("home"), self.registration_data(), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
        self.assertContains(response, "Your account is ready. Please log in.")
        user = User.objects.get(username="maya")
        self.assertTrue(user.check_password("S9!ample-Long-Password"))
        self.assertEqual(user.email, "maya@example.com")
        self.assertEqual(user.profile.role, Profile.ROLE_CHOICES[1][0])

    def test_customer_registration_then_login_opens_customer_dashboard(self):
        response = self.client.post(
            reverse("home"),
            self.registration_data(role="CUSTOMER"),
            follow=True,
        )

        self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
        self.assertContains(response, "Your account is ready. Please log in.")
        user = User.objects.get(username="maya")
        self.assertEqual(user.profile.role, "CUSTOMER")

        response = self.client.post(
            reverse("login"),
            {"username": "maya", "password": "S9!ample-Long-Password"},
            follow=True,
        )

        self.assertEqual(response.redirect_chain, [(reverse("customer_dashboard"), 302)])
        self.assertContains(response, "Customer dashboard")
        self.assertContains(response, "maya@example.com")

    def test_registration_rejects_bad_email_short_password_and_mismatch(self):
        form = RegisterForm(
            self.registration_data(
                email="not-an-email",
                password="short",
                confirm_password="different",
            )
        )

        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)
        self.assertIn("password", form.errors)
        self.assertIn("confirm_password", form.errors)
        self.assertEqual(User.objects.count(), 0)

    def test_registration_rejects_duplicate_email_case_insensitively(self):
        User.objects.create_user(username="existing", email="maya@example.com")
        form = RegisterForm(self.registration_data(email="MAYA@EXAMPLE.COM"))

        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_public_registration_cannot_create_an_admin(self):
        form = RegisterForm(self.registration_data(role="ADMIN"))

        self.assertFalse(form.is_valid())
        self.assertIn("role", form.errors)


class RoleLoginTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin-user",
            password="Admin-S9!ample-Password",
        )
        Profile.objects.create(user=self.admin, role="ADMIN")
        self.distributor = User.objects.create_user(
            username="distributor-user",
            password="Distributor-S9!ample-Password",
        )
        Profile.objects.create(user=self.distributor, role="DISTRIBUTOR")
        self.customer = User.objects.create_user(
            username="customer-user",
            password="Customer-S9!ample-Password",
        )
        Profile.objects.create(user=self.customer, role="CUSTOMER")

    def test_role_login_pages_render_separate_forms_and_copy(self):
        admin_response = self.client.get(reverse("admin_login"))
        distributor_response = self.client.get(reverse("distributor_login"))
        general_response = self.client.get(reverse("login"))

        self.assertContains(admin_response, "Admin sign in")
        self.assertContains(admin_response, reverse("admin_login"))
        self.assertContains(admin_response, "/static/accounts/css/login.css")
        self.assertContains(distributor_response, "Distributor sign in")
        self.assertContains(distributor_response, reverse("distributor_login"))
        self.assertContains(distributor_response, "/static/accounts/css/login.css")
        self.assertContains(general_response, reverse("admin_login"))
        self.assertContains(general_response, reverse("distributor_login"))
        self.assertContains(general_response, "/static/accounts/css/login.css")

    def test_admin_route_only_authenticates_admins(self):
        response = self.client.post(
            reverse("admin_login"),
            {"username": self.admin.username, "password": "Admin-S9!ample-Password"},
        )

        self.assertRedirects(response, reverse("admin_dashboard"))
        self.client.logout()

        response = self.client.post(
            reverse("admin_login"),
            {
                "username": self.distributor.username,
                "password": "Distributor-S9!ample-Password",
            },
        )
        self.assertContains(response, "Invalid username or password.")
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_distributor_route_only_authenticates_distributors(self):
        response = self.client.post(
            reverse("distributor_login"),
            {
                "username": self.distributor.username,
                "password": "Distributor-S9!ample-Password",
            },
        )

        self.assertRedirects(response, reverse("distributor_dashboard"))
        self.client.logout()

        response = self.client.post(
            reverse("distributor_login"),
            {"username": self.customer.username, "password": "Customer-S9!ample-Password"},
        )
        self.assertContains(response, "Invalid username or password.")
        self.assertFalse(response.wsgi_request.user.is_authenticated)


class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="maya",
            email="maya@example.com",
            password="S9!ample-Long-Password",
        )

    def test_login_has_forgot_password_link(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, reverse("password_reset"))
        self.assertLess(
            response.content.index(b"Create an account"),
            response.content.index(b"Forgot password?"),
        )

    def request_code(self, email=None):
        response = self.client.post(
            reverse("password_reset"),
            {"email": email or self.user.email},
            follow=True,
        )
        return response

    def test_password_reset_otp_sets_a_new_password(self):
        response = self.request_code()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "6-digit code")
        self.assertContains(response, "Resend code")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Your Billwise password reset code", mail.outbox[0].subject)

        code = re.search(r"code is (\d{6})", mail.outbox[0].body).group(1)
        challenge = PasswordResetOTP.objects.get(email=self.user.email)
        self.assertNotEqual(challenge.otp_digest, code)

        response = self.client.post(
            reverse("password_reset_verify"),
            {"otp": code},
            follow=True,
        )
        self.assertFalse(PasswordResetOTP.objects.filter(pk=challenge.pk).exists())
        self.assertContains(response, "Create a new password")
        self.assertContains(response, "New password")
        self.assertContains(response, "Confirm new password")

        response = self.client.post(
            reverse("password_reset_new_password"),
            {
                "new_password1": "New-S9!ample-Password",
                "new_password2": "New-S9!ample-Password",
            },
            follow=True,
        )

        self.assertContains(response, "Your password was reset. Please sign in.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("New-S9!ample-Password"))

    def test_unknown_email_does_not_disclose_account_existence(self):
        response = self.request_code(email="unknown@example.com")

        self.assertContains(response, "6-digit code")
        self.assertContains(response, "If an account exists for that email")
        self.assertEqual(len(mail.outbox), 0)
        challenge = PasswordResetOTP.objects.get(email="unknown@example.com")
        self.assertEqual(challenge.otp_digest, "")
        self.assertIsNone(challenge.user)

    def test_invalid_otp_is_limited_and_expires(self):
        self.request_code()
        challenge = PasswordResetOTP.objects.get(email=self.user.email)
        for _ in range(5):
            response = self.client.post(
                reverse("password_reset_verify"),
                {"otp": "abcdef"},
                follow=True,
            )

        self.assertContains(response, "Too many incorrect attempts")
        self.assertNotIn("password_reset_otp", self.client.session)
        self.assertFalse(PasswordResetOTP.objects.filter(pk=challenge.pk).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("S9!ample-Long-Password"))

    def test_expired_otp_is_deleted_and_cannot_be_verified(self):
        self.request_code()
        challenge = PasswordResetOTP.objects.get(email=self.user.email)
        challenge.expires_at = timezone.now() - timedelta(seconds=1)
        challenge.save(update_fields=["expires_at"])

        response = self.client.post(
            reverse("password_reset_verify"),
            {"otp": "000000"},
            follow=True,
        )

        self.assertContains(response, "Your code expired")
        self.assertFalse(PasswordResetOTP.objects.filter(pk=challenge.pk).exists())
        self.assertNotIn("password_reset_otp", self.client.session)

    def test_resend_obeys_cooldown_and_sends_a_fresh_code(self):
        self.request_code()
        first_code = re.search(r"code is (\d{6})", mail.outbox[0].body).group(1)
        challenge = PasswordResetOTP.objects.get(email=self.user.email)

        response = self.client.post(reverse("password_reset_resend"), follow=True)
        self.assertContains(response, "Please wait")
        self.assertEqual(len(mail.outbox), 1)

        challenge.sent_at = timezone.now() - timedelta(seconds=61)
        challenge.save(update_fields=["sent_at"])

        response = self.client.post(reverse("password_reset_resend"), follow=True)
        self.assertContains(response, "Resend code")
        self.assertEqual(len(mail.outbox), 2)
        second_code = re.search(r"code is (\d{6})", mail.outbox[1].body).group(1)
        self.assertNotEqual(first_code, second_code)
        challenge.refresh_from_db()
        self.assertEqual(challenge.send_count, 2)
        self.assertNotEqual(challenge.otp_digest, second_code)

    def test_password_confirmation_must_match(self):
        self.request_code()
        code = re.search(r"code is (\d{6})", mail.outbox[0].body).group(1)
        self.client.post(reverse("password_reset_verify"), {"otp": code})

        response = self.client.post(
            reverse("password_reset_new_password"),
            {
                "new_password1": "New-S9!ample-Password",
                "new_password2": "Different-S9!ample-Password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two password fields didn’t match")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("S9!ample-Long-Password"))


class DistributorAndInvoiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="distributor",
            email="distributor@example.com",
            password="S9!ample-Long-Password",
            first_name="Ravi",
            last_name="Shah",
        )
        Profile.objects.create(user=self.user, role="DISTRIBUTOR")

    def test_distributor_profile_shows_account_details(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("distributor_profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ravi Shah")
        self.assertContains(response, "distributor@example.com")
        self.assertContains(response, "Distributor")

    def test_distributor_can_update_profile_fields(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("distributor_profile"),
            {
                "first_name": "Asha",
                "last_name": "Desai",
                "username": "asha",
                "email": "asha@example.com",
            },
        )

        self.assertRedirects(response, reverse("distributor_profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Asha")
        self.assertEqual(self.user.last_name, "Desai")
        self.assertEqual(self.user.username, "asha")
        self.assertEqual(self.user.email, "asha@example.com")

    def test_distributor_profile_rejects_invalid_or_duplicate_email(self):
        User.objects.create_user(username="other", email="used@example.com")
        self.client.force_login(self.user)
        original_email = self.user.email

        for email in ("not-an-email", "USED@example.com"):
            response = self.client.post(
                reverse("distributor_profile"),
                {
                    "first_name": "Asha",
                    "last_name": "Desai",
                    "username": "asha",
                    "email": email,
                },
            )

            self.assertEqual(response.status_code, 200)
            self.assertIn("email", response.context["form"].errors)
            self.user.refresh_from_db()
            self.assertEqual(self.user.email, original_email)

    def test_dashboard_shows_recent_invoice_and_navigation(self):
        Invoice.objects.create(
            user=self.user,
            customer_name="Northwind Store",
            description="Monthly supplies",
            amount="125.50",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("distributor_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invoices created")
        self.assertContains(response, "Northwind Store")
        self.assertContains(response, "Create invoice")
        self.assertContains(response, "Add product")
        self.assertContains(response, "My profile")

    def test_invoice_is_saved_for_current_distributor_and_has_qr_payload(self):
        customer = Customer.objects.create(
            user=self.user,
            name="Northwind Store",
            email="billing@northwind.example",
        )
        product = Product.objects.create(
            user=self.user,
            name="Organic Green Tea",
            category="Beverages",
            price="12.50",
            stock=24,
            gst_rate="5.00",
        )
        second_product = Product.objects.create(
            user=self.user,
            name="Compostable Cups",
            category="Supplies",
            price="3.00",
            stock=50,
            gst_rate="18.00",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("invoice_create"),
            {
                "customer": customer.pk,
                "description": "Monthly supplies",
                "due_date": "2026-12-15",
                "items-TOTAL_FORMS": "2",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-product": product.pk,
                "items-0-quantity": 2,
                "items-0-discount_rate": "10.00",
                "items-1-product": second_product.pk,
                "items-1-quantity": 1,
                "items-1-discount_rate": "0.00",
            },
        )

        self.assertRedirects(response, reverse("invoices"))
        invoice = Invoice.objects.get(user=self.user)
        self.assertEqual(invoice.customer, customer)
        self.assertEqual(invoice.customer_name, "Northwind Store")
        self.assertEqual(invoice.customer_email, "billing@northwind.example")
        self.assertEqual(invoice.amount, Decimal("27.17"))
        items = list(invoice.items.order_by("pk"))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].product, product)
        self.assertEqual(items[0].quantity, 2)
        self.assertEqual(items[0].unit_price, Decimal("12.50"))
        self.assertEqual(items[0].gst_rate, Decimal("5.00"))
        self.assertEqual(items[0].discount_rate, Decimal("10.00"))
        self.assertEqual(items[1].product, second_product)
        self.assertEqual(items[1].quantity, 1)
        self.assertEqual(items[1].unit_price, Decimal("3.00"))
        self.assertEqual(items[1].gst_rate, Decimal("18.00"))
        self.assertEqual(items[1].discount_rate, Decimal("0.00"))
        self.assertIn("Northwind Store", invoice.qr_payload)
        self.assertIn("27.17", invoice.qr_payload)
        self.assertContains(self.client.get(reverse("invoices")), "Northwind Store")

    def test_invoice_form_only_offers_current_distributors_records(self):
        customer = Customer.objects.create(user=self.user, name="Own Customer")
        product = Product.objects.create(
            user=self.user,
            name="Own Product",
            category="Other",
            price="10.00",
            gst_rate="0.00",
        )
        other_user = User.objects.create_user(username="another-invoice-owner")
        other_customer = Customer.objects.create(user=other_user, name="Private Customer")
        other_product = Product.objects.create(
            user=other_user,
            name="Private Product",
            category="Other",
            price="10.00",
            gst_rate="0.00",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("invoice_create"))

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        item_formset = response.context["item_formset"]
        self.assertQuerySetEqual(form.fields["customer"].queryset, [customer])
        self.assertQuerySetEqual(item_formset.forms[0].fields["product"].queryset, [product])
        self.assertNotContains(response, other_customer.name)
        self.assertNotContains(response, other_product.name)
        self.assertContains(response, "accounts/js/invoice_form.js")
        self.assertContains(response, 'id="add-invoice-item"')
        self.assertContains(response, 'id="empty-invoice-item"')
        self.assertContains(response, 'id="id_items-TOTAL_FORMS"')
        self.assertContains(response, '"price": "10.00"')
        self.assertNotContains(response, "This field is required.")

    def test_invoice_form_rejects_another_distributors_customer_and_product(self):
        other_user = User.objects.create_user(username="private-invoice-owner")
        other_customer = Customer.objects.create(user=other_user, name="Private Customer")
        other_product = Product.objects.create(
            user=other_user,
            name="Private Product",
            category="Other",
            price="10.00",
            gst_rate="0.00",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("invoice_create"),
            {
                "customer": other_customer.pk,
                "description": "Monthly supplies",
                "due_date": "",
                "items-TOTAL_FORMS": "1",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-product": other_product.pk,
                "items-0-quantity": 0,
                "items-0-discount_rate": "101",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("customer", response.context["form"].errors)
        item_form_errors = response.context["item_formset"].forms[0].errors
        self.assertIn("product", item_form_errors)
        self.assertIn("quantity", item_form_errors)
        self.assertIn("discount_rate", item_form_errors)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_invoice_form_requires_at_least_one_item(self):
        customer = Customer.objects.create(user=self.user, name="Northwind Store")
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("invoice_create"),
            {
                "customer": customer.pk,
                "description": "Empty invoice",
                "due_date": "",
                "items-TOTAL_FORMS": "0",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["item_formset"].non_form_errors())
        self.assertEqual(Invoice.objects.count(), 0)

    def test_removed_item_is_not_saved_or_included_in_invoice_total(self):
        customer = Customer.objects.create(user=self.user, name="Northwind Store")
        product = Product.objects.create(
            user=self.user,
            name="Organic Green Tea",
            category="Beverages",
            price="12.50",
            gst_rate="5.00",
        )
        removed_product = Product.objects.create(
            user=self.user,
            name="Compostable Cups",
            category="Supplies",
            price="3.00",
            gst_rate="18.00",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("invoice_create"),
            {
                "customer": customer.pk,
                "description": "Selected items only",
                "due_date": "",
                "items-TOTAL_FORMS": "2",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-product": product.pk,
                "items-0-quantity": 1,
                "items-0-discount_rate": "0",
                "items-1-product": removed_product.pk,
                "items-1-quantity": 1,
                "items-1-discount_rate": "0",
                "items-1-DELETE": "on",
            },
        )

        self.assertRedirects(response, reverse("invoices"))
        invoice = Invoice.objects.get(user=self.user)
        self.assertEqual(invoice.amount, Decimal("13.13"))
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.items.get().product, product)

    def test_distributor_only_sees_their_own_invoices(self):
        other_user = User.objects.create_user(username="another", password="S9!ample-Long-Password")
        Invoice.objects.create(
            user=other_user,
            customer_name="Private Customer",
            description="Private bill",
            amount="10.00",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("invoices"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Private Customer")


class CustomerModelTests(TestCase):
    def test_customer_contact_details_are_saved_for_their_distributor(self):
        distributor = User.objects.create_user(username="customer-owner")

        customer = Customer.objects.create(
            user=distributor,
            name="Northwind Store",
            email="billing@northwind.example",
            phone="+1 555 0100",
            address="42 Market Street",
        )

        saved_customer = Customer.objects.get(pk=customer.pk)
        self.assertEqual(saved_customer.user, distributor)
        self.assertEqual(saved_customer.name, "Northwind Store")
        self.assertEqual(saved_customer.email, "billing@northwind.example")
        self.assertEqual(saved_customer.phone, "+1 555 0100")
        self.assertEqual(saved_customer.address, "42 Market Street")


class ProductModelTests(TestCase):
    def test_product_inventory_and_gst_are_saved_for_its_distributor(self):
        distributor = User.objects.create_user(username="product-owner")

        product = Product.objects.create(
            user=distributor,
            name="Organic Green Tea",
            category="Beverages",
            sku="TEA-001",
            description="Loose-leaf green tea",
            price="12.50",
            stock=24,
            gst_rate="5.00",
        )

        saved_product = Product.objects.get(pk=product.pk)
        self.assertEqual(saved_product.user, distributor)
        self.assertEqual(saved_product.name, "Organic Green Tea")
        self.assertEqual(saved_product.category, "Beverages")
        self.assertEqual(saved_product.sku, "TEA-001")
        self.assertEqual(saved_product.description, "Loose-leaf green tea")
        self.assertEqual(saved_product.price, Decimal("12.50"))
        self.assertEqual(saved_product.stock, 24)
        self.assertEqual(saved_product.gst_rate, Decimal("5.00"))


class InvoiceItemModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="invoice-item-owner")
        self.customer = Customer.objects.create(
            user=self.user,
            name="Northwind Store",
            email="billing@northwind.example",
        )
        self.product = Product.objects.create(
            user=self.user,
            name="Organic Green Tea",
            category="Beverages",
            price="12.50",
            stock=24,
            gst_rate="5.00",
        )
        self.invoice = Invoice.objects.create(
            user=self.user,
            customer=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            description="Monthly supplies",
            amount="25.00",
        )
        self.item = InvoiceItem.objects.create(
            invoice=self.invoice,
            product=self.product,
            product_name=self.product.name,
            quantity=2,
            unit_price="12.50",
            gst_rate="5.00",
        )

    def test_invoice_and_item_foreign_keys_link_existing_records(self):
        self.assertEqual(self.invoice.customer, self.customer)
        self.assertEqual(self.customer.invoices.get(), self.invoice)
        self.assertEqual(self.item.invoice, self.invoice)
        self.assertEqual(self.item.product, self.product)
        self.assertEqual(self.invoice.items.get(), self.item)
        self.assertEqual(self.product.invoice_items.get(), self.item)

        self.invoice.delete()
        self.assertFalse(InvoiceItem.objects.filter(pk=self.item.pk).exists())

    def test_deleting_customer_or_product_preserves_invoice_item_snapshots(self):
        self.customer.delete()
        self.product.delete()

        self.invoice.refresh_from_db()
        self.item.refresh_from_db()
        self.assertIsNone(self.invoice.customer)
        self.assertIsNone(self.item.product)
        self.assertEqual(self.item.product_name, "Organic Green Tea")
        self.assertEqual(self.item.unit_price, Decimal("12.50"))
        self.assertEqual(self.item.gst_rate, Decimal("5.00"))


class CustomerCreateViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer-distributor")
        self.client.force_login(self.user)

    def test_customer_form_saves_for_current_user_and_shows_success_alert(self):
        response = self.client.post(
            reverse("customer_create"),
            {
                "name": "Northwind Store",
                "email": "billing@northwind.example",
                "phone": "+1 555 0100",
                "address": "42 Market Street",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("customer_create"), 302)])
        self.assertContains(response, "Customer added successfully.")
        customer = Customer.objects.get(name="Northwind Store")
        self.assertEqual(customer.user, self.user)
        self.assertEqual(customer.email, "billing@northwind.example")
        self.assertEqual(customer.phone, "+1 555 0100")
        self.assertEqual(customer.address, "42 Market Street")

    def test_customer_form_rejects_missing_name_and_invalid_email(self):
        response = self.client.post(
            reverse("customer_create"),
            {
                "name": "",
                "email": "not-an-email",
                "phone": "555-0100",
                "address": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.assertIn("email", response.context["form"].errors)
        self.assertContains(response, "Enter a valid email address.")
        self.assertEqual(Customer.objects.count(), 0)


class ProductCreateViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="product-distributor")
        self.client.force_login(self.user)

    def product_data(self, **overrides):
        data = {
            "name": "Organic Green Tea",
            "category": "Beverages",
            "sku": "TEA-001",
            "description": "Loose-leaf green tea",
            "price": "12.50",
            "stock": "24",
            "gst_rate": "5.00",
        }
        data.update(overrides)
        return data

    def test_product_form_saves_product_for_current_distributor(self):
        response = self.client.post(reverse("product_create"), self.product_data())

        self.assertRedirects(response, reverse("product_create"))
        product = Product.objects.get(name="Organic Green Tea")
        self.assertEqual(product.user, self.user)
        self.assertEqual(product.price, Decimal("12.50"))
        self.assertEqual(product.stock, 24)
        self.assertEqual(product.gst_rate, Decimal("5.00"))

    def test_product_form_rejects_nonpositive_price_and_negative_stock(self):
        response = self.client.post(
            reverse("product_create"),
            self.product_data(price="0", stock="-1"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Price must be greater than zero.")
        self.assertIn("price", response.context["form"].errors)
        self.assertIn("stock", response.context["form"].errors)
        self.assertEqual(Product.objects.count(), 0)

    def test_customer_cannot_open_product_form(self):
        customer = User.objects.create_user(username="product-customer")
        Profile.objects.create(user=customer, role="CUSTOMER")
        self.client.force_login(customer)

        response = self.client.get(reverse("product_create"))

        self.assertRedirects(response, reverse("customer_dashboard"))


class ProductListViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="product-list-distributor")
        self.client.force_login(self.user)

    def test_product_list_searches_across_fields_and_only_shows_current_users_products(self):
        matching_product = Product.objects.create(
            user=self.user,
            name="Green Blend",
            category="Beverages",
            sku="TEA-001",
            description="Loose-leaf herbal drink",
            price="9.50",
            stock=8,
            gst_rate="5.00",
        )
        Product.objects.create(
            user=self.user,
            name="Rice",
            category="Grains",
            price="4.25",
            stock=20,
            gst_rate="0.00",
        )
        other_user = User.objects.create_user(username="other-product-owner")
        Product.objects.create(
            user=other_user,
            name="Other Tea",
            category="Beverages",
            sku="TEA-OTHER",
            price="8.00",
            stock=2,
            gst_rate="5.00",
        )

        for query in ("green", "beverages", "TEA-001", "loose-leaf"):
            with self.subTest(query=query):
                response = self.client.get(reverse("products"), {"q": query})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context["products"]), [matching_product])
                self.assertContains(response, "Products")
                self.assertContains(
                    response,
                    reverse("product_edit", args=[matching_product.pk]),
                )
                self.assertNotContains(response, "Other Tea")

    def test_product_list_paginates_and_keeps_search_query_in_navigation(self):
        for index in range(11):
            Product.objects.create(
                user=self.user,
                name=f"Tea Product {index:02}",
                category="Beverages",
                price="1.00",
                stock=index,
                gst_rate="5.00",
            )

        response = self.client.get(reverse("products"), {"q": "tea", "page": "2"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(response.context["page_obj"].paginator.count, 11)
        self.assertEqual(len(response.context["products"]), 1)
        self.assertContains(response, "?q=tea&amp;page=1")

    def test_customer_cannot_open_product_list(self):
        customer = User.objects.create_user(username="product-list-customer")
        Profile.objects.create(user=customer, role="CUSTOMER")
        self.client.force_login(customer)

        response = self.client.get(reverse("products"))

        self.assertRedirects(response, reverse("customer_dashboard"))


class ProductEditViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="product-edit-distributor")
        self.product = Product.objects.create(
            user=self.user,
            name="Organic Green Tea",
            category="Beverages",
            sku="TEA-001",
            description="Loose-leaf green tea",
            price="12.50",
            stock=24,
            gst_rate="5.00",
        )
        self.url = reverse("product_edit", args=[self.product.pk])
        self.client.force_login(self.user)

    def test_edit_page_prefills_and_updates_product_details(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Edit product")
        self.assertContains(response, 'value="Organic Green Tea"')
        self.assertContains(response, 'value="TEA-001"')
        self.assertContains(response, 'value="12.50"')
        self.assertContains(response, "Loose-leaf green tea")

        response = self.client.post(
            self.url,
            {
                "name": "Jasmine Green Tea",
                "category": "Tea",
                "sku": "TEA-002",
                "description": "Fragrant green tea",
                "price": "14.00",
                "stock": "18",
                "gst_rate": "5.00",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("products"), 302)])
        self.assertContains(response, "Product updated successfully.")
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, "Jasmine Green Tea")
        self.assertEqual(self.product.category, "Tea")
        self.assertEqual(self.product.sku, "TEA-002")
        self.assertEqual(self.product.description, "Fragrant green tea")
        self.assertEqual(self.product.price, Decimal("14.00"))
        self.assertEqual(self.product.stock, 18)

    def test_distributor_cannot_view_or_update_another_users_product(self):
        other_user = User.objects.create_user(username="different-product-owner")
        other_product = Product.objects.create(
            user=other_user,
            name="Private Tea",
            category="Beverages",
            price="8.00",
            stock=2,
            gst_rate="5.00",
        )
        url = reverse("product_edit", args=[other_product.pk])

        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            url,
            {
                "name": "Changed Name",
                "category": "Changed",
                "price": "1.00",
                "stock": "0",
                "gst_rate": "0.00",
            },
        )
        self.assertEqual(response.status_code, 404)
        other_product.refresh_from_db()
        self.assertEqual(other_product.name, "Private Tea")


class ProductDeleteViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="product-delete-distributor")
        self.product = Product.objects.create(
            user=self.user,
            name="Organic Green Tea",
            category="Beverages",
            price="12.50",
            stock=24,
            gst_rate="5.00",
        )
        self.url = reverse("product_delete", args=[self.product.pk])
        self.client.force_login(self.user)

    def test_product_list_confirms_before_posting_and_delete_removes_product(self):
        response = self.client.get(reverse("products"))

        self.assertContains(
            response,
            "return confirm('Delete this product? This action cannot be undone.');",
        )
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

        response = self.client.post(self.url, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("products"), 302)])
        self.assertContains(response, "Product deleted successfully.")
        self.assertFalse(Product.objects.filter(pk=self.product.pk).exists())

    def test_distributor_cannot_delete_another_users_product(self):
        other_user = User.objects.create_user(username="different-delete-product-owner")
        other_product = Product.objects.create(
            user=other_user,
            name="Private Tea",
            category="Beverages",
            price="8.00",
            stock=2,
            gst_rate="5.00",
        )
        url = reverse("product_delete", args=[other_product.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Product.objects.filter(pk=other_product.pk).exists())


class CustomerListViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer-list-distributor")
        self.client.force_login(self.user)

    def test_customer_list_shows_only_current_users_and_searches_contact_details(self):
        matching_customer = Customer.objects.create(
            user=self.user,
            name="Northwind Store",
            email="billing@northwind.example",
            phone="+1 555 0100",
            address="42 Market Street",
        )
        Customer.objects.create(
            user=self.user,
            name="Contoso Supplies",
            email="sales@contoso.example",
        )
        other_user = User.objects.create_user(username="other-customer-list-distributor")
        Customer.objects.create(
            user=other_user,
            name="Private Market Customer",
            address="42 Market Street",
        )

        response = self.client.get(reverse("customers"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Northwind Store")
        self.assertContains(response, "Contoso Supplies")
        self.assertNotContains(response, "Private Market Customer")
        self.assertContains(response, "billing@northwind.example")

        response = self.client.get(reverse("customers"), {"q": "MARKET"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["customers"]), [matching_customer])
        self.assertContains(response, "42 Market Street")
        self.assertNotContains(response, "Contoso Supplies")

    def test_customer_account_cannot_open_distributor_customer_list(self):
        customer_user = User.objects.create_user(username="customer-list-customer")
        Profile.objects.create(user=customer_user, role="CUSTOMER")
        self.client.force_login(customer_user)

        response = self.client.get(reverse("customers"))

        self.assertRedirects(response, reverse("customer_dashboard"))


class CustomerEditViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer-edit-distributor")
        self.customer = Customer.objects.create(
            user=self.user,
            name="Northwind Store",
            email="billing@northwind.example",
            phone="+1 555 0100",
            address="42 Market Street",
        )
        self.url = reverse("customer_edit", args=[self.customer.pk])
        self.client.force_login(self.user)

    def test_edit_page_prefills_and_updates_customer_details(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Edit customer")
        self.assertContains(response, "value=\"Northwind Store\"")
        self.assertContains(response, "value=\"billing@northwind.example\"")

        response = self.client.post(
            self.url,
            {
                "name": "Northwind Market",
                "email": "accounts@northwind.example",
                "phone": "+1 555 0199",
                "address": "18 Harbor Road",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("customers"), 302)])
        self.assertContains(response, "Customer updated successfully.")
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.name, "Northwind Market")
        self.assertEqual(self.customer.email, "accounts@northwind.example")
        self.assertEqual(self.customer.phone, "+1 555 0199")
        self.assertEqual(self.customer.address, "18 Harbor Road")

    def test_edit_rejects_invalid_email_without_saving_changes(self):
        response = self.client.post(
            self.url,
            {
                "name": "Changed Name",
                "email": "not-an-email",
                "phone": "+1 555 0199",
                "address": "18 Harbor Road",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form"].errors)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.name, "Northwind Store")
        self.assertEqual(self.customer.email, "billing@northwind.example")

    def test_distributor_cannot_view_or_update_another_users_customer(self):
        other_user = User.objects.create_user(username="different-customer-owner")
        other_customer = Customer.objects.create(
            user=other_user,
            name="Private Customer",
            email="private@example.com",
        )
        url = reverse("customer_edit", args=[other_customer.pk])

        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            url,
            {
                "name": "Changed Name",
                "email": "changed@example.com",
                "phone": "",
                "address": "",
            },
        )
        self.assertEqual(response.status_code, 404)
        other_customer.refresh_from_db()
        self.assertEqual(other_customer.name, "Private Customer")


class CustomerDeleteViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer-delete-distributor")
        self.customer = Customer.objects.create(
            user=self.user,
            name="Northwind Store",
        )
        self.url = reverse("customer_delete", args=[self.customer.pk])
        self.client.force_login(self.user)

    def test_customer_list_confirms_before_posting_and_delete_removes_customer(self):
        response = self.client.get(reverse("customers"))

        self.assertContains(
            response,
            "return confirm('Delete this customer? This action cannot be undone.');",
        )
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Customer.objects.filter(pk=self.customer.pk).exists())

        response = self.client.post(self.url, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse("customers"), 302)])
        self.assertContains(response, "Customer deleted successfully.")
        self.assertFalse(Customer.objects.filter(pk=self.customer.pk).exists())

    def test_distributor_cannot_delete_another_users_customer(self):
        other_user = User.objects.create_user(username="different-delete-owner")
        other_customer = Customer.objects.create(
            user=other_user,
            name="Private Customer",
        )
        url = reverse("customer_delete", args=[other_customer.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Customer.objects.filter(pk=other_customer.pk).exists())


class CustomerDashboardAccessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer-user")
        Profile.objects.create(user=self.user, role="CUSTOMER")
        self.client.force_login(self.user)

    def test_customer_cannot_open_distributor_invoice_pages(self):
        response = self.client.get(reverse("invoices"))

        self.assertRedirects(response, reverse("customer_dashboard"))
        response = self.client.get(reverse("invoice_create"))
        self.assertRedirects(response, reverse("customer_dashboard"))

    def test_customer_dashboard_shows_customer_account(self):
        response = self.client.get(reverse("customer_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Customer account")
