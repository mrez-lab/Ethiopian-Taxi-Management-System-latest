from __future__ import annotations

from rest_framework import serializers, viewsets

from apps.accounts.permissions import IsFinanceOrAdmin, filter_queryset_by_scope
from apps.audit.models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "company",
            "actor_email",
            "action",
            "target_model",
            "target_id",
            "before_data",
            "after_data",
            "created_at",
        ]


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [IsFinanceOrAdmin]
    filterset_fields = ["action", "target_model"]
    search_fields = ["action", "target_id", "actor__email"]

    def get_queryset(self):
        return filter_queryset_by_scope(
            AuditLog.objects.select_related("company", "actor"),
            self.request.user,
            company_field="company",
            branch_field=None,
            region_field=None,
        )
