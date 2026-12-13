import pytest
from botocore.stub import Stubber
from pydantic import SecretStr

from modules.collectors.document.file_store import DirectoryFileStore, S3FileStore

KEY = "documents/boj/1042/0.pdf"


def s3_store() -> tuple[S3FileStore, Stubber]:
    store = S3FileStore("finance", "http://rustfs.test:9000", "finance", SecretStr("secret"))
    return store, Stubber(store._client)


def test_a_directory_store_reads_back_what_it_wrote_under_the_key(tmp_path):
    store = DirectoryFileStore(tmp_path)
    store.write(KEY, b"%PDF-1.7")

    assert store.read(KEY) == b"%PDF-1.7"
    assert (tmp_path / KEY).read_bytes() == b"%PDF-1.7"


def test_the_s3_store_uses_the_storage_path_as_the_object_key():
    """키가 DB의 `storage_path` 그대로여야 NFS에서 옮긴 파일과 새 파일이 같은 자리에 산다."""
    store, stub = s3_store()
    stub.add_response("put_object", {}, {"Bucket": "finance", "Key": KEY, "Body": b"%PDF-1.7"})

    with stub:
        store.write(KEY, b"%PDF-1.7")
    stub.assert_no_pending_responses()


def test_the_s3_store_talks_path_style_because_rustfs_has_no_bucket_subdomains():
    store, _ = s3_store()

    assert store._client.meta.config.s3["addressing_style"] == "path"


def test_a_missing_object_is_a_file_not_found_like_the_directory_store():
    """파서는 없는 파일을 재시도 대상으로 올린다. 저장소마다 예외가 다르면 그 판정이 갈린다."""
    store, stub = s3_store()
    stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)

    with stub, pytest.raises(FileNotFoundError):
        store.read(KEY)
