"""Tests for the Django-served bilingual Customer-Facing Web Application & customer booking flow."""
from __future__ import annotations

import pytest
from django.utils import timezone


@pytest.mark.django_db
def test_customer_web_app_renders_bilingual_page(client):
    response = client.get("/app/")
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "Ethiopian National Taxi (ETTMS)" in body
    assert "አማርኛ" in body
    assert "/api/v1/locations/route-estimate/" in body
    assert "/ws/trips/" in body
    # Theme colors: Matt White & Shrub Green
    assert "#FDFFD4" in body
    assert "#073737" in body
    # Navigation bar: Home, About Us, Contact
    assert "Home" in body
    assert "About Us" in body
    assert "Contact" in body
    # Language dropdown with globe symbol
    assert 'id="lang-select"' in body
    # Satellite map mode
    assert "World_Imagery" in body
    # Admin API Docs button hidden by default on public/sign-up view
    assert 'id="admin-api-btn"' in body
    assert 'class="btn btn-matt hidden"' in body


@pytest.mark.django_db
def test_admin_login_renders_custom_shrub_green_theme(client):
    response = client.get("/admin/login/")
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "ETTMS Administration" in body
    assert "#073737" in body
    assert "#FDFFD4" in body


def test_customer_can_register_list_companies_and_book_without_customer_field(api_client, demo_env, settings):
    settings.ROUTING_PROVIDER = "haversine"

    # 1. Register a brand-new customer
    reg = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "newcust@example.et",
            "full_name": "Selamawit Tadesse",
            "phone_number": "+251911778899",
            "password": "StrongPassword123!",
            "preferred_language": "am",
        },
        format="json",
    )
    assert reg.status_code == 201
    token = reg.data["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

    # 2. Customer can list active companies & branches for the dropdowns
    comps = api_client.get("/api/v1/organizations/companies/")
    assert comps.status_code == 200
    comp_items = comps.data["results"] if "results" in comps.data else comps.data
    assert len(comp_items) >= 1

    brs = api_client.get("/api/v1/organizations/branches/")
    assert brs.status_code == 200
    br_items = brs.data["results"] if "results" in brs.data else brs.data
    assert len(br_items) >= 1

    # 3. Customer creates a booking without passing "customer" in payload
    bk = api_client.post(
        "/api/v1/bookings/",
        {
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "service_type": "RIDE_HAILING",
            "pickup_address": "Bole",
            "pickup_latitude": "8.995000",
            "pickup_longitude": "38.785000",
            "destination_address": "Piassa",
            "destination_latitude": "9.033000",
            "destination_longitude": "38.750000",
            "requested_pickup_time": timezone.now().isoformat(),
            "passenger_count": 1,
        },
        format="json",
    )
    assert bk.status_code == 201
