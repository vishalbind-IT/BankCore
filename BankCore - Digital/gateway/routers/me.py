from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from gateway.deps import current_user, django_connection

router = APIRouter(tags=["auth"])


@router.get("/me", dependencies=[Depends(django_connection)], summary="Caller identity (same JWT as Django)")
def gateway_me(request: Request, user=Depends(current_user)):
    from services.auth import public_user

    body = public_user(user)
    body["service"] = "gateway"
    body["correlation_id"] = getattr(request.state, "correlation_id", None)
    return body
