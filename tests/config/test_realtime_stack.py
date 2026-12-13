"""compose/local/realtime와 compose/prod/realtime의 정합.

두 스택은 DSN과 로깅만 다르고 이미지·의존성은 같아야 한다. 한쪽만 고치면
개발에서 통과한 코드가 운영 이미지에서 깨진다.
"""

from pathlib import Path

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


def test_dockerfiles_are_identical_between_local_and_prod():
    """`COPY`만 다르다 — 빌드 컨텍스트가 달라 경로가 다르고, 운영만 `apps/`를 굽는다(2026-11-14)."""

    def without_copy(path: Path) -> list[str]:
        return [line for line in payload_lines(path) if not line.startswith("COPY ")]

    assert without_copy(LOCAL / "Dockerfile") == without_copy(PROD / "Dockerfile")


def test_env_samples_share_the_same_variable_names():
    def names(path: Path) -> list[str]:
        return [line.split("=", 1)[0] for line in payload_lines(path / ".env.sample")]

    assert names(LOCAL) == names(PROD)
