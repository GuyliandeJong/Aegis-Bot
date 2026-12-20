"""Who may use the bot's administrator commands and buttons."""


def is_admin(user) -> bool:
    """True for a member with the Administrator permission on the server."""
    permissions = getattr(user, "guild_permissions", None)

    return bool(permissions is not None and permissions.administrator)
