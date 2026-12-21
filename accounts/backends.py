from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

UserModel = get_user_model()


def resolve_user_by_identifier(raw_identifier: str):
    """
    Resolve a user by case-insensitive username or email.
    Also tolerates leading '@' copy-pasted from UI handles (e.g. '@husnain.yasin').
    """
    identifier = (raw_identifier or "").strip()
    if not identifier:
        return None

    user = UserModel.objects.filter(username__iexact=identifier).first()
    if user is not None:
        return user

    if "@" in identifier:
        user = UserModel.objects.filter(email__iexact=identifier).first()
        if user is not None:
            return user
        if identifier.startswith("@") and identifier.count("@") == 1:
            stripped = identifier[1:].strip()
            if stripped:
                return UserModel.objects.filter(username__iexact=stripped).first()

    return None


class CaseInsensitiveUsernameOrEmailBackend(ModelBackend):
    """Authenticate using case-insensitive username or email."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get(UserModel.USERNAME_FIELD) or "").strip()
        if not identifier or password is None:
            return None

        user = resolve_user_by_identifier(identifier)
        if user is None:
            # Run default password hasher once to reduce timing difference.
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
