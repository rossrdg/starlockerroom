from django.urls import path

from apps.content import views

app_name = "content"

urlpatterns = [
    path("", views.day_list, name="day-list"),
    path("<int:number>/", views.day_detail, name="day-detail"),
    path("clip/<str:content_id>/video/", views.clip_video, name="clip-video"),
]
