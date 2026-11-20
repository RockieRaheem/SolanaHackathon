import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from harambeeone_api.config import Settings
from harambeeone_api.pilot import BLOCKED_PILOT_FEATURES, require_pilot_feature


def settings_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "NODE_ENV": "development",
        "database_url": "postgresql+psycopg://app:secret@db.example.test:5432/postgres",
        "migration_database_url": (
            "postgresql+psycopg://migrator:secret@db.example.test:5432/postgres"
        ),
        "supabase_url": "https://example.supabase.co",
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": "publishable-test-key",
    }
    values.update(overrides)
    return values


def test_pilot_mode_requires_an_allowlisted_school() -> None:
    with pytest.raises(ValidationError, match="REAL_DATA_PILOT_SCHOOL_IDS"):
        Settings.model_validate(settings_values(real_data_pilot_mode=True))


def test_pilot_school_allowlist_rejects_invalid_identifiers() -> None:
    with pytest.raises(ValidationError, match="must contain only UUIDs"):
        Settings.model_validate(
            settings_values(
                real_data_pilot_mode=True,
                real_data_pilot_school_ids="not-a-school-id",
            )
        )


def test_restricted_school_blocks_every_high_risk_feature() -> None:
    school_id = uuid.uuid4()
    settings = Settings.model_validate(
        settings_values(
            real_data_pilot_mode=True,
            real_data_pilot_school_ids=str(school_id),
        )
    )

    for feature in BLOCKED_PILOT_FEATURES:
        with pytest.raises(HTTPException) as blocked:
            require_pilot_feature(school_id, feature, settings)
        assert blocked.value.status_code == 403
        assert blocked.value.headers == {"X-HarambeeOne-Code": "PILOT_FEATURE_DISABLED"}


def test_non_allowlisted_school_keeps_existing_features() -> None:
    pilot_school_id = uuid.uuid4()
    settings = Settings.model_validate(
        settings_values(
            real_data_pilot_mode=True,
            real_data_pilot_school_ids=str(pilot_school_id),
        )
    )

    for feature in BLOCKED_PILOT_FEATURES:
        require_pilot_feature(uuid.uuid4(), feature, settings)


def test_disabled_pilot_mode_does_not_change_existing_schools() -> None:
    settings = Settings.model_validate(settings_values())

    for feature in BLOCKED_PILOT_FEATURES:
        require_pilot_feature(uuid.uuid4(), feature, settings)
