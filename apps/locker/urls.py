from django.urls import path

from apps.locker import views

app_name = "locker"

urlpatterns = [
    path("play/locker/", views.locker, name="locker"),
    path("play/locker/hero/", views.hero, name="hero"),
    path("play/locker/wear/", views.wear, name="wear"),
]
