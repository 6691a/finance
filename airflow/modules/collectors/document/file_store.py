"""첨부 파일을 두는 자리. 운영은 S3(homelab RustFS), 로컬 개발과 테스트는 디렉터리다.

**키는 `document_attachment.storage_path` 그대로다** — `documents/<출처>/<문서ID>/<순서>.<확장자>`.
저장소가 바뀌어도 행을 고치지 않는다. 2026-12-13에 NAS NFS(`/opt/airflow/files`)의 7.3GB를
같은 키로 버킷에 옮겨 이 계약을 지켰다.

**재시도 핸들러를 붙이지 않는다.** `slack.py`와 같은 이유다 — 재시도는 Airflow가 한다.

이 모듈은 Airflow를 import하지 않는다. 어느 저장소를 쓸지는 DAG가 환경 변수로 정한다
(`dag_common.file_store`).
"""

from pathlib import Path
from typing import Protocol

from pydantic import SecretStr

# 로컬 compose가 첨부 디렉터리를 마운트하는 자리. 운영(k3s)은 이 디렉터리 대신 S3다.
DEFAULT_FILE_ROOT = Path("/opt/airflow/files")


class FileStore(Protocol):
    def write(self, key: str, payload: bytes) -> None: ...

    def read(self, key: str) -> bytes:
        """없는 키는 `FileNotFoundError`다. 저장소마다 다른 예외를 부르는 쪽이 모르게 한다."""
        ...


class DirectoryFileStore:
    """키를 뿌리 아래 상대경로로 쓴다. 로컬 compose와 테스트용."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def write(self, key: str, payload: bytes) -> None:
        destination = self._root / key
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)

    def read(self, key: str) -> bytes:
        return (self._root / key).read_bytes()


class S3FileStore:
    """버킷 하나. 생성자가 받는 것은 실행 동안 안 변하는 접속 정보다.

    RustFS는 가상 호스트 주소(`<버킷>.<호스트>`)를 받지 않아 path-style로 부른다.
    """

    def __init__(self, bucket: str, endpoint: str, access_key_id: str, secret_access_key: SecretStr) -> None:
        # boto3는 첫 import에 1초 가까이 쓴다. DagBag이 무는 무게라 만들 때만 올린다
        # (tests/modules/test_import_weight.py와 같은 이유).
        import boto3
        from botocore.config import Config

        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="us-east-1",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key.get_secret_value(),
            config=Config(s3={"addressing_style": "path"}, retries={"mode": "standard", "max_attempts": 1}),
        )

    def write(self, key: str, payload: bytes) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=payload)

    def read(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except self._client.exceptions.NoSuchKey as error:
            raise FileNotFoundError(key) from error
        return response["Body"].read()
