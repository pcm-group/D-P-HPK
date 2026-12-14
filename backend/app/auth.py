import hashlib, hmac, os, time, uuid
import jwt
from fastapi import Depends, Header, HTTPException

SECRET = os.environ["JWT_SECRET"]


def hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    return salt.hex() + ":" + hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def check_pw(pw: str, stored: str) -> bool:
    salt, _ = stored.split(":")
    return hmac.compare_digest(hash_pw(pw, bytes.fromhex(salt)), stored)


def make_token(user_id, tenant_id, roles: str) -> str:
    return jwt.encode({"sub": str(user_id), "tid": str(tenant_id), "roles": roles, "exp": time.time() + 12 * 3600}, SECRET, "HS256")


def current(authorization: str = Header("")) -> dict:
    try:
        return jwt.decode(authorization.removeprefix("Bearer "), SECRET, ["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid token")


def require(*roles: str):
    def dep(c: dict = Depends(current)):
        if not set(c["roles"].split(",")) & set(roles):
            raise HTTPException(403, "forbidden")  # checked in backend, never only in the frontend
        return c
    return dep
