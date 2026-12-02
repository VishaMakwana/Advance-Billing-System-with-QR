from django.contrib import admin

from .models import Customer, Invoice, Product, Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role")
    list_filter = ("role",)
    search_fields = ("user__username", "user__email")


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "phone", "user", "created_at")
    search_fields = ("name", "email", "phone", "user__username")
    list_filter = ("created_at",)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("id", "customer_name", "user", "amount", "due_date", "created_at")
    list_filter = ("created_at", "due_date")
    search_fields = ("customer_name", "customer_email", "user__username")
    readonly_fields = ("created_at",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "price", "stock", "gst_rate", "user")
    list_filter = ("category", "gst_rate")
    search_fields = ("name", "category", "sku", "user__username")
