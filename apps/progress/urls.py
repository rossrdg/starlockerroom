from django.urls import path

from apps.progress import views

app_name = "progress"

urlpatterns = [
    path("play/", views.play, name="play"),
    path("play/story/", views.story, name="story"),
    path("play/clip/", views.clip, name="clip"),
    path("play/quiz/", views.quiz, name="quiz"),
    path("play/habits/", views.habits, name="habits"),
    path("play/video/", views.video, name="video"),
    path("play/stories/", views.stories, name="stories"),
    path("play/stories/<int:number>/", views.stories_day, name="stories-day"),
]
