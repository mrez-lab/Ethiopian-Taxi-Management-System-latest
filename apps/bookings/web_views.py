"""Django template views serving the bilingual Customer & Driver Web Applications."""
from __future__ import annotations

from django.shortcuts import render


def customer_web_app(request):
    """Render the responsive English/Amharic Customer Booking & Live Tracking Web App."""
    return render(request, "web/customer_app.html")


def driver_web_app(request):
    """Render the responsive English/Amharic Driver Dispatch & Trip Web App."""
    return render(request, "web/driver_app.html")


def admin_dashboard_web_app(request):
    """Render the responsive English/Amharic Admin System Statistics & Health Dashboard."""
    return render(request, "web/admin_dashboard.html")
