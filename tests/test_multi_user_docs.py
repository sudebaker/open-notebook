from pathlib import Path

DECISIONS = Path("docs/7-DEVELOPMENT/decisions")
CHANGELOG = Path("CHANGELOG.md")


def test_pdr_is_renamed_and_the_placeholder_is_gone():
    assert (DECISIONS / "PDR-004-multi-user.md").exists()
    assert not (DECISIONS / "PDR-0XX-multi-user.md").exists()


def test_adr_015_supersedes_adr_014():
    adr_014 = (DECISIONS / "ADR-014-same-host-cors-without-password.md").read_text()
    adr_015 = (DECISIONS / "ADR-015-multi-user-session-auth.md").read_text()
    assert "Superseded by ADR-015" in adr_014
    assert "Supersedes ADR-014" in adr_015


def test_changelog_has_the_breaking_multi_user_entry():
    text = CHANGELOG.read_text().lower()
    assert "multi-user" in text
    assert "open_notebook_password" in text


def test_password_env_is_gone_from_shipped_configuration():
    for path in (
        ".env.example",
        "docker-compose.yml",
        "docker-compose.override.yml.example",
    ):
        assert "OPEN_NOTEBOOK_PASSWORD" not in Path(path).read_text()
