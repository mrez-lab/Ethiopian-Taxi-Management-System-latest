"""Tests for profile picture upload, professional booking error messages, and map search UI."""
from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile


@pytest.mark.django_db
def test_profile_picture_upload_and_validation(api_client, demo_env, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    api_client.force_authenticate(user=demo_env["cust_user_1"])

    bad_file = SimpleUploadedFile("malware.exe", b"bad", content_type="application/octet-stream")
    bad_resp = api_client.patch("/api/v1/auth/me/", {"profile_picture": bad_file}, format="multipart")
    assert bad_resp.status_code == 400
    assert "valid image file" in bad_resp.data["detail"]

    good_file = SimpleUploadedFile("avatar.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")
    good_resp = api_client.patch("/api/v1/auth/me/", {"profile_picture": good_file}, format="multipart")
    assert good_resp.status_code == 200
    assert good_resp.data["profile_picture_url"]
    assert good_resp.data["profile_picture_url"].startswith("/media/")
    assert "avatar" in good_resp.data["profile_picture_url"]


@pytest.mark.django_db
def test_booking_null_company_branch_returns_professional_error(api_client, demo_env):
    api_client.force_authenticate(user=demo_env["cust_user_1"])
    resp = api_client.post(
        "/api/v1/bookings/",
        {
            "company": None,
            "branch": None,
            "service_type": "RIDE_HAILING",
            "pickup_address": "Bole",
            "destination_address": "Piassa",
            "requested_pickup_time": "2026-12-13T12:00:00Z",
        },
        format="json",
    )
    assert resp.status_code == 400
    assert resp.data["company"] == ["Please select a taxi company."]
    assert resp.data["branch"] == ["Please select a branch."]


@pytest.mark.django_db
def test_web_app_has_map_search_live_gps_and_profile_upload(client):
    resp = client.get("/app/")
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    for marker in (
        'id="search-from"',
        'id="search-to"',
        "detectLiveLocation",
        'id="profile-pic-input"',
        "uploadProfilePicture",
        'id="profile-pic-plus-btn"',
        'id="profile-display-name"',
        "World_Boundaries_and_Places",
        "formatApiError",
    ):
        assert marker in body
