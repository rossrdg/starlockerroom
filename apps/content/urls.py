from django.urls import path

from apps.content import views

app_name = "content"

urlpatterns = [
    path("", views.day_list, name="day-list"),
    path("<int:number>/", views.day_detail, name="day-detail"),
    path("rules/<int:number>/", views.rule_detail, name="rule-detail"),
    path("rules/<int:number>/animation/", views.rule_animation, name="rule-animation"),
]
