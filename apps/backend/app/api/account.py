from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from supabase import create_client
from supabase_auth.errors import AuthApiError
import httpx

from app.commerce.domain import normalize_allergen
from app.commerce.service import connect
from app.config import settings
from app.identity import current_user
from app.models.schemas import Diet

router = APIRouter(prefix="/api/account", tags=["account"])


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class SignupCredentials(Credentials):
    display_name: str = Field(min_length=1, max_length=100)


class ProfileInput(BaseModel):
    display_name: str = Field(min_length=1, max_length=100)
    city: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=500)
    diet: Diet
    allergens: list[str] = Field(max_length=30)
    budget: int = Field(gt=0, le=1000000)


def auth_client():
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(status_code=503, detail="Auth is not configured")
    return create_client(settings.supabase_url, settings.supabase_anon_key.get_secret_value())


@router.post("/signup")
def signup(data: SignupCredentials):
    name = data.display_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name is required")
    client = auth_client()
    try:
        result = client.auth.sign_up({"email": data.email.strip(), "password": data.password,
                                      "options": {"data": {"display_name": name}}})
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail="Signup failed. Check your email and password requirements.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Authentication service unavailable") from exc
    return {"token": result.session.access_token if result.session else None, "display_name": name,
            "check_email": result.session is None}


@router.post("/login")
def login(data: Credentials):
    client = auth_client()
    try:
        result = client.auth.sign_in_with_password({"email": data.email.strip(), "password": data.password})
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Invalid credentials or email not confirmed") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Authentication service unavailable") from exc
    if not result.session:
        raise HTTPException(status_code=401, detail="No session returned")
    metadata = result.user.user_metadata if result.user else {}
    name = (metadata or {}).get("display_name")
    return {"token": result.session.access_token,
            "display_name": name if isinstance(name, str) and len(name) <= 100 else None}


@router.get("/profile")
def get_account_profile(user_id: str = Depends(current_user)):
    with connect() as db:
        row = db.execute("""select display_name, city, address, diet, allergens, default_budget_paise
                            from public.profiles where user_id = %s""", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Profile not created")
    return {"display_name": row["display_name"], "city": row["city"], "address": row["address"], "diet": row["diet"],
            "allergens": row["allergens"], "budget": row["default_budget_paise"] // 100}


@router.put("/profile")
def save_account_profile(data: ProfileInput, user_id: str = Depends(current_user)):
    city, address, display_name = data.city.strip(), data.address.strip(), data.display_name.strip()
    allergens = sorted({normalize_allergen(a) for a in data.allergens})
    if not city or not address or not display_name or any(not a or len(a) > 100 for a in allergens):
        raise HTTPException(status_code=422, detail="Name, city, address and allergen values must be valid")
    with connect() as db:
        db.execute("""insert into public.profiles
            (user_id, display_name, city, address, diet, allergens, default_budget_paise)
            values (%s, %s, %s, %s, %s, %s, %s)
            on conflict (user_id) do update set city = excluded.city,
            display_name = excluded.display_name,
            address = excluded.address, diet = excluded.diet, allergens = excluded.allergens,
            default_budget_paise = excluded.default_budget_paise, updated_at = now()""",
            (user_id, display_name, city, address, data.diet.value, allergens, data.budget * 100))
        db.execute("""update public.confirmation_tokens set consumed_at = now()
                      where user_id = %s and consumed_at is null""", (user_id,))
    return {"display_name": display_name, "city": city, "address": address, "diet": data.diet.value,
            "allergens": allergens, "budget": data.budget}
