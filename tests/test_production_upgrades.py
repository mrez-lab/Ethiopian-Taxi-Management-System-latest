"""Comprehensive tests for production upgrades: multi-device expiring tokens, email OTP/link,
password reset, Google Sign-In, audit IP capture, payment cancel, customer emergency contact,
geocoding proxy & Google polyline decode, driver offer WebSockets, maintenance commands, and UIs.
"""
from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.accounts.models import EmailVerificationCode, User, UserAuthToken, UserRole
from apps.accounts.services import hash_secret, issue_auth_token, issue_email_code
from apps.audit.models import AuditLog
from apps.audit.services import log_audit_event
from apps.bookings.models import Booking, BookingStatus
from apps.bookings.services import accept_and_confirm_booking
from apps.dispatch.models import DispatchAssignment
from apps.dispatch.services import manual_dispatch
from apps.drivers.models import DriverLocation
from apps.locations.routing import _decode_google_polyline
from apps.payments.models import Payment
from apps.payments.services import initiate_payment
from apps.pricing.models import ServiceType
from config.asgi import application


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.django_db
def test_multi_device_expiring_tokens_and_sessions_api(api_client, demo_env):
    creds = {"email": demo_env["cust_user_1"].email, "password": "TestPass!2026"}
    r1 = api_client.post("/api/v1/auth/login/", {**creds, "device_label": "Pixel Phone"}, format="json")
    r2 = api_client.post("/api/v1/auth/login/", {**creds, "device_label": "Laptop Browser"}, format="json")
    assert r1.status_code == 200 and r2.status_code == 200
    tok1, tok2 = r1.data["token"], r2.data["token"]
    assert tok1 != tok2

    # Both devices see 2 active sessions
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {tok1}")
    sess_res = api_client.get("/api/v1/auth/sessions/")
    assert sess_res.status_code == 200
    sessions = sess_res.data["results"]
    assert len(sessions) == 2
    labels = {s["device_label"] for s in sessions}
    assert labels == {"Pixel Phone", "Laptop Browser"}

    # Revoking device 1 logs out only device 1
    assert api_client.post("/api/v1/auth/logout/", {}, format="json").status_code == 200
    assert api_client.get("/api/v1/auth/me/").status_code == 401

    api_client.credentials(HTTP_AUTHORIZATION=f"Token {tok2}")
    assert api_client.get("/api/v1/auth/me/").status_code == 200

    # Expired token is rejected
    raw_exp, exp_obj = issue_auth_token(user=demo_env["cust_user_1"], device_label="Old Tablet")
    UserAuthToken.objects.filter(pk=exp_obj.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {raw_exp}")
    assert api_client.get("/api/v1/auth/me/").status_code == 401

    # all_devices=true revokes remaining tokens
    raw_3, _ = issue_auth_token(user=demo_env["cust_user_1"], device_label="Web 3")
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {tok2}")
    assert api_client.post("/api/v1/auth/logout/", {"all_devices": True}, format="json").status_code == 200
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {raw_3}")
    assert api_client.get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
def test_email_verification_otp_link_lockout_and_booking_gate(api_client, demo_env, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.REQUIRE_EMAIL_VERIFICATION_FOR_BOOKING = True

    reg = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "newverify@test.et",
            "phone_number": "+251911776655",
            "full_name": "Verify Rider",
            "password": "StrongPassword!2026",
        },
        format="json",
    )
    assert reg.status_code == 201
    assert reg.data["user"]["email_verified"] is False
    assert len(mail.outbox) == 1
    body = mail.outbox[0].body
    otp_match = re.search(r"code is:\s*(\d{6})", body)
    tok_match = re.search(r"verify_token=([A-Za-z0-9_-]+)", body)
    assert otp_match and tok_match
    otp_code = otp_match.group(1)

    # Booking blocked while unverified when gate enabled
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {reg.data['token']}")
    blocked = api_client.post(
        "/api/v1/bookings/",
        {
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "service_type": ServiceType.METER,
            "pickup_address": "Bole",
            "destination_address": "Piassa",
            "requested_pickup_time": timezone.now().isoformat(),
            "passenger_count": 1,
        },
        format="json",
    )
    assert blocked.status_code == 403

    # 5 wrong attempts lock the OTP
    wrong_code = "000000" if otp_code != "000000" else "999999"
    for _ in range(5):
        r_bad = api_client.post(
            "/api/v1/auth/verify-email/confirm/",
            {"email": "newverify@test.et", "code": wrong_code},
            format="json",
        )
        assert r_bad.status_code == 400
    r_locked = api_client.post(
        "/api/v1/auth/verify-email/confirm/",
        {"email": "newverify@test.et", "code": otp_code},
        format="json",
    )
    assert r_locked.status_code == 400

    # Resend returns generic 200 and sends a fresh token; confirm via link token
    r_req = api_client.post("/api/v1/auth/verify-email/request/", {"email": "newverify@test.et"}, format="json")
    assert r_req.status_code == 200
    assert len(mail.outbox) == 2
    fresh_tok = re.search(r"verify_token=([A-Za-z0-9_-]+)", mail.outbox[1].body).group(1)
    r_ok = api_client.post("/api/v1/auth/verify-email/confirm/", {"token": fresh_tok}, format="json")
    assert r_ok.status_code == 200
    assert r_ok.data["user"]["email_verified"] is True

    # Booking now allowed
    allowed = api_client.post(
        "/api/v1/bookings/",
        {
            "company": str(demo_env["company_a"].id),
            "branch": str(demo_env["branch_a1"].id),
            "service_type": ServiceType.METER,
            "pickup_address": "Bole",
            "destination_address": "Piassa",
            "requested_pickup_time": timezone.now().isoformat(),
            "passenger_count": 1,
        },
        format="json",
    )
    assert allowed.status_code == 201


