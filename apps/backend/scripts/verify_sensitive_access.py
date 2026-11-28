from sqlalchemy import text

from harambeeone_api.database import get_engine

EXPECTED_CONSTRAINTS = {
    "ck_sensitive_access_actor_role",
    "ck_sensitive_access_level",
    "sensitive_data_access_events_pkey",
}
EXPECTED_INDEXES = {
    "ix_sensitive_data_access_events_actor_user_id",
    "ix_sensitive_data_access_events_school_id",
    "ix_sensitive_data_access_events_student_id",
    "ix_sensitive_access_school_student_time",
    "sensitive_data_access_events_pkey",
}


def main() -> None:
    with get_engine().connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        rls_enabled = connection.execute(
            text(
                """
                SELECT relrowsecurity
                FROM pg_class
                WHERE oid = 'public.sensitive_data_access_events'::regclass
                """
            )
        ).scalar_one()
        browser_grants = connection.execute(
            text(
                """
                SELECT grantee, privilege_type
                FROM information_schema.role_table_grants
                WHERE table_schema = 'public'
                  AND table_name = 'sensitive_data_access_events'
                  AND grantee IN ('anon', 'authenticated')
                """
            )
        ).all()
        triggers = set(
            connection.execute(
                text(
                    """
                    SELECT tgname
                    FROM pg_trigger
                    WHERE tgrelid = 'public.sensitive_data_access_events'::regclass
                      AND NOT tgisinternal
                    """
                )
            ).scalars()
        )
        constraints = set(
            connection.execute(
                text(
                    """
                    SELECT conname
                    FROM pg_constraint
                    WHERE conrelid = 'public.sensitive_data_access_events'::regclass
                    """
                )
            ).scalars()
        )
        indexes = set(
            connection.execute(
                text(
                    """
                    SELECT indexname
                    FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND tablename = 'sensitive_data_access_events'
                    """
                )
            ).scalars()
        )
        public_execute = connection.execute(
            text(
                """
                SELECT has_function_privilege(
                    'public',
                    'private.protect_sensitive_data_access_event()',
                    'EXECUTE'
                )
                """
            )
        ).scalar_one()

    assert revision == "c5a7e2d9f104", f"Unexpected migration head: {revision}"
    assert rls_enabled is True
    assert browser_grants == []
    assert triggers == {"sensitive_data_access_events_immutable"}
    assert EXPECTED_CONSTRAINTS.issubset(constraints)
    assert EXPECTED_INDEXES.issubset(indexes)
    assert public_execute is False
    print(
        "Sensitive access evidence verified: migration head, RLS, revoked browser grants, "
        "constraints, indexes, immutable trigger and private function privileges are correct"
    )


if __name__ == "__main__":
    main()
