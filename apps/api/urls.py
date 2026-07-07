from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .dashboard import BottleneckView, DashboardView
from .views import BatchViewSet, StageViewSet

router = DefaultRouter()
router.register("stages", StageViewSet, basename="stage")
router.register("batches", BatchViewSet, basename="batch")

urlpatterns = [
    path("", include(router.urls)),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("dashboard/bottleneck/", BottleneckView.as_view(), name="dashboard-bottleneck"),
]
