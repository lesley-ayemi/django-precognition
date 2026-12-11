from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("api/posts", views.PostViewSet)

urlpatterns = [
    path("posts/", views.PostCreate.as_view()),
    path("posts/<int:pk>/", views.PostUpdate.as_view()),
    path("fbv/", views.fbv_create),
    path("explicit/", views.explicit_create),
    path("unmarked/", views.unmarked),
    path("async/", views.async_create),
    path("async/<int:pk>/", views.async_edit),
    path("async-explicit/", views.async_explicit),
    path("async-unmarked/", views.async_unmarked),
    path("api/protected/", views.ProtectedCreate.as_view()),
    path("api/plain/", views.PlainAPIView.as_view()),
    path("upload/", views.UploadView.as_view()),
    path("orders/", views.OrderView.as_view()),
    path("orders-fbv/", views.order_fbv),
    path("api/upload/", views.UploadAPIView.as_view()),
    path("", include(router.urls)),
]
