from django.urls import path

from apps.progress import views

app_name = "progress"

urlpatterns = [
    path("play/", views.play, name="play"),
    path("play/story/", views.story, name="story"),
    path("play/quiz/", views.quiz, name="quiz"),
    path("play/habits/", views.habits, name="habits"),
    path("play/training/", views.training, name="training"),
    path("play/stories/", views.stories, name="stories"),
    path("play/stories/<int:number>/", views.stories_day, name="stories-day"),
    path("play/rules/", views.rules, name="rules"),
    path("play/rules/<int:number>/", views.rules_rule, name="rules-rule"),
    path("play/rules/<int:number>/animation/", views.rules_animation, name="rules-animation"),
]
