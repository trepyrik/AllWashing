from pydantic import BaseModel, Field


class RequestCodeRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)


class RequestCodeResponse(BaseModel):
    status: str = "accepted"
    expires_in_seconds: int = 300


class VerifyCodeRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)
    code: str = Field(pattern=r"^\d{6}$")


class PasswordLoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
