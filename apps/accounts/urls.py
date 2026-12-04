from django.urls import path

from apps.accounts import views

app_name = "accounts"

urlpatterns = [
    path("", views.home, name="home"),
    path("register/", views.register, name="register"),
    path("register/sent/", views.register_sent, name="register-sent"),
    path("verify/<str:token>/", views.verify, name="verify"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("password/forgot/", views.forgot, name="forgot"),
    path("password/forgot/sent/", views.forgot_sent, name="forgot-sent"),
    path("password/reset/<str:uidb64>/<str:token>/", views.reset, name="reset"),
    path("password/change/", views.change_password, name="change-password"),
    path("parent/", views.dashboard, name="dashboard"),
    path("privacy/", views.privacy, name="privacy"),
]
