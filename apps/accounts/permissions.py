"""Server-side RBAC and multi-company/branch tenant scoping helpers."""
from __future__ import annotations

from django.db.models import QuerySet
from rest_framework import permissions

from apps.accounts.models import User, UserRole

STAFF_ROLES = {
    UserRole.SUPER_ADMIN,
    UserRole.COMPANY_ADMIN,
    UserRole.REGIONAL_MANAGER,
    UserRole.BRANCH_MANAGER,
    UserRole.DISPATCHER,
    UserRole.FINANCE_STAFF,
}

OPERATIONAL_ROLES = {
    UserRole.SUPER_ADMIN,
    UserRole.COMPANY_ADMIN,
    UserRole.REGIONAL_MANAGER,
    UserRole.BRANCH_MANAGER,
    UserRole.DISPATCHER,
}

FINANCE_AND_ADMIN_ROLES = {
    UserRole.SUPER_ADMIN,
    UserRole.COMPANY_ADMIN,
    UserRole.REGIONAL_MANAGER,
    UserRole.BRANCH_MANAGER,
    UserRole.FINANCE_STAFF,
}


def filter_queryset_by_scope(
    queryset: QuerySet,
    user: User,
    *,
    company_field: str | None = "company",
    branch_field: str | None = "branch",
    region_field: str | None = "branch__region",
) -> QuerySet:
    """
    Enforce strict company, regional, and branch isolation on querysets.
    Returns an empty queryset if the user lacks a required scope assignment.
    """
    if not user or not user.is_authenticated:
        return queryset.none()
    if user.is_super_admin:
        return queryset

    if company_field:
        if not user.company_id:
            return queryset.none()
        queryset = queryset.filter(**{f"{company_field}_id": user.company_id})

    if user.role == UserRole.REGIONAL_MANAGER and region_field:
        if not user.assigned_region_id:
            return queryset.none()
        queryset = queryset.filter(**{f"{region_field}_id": user.assigned_region_id})
    elif user.role in {UserRole.BRANCH_MANAGER, UserRole.DISPATCHER} and branch_field:
        if not user.assigned_branch_id:
            return queryset.none()
        queryset = queryset.filter(**{f"{branch_field}_id": user.assigned_branch_id})

    return queryset


class RolePermission(permissions.BasePermission):
    """Generic permission checking allowed_roles attribute on the view."""

    allowed_roles: set[str] = set()

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_super_admin:
            return True
        roles = getattr(view, "allowed_roles", self.allowed_roles)
        return user.role in roles


class IsSuperAdmin(permissions.BasePermission):
    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_active
            and request.user.is_super_admin
        )


class IsCompanyAdminOrAbove(RolePermission):
    allowed_roles = {UserRole.SUPER_ADMIN, UserRole.COMPANY_ADMIN}


class IsManagerOrAbove(RolePermission):
    allowed_roles = {
        UserRole.SUPER_ADMIN,
        UserRole.COMPANY_ADMIN,
        UserRole.REGIONAL_MANAGER,
        UserRole.BRANCH_MANAGER,
    }


class IsOperationsStaff(RolePermission):
    allowed_roles = OPERATIONAL_ROLES


class IsFinanceOrAdmin(RolePermission):
    allowed_roles = FINANCE_AND_ADMIN_ROLES