@pytest.mark.django_db
def test_password_reset_flow_revokes_existing_tokens(api_client, demo_env, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    user = demo_env["cust_user_1"]
    raw_old, _ = issue_auth_token(user=user, device_label="Old Session")

    # Unknown email still returns generic 200
    assert api_client.post(
        "/api/v1/auth/password-reset/request/", {"email": "nobody@test.et"}, format="json"
    ).status_code == 200
    assert len(mail.outbox) == 0

    req = api_client.post("/api/v1/auth/password-reset/request/", {"email": user.email}, format="json")
    assert req.status_code == 200
    assert len(mail.outbox) == 1
    code = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body).group(1)

    confirm = api_client.post(
        "/api/v1/auth/password-reset/confirm/",
        {"email": user.email, "code": code, "new_password": "BrandNewStrongPassword!2026"},
        format="json",
    )
    assert confirm.status_code == 200

    # Old token invalidated
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {raw_old}")
    assert api_client.get("/api/v1/auth/me/").status_code == 401

    # Can sign in with new password
    api_client.credentials()
    login_ok = api_client.post(
        "/api/v1/auth/login/", {"email": user.email, "password": "BrandNewStrongPassword!2026"}, format="json"
    )
    assert login_ok.status_code == 200

    # Verify issue_email_code stores only hashes (never plaintext code)
    raw_code, raw_tok, rec = issue_email_code(
        user=user, purpose=EmailVerificationCode.Purpose.EMAIL_VERIFY, send_email=False
    )
    assert rec.code_hash == hash_secret(raw_code)
    assert rec.token_hash == hash_secret(raw_tok)
    assert rec.code_hash != raw_code


