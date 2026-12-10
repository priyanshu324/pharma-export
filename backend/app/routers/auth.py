"""Registration, sign-in, email verification, password reset and session management."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, documents, mfa, ratelimit, sessions
from ..deps import CurrentAuth, DbDep, OptionalAuth, SettingsDep, csrf_protect
from ..domain import TokenPurpose, VerificationStatus
from ..errors import ApiError
from ..models import AcceptInvitationIn, InvitationTokenIn, EmailIn, LoginIn, MfaCodeIn, MfaConfirmIn, PasswordConfirmIn, RegistrationIn, ResetPasswordIn, TokenIn
from ..net import client_ip
from ..security.passwords import hash_password, needs_rehash, password_problems, verify_password
from ..security.rbac import Role
from ..security.tokens import make_csrf_token

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(csrf_protect)])

GENERIC_REGISTRATION = (
    "Check your inbox to confirm your email address. Once it is confirmed, "
    "our compliance team reviews your company details."
)
GENERIC_EMAIL_SENT = "If an account exists for this email address, we have sent it a link."

MINUTE, HOUR = 60, 3600


@router.get("/csrf")
async def csrf_token(response: Response, settings: SettingsDep, auth: OptionalAuth) -> dict[str, str]:
    token = make_csrf_token(settings.secret_key, auth.session["token_hash"] if auth else "anon")
    sessions.set_csrf_cookie(response, settings, token)
    return {"csrf_token": token}


@router.post("/register", status_code=202)
async def register(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    payload: Annotated[str, Form(max_length=20_000)],
    documents_: Annotated[list[UploadFile], File(alias="documents")] = [],  # noqa: B006
    document_types: Annotated[list[str], Form()] = [],  # noqa: B006
) -> dict[str, str]:
    await ratelimit.enforce(db, "register-ip", client_ip(request), limit=5, window_seconds=HOUR)
    try:
        data = RegistrationIn.model_validate_json(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_context=False)) from exc

    account, company, verification = data.account, data.company, data.verification
    problems = password_problems(account.password, email=account.email, full_name=account.full_name)
    if problems:
        raise ApiError(422, "validation_error", problems[0], fields={"account.password": problems[0]})
    files = await documents.validate_uploads(settings, documents_, document_types, required=True)

    existing = await db.users.find_one({"email": account.email})
    if existing is not None:
        # Same response as a new registration, so the form cannot be used to discover accounts.
        await accounts.notify(
            db, settings, existing, "Registration attempt",
            "Someone tried to register a new buyer account with this email address. If it was you, "
            "sign in instead or reset your password. If not, you can ignore this email.",
        )
        await audit.record(db, "auth.register_duplicate", request=request, target_type="user", target_id=existing["_id"])
        return {"status": "submitted", "message": GENERIC_REGISTRATION}

    now = datetime.now(UTC)
    licence = None
    if verification.importer_licence_number:
        licence = {
            "number": verification.importer_licence_number,
            "issuing_authority": verification.importer_licence_authority,
            "expiry_date": verification.importer_licence_expiry.isoformat() if verification.importer_licence_expiry else None,
        }
    org_doc = {
        "legal_name": company.legal_name,
        "country": company.country,
        "country_other": company.country_other,
        "address": company.address.model_dump(),
        "registration_number": company.registration_number,
        "tax_id": company.tax_id,
        "importer_licence": licence,
        "business_category": verification.business_category,
        "product_interests": verification.product_interests,
        "primary_user_id": None,
        "verification": {
            "status": VerificationStatus.PENDING.value,
            "submitted_at": now,
            "decided_at": None,
            "decided_by": None,
            "note": None,
            "suspended_from": None,
            "history": [{"status": VerificationStatus.PENDING.value, "note": None, "actor_id": None, "at": now}],
        },
        "created_at": now,
        "updated_at": now,
    }
    org_id = (await db.organizations.insert_one(org_doc)).inserted_id
    user_doc = {
        "email": account.email,
        "password_hash": hash_password(account.password),
        "full_name": account.full_name,
        "phone": account.phone,
        "role": Role.BUYER_ADMIN.value,
        "status": "active",
        "email_verified": False,
        "email_verified_at": None,
        "organization_id": org_id,
        "last_login_at": None,
        "password_changed_at": now,
        "created_by": None,
        "created_at": now,
        "updated_at": now,
    }
    try:
        user_id = (await db.users.insert_one(user_doc)).inserted_id
    except DuplicateKeyError:
        await db.organizations.delete_one({"_id": org_id})  # concurrent registration won the race
        return {"status": "submitted", "message": GENERIC_REGISTRATION}
    user_doc["_id"] = user_id
    await db.organizations.update_one({"_id": org_id}, {"$set": {"primary_user_id": user_id}})
    await documents.store(db, files, organization_id=org_id, uploaded_by=user_id)

    actor = {"_id": user_id, "role": Role.BUYER_ADMIN.value}
    await audit.record(db, "buyer.registered", request=request, actor=actor, target_type="organization", target_id=org_id,
                       documents=len(files))
    await accounts.send_verification(db, settings, user_doc)
    return {"status": "submitted", "message": GENERIC_REGISTRATION}


@router.post("/verify-email")
async def verify_email(body: TokenIn, request: Request, db: DbDep) -> dict[str, str]:
    await ratelimit.enforce(db, "token-ip", client_ip(request), limit=30, window_seconds=15 * MINUTE)
    token = await accounts.consume_token(db, body.token, TokenPurpose.EMAIL_VERIFICATION)
    if token is None:
        raise ApiError(400, "invalid_token", "This link is invalid or has expired. Request a new one.")
    now = datetime.now(UTC)
    await db.users.update_one(
        {"_id": token["user_id"]}, {"$set": {"email_verified": True, "email_verified_at": now, "updated_at": now}}
    )
    await audit.record(db, "auth.email_verified", request=request, target_type="user", target_id=token["user_id"])
    return {"status": "verified"}


@router.post("/resend-verification", status_code=202)
async def resend_verification(body: EmailIn, request: Request, db: DbDep, settings: SettingsDep) -> dict[str, str]:
    await ratelimit.enforce(db, "resend-ip", client_ip(request), limit=10, window_seconds=HOUR)
    await ratelimit.enforce(db, "resend-email", ratelimit.subject_key(body.email), limit=3, window_seconds=HOUR)
    user = await db.users.find_one({"email": body.email, "status": "active", "email_verified": False})
    if user is not None:
        await accounts.send_verification(db, settings, user)
    return {"status": "sent", "message": GENERIC_EMAIL_SENT}


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: OptionalAuth) -> dict:
    await ratelimit.enforce(db, "login-ip", client_ip(request), limit=20, window_seconds=15 * MINUTE)
    await ratelimit.enforce(db, "login-email", ratelimit.subject_key(body.email), limit=8, window_seconds=15 * MINUTE)

    user = await db.users.find_one({"email": body.email})
    valid = verify_password(user["password_hash"] if user else None, body.password)
    if user is None or not valid or user["status"] != "active":
        await audit.record(db, "auth.login_failed", request=request, target_type="user" if user else None,
                           target_id=user["_id"] if user else None,
                           reason="disabled" if user and valid else "bad_credentials")
        raise ApiError(401, "invalid_credentials", "The email address or password is incorrect.")
    if not user["email_verified"]:
        raise ApiError(403, "email_unverified", "Confirm your email address before signing in. We can send you a new link.")

    if needs_rehash(user["password_hash"]):
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(body.password)}})
    if mfa.enabled(user):
        # Password accepted; the session is only created after the second step (POST /login/mfa).
        challenge = await accounts.issue_token(db, user["_id"], TokenPurpose.MFA_LOGIN, MFA_CHALLENGE_TTL)
        response.set_cookie(settings.mfa_cookie, challenge, max_age=int(MFA_CHALLENGE_TTL.total_seconds()), httponly=True,
                            secure=settings.cookie_secure, samesite="strict", path="/")
        await audit.record(db, "auth.mfa_challenge", request=request, actor=user, target_type="user", target_id=user["_id"])
        return {"mfa_required": True}
    return await _start_session(db, settings, request, response, user, auth, mfa_used=False, method="password")


MFA_CHALLENGE_TTL = timedelta(minutes=5)


async def _start_session(db, settings, request: Request, response: Response, user: dict, auth, *, mfa_used: bool, method: str) -> dict:
    if auth is not None:  # never reuse a session across sign-ins (session fixation)
        await sessions.revoke(db, auth.session["_id"])
    token, session = await sessions.create(db, settings, user, request, mfa=mfa_used)
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": session["created_at"]}})
    await audit.record(db, "auth.login", request=request, actor=user, target_type="user", target_id=user["_id"], method=method)
    sessions.set_cookies(response, settings, token=token, session=session)
    return await accounts.me_view(db, user, session, settings)


@router.post("/login/mfa")
async def login_mfa(body: MfaCodeIn, request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: OptionalAuth) -> dict:
    """Second sign-in step: an authenticator code or a recovery code, within 5 minutes of the password step."""
    await ratelimit.enforce(db, "mfa-ip", client_ip(request), limit=20, window_seconds=15 * MINUTE)
    challenge = request.cookies.get(settings.mfa_cookie, "")
    record = await accounts.peek_token(db, challenge, TokenPurpose.MFA_LOGIN) if 0 < len(challenge) <= 200 else None
    if record is None:
        raise ApiError(401, "mfa_expired", "Your sign-in timed out. Enter your email address and password again.")
    await ratelimit.enforce(db, "mfa-user", str(record["user_id"]), limit=6, window_seconds=15 * MINUTE)
    user = await db.users.find_one({"_id": record["user_id"], "status": "active"})
    method = await mfa.check_code(db, settings, user, body.code) if user else None
    if method is None:
        await audit.record(db, "auth.mfa_failed", request=request, target_type="user", target_id=record["user_id"])
        raise ApiError(401, "invalid_code", "That code is not correct or has already been used. Try the current code from your app.")
    if await accounts.consume_token(db, challenge, TokenPurpose.MFA_LOGIN) is None:
        raise ApiError(401, "mfa_expired", "Your sign-in timed out. Enter your email address and password again.")
    response.delete_cookie(settings.mfa_cookie, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict")
    user = await db.users.find_one({"_id": user["_id"]})  # fresh recovery-code count
    return await _start_session(db, settings, request, response, user, auth, mfa_used=True, method=method)


# ---------------------------------------------------------------- two-step sign-in (staff)


def _staff_only(auth) -> None:
    if not auth.is_staff:
        raise ApiError(403, "forbidden", "Two-step sign-in is available for staff accounts.")


async def _confirm_password(db, auth, password: str) -> None:
    await ratelimit.enforce(db, "mfa-password", str(auth.user["_id"]), limit=8, window_seconds=15 * MINUTE)
    if not verify_password(auth.user["password_hash"], password):
        raise ApiError(403, "invalid_password", "Your password is not correct.", fields={"password": "Not correct."})


@router.get("/mfa")
async def mfa_status(settings: SettingsDep, auth: CurrentAuth) -> dict:
    return {"mfa": mfa.summary(settings, auth.user)}


@router.post("/mfa/setup")
async def mfa_setup(body: PasswordConfirmIn, request: Request, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> dict:
    """Start (or restart) setting up an authenticator app. Nothing changes until a code confirms it."""
    _staff_only(auth)
    if mfa.enabled(auth.user):
        raise ApiError(409, "mfa_enabled", "Two-step sign-in is already on.")
    await _confirm_password(db, auth, body.password)
    secret, uri = await mfa.start_setup(db, settings, auth.user)
    await audit.record(db, "auth.mfa_setup_started", request=request, actor=auth.user, target_type="user", target_id=auth.user["_id"])
    return {"secret": secret, "otpauth_uri": uri}


@router.post("/mfa/enable")
async def mfa_enable(body: MfaCodeIn, request: Request, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> dict:
    _staff_only(auth)
    await ratelimit.enforce(db, "mfa-enable", str(auth.user["_id"]), limit=8, window_seconds=15 * MINUTE)
    codes = await mfa.confirm_setup(db, settings, auth.user, body.code)
    if codes is None:
        raise ApiError(422, "invalid_code", "That code does not match. Check the app shows this account and enter the current code.",
                       fields={"code": "Not correct."})
    # This session has just proved the second factor; every other session must sign in again with it.
    await db.sessions.update_one({"_id": auth.session["_id"]}, {"$set": {"mfa": True}})
    await db.sessions.update_many({"user_id": auth.user["_id"], "_id": {"$ne": auth.session["_id"]}, "revoked_at": None},
                                  {"$set": {"revoked_at": datetime.now(UTC)}})
    await audit.record(db, "auth.mfa_enabled", request=request, actor=auth.user, target_type="user", target_id=auth.user["_id"])
    return {"recovery_codes": codes, "mfa": mfa.summary(settings, await db.users.find_one({"_id": auth.user["_id"]}))}


@router.post("/mfa/recovery-codes")
async def mfa_recovery_codes(body: MfaConfirmIn, request: Request, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> dict:
    """Replace all recovery codes (the old ones stop working)."""
    _staff_only(auth)
    await _confirm_password(db, auth, body.password)
    if await mfa.check_code(db, settings, auth.user, body.code) is None:
        raise ApiError(422, "invalid_code", "That code is not correct or has already been used.", fields={"code": "Not correct."})
    codes = await mfa.replace_recovery_codes(db, auth.user)
    await audit.record(db, "auth.mfa_recovery_regenerated", request=request, actor=auth.user, target_type="user", target_id=auth.user["_id"])
    return {"recovery_codes": codes}


@router.post("/mfa/disable")
async def mfa_disable(body: MfaConfirmIn, request: Request, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> dict:
    _staff_only(auth)
    if mfa.required_for(settings, auth.user):
        raise ApiError(409, "mfa_required", "Two-step sign-in is required for staff accounts and cannot be turned off. "
                       "If you changed phones, sign in with a recovery code or ask a super administrator to reset it.")
    await _confirm_password(db, auth, body.password)
    if await mfa.check_code(db, settings, auth.user, body.code) is None:
        raise ApiError(422, "invalid_code", "That code is not correct or has already been used.", fields={"code": "Not correct."})
    await mfa.disable(db, auth.user["_id"])
    await audit.record(db, "auth.mfa_disabled", request=request, actor=auth.user, target_type="user", target_id=auth.user["_id"])
    return {"mfa": mfa.summary(settings, await db.users.find_one({"_id": auth.user["_id"]}))}


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: OptionalAuth) -> None:
    if auth is not None:
        await sessions.revoke(db, auth.session["_id"])
        await audit.record(db, "auth.logout", request=request, actor=auth.user, target_type="user", target_id=auth.user["_id"])
    sessions.clear_cookies(response, settings)


@router.post("/logout-all", status_code=204)
async def logout_all(request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> None:
    count = await sessions.revoke_all(db, [auth.user["_id"]])
    await audit.record(db, "auth.logout_all", request=request, actor=auth.user, target_type="user",
                       target_id=auth.user["_id"], sessions=count)
    sessions.clear_cookies(response, settings)


@router.get("/me")
async def me(db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> dict:
    return await accounts.me_view(db, auth.user, auth.session, settings)


@router.get("/sessions")
async def list_sessions(db: DbDep, auth: CurrentAuth) -> dict:
    now = datetime.now(UTC)
    cursor = db.sessions.find(
        {"user_id": auth.user["_id"], "revoked_at": None, "expires_at": {"$gt": now}, "idle_expires_at": {"$gt": now}}
    ).sort("last_seen_at", -1)
    items = [
        {
            "id": str(s["_id"]),
            "created_at": accounts.iso(s["created_at"]),
            "last_seen_at": accounts.iso(s["last_seen_at"]),
            "ip": s.get("ip"),
            "user_agent": s.get("user_agent"),
            "current": s["_id"] == auth.session["_id"],
        }
        async for s in cursor
    ]
    return {"items": items}


@router.delete("/sessions/{session_id}", status_code=204)
async def revoke_session(session_id: str, request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: CurrentAuth) -> None:
    oid = accounts.parse_id(session_id)
    result = await db.sessions.update_one(
        {"_id": oid, "user_id": auth.user["_id"], "revoked_at": None}, {"$set": {"revoked_at": datetime.now(UTC)}}
    )
    if result.matched_count == 0:
        raise ApiError(404, "not_found", "Session not found.")
    await audit.record(db, "auth.session_revoked", request=request, actor=auth.user, target_type="session", target_id=oid)
    if oid == auth.session["_id"]:
        sessions.clear_cookies(response, settings)


@router.post("/forgot-password", status_code=202)
async def forgot_password(body: EmailIn, request: Request, db: DbDep, settings: SettingsDep) -> dict[str, str]:
    await ratelimit.enforce(db, "forgot-ip", client_ip(request), limit=10, window_seconds=HOUR)
    await ratelimit.enforce(db, "forgot-email", ratelimit.subject_key(body.email), limit=3, window_seconds=HOUR)
    user = await db.users.find_one({"email": body.email, "status": "active"})
    if user is not None:
        await accounts.send_password_reset(db, settings, user)
        await audit.record(db, "auth.password_reset_requested", request=request, target_type="user", target_id=user["_id"])
    return {"status": "sent", "message": GENERIC_EMAIL_SENT}


INVALID_INVITATION = "This invitation link is invalid, has expired or was withdrawn. Ask an administrator to send a new one."


async def _invited_user(db, token: str) -> dict | None:
    pending = await accounts.peek_token(db, token, TokenPurpose.STAFF_INVITE)
    if pending is None:
        return None
    user = await db.users.find_one({"_id": pending["user_id"], "status": "invited", "invitation.status": "pending"})
    if user is None or user["invitation"]["expires_at"] <= datetime.now(UTC):
        return None
    return user


@router.post("/invitation")
async def invitation_details(body: InvitationTokenIn, request: Request, db: DbDep) -> dict:
    """What the invitation page shows before the invitee chooses a password. Does not use up the link."""
    await ratelimit.enforce(db, "token-ip", client_ip(request), limit=30, window_seconds=15 * MINUTE)
    user = await _invited_user(db, body.token)
    if user is None:
        raise ApiError(400, "invalid_token", INVALID_INVITATION)
    return {"invitation": {"full_name": user["full_name"], "email": user["email"], "role": user["role"]}}


@router.post("/accept-invitation")
async def accept_invitation(body: AcceptInvitationIn, request: Request, db: DbDep, settings: SettingsDep) -> dict[str, str]:
    """The invitee chooses their password; the account becomes active and the link stops working."""
    await ratelimit.enforce(db, "token-ip", client_ip(request), limit=30, window_seconds=15 * MINUTE)
    user = await _invited_user(db, body.token)
    if user is None:
        await audit.record(db, "auth.invitation_failed", request=request, reason="Invalid, expired or withdrawn invitation link.")
        raise ApiError(400, "invalid_token", INVALID_INVITATION)
    problems = password_problems(body.password, email=user["email"], full_name=user["full_name"])
    if problems:
        raise ApiError(422, "validation_error", problems[0], fields={"password": problems[0]})
    token = await accounts.consume_token(db, body.token, TokenPurpose.STAFF_INVITE)
    if token is None:
        raise ApiError(400, "invalid_token", INVALID_INVITATION)
    now = datetime.now(UTC)
    accepted = {**user["invitation"], "status": "accepted", "accepted_at": now}
    result = await db.users.update_one(
        {"_id": user["_id"], "status": "invited", "invitation.status": "pending"},
        {"$set": {"status": "active", "password_hash": hash_password(body.password), "password_changed_at": now,
                  "email_verified": True, "email_verified_at": now, "invitation": accepted, "updated_at": now}},
    )
    if result.matched_count == 0:
        raise ApiError(400, "invalid_token", INVALID_INVITATION)
    try:
        await audit.record(db, "auth.account_activated", request=request, actor=user, target_type="user", target_id=user["_id"],
                           before={"status": "invited"}, after={"status": "active"}, via="invitation")
    except audit.AuditWriteError:
        # Undo, so the account is never activated without its audit record; the link works again.
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"status": "invited", "password_hash": user["password_hash"],
                                                                     "password_changed_at": None, "email_verified": False,
                                                                     "email_verified_at": None, "invitation": user["invitation"],
                                                                     "updated_at": user["updated_at"]}})
        await db.auth_tokens.update_one({"_id": token["_id"]}, {"$set": {"used_at": None}})
        raise
    return {"message": "Your account is ready. Sign in with your email address and the password you chose."}


@router.post("/reset-password")
async def reset_password(body: ResetPasswordIn, request: Request, response: Response, db: DbDep, settings: SettingsDep) -> dict[str, str]:
    await ratelimit.enforce(db, "token-ip", client_ip(request), limit=30, window_seconds=15 * MINUTE)
    pending = await accounts.peek_token(db, body.token, TokenPurpose.PASSWORD_RESET)
    user = await db.users.find_one({"_id": pending["user_id"], "status": "active"}) if pending else None
    if user is None:
        raise ApiError(400, "invalid_token", "This link is invalid or has expired. Request a new one.")
    problems = password_problems(body.password, email=user["email"], full_name=user["full_name"])
    if problems:
        raise ApiError(422, "validation_error", problems[0], fields={"password": problems[0]})
    if await accounts.consume_token(db, body.token, TokenPurpose.PASSWORD_RESET) is None:
        raise ApiError(400, "invalid_token", "This link is invalid or has expired. Request a new one.")

    now = datetime.now(UTC)
    update = {"password_hash": hash_password(body.password), "password_changed_at": now, "updated_at": now}
    if not user["email_verified"]:  # following the emailed link proves the mailbox
        update |= {"email_verified": True, "email_verified_at": now}
    await db.users.update_one({"_id": user["_id"]}, {"$set": update})
    revoked = await sessions.revoke_all(db, [user["_id"]])
    await audit.record(db, "auth.password_reset", request=request, target_type="user", target_id=user["_id"], sessions_revoked=revoked)
    await accounts.notify(
        db, settings, user, "Your password was changed",
        "Your password was just changed and all your devices were signed out. "
        "If you did not do this, reset your password straight away and contact us.",
    )
    sessions.clear_cookies(response, settings)
    return {"status": "password_reset"}
