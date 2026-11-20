import uuid
from datetime import UTC, datetime

from harambeeone_api.auth import (
    AuthenticatedUser,
    AuthenticationMethod,
)


def privileged_user(user_id: uuid.UUID, email: str) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        email=email,
        assurance_level="aal2",
        authentication_methods=(
            AuthenticationMethod(method="totp", authenticated_at=datetime.now(UTC)),
        ),
    )
