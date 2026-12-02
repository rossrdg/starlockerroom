from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    # Content preview only. The real daily cycle arrives with the progress slice.
    path("content/", include("apps.content.urls")),
]
