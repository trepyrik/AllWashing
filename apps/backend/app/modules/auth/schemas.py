from pydantic import BaseModel, Field

from app.core.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


class RequestCodeRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)


class RequestCodeResponse(BaseModel):
    status: str = "accepted"
    challenge_id: str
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


class RegistrationPhoneVerifiedResponse(BaseModel):
    registration_token: str
    expires_in_seconds: int


class RegistrationEmailRequest(BaseModel):
    registration_token: str = Field(min_length=32, max_length=128)
    email: str = Field(min_length=3, max_length=320)


class RegistrationEmailVerifyRequest(BaseModel):
    registration_token: str = Field(min_length=32, max_length=128)
    challenge_id: str = Field(min_length=32, max_length=128)
    code: str = Field(pattern=r"^\d{6}$")


class RegistrationEmailAcceptedResponse(BaseModel):
    status: str = "accepted"
    challenge_id: str
    expires_in_seconds: int


class RegisterRequest(BaseModel):
    registration_token: str = Field(min_length=32, max_length=128)
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    terms_accepted: bool


class PasswordLoginRequest(BaseModel):
    login: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class PasswordResetRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=320)


class PasswordResetRequestedResponse(BaseModel):
    status: str = "accepted"
    request_id: str
    expires_in_seconds: int


class PasswordResetVerifyRequest(BaseModel):
    request_id: str = Field(min_length=32, max_length=128)
    code: str = Field(pattern=r"^\d{6}$")


class PasswordResetVerifiedResponse(BaseModel):
    reset_token: str
    expires_in_seconds: int


class PasswordResetCompleteRequest(BaseModel):
    reset_token: str = Field(min_length=32, max_length=128)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class DevelopmentAuthChallengeResponse(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")
    expires_in_seconds: int = Field(gt=0, le=300)
