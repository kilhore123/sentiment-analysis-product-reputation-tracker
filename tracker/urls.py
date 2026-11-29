from django.contrib.auth import views as auth_views
from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from . import api
from . import views
urlpatterns = [
    path("", views.search, name="search"),
    path("product-search/", views.product_search, name="product_search"),
    path("products/", views.products, name="products"),
    path("reviews/", views.reviews, name="reviews"),
    path("compare/", views.compare, name="compare"),
    path("reports/export/", views.export_report_csv, name="report_export"),
    path("reports/", views.reports, name="reports"),
    path("sources/", views.sources, name="sources"),
    path("alerts/", views.alerts, name="alerts"),
    path("help/", views.help_center, name="help"),
    path("account/", views.account, name="account"),
    path("manage/", views.admin_dashboard, name="admin_dashboard"),
    path("manage/support/<int:pk>/status/", views.update_support_status, name="admin_support_status"),
    path("manage/collect/", views.run_daily_collection, name="run_daily_collection"),
    path("manage/retrain/", views.retrain_sentiment_model, name="retrain_sentiment_model"),
    path("reports/save/", views.save_report, name="report_save"),
    path("api/token/", TokenObtainPairView.as_view(), name="api_token"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="api_token_refresh"),
    path("api/products/", api.api_products, name="api_products"),
    path("api/products/<int:pk>/reviews/", api.api_product_reviews, name="api_product_reviews"),
    path("register/", views.register, name="register"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("product/<int:pk>/", views.dashboard, name="dashboard"),
    path("product/<int:pk>/insights/", views.topics, name="topics"),
    path("product/<int:pk>/export/", views.export_csv, name="export"),
    path("product/<int:pk>/delete/", views.delete_product, name="delete"),
]
