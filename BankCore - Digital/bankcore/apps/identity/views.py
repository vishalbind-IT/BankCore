from __future__ import annotations

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasPermission
from apps.identity.constants import PERM_ROLE_MANAGE, PERM_USER_READ, ROLE_ADMIN
from apps.identity.models import User
from apps.identity.serializers import (
    AssignRoleSerializer,
    LoginSerializer,
    LogoutSerializer,
    MeUpdateSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RefreshSerializer,
    RegisterSerializer,
)
from domain.errors import DomainError, ErrorCode
from services.auth import (
    authenticate_user,
    change_password,
    confirm_password_reset,
    issue_token_pair,
    logout,
    public_user,
    register_user,
    request_password_reset,
    rotate_refresh,
)
from services.rate_limit import client_ip, enforce_rate_limit
from services.rbac import assign_role, has_permission, user_role_codes


def _ua(request) -> str | None:
    return request.META.get("HTTP_USER_AGENT")


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        from django.conf import settings

        limit, window = getattr(settings, "AUTH_REGISTER_RATE", (5, 3600))
        enforce_rate_limit(f"rl:register:{client_ip(request)}", limit, window)
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = register_user(
            email=ser.validated_data["email"],
            password=ser.validated_data["password"],
            phone=ser.validated_data.get("phone") or None,
        )
        tokens = issue_token_pair(user, ip=client_ip(request), user_agent=_ua(request))
        return Response({"user": public_user(user), **tokens, "simulation": True}, status=201)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        from django.conf import settings

        limit, window = getattr(settings, "AUTH_LOGIN_RATE", (10, 15 * 60))
        enforce_rate_limit(f"rl:login:{client_ip(request)}", limit, window)
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = authenticate_user(
            email=ser.validated_data["email"],
            password=ser.validated_data["password"],
            ip=client_ip(request),
        )
        tokens = issue_token_pair(user, ip=client_ip(request), user_agent=_ua(request))
        return Response({"user": public_user(user), **tokens, "simulation": True})


class RefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ser = RefreshSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        tokens = rotate_refresh(
            ser.validated_data["refresh_token"],
            ip=client_ip(request),
            user_agent=_ua(request),
        )
        return Response({**tokens, "simulation": True})


class LogoutView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ser = LogoutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        logout(refresh_token=ser.validated_data["refresh_token"])
        return Response({"status": "ok", "simulation": True})


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = PasswordChangeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        change_password(
            request.user,
            current_password=ser.validated_data["current_password"],
            new_password=ser.validated_data["new_password"],
        )
        return Response({"status": "ok", "simulation": True})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ser = PasswordResetRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        request_password_reset(ser.validated_data["email"])
        return Response(
            {
                "status": "ok",
                "message": "If the account exists, a reset token was written to application logs (simulation).",
                "simulation": True,
            }
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ser = PasswordResetConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        confirm_password_reset(
            token=ser.validated_data["token"],
            new_password=ser.validated_data["new_password"],
        )
        return Response({"status": "ok", "simulation": True})


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from services.customers import get_customer, public_customer

        body = public_user(request.user)
        customer = get_customer(request.user)
        body["customer"] = public_customer(customer) if customer else None
        return Response(body)

    def patch(self, request):
        if "role" in request.data or "is_staff" in request.data or "is_superuser" in request.data:
            raise DomainError(ErrorCode.FORBIDDEN, "Mass assignment of privileged fields is not allowed.")
        ser = MeUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        phone = ser.validated_data.get("phone")
        if phone == "":
            phone = None
        if "phone" in ser.validated_data:
            request.user.phone = phone
            request.user.save(update_fields=["phone", "updated_at"])
        return Response(public_user(request.user))


class UserDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, user_id: str):
        if str(request.user.id) == str(user_id):
            return Response(public_user(request.user))
        if not has_permission(request.user, PERM_USER_READ):
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        try:
            target = User.objects.get(pk=user_id)
        except User.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        return Response(public_user(target))


class StaffUserListView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_USER_READ

    def get(self, request):
        users = User.objects.all().order_by("created_at")[:100]
        return Response({"results": [public_user(u) for u in users], "simulation": True})


class StaffAssignRoleView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ROLE_MANAGE

    def post(self, request, user_id: str):
        ser = AssignRoleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if ROLE_ADMIN not in user_role_codes(request.user):
            raise DomainError(ErrorCode.FORBIDDEN, "Only admins can assign roles.")
        try:
            target = User.objects.get(pk=user_id)
        except User.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        assign_role(target, ser.validated_data["role"])
        if ser.validated_data["role"] == ROLE_ADMIN:
            target.is_staff = True
            target.is_superuser = True
            target.save(update_fields=["is_staff", "is_superuser", "updated_at"])
        return Response(public_user(target))