@pytest.mark.django_db
def test_google_signin_validation_new_user_and_existing_link(api_client, demo_env, settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = "test-client-id.apps.googleusercontent.com"
    future_exp = str(int((timezone.now() + timedelta(hours=1)).timestamp()))

    def _mock_resp(payload, status_code=200):
        m = MagicMock()
        m.status_code = status_code
        m.json.return_value = payload
        return m

    with patch("apps.accounts.services.requests.get") as mock_get:
        # Wrong audience rejected
        mock_get.return_value = _mock_resp({
            "aud": "other-client.apps.googleusercontent.com",
            "iss": "https://accounts.google.com",
            "email_verified": "true",
            "exp": future_exp,
            "sub": "g-sub-1",
            "email": "g1@test.et",
        })
        assert api_client.post("/api/v1/auth/google/", {"id_token": "tok"}, format="json").status_code == 400

        # Unverified Google email rejected
        mock_get.return_value = _mock_resp({
            "aud": settings.GOOGLE_OAUTH_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email_verified": "false",
            "exp": future_exp,
            "sub": "g-sub-1",
            "email": "g1@test.et",
        })
        assert api_client.post("/api/v1/auth/google/", {"id_token": "tok"}, format="json").status_code == 400

        # New user without phone -> needs_phone=True
        mock_get.return_value = _mock_resp({
            "aud": settings.GOOGLE_OAUTH_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email_verified": "true",
            "exp": future_exp,
            "sub": "g-sub-new",
            "email": "newgoogle@test.et",
            "name": "Google Rider",
        })
        r_need = api_client.post("/api/v1/auth/google/", {"id_token": "tok"}, format="json")
        assert r_need.status_code == 400
        assert r_need.data["needs_phone"] is True

        # New user with Ethiopian phone -> creates verified CUSTOMER
        r_create = api_client.post(
            "/api/v1/auth/google/", {"id_token": "tok", "phone_number": "0911445566"}, format="json"
        )
        assert r_create.status_code == 200
        created_user = User.objects.get(email="newgoogle@test.et")
        assert created_user.role == UserRole.CUSTOMER
        assert created_user.email_verified is True
        assert created_user.google_sub == "g-sub-new"

        # Existing email gets linked and marked verified
        existing = demo_env["cust_user_1"]
        mock_get.return_value = _mock_resp({
            "aud": settings.GOOGLE_OAUTH_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email_verified": "true",
            "exp": future_exp,
            "sub": "g-sub-existing",
            "email": existing.email,
        })
        r_link = api_client.post("/api/v1/auth/google/", {"id_token": "tok"}, format="json")
        assert r_link.status_code == 200
        existing.refresh_from_db()
        assert existing.google_sub == "g-sub-existing"
        assert existing.email_verified is True


@pytest.mark.django_db
def test_audit_client_ip_middleware_direct_and_proxied(api_client, demo_env, settings):
    settings.NUM_PROXIES = 0
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    api_client.get(
        "/api/v1/auth/me/",
        REMOTE_ADDR="198.51.100.10",
        HTTP_X_FORWARDED_FOR="203.0.113.99",
    )
    # Call log_audit_event during a real request via profile patch or direct middleware test
    from django.test import RequestFactory

    from apps.audit.middleware import AuditRequestContextMiddleware

    rf = RequestFactory()
    seen_ips = []

    def view(request):
        ev = log_audit_event(action="IP_TEST", target_model="test.Item", target_id="1", actor=demo_env["cust_user_1"])
        seen_ips.append(ev.ip_address)
        from django.http import HttpResponse

        return HttpResponse("ok")

    mw = AuditRequestContextMiddleware(view)
    mw(rf.get("/", REMOTE_ADDR="198.51.100.10", HTTP_X_FORWARDED_FOR="203.0.113.99"))
    assert seen_ips[-1] == "198.51.100.10"

    settings.NUM_PROXIES = 1
    mw(rf.get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.99, 198.51.100.7"))
    assert seen_ips[-1] == "198.51.100.7"
    assert AuditLog.objects.filter(action="IP_TEST").count() == 2


@pytest.mark.django_db
def test_cancel_pending_cash_payment_and_customer_emergency_contact(api_client, demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Bole",
        destination_address="CMC",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.COMPLETED,
    )
    pay, _ = initiate_payment(
        booking=booking,
        method=Payment.Method.CASH,
        amount_etb=Decimal("200.00"),
        idempotency_key="cancel-cash-1",
        actor=demo_env["cust_user_1"],
        require_completed_trip=False,
        require_cash_confirmation=True,
    )
    assert pay.status == Payment.Status.PENDING

    api_client.force_authenticate(user=demo_env["cust_user_1"])
    r_cancel = api_client.post(f"/api/v1/payments/{pay.id}/cancel/", {"reason": "Changed mind"}, format="json")
    assert r_cancel.status_code == 200
    assert r_cancel.data["status"] == Payment.Status.FAILED

    # Customer can update emergency contact only, not account_status or primary_company
    cust_prof = demo_env["cust_1"]
    bad_phone = api_client.patch(
        f"/api/v1/customers/{cust_prof.id}/",
        {"emergency_contact_phone": "+15551234567"},
        format="json",
    )
    assert bad_phone.status_code == 400

    ok_patch = api_client.patch(
        f"/api/v1/customers/{cust_prof.id}/",
        {
            "emergency_contact_name": "Aster Bekele",
            "emergency_contact_phone": "0911223344",
            "account_status": "SUSPENDED",
            "primary_company": str(demo_env["company_b"].id),
        },
        format="json",
    )
    assert ok_patch.status_code == 200
    cust_prof.refresh_from_db()
    assert cust_prof.emergency_contact_name == "Aster Bekele"
    assert cust_prof.emergency_contact_phone == "+251911223344"
    assert cust_prof.account_status != "SUSPENDED"
    assert cust_prof.primary_company_id != demo_env["company_b"].id


@pytest.mark.django_db
def test_geocoding_proxy_caches_and_google_polyline_decodes(api_client, demo_env):
    cache.clear()
    api_client.force_authenticate(user=demo_env["cust_user_1"])

    mock_geo = MagicMock()
    mock_geo.raise_for_status.return_value = None
    mock_geo.json.return_value = [{"display_name": "Bole Medhanialem, Addis Ababa", "lat": "8.997", "lon": "38.786"}]

    mock_rev = MagicMock()
    mock_rev.raise_for_status.return_value = None
    mock_rev.json.return_value = {"display_name": "Piassa, Addis Ababa"}

    with patch("apps.locations.views.requests.get", side_effect=[mock_geo, mock_rev]) as mock_get:
        g1 = api_client.get("/api/v1/locations/geocode/?q=Bole")
        g2 = api_client.get("/api/v1/locations/geocode/?q=Bole")
        assert g1.status_code == 200 and g1.data["cached"] is False
        assert g2.status_code == 200 and g2.data["cached"] is True
        assert len(g2.data["results"]) == 1

        rv1 = api_client.get("/api/v1/locations/reverse-geocode/?lat=9.033&lon=38.750")
        rv2 = api_client.get("/api/v1/locations/reverse-geocode/?lat=9.033&lon=38.750")
        assert rv1.status_code == 200 and rv1.data["cached"] is False
        assert rv2.status_code == 200 and rv2.data["cached"] is True
        assert mock_get.call_count == 2

    # Google canonical encoded polyline sample: _p~iF~ps|U_ulLnnqC_mqNvxq`@
    poly = _decode_google_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert poly["type"] == "LineString"
    coords = poly["coordinates"]
    assert len(coords) == 3
    assert round(coords[0][0], 3) == -120.2
    assert round(coords[0][1], 3) == 38.5


@pytest.mark.django_db(transaction=True)
def test_driver_offers_websocket_blocks_customer_and_pushes_offer(demo_env):
    async def _run():
        cust_raw, _ = await sync_to_async(issue_auth_token)(user=demo_env["cust_user_1"], device_label="Cust")
        drv_raw, _ = await sync_to_async(issue_auth_token)(user=demo_env["drv_user_1"], device_label="Drv")

        # Customer rejected
        c_comm = WebsocketCommunicator(
            application, "/ws/driver/offers/", subprotocols=["ettms-auth", f"token.{cust_raw}"]
        )
        ok_c, code_c = await c_comm.connect()
        assert ok_c is False and code_c == 4003

        # Driver connects and receives dispatch_offer when manually dispatched
        d_comm = WebsocketCommunicator(
            application, "/ws/driver/offers/", subprotocols=["ettms-auth", f"token.{drv_raw}"]
        )
        ok_d, sub_d = await d_comm.connect()
        assert ok_d is True and sub_d == "ettms-auth"
        assert (await d_comm.receive_json_from())["event"] == "connected"

        def _create_and_dispatch():
            booking = Booking.objects.create(
                company=demo_env["company_a"],
                branch=demo_env["branch_a1"],
                customer=demo_env["cust_1"],
                service_type=ServiceType.METER,
                pickup_address="Bole",
                destination_address="Kazanchis",
                requested_pickup_time=timezone.now(),
            )
            accept_and_confirm_booking(booking=booking, actor=demo_env["cust_user_1"])
            return manual_dispatch(
                booking=booking,
                driver=demo_env["driver_1"],
                vehicle=demo_env["vehicle_1"],
                dispatcher=demo_env["dispatcher_a1"],
            )

        assignment = await sync_to_async(_create_and_dispatch)()
        evt = await d_comm.receive_json_from(timeout=2)
        assert evt["event"] == "dispatch_offer"
        assert evt["assignment_id"] == str(assignment.id)
        await d_comm.disconnect()

    async_to_sync(_run)()


@pytest.mark.django_db
def test_maintenance_commands_expire_offers_and_purge_locations(demo_env):
    booking = Booking.objects.create(
        company=demo_env["company_a"],
        branch=demo_env["branch_a1"],
        customer=demo_env["cust_1"],
        service_type=ServiceType.METER,
        pickup_address="Bole",
        destination_address="Piassa",
        requested_pickup_time=timezone.now(),
        status=BookingStatus.CONFIRMED,
    )
    a = manual_dispatch(
        booking=booking, driver=demo_env["driver_1"], vehicle=demo_env["vehicle_1"], dispatcher=demo_env["dispatcher_a1"]
    )
    DispatchAssignment.objects.filter(pk=a.pk).update(expires_at=timezone.now() - timedelta(minutes=2))
    call_command("expire_dispatch_offers")
    a.refresh_from_db()
    assert a.status == DispatchAssignment.Status.TIMED_OUT

    old_loc = DriverLocation.objects.create(
        company=demo_env["company_a"],
        driver=demo_env["driver_1"],
        latitude=Decimal("9.010000"),
        longitude=Decimal("38.760000"),
        is_on_duty=True,
        recorded_at=timezone.now() - timedelta(days=45),
    )
    new_loc = DriverLocation.objects.create(
        company=demo_env["company_a"],
        driver=demo_env["driver_1"],
        latitude=Decimal("9.011000"),
        longitude=Decimal("38.761000"),
        is_on_duty=True,
        recorded_at=timezone.now(),
    )
    call_command("purge_old_locations", "--days", "30", "--dry-run")
    assert DriverLocation.objects.filter(pk=old_loc.pk).exists()
    call_command("purge_old_locations", "--days", "30")
    assert not DriverLocation.objects.filter(pk=old_loc.pk).exists()
    assert DriverLocation.objects.filter(pk=new_loc.pk).exists()
    with pytest.raises(CommandError):
        call_command("purge_old_locations", "--days", "0")


@pytest.mark.django_db
def test_upgraded_web_templates_markers(client):
    cust = client.get("/app/").content.decode("utf-8")
    assert "nominatim.openstreetmap.org" not in cust
    assert "/api/v1/locations/geocode/" in cust
    assert "/api/v1/locations/reverse-geocode/" in cust
    assert "/api/v1/auth/verify-email/confirm/" in cust
    assert "/api/v1/auth/password-reset/confirm/" in cust
    assert "/api/v1/auth/google/" in cust
    assert "/api/v1/payments/" in cust and "/cancel/" in cust
    assert "saveEmergencyContact" in cust
    assert "100.00" not in cust
    assert "?token=" not in cust

    drv = client.get("/driver/").content.decode("utf-8")
    assert "/ws/driver/offers/" in drv
    assert "resendDriverEmailOtp" in drv
    assert "confirmDriverPwReset" in drv

    adm = client.get("/admin-dashboard/").content.decode("utf-8")
    assert "/api/v1/fare-adjustments/" in adm
    assert "/api/v1/dispatch/auto/" in adm
    assert "bookingOpsAction" in adm
    assert "adjAction" in adm
