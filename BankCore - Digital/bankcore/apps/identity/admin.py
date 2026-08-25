from django.contrib import admin

from apps.identity.models import User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "is_staff", "is_active", "locked_until")
    search_fields = ("email", "phone")
    list_filter = ("is_staff", "is_active")
    readonly_fields = ("id", "created_at", "updated_at", "last_login")
