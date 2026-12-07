from django.urls import path

from apps.accounts import child_views, rights_views, views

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
    path("parent/confirm/", child_views.confirm_password, name="confirm-password"),
    path("parent/data/", rights_views.data, name="data"),
    path("parent/data/download/", rights_views.data_download, name="data-download"),
    path("parent/delete/", rights_views.account_delete, name="account-delete"),
    path("deleted/", rights_views.account_deleted, name="account-deleted"),
    path("parent/children/add/", child_views.child_add, name="child-add"),
    path(
        "parent/children/<int:child_id>/nickname/",
        child_views.child_nickname,
        name="child-nickname",
    ),
    path(
        "parent/children/<int:child_id>/logout/",
        child_views.child_logout_everywhere,
        name="child-logout-everywhere",
    ),
    path(
        "parent/children/<int:child_id>/new/",
        child_views.child_credentials,
        name="child-credentials",
    ),
    path("parent/children/<int:child_id>/link/", child_views.child_link, name="child-link"),
    path(
        "parent/children/<int:child_id>/link/new/",
        child_views.child_new_link,
        name="child-new-link",
    ),
    path("parent/children/<int:child_id>/code/", child_views.child_new_code, name="child-new-code"),
    path("parent/children/<int:child_id>/delete/", child_views.child_delete, name="child-delete"),
    path("privacy/", views.privacy, name="privacy"),
    # The child's side. The game itself (/play/) is apps.progress.
    path("k/<str:token>/", child_views.child_enter, name="child-enter"),
    path("play/logout/", child_views.child_logout, name="child-logout"),
]
