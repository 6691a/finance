"""compose/local/realtime와 compose/prod/realtime의 정합.

두 스택은 DSN과 로깅만 다르고 이미지·의존성은 같아야 한다. 한쪽만 고치면
개발에서 통과한 코드가 운영 이미지에서 깨진다.
"""

from pathlib import Path

from packaging.requirements import Requirement

LOCAL = Path("compose/local/realtime")
PROD = Path("compose/prod")


def payload_lines(path: Path) -> list[str]:
    """주석과 빈 줄을 뺀 실질 내용."""
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_requirements_are_identical_between_local_and_prod():
    assert payload_lines(LOCAL / "requirements.txt") == payload_lines(PROD / "requirements.txt")


def test_realtime_sentry_supports_send_default_pii():
    """운영 이미지를 다시 빌드해도 send_default_pii를 제거한 SDK 3.x가 설치되지 않아야 한다."""
    requirements = [Requirement(line) for line in payload_lines(PROD / "requirements.txt")]
    sentry = next(req for req in requirements if req.name == "sentry-sdk")
    assert "2.75.0" in sentry.specifier
    assert "3.1.0" not in sentry.specifier


def test_dockerfiles_are_identical_between_local_and_prod():
    """`COPY`만 다르다 — 빌드 컨텍스트가 달라 경로가 다르고, 운영만 `apps/`를 굽는다(2026-11-14)."""

    def without_copy(path: Path) -> list[str]:
        return [line for line in payload_lines(path) if not line.startswith("COPY ")]

    assert without_copy(LOCAL / "Dockerfile") == without_copy(PROD / "Dockerfile")


def test_env_samples_share_the_same_variable_names():
    def names(path: Path) -> list[str]:
        return [line.split("=", 1)[0] for line in payload_lines(path / ".env.sample")]

    assert names(LOCAL) == names(PROD)
