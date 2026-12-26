import logging
import secrets
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException
from postgrest.exceptions import APIError
from supabase import create_client
from supabase_auth.errors import AuthApiError

from app.config import settings
from app.models.schemas import EvalTokenRequest, EvalTokenResponse

router = APIRouter(prefix="/api/eval", tags=["evaluation"])
logger = logging.getLogger(__name__)


def _delete_eval_user(admin, user_id: str) -> None:
    try:
        admin.auth.admin.delete_user(user_id)
    except (AuthApiError, httpx.HTTPError):
        logger.exception("Failed to clean up evaluation user %s", user_id)


@router.post("/token", response_model=EvalTokenResponse)
def create_eval_token(request: EvalTokenRequest) -> EvalTokenResponse:
    enabled = settings.enable_eval_tokens
    if enabled is None:
        enabled = settings.app_env.casefold() != "production"
    if not enabled:
        raise HTTPException(status_code=404, detail="Evaluation endpoint disabled")
    if (
        not settings.supabase_url
        or not settings.supabase_anon_key
        or not settings.supabase_service_role_key
    ):
        raise RuntimeError(
            "SUPABASE_URL, SUPABASE_ANON_KEY, and "
            "SUPABASE_SERVICE_ROLE_KEY must be configured"
        )

    admin = create_client(
        settings.supabase_url,
        settings.supabase_service_role_key.get_secret_value(),
    )
    public = create_client(
        settings.supabase_url,
        settings.supabase_anon_key.get_secret_value(),
    )

    email = f"eval-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(32)
    try:
        user_response = admin.auth.admin.create_user(
            {"email": email, "password": password, "email_confirm": True}
        )
    except (AuthApiError, httpx.HTTPError) as exc:
        logger.exception("Could not create evaluation Auth user")
        raise HTTPException(
            status_code=502,
            detail="Could not create evaluation user; check the API log.",
        ) from exc
    user_id = str(user_response.user.id)

    try:
        admin.table("profiles").insert(
            {
                "user_id": user_id,
                "city": request.city,
                "address": f"Evaluation test address, {request.city}",
                "diet": request.diet.value,
                "allergens": [item.strip().lower() for item in request.allergens],
                "default_budget_paise": request.budget * 100,
            }
        ).execute()
    except (APIError, httpx.HTTPError) as exc:
        logger.exception("Could not insert profile for evaluation user %s", user_id)
        _delete_eval_user(admin, user_id)
        raise HTTPException(
            status_code=502,
            detail="Could not create evaluation profile; check the API log.",
        ) from exc

    try:
        auth_result = public.auth.sign_in_with_password(
            {"email": email, "password": password}
        )
    except (AuthApiError, httpx.HTTPError) as exc:
        logger.exception("Could not sign in evaluation user %s", user_id)
        _delete_eval_user(admin, user_id)
        raise HTTPException(
            status_code=502,
            detail="Could not issue evaluation token; check the API log.",
        ) from exc

    if auth_result.session is None:
        logger.error("Supabase returned no session for evaluation user %s", user_id)
        _delete_eval_user(admin, user_id)
        raise HTTPException(
            status_code=502,
            detail="Supabase did not issue an access token; check the API log.",
        )

    return EvalTokenResponse(token=auth_result.session.access_token)
