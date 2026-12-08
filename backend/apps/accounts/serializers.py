"""Request and response bodies for sign-in, the current user, users, passwords and the audit log."""
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from apps.core.phone import InvalidPhone, normalize

from .models import AuditLog, User
from .services import TRAVEL, check_travel, may_see_travel, validate_new_password


class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False)
    avatar_url = serializers.SerializerMethodField()
    phone = serializers.CharField(required=False, allow_blank=True)
    home_lat = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90,
                                        max_value=90, required=False, allow_null=True)
    home_lng = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-180,
                                        max_value=180, required=False, allow_null=True)
    travel_rate = serializers.DecimalField(max_digits=7, decimal_places=2, min_value=0,
                                           max_value=10000, required=False, allow_null=True)

    class Meta:
        model = User
        fields = ["id", "username", "name", "email", "role", "is_active",
                  "must_change_password", "locked_until", "password", "phone", "avatar_url",
                  "last_login", "cities", *TRAVEL]
        read_only_fields = ["must_change_password", "locked_until", "last_login"]

    def get_fields(self):
        """The travel fields only for a caller with users.travel: anyone else neither sees nor
        sets them (sign-in replies have no request, so never)."""
        fields = super().get_fields()
        if not may_see_travel(self.context.get("request")):
            for k in TRAVEL:
                fields.pop(k, None)
        return fields

    def get_avatar_url(self, obj) -> str | None:
        """Where this person's picture is served from (the version busts the browser's cache);
        null when they have none."""
        if not obj.has_avatar:
            return None
        return f"/api/v1/users/{obj.pk}/picture?v={obj.avatar_version}"

    def validate_phone(self, value):
        """The same Indian mobile format as customer phones, stored as +91XXXXXXXXXX."""
        if not value.strip():
            return ""
        try:
            return normalize(value)
        except InvalidPhone as e:
            raise serializers.ValidationError(str(e)) from e

    def validate_cities(self, value):
        """Keys of the City list, each once (the order Admin ticked them in is kept)."""
        from apps.notify.notices import check_cities

        if not isinstance(value, list) or not all(isinstance(c, str) for c in value):
            raise serializers.ValidationError("Send a list of city keys.")
        try:
            return check_cities(value)
        except ValueError as e:
            raise serializers.ValidationError(str(e)) from e

    def validate_username(self, value):
        value = value.strip()
        if self.instance is not None:
            if value != self.instance.username:  # also blocks case-variant clashes (DB 500)
                raise serializers.ValidationError("Usernames cannot be changed.")
        elif User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Username already taken.")
        return value

    def validate(self, attrs):
        if any(k in attrs for k in TRAVEL) or "role" in attrs:
            attrs.update(check_travel(
                attrs.get("role", getattr(self.instance, "role", None)),
                {k: getattr(self.instance, k, None) for k in TRAVEL},
                {k: attrs[k] for k in TRAVEL if k in attrs}))
        role = attrs.get("role", getattr(self.instance, "role", None))
        if role != "expert" and ("cities" in attrs or "role" in attrs):
            attrs["cities"] = []      # only experts work in cities (beta #1-2)
        if self.instance is None:
            if "password" not in attrs:
                raise serializers.ValidationError({"password": "This field is required."})
            validate_new_password(attrs["password"], attrs["username"])
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("password", None)  # passwords change via the dedicated endpoints
        return super().update(instance, validated_data)


class MeSerializer(UserSerializer):
    """The signed-in person's own record: adds their saved theme."""

    class Meta(UserSerializer.Meta):
        fields = [*(f for f in UserSerializer.Meta.fields if f not in TRAVEL), "theme",
                  "notify_prefs"]
        read_only_fields = [*UserSerializer.Meta.read_only_fields, "theme", "notify_prefs",
                            "cities"]


# its own name in openapi.yaml: "Login" is the sign-in reply
@extend_schema_serializer(component_name="LoginRequest")
class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField()
    client = serializers.ChoiceField(choices=["web", "mobile"])
    device_name = serializers.CharField(required=False, allow_blank=True, default="")
    # the app's install (see Device.install_id); older apps don't send it
    install_id = serializers.UUIDField(required=False, allow_null=True, default=None,
                                       write_only=True)


class PasswordSerializer(serializers.Serializer):
    password = serializers.CharField()


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField()
    new_password = serializers.CharField()


class AuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True, default=None)
    actor_name = serializers.CharField(source="actor.shown_name", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = ["id", "actor", "actor_username", "actor_name", "action", "target_type",
                  "target_id", "summary", "created_at"]


