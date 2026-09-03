"""
Authentication middleware and security dependency for validating Kinetic Gateway proxy API keys.
"""

import logging
from fastapi import Request, HTTPException, status, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from db.database import verify_api_key

logger = logging.getLogger(__name__)

# auto_error=False allows us to emit custom detailed error messages when key is missing or invalid.
security_bearer = HTTPBearer(auto_error=False)

async def verify_kinetic_key(request: Request, creds: HTTPAuthorizationCredentials = Security(security_bearer)) -> str:
    """
    Intercepts incoming chat completions requests, extracts the Bearer token (e.g. Authorization: Bearer sk-kinetic-...),
    validates the key against the SQLite users_keys database, and returns the active key.
    Throws HTTP 401 Unauthorized if missing or invalid.
    """
    token = None
    if creds and creds.credentials:
        token = creds.credentials
    else:
        auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
        if auth_header and auth_header.lower().startswith("bearer "):
            token = auth_header.split(" ", 1)[1].strip()

    if not token:
        logger.warning(f"Rejected unauthenticated request from {request.client.host if request.client else 'unknown'}: missing Bearer token.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Missing Authorization Bearer token (format: 'Bearer sk-kinetic-...'). Generate an API key in the dashboard.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not verify_api_key(token):
        logger.warning(f"Rejected request with invalid or inactive key: {token[:15]}...")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Invalid or inactive Kinetic Gateway API key ('sk-kinetic-...'). Please check your key or generate a new one.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return token
