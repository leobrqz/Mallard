"""Deleting a user removes every credential and permission row they own.

Orphaned passkey/API-key/TOTP rows used to survive deletion; because SQLite
can reuse the highest deleted integer id, a later account could inherit them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from peewee import SqliteDatabase

from app.classes.controllers.users_controller import UsersController
from app.classes.models.base_model import database_proxy
from app.classes.models.crafty_permissions import UserCrafty
from app.classes.models.passkey import PasskeyChallenge, PasskeyData
from app.classes.models.roles import Roles
from app.classes.models.totp import TOTPData, TOTPRecovery
from app.classes.models.users import ApiKeys, HelperUsers, UserRoles, Users

MODELS = [
    Users,
    Roles,
    UserRoles,
    ApiKeys,
    UserCrafty,
    PasskeyData,
    PasskeyChallenge,
    TOTPData,
    TOTPRecovery,
]


def test_remove_user_deletes_owned_credentials_and_permissions():
    db = SqliteDatabase(":memory:")
    original_proxy = database_proxy.obj
    database_proxy.initialize(db)
    try:
        db.connect()
        db.create_tables(MODELS)
        uid = Users.insert(
            {
                Users.username: "deleteme",
                Users.password: "hash",
                Users.valid_tokens_from: datetime.now(timezone.utc) - timedelta(days=1),
            }
        ).execute()
        role_id = Roles.insert({"role_name": "role-one", "manager": uid}).execute()
        UserRoles.insert({"user_id": uid, "role_id": role_id}).execute()
        ApiKeys.insert(
            {
                "name": "key-one",
                "user_id": uid,
                "server_permissions": "00000000",
                "crafty_permissions": "000",
                "full_access": False,
            }
        ).execute()
        UserCrafty.insert(
            {
                "user_id": uid,
                "permissions": "010",
                "limit_server_creation": 0,
                "limit_user_creation": 1,
                "limit_role_creation": 1,
            }
        ).execute()
        PasskeyData.create(
            id="pk-1",
            name="Laptop",
            user=uid,
            credential_id=b"cred",
            public_key=b"pub",
            sign_count=0,
            transports="[]",
            device_type="single_device",
            backed_up=False,
        )
        PasskeyChallenge.create(
            id="ch-1",
            user=uid,
            challenge=b"challenge",
            challenge_type="authentication",
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5),
        )
        TOTPData.create(id="totp-1", name="Phone", user=uid, totp_secret="SECRET")
        TOTPRecovery.create(id="rec-1", user=uid, recovery_secret="CODE")

        controller = UsersController.__new__(UsersController)
        controller.users_helper = HelperUsers(db, None)
        controller.remove_user(uid)

        assert Users.get_or_none(Users.user_id == uid) is None
        assert UserRoles.select().where(UserRoles.user_id == uid).count() == 0
        assert ApiKeys.select().where(ApiKeys.user_id == uid).count() == 0
        assert UserCrafty.select().where(UserCrafty.user_id == uid).count() == 0
        assert PasskeyData.select().where(PasskeyData.user == uid).count() == 0
        assert PasskeyChallenge.select().where(PasskeyChallenge.user == uid).count() == 0
        assert TOTPData.select().where(TOTPData.user == uid).count() == 0
        assert TOTPRecovery.select().where(TOTPRecovery.user == uid).count() == 0
        # A role previously managed by the removed user is released, not orphaned.
        assert Roles.get_by_id(role_id).manager is None
    finally:
        db.close()
        database_proxy.obj = original_proxy
