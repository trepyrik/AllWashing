from pydantic import BaseModel, Field


class RequestCodeRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)


class RequestCodeResponse(BaseModel):
    status: str = "accepted"
    expires_in_seconds: int = 300


class VerifyCodeRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)
    code: str = Field(pattern=r"^\d{6}$")


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
