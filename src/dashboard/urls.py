"""URL config for the dashboard app."""

from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("welcome/", views.welcome_view, name="welcome"),
]
