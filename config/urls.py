from django.contrib import admin
from django.urls import include, path

from apps.accounts import views as accounts_views

urlpatterns = [
    # Before admin.site.urls: the admin's own login form would skip the attempt limit.
    path("admin/login/", accounts_views.admin_login, name="admin-login"),
    path("admin/", admin.site.urls),
    # Content preview, for staff only. The child plays at /play/ (apps.progress).
    path("content/", include("apps.content.urls")),
    path("", include("apps.progress.urls")),
    path("", include("apps.locker.urls")),
    path("", include("apps.accounts.urls")),
]
