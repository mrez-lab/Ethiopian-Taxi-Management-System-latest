"""Root URL configuration for ETTMS (/admin/, /api/v1/, OpenAPI schema & Swagger UI)."""
from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles.views import serve as staticfiles_serve
from django.http import Http404
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts.views import (
    AuthSessionListView,
    AuthSessionRevokeView,
    ConfirmEmailVerificationView,
    ConfirmPasswordResetView,
    GoogleSignInView,
    LoginView,
    LogoutView,
    MeView,
    RegisterCustomerView,
    RegisterDriverView,
    RequestEmailVerificationView,
    RequestPasswordResetView,
)
from apps.audit.views import AuditLogViewSet
from apps.bookings.views import BookingViewSet
from apps.bookings.web_views import admin_dashboard_web_app, customer_web_app, driver_web_app
from apps.customers.views import CustomerProfileViewSet
from apps.dispatch.views import DispatchAssignmentViewSet
from apps.drivers.views import DriverLocationViewSet, DriverProfileViewSet
from apps.locations.views import (
    AdministrativeRegionViewSet,
    CityViewSet,
    GeocodeProxyAPIView,
    ReverseGeocodeProxyAPIView,
    RouteEstimateAPIView,
    ServiceZoneViewSet,
)
from apps.organizations.views import CompanyBranchViewSet, PublicBranchListView, TaxiCompanyViewSet
from apps.payments.views import PaymentViewSet
from apps.pricing.views import FareEstimateAPIView, FareRuleViewSet, VehicleCategoryListAPIView
from apps.reporting.views import OperationsReportView, RevenueReportView, SystemHealthReportView
from apps.trips.views import FareAdjustmentViewSet, TripViewSet
from apps.vehicles.views import DriverVehicleAssignmentViewSet, VehicleViewSet

router = DefaultRouter()
router.register(r"locations/regions", AdministrativeRegionViewSet, basename="region")
router.register(r"locations/cities", CityViewSet, basename="city")
router.register(r"locations/service-zones", ServiceZoneViewSet, basename="service-zone")
router.register(r"organizations/companies", TaxiCompanyViewSet, basename="company")
router.register(r"organizations/branches", CompanyBranchViewSet, basename="branch")
router.register(r"customers", CustomerProfileViewSet, basename="customer")
router.register(r"drivers", DriverProfileViewSet, basename="driver")
router.register(r"driver-locations", DriverLocationViewSet, basename="driver-location")
router.register(r"vehicles", VehicleViewSet, basename="vehicle")
router.register(r"driver-vehicle-assignments", DriverVehicleAssignmentViewSet, basename="driver-vehicle-assignment")
router.register(r"pricing/fare-rules", FareRuleViewSet, basename="fare-rule")
router.register(r"bookings", BookingViewSet, basename="booking")
router.register(r"dispatch", DispatchAssignmentViewSet, basename="dispatch")
router.register(r"trips", TripViewSet, basename="trip")
router.register(r"fare-adjustments", FareAdjustmentViewSet, basename="fare-adjustment")
router.register(r"payments", PaymentViewSet, basename="payment")
router.register(r"audit/logs", AuditLogViewSet, basename="audit-log")

def _guarded_static_serve(request, path):
    if not (settings.DEBUG or getattr(settings, "SERVE_STATIC_AND_MEDIA", False)):
        raise Http404("Static files are served by the reverse proxy in production.")
    return staticfiles_serve(request, path, insecure=True)


def _guarded_media_serve(request, path):
    if not (settings.DEBUG or getattr(settings, "SERVE_STATIC_AND_MEDIA", False)):
        raise Http404("Media files are served by the reverse proxy in production.")
    resp = serve(request, path, document_root=settings.MEDIA_ROOT)
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


urlpatterns = [
    path("", RedirectView.as_view(url="/app/", permanent=False)),
    path("app/", customer_web_app, name="customer-web-app"),
    path("driver/", driver_web_app, name="driver-web-app"),
    path("admin-dashboard/", admin_dashboard_web_app, name="admin-dashboard-web-app"),
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/auth/register/", RegisterCustomerView.as_view(), name="auth-register"),
    path("api/v1/auth/register-driver/", RegisterDriverView.as_view(), name="auth-register-driver"),
    path("api/v1/organizations/public-branches/", PublicBranchListView.as_view(), name="public-branches"),
    path("api/v1/auth/login/", LoginView.as_view(), name="auth-login"),
    path("api/v1/auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("api/v1/auth/me/", MeView.as_view(), name="auth-me"),
    path("api/v1/auth/google/", GoogleSignInView.as_view(), name="auth-google"),
    path("api/v1/auth/sessions/", AuthSessionListView.as_view(), name="auth-sessions"),
    path("api/v1/auth/sessions/<uuid:pk>/", AuthSessionRevokeView.as_view(), name="auth-session-revoke"),
    path("api/v1/auth/verify-email/request/", RequestEmailVerificationView.as_view(), name="auth-verify-email-request"),
    path("api/v1/auth/verify-email/confirm/", ConfirmEmailVerificationView.as_view(), name="auth-verify-email-confirm"),
    path("api/v1/auth/password-reset/request/", RequestPasswordResetView.as_view(), name="auth-password-reset-request"),
    path("api/v1/auth/password-reset/confirm/", ConfirmPasswordResetView.as_view(), name="auth-password-reset-confirm"),
    path("api/v1/locations/geocode/", GeocodeProxyAPIView.as_view(), name="locations-geocode"),
    path("api/v1/locations/reverse-geocode/", ReverseGeocodeProxyAPIView.as_view(), name="locations-reverse-geocode"),
    path("api/v1/locations/route-estimate/", RouteEstimateAPIView.as_view(), name="locations-route-estimate"),
    path("api/v1/pricing/estimate/", FareEstimateAPIView.as_view(), name="pricing-estimate"),
    path("api/v1/pricing/vehicle-categories/", VehicleCategoryListAPIView.as_view(), name="pricing-vehicle-categories"),
    path("api/v1/reporting/revenue/", RevenueReportView.as_view(), name="reporting-revenue"),
    path("api/v1/reporting/operations/", OperationsReportView.as_view(), name="reporting-operations"),
    path("api/v1/reporting/health/", SystemHealthReportView.as_view(), name="reporting-health"),
    path("api/v1/", include(router.urls)),
    re_path(r"^static/(?P<path>.*)$", _guarded_static_serve),
    re_path(r"^media/(?P<path>.*)$", _guarded_media_serve),
]
