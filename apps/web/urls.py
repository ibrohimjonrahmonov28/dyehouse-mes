from django.urls import path
from django.views.generic import TemplateView

from . import views

urlpatterns = [
    # Auth
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),

    # Pages
    path("", views.DashboardView.as_view(), name="home"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
    path("batches/", views.BatchListView.as_view(), name="batch_list"),
    path("batches/create/", views.BatchCreateView.as_view(), name="batch_create"),
    path("batches/<int:pk>/", views.BatchDetailView.as_view(), name="batch_detail"),
    path("batches/<int:pk>/edit/", views.BatchEditView.as_view(), name="batch_edit"),

    # HTMX action endpoints
    path("batches/<int:pk>/accept/", views.BatchAcceptView.as_view(), name="batch_accept"),
    path("batches/<int:pk>/send/", views.BatchSendView.as_view(), name="batch_send"),
    path("batches/<int:pk>/qc-ok/", views.BatchQCOkView.as_view(), name="batch_qc_ok"),
    path("batches/<int:pk>/complete-stage/", views.BatchCompleteStageView.as_view(), name="batch_complete_stage"),
    path("batches/<int:pk>/finish/", views.BatchFinishView.as_view(), name="batch_finish"),
    path("batches/<int:pk>/return/", views.BatchReturnView.as_view(), name="batch_return"),
    path("batches/<int:pk>/reject/", views.BatchRejectView.as_view(), name="batch_reject"),

    # Boyash qozon
    path("batches/<int:pk>/qozon-assign/", views.BatchQozonAssignView.as_view(), name="batch_qozon_assign"),
    path("batches/<int:pk>/qozon-done/", views.BatchQozonDoneView.as_view(), name="batch_qozon_done"),
    path("boyash/monitor/", views.BoyashMonitorView.as_view(), name="boyash_monitor"),
    path("braklar/", views.BrakView.as_view(), name="braklar"),

    # QR code
    path("batches/<int:pk>/qr.png", views.BatchQRView.as_view(), name="batch_qr"),
    path("batches/<int:pk>/print/", views.BatchPrintView.as_view(), name="batch_print"),
    path("batches/<int:pk>/karta/", views.BatchKartaView.as_view(), name="batch_karta"),
    path("scan/", views.QRScannerView.as_view(), name="qr_scan"),

    # Foydalanuvchi so'rovlari
    path("users/pending/", views.PendingUsersView.as_view(), name="pending_users"),
    path("users/<int:pk>/approve/", views.ApproveUserView.as_view(), name="approve_user"),
    path("users/<int:pk>/reject/", views.RejectUserView.as_view(), name="reject_user"),
    path("users/", views.UsersListView.as_view(), name="users_list"),
    path("users/<int:pk>/delete/", views.DeleteUserView.as_view(), name="delete_user"),

    # Statistika va hisobot
    path("stats/",   views.StatsView.as_view(),   name="stats"),
    path("hisobot/", views.HisobotView.as_view(), name="hisobot"),

    # PWA
    path("sw.js", TemplateView.as_view(
        template_name="sw.js",
        content_type="application/javascript",
    ), name="sw"),
    path("manifest.json", TemplateView.as_view(
        template_name="manifest.json",
        content_type="application/manifest+json",
    ), name="manifest"),
]
