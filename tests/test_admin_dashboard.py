"""Automated tests for the Admin System Statistics & Health Dashboard."""
from __future__ import annotations

import pytest


@pytest.mark.django_db
def test_admin_dashboard_web_page_renders(client):
    resp = client.get("/admin-dashboard/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "#073737" in html
    assert "#FDFFD4" in html
    assert "/api/v1/reporting/health/" in html
    assert "/api/v1/reporting/revenue/" in html
    assert "/api/v1/reporting/operations/" in html


@pytest.mark.django_db
def test_customer_app_redirects_admins_to_admin_dashboard(client):
    resp = client.get("/app/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "/admin-dashboard/" in html
    assert "ettms_admin_token" in html


@pytest.mark.django_db
def test_system_health_endpoint_for_admin_and_customer(api_client, demo_env):
    api_client.force_authenticate(user=demo_env["admin_a"])
    resp = api_client.get("/api/v1/reporting/health/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "HEALTHY"
    assert data["checks"]["database"] == "OK"
    assert data["checks"]["cache"] == "OK"
    assert "routing_provider" in data["checks"]
    assert data["checks"]["websockets"] == "ASGI Ready"
    assert data["counts"]["companies"] == 1
    assert data["counts"]["drivers_total"] >= 1
    assert data["counts"]["vehicles_active"] >= 1

    api_client.force_authenticate(user=demo_env["cust_user_1"])
    denied = api_client.get("/api/v1/reporting/health/")
    assert denied.status_code == 403


@pytest.mark.django_db
def test_admin_static_css_served_in_asgi_mode(client, settings):
    settings.DEBUG = False
    settings.SERVE_STATIC_AND_MEDIA = True
    css_resp = client.get("/static/admin/css/base.css")
    assert css_resp.status_code == 200
    admin_login = client.get("/admin/login/")
    assert admin_login.status_code == 200
    assert "#073737" in admin_login.content.decode("utf-8")

    settings.SERVE_STATIC_AND_MEDIA = False
    blocked_resp = client.get("/static/admin/css/base.css")
    assert blocked_resp.status_code == 404


@pytest.mark.django_db
def test_driver_self_registration_and_admin_approval_flow(api_client, client, demo_env):
    # Public branches available without auth
    branches_resp = api_client.get("/api/v1/organizations/public-branches/")
    assert branches_resp.status_code == 200
    branches = branches_resp.json()
    assert len(branches) >= 1

    # Driver self-registers (Objective 4)
    reg_resp = api_client.post(
        "/api/v1/auth/register-driver/",
        {
            "email": "newdriver@test.et",
            "phone_number": "+251922334455",
            "full_name": "Bekele New Driver",
            "password": "StrongPassword!2026",
            "branch": str(demo_env["branch_a1"].id),
            "license_number": "ETH-NEW-9901",
            "preferred_language": "am",
        },
        format="json",
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "DRIVER"
    assert reg_data["approval_status"] == "PENDING"
    token = reg_data["token"]

    # Fetch own profile and verify unapproved driver cannot go online
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    drv_list = api_client.get("/api/v1/drivers/").json()
    results = drv_list["results"] if isinstance(drv_list, dict) else drv_list
    drv_id = results[0]["id"]
    blocked = api_client.post(f"/api/v1/drivers/{drv_id}/set-status/", {"operational_status": "AVAILABLE"}, format="json")
    assert blocked.status_code == 400

    # Admin approves driver (Objective 6)
    api_client.credentials()
    api_client.force_authenticate(user=demo_env["admin_a"])
    approved = api_client.post(f"/api/v1/drivers/{drv_id}/approve/")
    assert approved.status_code == 200
    assert approved.json()["approval_status"] == "APPROVED"

    # Now approved driver can go AVAILABLE
    api_client.force_authenticate(user=None)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    online = api_client.post(f"/api/v1/drivers/{drv_id}/set-status/", {"operational_status": "AVAILABLE"}, format="json")
    assert online.status_code == 200
    assert online.json()["operational_status"] == "AVAILABLE"

    # Verify Driver & Admin pages include new controls
    drv_html = client.get("/driver/").content.decode("utf-8")
    assert "/api/v1/auth/register-driver/" in drv_html
    adm_html = client.get("/admin-dashboard/").content.decode("utf-8")
    assert "/api/v1/driver-locations/" in adm_html
    assert "driverAction" in adm_html


@pytest.mark.django_db
def test_token_api_and_login_work_with_admin_session_cookie(client, demo_env):
    client.force_login(demo_env["admin_a"])
    # Login POST with active session cookie must not fail with CSRF 403
    login_resp = client.post(
        "/api/v1/auth/login/",
        data={"email": demo_env["admin_a"].email, "password": "TestPass!2026"},
        content_type="application/json",
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["token"]
    # Token-authenticated POST with active session cookie must not fail with CSRF 403
    approve_resp = client.post(
        f"/api/v1/drivers/{demo_env['driver_1'].id}/approve/",
        HTTP_AUTHORIZATION=f"Token {token}",
    )
    assert approve_resp.status_code == 200
