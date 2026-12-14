"""URL config for the dashboard app."""

from django.urls import path

from . import errors, views

app_name = "dashboard"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("welcome/", views.welcome_view, name="welcome"),
    path("errors/", errors.errors_view, name="errors"),
    path("errors/action/", errors.errors_action_view, name="errors_action"),
]
