from django.urls import path

from apps.locker import views

app_name = "locker"

urlpatterns = [
    path("play/locker/", views.locker, name="locker"),
    path("play/locker/hero/", views.hero, name="hero"),
    path("play/locker/wear/", views.wear, name="wear"),
    path("play/games/", views.games_list, name="games"),
    path("play/games/<slug:content_id>/", views.game, name="game"),
    path("play/games/<slug:content_id>/frame/", views.game_frame, name="game-frame"),
]
