"""URL config for accounts — login, logout, profile, password, two-factor, the accounts (superusers)."""

from django.contrib.auth.views import LogoutView
from django.urls import path

from . import two_factor, users, views

app_name = "accounts"

urlpatterns = [
    path("login/", views.PhoresisLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("profile/", views.profile_view, name="profile"),
    path("theme/", views.theme_set_view, name="theme_set"),
    path("password/", views.PhoresisPasswordChangeView.as_view(), name="password_change"),
    path("users/", users.user_list_view, name="user_list"),
    path("users/new/", users.user_create_view, name="user_create"),
    path("users/<int:pk>/", users.user_edit_view, name="user_edit"),
    path("users/<int:pk>/password/", users.user_password_view, name="user_password"),
    path("users/<int:pk>/two-factor/reset/", users.user_two_factor_reset_view, name="user_two_factor_reset"),
    path("two-factor/setup/", two_factor.setup_view, name="two_factor_setup"),
    path("two-factor/verify/", two_factor.verify_view, name="two_factor_verify"),
    path("two-factor/backup-codes/", two_factor.backup_codes_view, name="two_factor_backup_codes"),
    path("two-factor/disable/", two_factor.disable_view, name="two_factor_disable"),
]
