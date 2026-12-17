from django.contrib.auth import get_user_model
from rest_framework import serializers

User = get_user_model()


class PlatformDashboardSerializer(serializers.Serializer):
    total_institutions = serializers.IntegerField()
    pending_institutions = serializers.IntegerField()
    approved_institutions = serializers.IntegerField()
    rejected_institutions = serializers.IntegerField()
    suspended_institutions = serializers.IntegerField()
    total_students = serializers.IntegerField()
    total_users = serializers.IntegerField()


class InstitutionStatusReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000, trim_whitespace=True)


class EmptyActionSerializer(serializers.Serializer):
    pass


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "first_name",
            "last_name",
            "account_type",
            "is_active",
            "date_joined",
        )
        read_only_fields = fields
