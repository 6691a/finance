# 저장소 운영 안내

- 상태: 지금 도는 코드의 설명이다. Grafana는 2026-08-26에 쓰지 않기로 했고 2026-09-06에
  compose·대시보드 JSON·테스트를 지웠다.
- 무엇: 설정·DB alias·마이그레이션·DAG 목록·배포·관측. **저장소를 돌리는 사람과 에이전트가 읽는다.**
  프로젝트가 무엇인지는 루트 [README.md](../README.md)가 갖는다.

## 설정

애플리케이션 설정은 루트의 `config.yaml` 하나에서만 읽습니다. 환경 변수와 `.env`는 애플리케이션 설정 소스로 사용하지 않습니다.

```powershell
Copy-Item config.yaml.sample config.yaml
```

`config.yaml`에 실제 API 키와 비밀번호를 입력하세요. 이 파일은 Git에서 제외되며, 모든 설정 항목의 예시는 [config.yaml.sample](../config.yaml.sample)에 있습니다.

## 데이터베이스

여러 데이터베이스를 alias별로 YAML에 직접 등록합니다. `default` alias는 반드시 있어야 하며, `DATABASE_URL` 같은 단일 URL은 자동 변환하지 않습니다.

```yaml
databases:
  default:
    url: postgresql+asyncpg://finance:finance@localhost:15432/finance
    runtime_enabled: true
    migration:
      enabled: true
      model_modules:
        - apps.models
  market_read:
    url: postgresql+asyncpg://market_reader:password@localhost:15432/finance
    runtime_enabled: true
    read_only: true
  market_migration:
    url: postgresql+asyncpg://migration_owner:password@localhost:15432/finance
    runtime_enabled: false
    migration:
      enabled: true
      model_modules:
        - apps.models

```

- `runtime_enabled: false`인 alias는 애플리케이션 런타임에서 제외되고 migration 명령에서만 사용할 수 있습니다.
- `read_only: true`는 PostgreSQL 연결을 읽기 전용 transaction으로 설정합니다. 최종 권한 보호는 DB role 권한으로 관리하세요.
- 런타임에서 사용할 DB와 migration 전용 DB를 분리할 수 있습니다.
- migration이 켜진 alias의 `model_modules`는 모두 `apps.models`로 둡니다. 어떤 테이블이 어떤 alias에 속하는지는 모델이 직접 선언하며, 자세한 내용은 아래 [테이블 라우팅](#테이블-라우팅)에 있습니다.

## DB alias 추가

1. `config.yaml`의 `databases`에 alias 블록을 추가합니다.
2. migration 전용이면 `runtime_enabled: false`와 `migration` 설정을 함께 추가합니다.
3. 다음 `just makemigrations`부터 새 alias의 `upgrade_<alias>()` 섹션이 revision 파일에 함께 생성됩니다. 이전 revision 파일은 고치지 않아도 됩니다. 해당 alias의 섹션이 없으면 그 revision은 그 alias에서 아무 것도 하지 않습니다.

`model_modules`는 프로젝트의 ORM 모델 모듈 경로를 직접 입력하는 값입니다. 모델이나 revision 파일은 자동으로 만들지 않습니다.

## 테이블 라우팅

테이블이 어느 alias에 속하는지는 모델에서 선언합니다. `core.database.table_options`를 `__table_args__`의 **마지막** 요소로 씁니다.

```python
from apps.core.database import EntityBase, table_options


class Instrument(EntityBase):
    __tablename__ = "instrument"
    __table_args__ = (
        UniqueConstraint("ticker", "market", name="uq_instrument_ticker_market"),
        table_options(
            comment="시세·뉴스·시그널이 참조하는 추적 종목 마스터",
            database="default",
        ),
    )
```

| 인자 | 기본값 | 의미 |
| --- | --- | --- |
| `comment` | 없음(필수) | 테이블 목적을 적는 한국어 주석 |
| `database` | `"default"` | 이 테이블의 migration을 담당하는 alias |
| `managed` | `True` | 이 프로젝트가 테이블 스키마를 소유하는지 |

스키마는 지정하지 않습니다. 연결의 `search_path`(PostgreSQL 기본 `public`)를 그대로 따르므로 모든
테이블이 `public` 스키마에 있습니다. 선언한 값은 `Table.info`에 들어가고 `migrations/env.py`가
읽습니다. 판단 함수는 [migrations/routing.py](../migrations/routing.py)에 따로 있습니다.

### 동작 방식

Alembic 공식 multidb 템플릿과 같은 구조입니다. `migrations/env.py`가 alias를 순회하며 각각 `context.configure()` 후 `run_migrations(engine_name=alias)`를 호출합니다.

- alias 목록은 `alembic.ini`가 아니라 `config.yaml`에서 옵니다. `migrations/cli.py`가 읽어 Alembic의 `databases` 옵션으로 넘깁니다.
- `env.py`는 migration이 켜진 **모든** alias의 `model_modules`를 import합니다. 현재 alias가 소유하지 않는 테이블도 metadata에 있어야 autogenerate에서 제외할 수 있기 때문입니다.
- alias들이 같은 PostgreSQL 인스턴스를 보므로, 제외하지 않으면 각 alias가 서로의 테이블에 `DROP TABLE`을 만들어 냅니다.
- alias마다 revision 포인터 테이블이 다릅니다. `default`는 `alembic_version`, 나머지는 `alembic_version_<alias>`입니다. 공식 템플릿은 DB가 물리적으로 다르다고 보고 이름을 나누지 않지만, 여기서는 한 인스턴스를 공유하므로 나눠야 합니다.
- MetaData는 **하나만** 씁니다. 공식 템플릿처럼 alias별 MetaData로 쪼개면 `indicator_observation` → `source_record.id` 같은 alias 간 ForeignKey가 resolve되지 않습니다. 대신 Alembic 훅에서 `table.info["database"]`로 걸러냅니다.
- 훅은 `include_name`과 `include_object` **둘 다** 필요합니다. `include_name`은 DB에서 reflection된 이름만 보므로 다른 alias의 테이블이 "사라진 테이블"로 잡히는 것만 막습니다. 모델 metadata까지 보는 `include_object`가 있어야 다른 alias 소유 테이블에 `CREATE TABLE`을 내지 않습니다. 판정은 둘 다 `migrations.routing.include_table` 하나에 위임합니다.
- 테이블을 다른 alias로 옮기려면 모델의 `database=` 값을 바꾸고 `makemigrations`를 한 번 실행합니다. 한 revision 파일 안에서 한쪽 섹션에 `CREATE TABLE`, 다른 쪽에 `DROP TABLE`이 생깁니다. 데이터는 자동으로 옮겨가지 않으므로 필요하면 revision에 직접 씁니다.

### 읽기 전용

읽기 전용은 층이 두 개고, 서로 다른 것을 막습니다.

**스키마 소유권 — `managed=False` (테이블 단위)**

```python
table_options(
    comment="외부 시스템이 만들고 관리하는 테이블",
    managed=False,
)
```

ORM 매핑은 그대로라 읽고 쓸 수 있지만, **어떤 alias의 autogenerate에도 나오지 않습니다.** 이 프로젝트가 만들지 않은 테이블(다른 서비스 소유, 뷰, 외부 ETL 산출물)을 모델로만 읽을 때 씁니다. Django의 `Meta.managed = False`와 같은 뜻입니다.

**연결 권한 — `read_only: true` (alias 단위)**

```yaml
market_read:
  url: postgresql+asyncpg://market_reader:password@localhost:15432/finance
  runtime_enabled: true
  read_only: true
```

해당 alias의 모든 연결에 `default_transaction_read_only=on`을 겁니다. 그 세션으로는 어떤 테이블에도 쓸 수 없습니다. 테이블 하나만 골라 쓰기를 막는 설정이 아니며, 최종 방어선은 DB role 권한입니다.

### 이미 존재하는 외부 테이블 편입 (fake-initial)

다른 시스템이 이미 만들어 운영 데이터가 들어 있는 테이블을, DDL은 건드리지 않으면서 migration 이력에만 올리는 방법입니다. Django의 `migrate --fake-initial`과 같습니다. 하나은행 환율 `exchange_rate`가 이 방식이었습니다(2026-08-19 수집 종료와 함께 삭제).

1. 모델을 실제 DDL 그대로 미러링합니다. 컬럼 타입, nullable, 기본값, 제약·인덱스 **이름**까지 같아야 합니다. 한 글자라도 다르면 다음 autogenerate가 그 차이를 `ALTER`로 뱉습니다.
2. 프로젝트 기본 규칙을 여기서는 적용하지 않습니다. BIGSERIAL 기본키, timezone-aware UTC 시각, 테이블·컬럼 주석 모두 실제 DB를 따릅니다. 주석이 없는 테이블이면 `table_options(comment=None)`으로 둡니다. 모델에만 주석을 달면 `COMMENT ON` 차이가 영구히 남습니다. 편입한 테이블을 이 프로젝트가 이어받아 직접 채우기로 했다면 주석은 나중에 붙일 수 있습니다. 주석은 데이터를 옮기는 데 영향을 주지 않으므로 `COMMENT ON` 리비전 하나로 정리하면 그 뒤 autogenerate는 다시 조용해집니다.
3. `managed=True`로 둡니다. `managed=False`는 autogenerate에서 완전히 빼는 설정이라 이후 스키마 변경을 추적하지 못합니다.
4. revision은 손으로 씁니다. 해당 alias 함수 맨 앞에서 테이블 존재 여부를 확인하고, 있으면 그대로 반환합니다.

   ```python
   def _already_exists() -> bool:
       if context.is_offline_mode():
           return False
       return sa.inspect(op.get_bind()).has_table(TABLE)


   def upgrade_finance() -> None:
       if _already_exists():
           return

       op.create_table(TABLE, ...)
   ```

   본문은 그 DB를 처음부터 만들 때 나올 DDL이고, 실제 DB에는 실행되지 않습니다. offline(`--sql`)은 연결이 없어 항상 전체 DDL을 찍으므로 테스트에서 스키마를 검증할 수 있습니다.
5. `downgrade_<alias>()`는 `pass`로 둡니다. 데이터 소유자가 이 프로젝트가 아니므로 `DROP TABLE`을 내면 안 됩니다.
6. `just migrate upgrade head`를 한 번 실행하면 그 DB에 `alembic_version_<alias>` 테이블만 생기고 대상 테이블은 그대로입니다. 이후 `just makemigrations`에서 해당 alias 섹션이 비어 있으면 미러링이 정확한 것입니다.

Django에는 테이블 단위 읽기 전용 옵션이 없습니다. `Meta.managed = False`는 위의 스키마 소유권만 담당하고 ORM 쓰기는 그대로 허용하며, 읽기/쓰기 분리는 라우터의 `db_for_read`와 `db_for_write`로 DB 단위로 합니다. 이 프로젝트의 두 층도 같은 구분을 따릅니다.

## Migration 명령

한 번의 명령이 migration이 켜진 모든 alias를 순서대로 처리합니다. alias를 인자로 주지 않습니다.

```powershell
just makemigrations "create instrument table"
just migrate upgrade head
just migrate downgrade -1
```

`just makemigrations "<메시지>"`는 `revision --autogenerate`만 실행합니다. `just migrate <args>`는 임의의 Alembic 명령을 그대로 전달합니다.

migration 설정이 있는 alias가 하나도 없거나, 목록에 없는 alias를 만나면 DB 연결 전에 오류가 발생합니다.

`--autogenerate`는 **모든** alias에 실제로 연결합니다. alias 중 하나라도 접속할 수 없으면 revision을 만들 수 없습니다.

### revision 파일 구조

revision 파일은 `migrations/versions` 하나에 모이고, 파일 안에서 alias별로 갈라집니다.

```python
def upgrade(engine_name: str) -> None:
    _run(f"upgrade_{engine_name}")


def upgrade_default() -> None:
    op.create_table("instrument", ...)


def upgrade_market_migration() -> None:
    pass
```

`_run`은 해당 alias의 함수가 없으면 아무 것도 하지 않습니다. alias를 나중에 추가해도 과거 revision 파일을 전부 고칠 필요가 없습니다.

### 생성된 revision 확인

autogenerate 결과는 **반드시 열어서 확인합니다.**

- autogenerate는 `CREATE SCHEMA`를 절대 만들지 않습니다. 새 스키마를 쓰는 revision은 해당 alias 함수 맨 앞에 직접 넣습니다.

  ```python
  op.execute("CREATE SCHEMA IF NOT EXISTS reference")
  ```

- autogenerate는 모델과 **실제 DB 상태**를 비교합니다. revision 이력이 아닙니다. 밀린 revision이 있으면 이미 만든 테이블을 또 만들려고 하므로, `makemigrations` 전에 `just migrate upgrade head`로 모든 alias를 최신 상태로 맞춥니다.
- `op.create_table(...)`에 `info={'database': ..., 'managed': ...}`가 함께 렌더링됩니다. 라우팅 선언이 `Table.info`에 있어서 그대로 따라온 값이며 DDL에는 영향이 없습니다. 지워도 됩니다.

- 의도하지 않은 `DROP TABLE`이 보이면 그 테이블의 `database=` 선언이 빠졌거나 `model_modules`에 모델 모듈이 없는 경우입니다.
- 엉뚱한 alias 섹션에 작업이 들어갔으면 모델의 `database=` 값을 확인합니다.
- revision 파일 형식은 [migrations/script.py.mako](../migrations/script.py.mako)가 정하며 ruff 규칙에 맞춰져 있습니다.

## Airflow와 공유하는 코드

저장소의 `airflow/`가 컨테이너의 `/opt/airflow`입니다. 운영 Airflow가 마운트하는 경로와 1:1로 맞춰 둡니다.

| 저장소 | 컨테이너 | 용도 |
| --- | --- | --- |
| `airflow/dags/` | `/opt/airflow/dags` | 스케줄과 오케스트레이션만 |
| `airflow/modules/` | `/opt/airflow/modules` | DAG가 import하는 실행 코드 |
| `airflow/utility/` | `/opt/airflow/utility` | 비어 있습니다(`.gitkeep`만). 운영 마운트와 짝을 맞추려고 남겨 둔 자리입니다 |
| `airflow/sql/` | `/opt/airflow/sql` | 쿼리 파일 |
| `airflow/plugins/` | `/opt/airflow/plugins` | Airflow 플러그인 |
| `airflow/config/` | `/opt/airflow/config` | Airflow 설정 |
| `airflow/files/` | `/opt/airflow/files` | **코드가 아니라 데이터.** 로컬 compose에서 `document_body_hourly`가 받은 첨부 파일이 쌓이는 자리이고 `.gitkeep`만 커밋합니다. 운영(k3s)은 이 디렉터리 대신 S3입니다 |

Airflow는 `apps/`, `apps/core/`, `migrations/`를 **보지 못합니다.** DAG가 실행 시점에 import하는 코드는 전부 `airflow/` 아래 있어야 합니다.

import 뿌리는 `airflow/`입니다. DAG는 배포와 같은 이름으로 `from modules.collectors import ...`처럼 씁니다. 로컬 도구도 같은 뿌리를 쓰도록 [pyproject.toml](../pyproject.toml)에 맞춰 뒀습니다.

- `[tool.pytest.ini_options] pythonpath = [".", "airflow"]`
- `[tool.pyrefly] search-path = [".", "airflow"]`
- `[tool.ruff.lint.isort] known-first-party`에 `modules`, `utility` 포함

쿼리는 Python 문자열이 아니라 `airflow/sql/<엔진>/<테이블>/<동작>.sql`에 둡니다. `modules/sql.py`의 `read_sql`이 `AIRFLOW_HOME`이 있으면 그 아래를, 없으면 저장소의 `airflow/sql`을 읽으므로 컨테이너와 로컬 pytest가 같은 파일을 씁니다.

로컬 Compose와 Dockerfile은 운영 Airflow에 맞춰 둔 상태이므로 코드 배치로만 맞춥니다. import 문제를 이미지에 코드를 더 굽거나 `apps/`를 볼륨으로 붙여서 풀지 않습니다. 운영 이미지가 `airflow/`를 굽는 것은 배포 방식이고, 굽는 경로는 위 표와 1:1입니다(아래 "이미지 빌드").

### 겹치는 코드의 위치와 규칙

- **`airflow/` 아래에는 DAG가 실제로 실행하는 코드만 둡니다.** DAG가 쓰는 수집 코드는 `airflow/modules` 아래 한 벌만 둡니다. 배포에서 보이지 않는 경로에 실행 코드를 두면 DAG가 죽습니다. 반대로 Airflow가 실행하지 않는 상주 서비스(`apps/realtime/` — KIS 실시간 WebSocket 수집)는 `apps/` 아래에 백엔드 규칙(ORM, `config.yaml`)으로 두고 별도 컨테이너(`compose/prod/`)로 배포합니다. 두 트리가 겹치는 도메인 상수는 중복을 허용하되 테스트로 대조합니다.
- **규칙은 백엔드를 따릅니다.** 외부 입력은 Pydantic으로 검증하고, 시각은 timezone-aware UTC이며, 주석은 한국어로 씁니다.
- **`dags/`에는 오케스트레이션만 둡니다.** 스케줄, 재시도, 태스크 매핑, Hook 사용, 실패 분류가 여기에 해당합니다. 파싱·검증·저장 규칙은 `modules/`에 둡니다.
- **의존성은 Airflow 환경에 있는 것만 씁니다.** 표준 라이브러리, Pydantic, PEP 249 연결이 기본이고, 여기에 HTML 수집용 `scrapling[fetchers]`, PDF 파싱용 `pymupdf`, LLM 호출용 `langchain-xai`·`langgraph`·`openai`·`langsmith`, Slack 발송용 `slack-sdk`, 차트용 `matplotlib`, 관계 그래프용 `neo4j`, Airflow의 Sentry 통합이 쓰는 `sentry-sdk`가 더해집니다. 목록은 [compose/local/airflow/requirements.txt](../compose/local/airflow/requirements.txt)에 있고, 새로 쓰려면 운영 Airflow 이미지에 먼저 들어가야 합니다. SQLAlchemy 모델과 `core.config`는 import하지 않습니다.
- **테이블 정의의 원본은 백엔드입니다.** 수집기는 ORM 없이 문자열 SQL을 쓰므로 컬럼 이름이 어긋나면 실행 시점에야 드러납니다. [tests/collectors/test_fred.py](../tests/collectors/test_fred.py)와 [tests/collectors/test_ecos.py](../tests/collectors/test_ecos.py)가 INSERT 컬럼 목록과 `ON CONFLICT` 키를 `apps/models`의 metadata와 대조합니다. 모델을 고치면 이 테스트가 먼저 깨집니다.

### 수집기 작성 규칙

[airflow/modules/collectors/indicator/fred.py](../airflow/modules/collectors/indicator/fred.py)가 기준 예시입니다.

- 요청 값(`FredRequest`), 외부 응답 본문(`FredObservationsPayload`), 정규화 결과(`FredObservation`), 수집 결과(`FredResponse`)를 모두 Pydantic 모델로 선언합니다. `dataclass`를 쓰지 않습니다. 외부 JSON은 `model_validate_json`으로 검증합니다.
- 모델은 `ConfigDict(frozen=True)`로 둡니다. 재시도 경로에서 값이 바뀌면 원본과 저장값이 어긋납니다.
- 시각 필드는 `AwareDatetime`으로 받고 validator에서 UTC로 정규화합니다. naive datetime은 모델 단계에서 거부됩니다.
- 허용 값이 정해진 필드는 validator로 막습니다. 시계열 ID는 `FredSeries` Enum에 있는 값만 받습니다. 이 Enum이 저장 식별자, FRED 좌표, 단위, 종류를 한 줄에 묶습니다. `CPIAUCSL`처럼 제공처 ID만 보고 무슨 값인지 알 수 없는 계열은 `CPI_M` 같은 읽히는 ID로 저장하고, 제공처 좌표는 요청과 `source_record.metadata`에만 씁니다.
- API 키는 `SecretStr`로 받습니다. URL에 키가 들어가므로 예외 메시지와 로그에 URL을 넣지 않습니다. 키는 Git에서 제외된 `compose/local/airflow/.env`의 `FRED_API_KEY`로만 주입합니다.
- 외부 오류는 재시도 가능 여부로 나눕니다. HTTP 상태는 `FredHTTPError`, 형식 오류는 `FredPayloadError`, 연결 실패는 `ConnectionError`입니다. 판단은 DAG가 합니다.

제공처가 FRED처럼 얌전하지 않을 때 더 필요한 규칙은 [airflow/modules/collectors/indicator/ecos.py](../airflow/modules/collectors/indicator/ecos.py)에 있습니다.

- **실패를 HTTP 상태로 알리지 않는 API는 본문 코드를 담는 예외를 따로 둡니다.** ECOS는 인증 실패도 데이터 없음도 HTTP 200에 `{"RESULT": {"CODE": ...}}`로 답합니다. 수집기는 그 코드를 `EcosResultError`에 담아 올리고 해석하지 않습니다. 재시도 여부는 DAG가 정합니다.
- **잘못된 식별자에 정상 응답이 오면 식별자를 Enum으로 좁힙니다.** ECOS는 없는 항목코드에도 데이터 없음과 같은 `INFO-200`으로 답해서, 오타가 조용한 0건이 됩니다. `MarketRateSeries`가 요청 전에 막습니다.
- **응답이 잘릴 수 있으면 전체 건수와 받은 행 수를 대조합니다.** ECOS는 요청한 건수 범위를 넘으면 경고 없이 앞부분만 돌려줍니다. 그대로 저장하면 조회 구간에 조용히 구멍이 남습니다.
- **단위는 제공처 표기가 아니라 정규화한 표기로 저장합니다.** ECOS는 `연%`, FRED는 단위를 주지 않습니다. 둘 다 `Percent`로 저장해야 두 나라 금리를 한 쿼리로 비교할 수 있습니다. 원본 표기는 `source_record`에 남습니다.

### 수집 DAG 목록

DAG마다 절을 두지 않습니다. 상세는 각 DAG 파일의 `doc_md`에 있고, 여기서는 무엇이 언제 도는지까지만 봅니다. 아래 절들은 수집기 성질이 서로 다른 국채 DAG만 골라 설명합니다.

| DAG | 스케줄(KST) | 채우는 테이블 | 제공처 |
| --- | --- | --- | --- |
| `fred_treasury_daily` | 화~토 07:30 | `indicator_observation` | FRED |
| `fred_macro_daily` | 화~토 07:40 | `indicator_observation` | FRED |
| `fred_signal_daily` | 화~토 07:50 | `indicator_observation`(실질금리·기대인플레·신용스프레드) | FRED |
| `ecos_market_rate_daily` | 화~토 08:00 | `indicator_observation` | 한국은행 ECOS |
| `ecos_sentiment_monthly` | 월요일 10:00 | `indicator_observation`(소비자심리·업황BSI·선행지수) | 한국은행 ECOS |
| `bbk_bund_daily` | 화~토 08:10 | `indicator_observation` | 분데스방크 |
| `mof_jgb_daily` | 화~토 08:20 | `indicator_observation` | 일본 재무성 |
| `boe_gilt_daily` | 화~토 08:40 | `indicator_observation` | 잉글랜드은행 |
| `ecb_yield_curve_daily` | 화~토 08:50 | `indicator_observation` | ECB |
| `ecb_convergence_monthly` | 수 08:30 | `indicator_observation` | ECB |
| `policy_rate_weekly` | 월 09:00 | `indicator_observation`(중앙은행 다섯 정책금리) | ECOS·FRED·BoE |
| `central_bank_assets_weekly` | 월 09:20 | `indicator_observation`(중앙은행 여섯 총자산) | FRED·ECOS·BBK·BoE |
| `kcs_trade_daily` | 매일 09:30 | `indicator_observation`(10일 단위 수출입 42계열) | 관세청 |
| `dtcc_cds_daily` | 화~토 10:00 | `indicator_observation`(미국 빅테크 열 곳 1·3·5년 CDS 30계열) | DTCC |
| `market_calendar_daily` | 매일 07:00 | `market_session` | KIS·NYSE |
| `kis_quote_intraday` | 평일 08~16시 5분마다 | `quote_bar`, `market_movement_snapshot` | KIS |
| `kis_investor_flow_intraday` | 평일 09~15시 5분마다 | `market_investor_flow_snapshot` | KIS |
| `kis_investor_estimate_intraday` | 평일 09:35·10:05·11:25·13:25·14:35 | `stock_investor_estimate_snapshot` | KIS |
| `kis_investor_trade_daily` | 평일 18:10 | `stock_investor_trade_daily`(KRX) | KIS |
| `kis_investor_trade_nxt_daily` | 평일 20:10 | `stock_investor_trade_daily_nxt`(NXT. 같은 파일에서 시장 코드만 다른 DAG) | KIS |
| `kis_stock_minute_bars_daily` | 평일 20:05 | `stock_bar` | KIS |
| `kis_equity_bar_reconcile` | 평일 08~19시 05·35분 | `stock_bar`(실시간 잠정 봉을 REST 확정값으로 조정) | KIS |
| `kis_index_daily` | 평일 18:20 | `index_daily`(코스피·코스닥·코스피200) | KIS |
| `kis_future_daily` | 평일 18:30 | `index_future_daily`(코스피200·코스닥150 선물 연결 시계열) | KIS |
| `kis_analyst_opinion_daily` | 평일 08:20 | `stock_analyst_opinion` | KIS |
| `kis_market_positioning_daily` | 화~토 08:10 | `krx_*` 6종(신용·공매도·대차·증시자금) | KIS |
| `kis_overseas_index_close` | 화~토 07:30 | `index_bar`(S&P500·나스닥 종합 마감 분봉) | KIS |
| `kis_overseas_index_daily` | 화~토 07:35 | `index_daily`(S&P500·나스닥 확정 일봉) | KIS |
| `kis_asia_index_intraday` | 평일 09~17시 5분마다 | `index_bar`(니케이·상해·항셍·대만 1분봉, 15분 지연) | KIS |
| `kis_asia_index_daily` | 평일 18:00 | `index_daily`(니케이·상해·항셍·대만 확정 일봉) | KIS |
| `yahoo_quote_intraday` | 5분마다(시간 창 없음) | `quote_bar` | Yahoo |
| `yahoo_quote_daily` | 매일 07:30 | `quote_daily` | Yahoo |
| `dart_disclosure_intraday` | 평일 07~20시 2분마다 | `disclosure_event`, `earnings_fact`(산업 대표 20사) | DART |
| `dart_multi_earnings_quarterly` | 평일 20:00 | `earnings_fact`(산업 대표 20사 최근 네 분기) | DART |
| `document_ingestion_hourly` | 매시 05분 | `document`, `document_source` | 공식기관·언론 피드 |
| `document_body_hourly` | 매시 15분 | `document`(`body`·`body_status`), `document_attachment` | 문서 원문 페이지 |
| `document_attachment_parse_hourly` | 매시 20분 | `document_attachment`(`extracted_text`·`parse_status`) | 받아 둔 첨부 PDF (외부 호출 없음) |
| `document_assessment_hourly` | 매시 25분 | `document`, `document_instrument`, `document_indicator` | LLM (`gpt-5.6-luna`) |

수집하는 DAG는 전부 `source_record`도 함께 남깁니다. 관측값이 0건이어도 남겨서, 조회했지만 값이 없는 구간과 아직 조회하지 않은 구간을 구분합니다. 예외는 셋입니다. `document_body_hourly`·`document_attachment_parse_hourly`·`document_assessment_hourly`는 새 문서를 발견하지 않고 이미 저장된 문서·첨부의 행을 채웁니다.

`yahoo_quote_intraday`에만 시간 창이 없습니다. 한국 장중의 미국 선물 변동을 보는 것이 이 수집의 목적이라 미국 장 시간에만 도는 스케줄로는 목적을 못 이룹니다.

구현 계약은 [KIS 시장 수급·포지션·캘린더](collection/kis-market-data-collection.md),
[DART 공시·실적](collection/dart-disclosure-earnings.md),
[ECB 회원국 10년물 월평균](collection/ecb-convergence-monthly.md) 문서에 정리했습니다.

### 분석 DAG 목록

수집한 것으로 판단을 만드는 DAG들입니다. 설계는 `docs/analysis/`에 있습니다.

| DAG | 스케줄(KST) | 채우는 테이블 | 무엇 |
| --- | --- | --- | --- |
| `technical_signal_daily` | 평일 18:40 | `technical_signal` | 확정 일봉에서 이평·MACD·RSI 교차 사건을 검출한다. LLM 없음 |
| `event_expectation_hourly` | 매시 45분 | `stock_event_claim`, `stock_event_extraction`, `stock_event_outcome` | 문서에서 실적 기대치를 뽑고 실제값과 대조한다 (LLM) |
| `kospi_forecast_daily` | 평일 08:35 | `kospi_forecast`, `kospi_llm_run` | 장전 코스피 전망 (LLM+툴) |
| `kospi_intraday_daily` | 평일 11:35·14:35 | `kospi_forecast`, `kospi_llm_run` | 장중·마감전 코스피 전망. 슬롯은 Param → `logical_date` 순으로 정한다 |
| `kospi_review_daily` | 평일 19:00 | Neo4j 관계·메모, `kospi_llm_run` | 오늘 무엇이 코스피를 움직였나를 관찰하고 전망을 채점한다 (LLM+툴) |

`document_assessment_hourly`와 급변 포착 둘은 각각 위 수집 표와 아래 급변 표에 있습니다.

### Slack 브리핑 DAG 목록

수집하지 않고 **읽어서 내보내기만 하는** DAG들입니다. 설계는 [docs/briefing/slack-report-design.md](briefing/slack-report-design.md)에 있습니다.

| DAG | 스케줄(KST) | 채널 | 내용 |
| --- | --- | --- | --- |
| `slack_kr_market_briefing` | 평일 08:10·09:00·10~19시 매시·15:35·20:15 | `SLACK_CHANNEL_MARKET` | NXT·KRX 시세, 수급, 전일 비교, 당일·일봉 기술 차트 |
| `slack_us_market_briefing` | 화~토 08:00 | `SLACK_CHANNEL_MARKET` | 밤사이 미국 지수·선물(현물 옆에 선물)·원자재·크립토·ADR, 주요국 10년 금리, 전일 국내 복기 |
| `slack_document_briefing` | 매일 08:00·12:00·15:30·20:00 | `SLACK_CHANNEL_DOCUMENT` | 직전 발송 이후 평가 집계와 LLM 선별 문서 |
| `slack_ops_briefing` | 매일 08:00 | `SLACK_CHANNEL_OPS` | 지난 24시간 수집 성공·실패·무소식·0건 |
| `slack_disclosure_briefing` | 평일 07:00~20:50 10분마다 | `SLACK_CHANNEL_MARKET` | 새 공시 알림. 실적 공시면 숫자와 전년 대비를 붙인다 |

표와 비교값은 SQL 집계가 만듭니다. 시장·운영 브리핑은 LLM을 쓰지 않고, 문서 브리핑만
후보 선별에 사용합니다. 선별이 실패해도 점수순 대체 목록으로 리포트는 나갑니다.

미국 정규장은 KST로 밤이라 장중 알림을 보내지 않습니다. 대신 다음 날 아침 리포트가 밤사이
결과와 전일 한국장을 같은 메시지에 놓습니다.

### 급변 포착 DAG

| DAG | 스케줄(KST) | 채널 | 내용 |
| --- | --- | --- | --- |
| `market_shock_intraday` | 평일 09:00~15:55 매 5분 | `SLACK_CHANNEL_MARKET` | 코스피 30분 창에서 ±2% 움직이면 아시아 넷·코스닥의 같은 창 등락과 함께 알린다 |
| `market_shock_cause_daily` | 평일 08:00 | `SLACK_CHANNEL_MARKET` | 포착된 급변의 원인을 문서와 외부 검색으로 찾는다. 최대 3영업일 |

**포착에는 LLM이 없습니다.** 장중에는 사실만 냅니다 — 그 시각에 우리가 가진 문서로는
원인이 안 나오고(기사 발행에서 평가까지 중앙값 58분), 물으면 모델이 관계없는 같은 날
기사를 붙여 지어냅니다.

**원인은 다음 영업일 아침부터 최대 3영업일 동안 찾습니다.** 문서 창의 하한이 포착 시각이라
그 이전 기사는 아예 안 봅니다 — 재료는 대개 며칠 전부터 있고, 그것을 근거로 받으면
"전부터 있던 것"이 그날 그 시각의 방아쇠로 둔갑합니다.

**검색은 툴이 아니라 목록입니다.** 코드가 먼저 Tavily에 묻고 결과를 프롬프트에 실어,
모델이 준 목록의 번호로만 인용하게 합니다. 받은 결과는 전부 `market_shock_search_hit`에
남습니다 — 밖의 페이지는 바뀌고 사라지므로 우리가 본 스냅샷이 근거의 원본입니다.
`TAVILY_API_KEY`가 없으면 우리 문서만 보고 계속합니다(실패가 아닙니다).

**창의 끝이 실행 시각보다 25분 앞입니다.** 니케이가 KIS에서도 15~16분 지연이라 창을
"지금"까지 잡으면 아시아 칸이 비고, 그러면 "한국만의 재료가 아닐 수 있다"는 판단을 못
합니다. `kis_asia_index_intraday`가 돌고 있어야 그 칸이 찹니다.

설계는 [analysis/market-shock-capture.md](analysis/market-shock-capture.md)에 있습니다.

### 미국 국채 수집 DAG

[airflow/dags/fred_treasury_daily.py](../airflow/dags/fred_treasury_daily.py)는 FRED에서 국채 수익률 곡선(`DGS3MO`, `DGS2`, `DGS10`, `DGS30`)을 한국 시간 화~토 07:30(UTC 월~금 22:30)에 수집합니다.

배치 트리거 시간대는 한국 시간입니다. `AIRFLOW__CORE__DEFAULT_TIMEZONE=Asia/Seoul`이고, cron과 `start_date`를 KST로 선언한 뒤 같은 줄 주석에 UTC를 병기합니다. 조회 기간과 날짜 경계도 KST로 계산합니다. DB에 저장하는 시각과 로그는 UTC 그대로입니다.

- 시계열마다 태스크를 매핑합니다. 하나가 실패해도 나머지는 저장되고, 재시도도 실패한 시계열만 다시 호출합니다.
- 실행마다 최근 7일을 다시 조회합니다. 휴장일과 발표 지연을 별도 캘린더 없이 흡수합니다.
- 정규화 멱등 키는 `(provider, series_id, observation_date)`입니다. 재조회분은 행을 늘리지 않고 최신 발표로 갱신합니다.
- FRED가 결측을 뜻하는 `.`을 보내면 정규화하지 않습니다. 원본 응답에는 그대로 남습니다.
- 원본 INSERT와 정규화 UPSERT는 하나의 트랜잭션입니다. 커밋과 롤백은 DAG가 결정합니다.
- `FRED_API_KEY`가 없거나 HTTP 400·401·403·404면 재시도하지 않고 즉시 실패합니다. 429는 `Retry-After`를 로그에 남기고 재시도합니다.

### 국내 시장금리 수집 DAG

[airflow/dags/ecos_market_rate_daily.py](../airflow/dags/ecos_market_rate_daily.py)는 한국은행 ECOS의 통계표 `1.3.2.1. 시장금리(일별)`(817Y002)에서 국고채 2·3·10·30년과 CD 91일을 한국 시간 화~토 08:00(UTC 월~금 23:00)에 수집합니다. 미국 국채와 같은 `indicator_observation` 테이블에 쌓이고 `provider`로 갈립니다.

구간 계산, 태스크 매핑, 트랜잭션 경계는 미국 국채 DAG와 같습니다. 제공처 성질이 달라 아래가 다릅니다.

- 저장하는 `series_id`는 `KTB10Y`처럼 읽을 수 있는 ID입니다. ECOS 통계표 코드와 항목코드(`817Y002`, `010210000`)는 `MarketRateSeries` Enum이 들고 있다가 요청 URL에만 쓰고 `source_record.metadata`에 남깁니다. 숫자 코드를 그대로 저장하면 DB와 대시보드에서 무슨 값인지 읽을 수 없습니다.
- 조회 구간 밖의 날짜가 딸려 오지 않습니다. 되돌아본 만큼이 그대로 조회 구간이라 백필이 요청 범위를 넘지 않습니다. FRED는 넘칩니다.
- 휴장일은 행 자체가 없습니다. 구간 전체가 휴장이면 `INFO-200`이 오고, 이건 실패가 아니라 관측값 0건입니다. 그래도 `source_record`는 남겨 조회한 구간과 아직 조회하지 않은 구간을 구분합니다.
- `INFO-100`(인증키 무효)과 `ERROR-1xx~4xx`(요청 인자 문제)는 즉시 실패합니다. 그 밖의 `RESULT` 코드는 제공처 쪽 오류로 보고 재시도합니다. 실제 응답으로 확인한 코드는 `INFO-100`과 `INFO-200`뿐이라 모르는 코드는 재시도 쪽에 둡니다.
- 관측일 기준은 국내 영업일입니다. 인증키는 `compose/local/airflow/.env`의 `ECOS_API_KEY`로 주입하며, ECOS는 이 키를 질의 문자열이 아니라 URL 경로에 받습니다.

### 일본 국채 수집 DAG

[airflow/dags/mof_jgb_daily.py](../airflow/dags/mof_jgb_daily.py)는 일본 재무성 국채금리정보 CSV에서 JGB 2·5·10·20·30·40년을 한국 시간 화~토 08:20(UTC 월~금 23:20)에 수집합니다. 미국·국내 금리와 같은 `indicator_observation` 테이블에 쌓이고 `provider = 'mof'`로 갈립니다. 조회 구간 계산과 트랜잭션 경계는 앞의 두 DAG와 같고, 제공처 성질이 달라 아래가 다릅니다.

- **태스크가 하나입니다.** 파일 하나가 곡선 전체를 담고 있어 시계열마다 나눠 요청할 것이 없습니다. `source_record`도 시계열이 아니라 파일 단위로 남고 `source_key`가 파일 이름입니다.
- **파일이 둘로 나뉘고 겹치지 않습니다.** `jgbcm.csv`는 이번 달치만 담고 매달 1일에 비워지며, `data/jgbcm_all.csv`는 1974-09-24부터 지난달 말까지입니다. 어느 한쪽도 최근 며칠과 과거를 함께 담지 못하므로 구간이 달 경계를 넘으면 둘 다 받습니다. `fetch_curves`가 이번 달 파일의 첫 날짜를 보고 정합니다. 이 판단이 없으면 매달 초 며칠 동안 되돌아본 구간이 조용히 사라집니다.
- **인증이 없습니다.** API 키도 등록도 없어 환경 변수는 `AIRFLOW_CONN_FINANCE` 하나면 됩니다. URL에 비밀이 없으므로 예외 메시지와 로그에 URL을 그대로 남깁니다. 대신 기본 `Python-urllib/3.x`가 막히는 경우가 있어 User-Agent를 명시합니다.
- **인코딩이 CP932이고 날짜가 和暦입니다.** `R8.8.3`은 令和8年8月3日, 즉 2026-08-03입니다. 모르는 연호 글자는 실패시킵니다. 조용히 엉뚱한 연도로 저장되는 것보다 멈추는 편이 낫습니다.
- **헤더 열여섯 칸을 전부 대조합니다.** 재무성 CSV는 1~40년 열다섯 개를 주지만 실제 입찰 발행되는 연한만 저장합니다. 저장 대상만 확인하면 재무성이 열을 추가했을 때 값이 옆 칸으로 밀린 것을 못 잡습니다.
- **`payload`는 비웁니다.** 원본이 CSV라 jsonb 컬럼에 들어가지 않고 과거 전체 파일은 1MB가 넘습니다. 어느 파일이 어느 구간을 담고 있었는지는 `metadata`가 남깁니다.
- 아직 발행되지 않은 만기는 `-`로 옵니다. 1974년 구간에는 2년과 5년만 값이 있습니다. 결측이지 오류가 아니므로 건너뜁니다.
- 관측일 기준은 일본 영업일입니다. 일본(JST)과 한국(KST)은 offset이 같아 날짜 경계가 어긋나지 않습니다.

전 구간(1974-09-24 ~ 현재)을 넣으면 관측값이 6만 행쯤 됩니다. 한 트랜잭션이 커지므로 5년 단위로 잘라 `source_file`, `observation_start`, `observation_end`를 직접 넘깁니다.

```powershell
airflow dags trigger mof_jgb_daily --conf '{\"source_file\": \"all\", \"observation_start\": \"2020-01-01\", \"observation_end\": \"2024-12-31\"}'
```

### 영국 국채 수집 DAG

[airflow/dags/boe_gilt_daily.py](../airflow/dags/boe_gilt_daily.py)는 잉글랜드은행 IADB에서 gilt 5·10·20년 명목 par yield를 한국 시간 화~토 08:40(UTC 월~금 23:40)에 수집합니다. 앞의 DAG들과 같은 `indicator_observation` 테이블에 쌓이고 `provider = 'boe'`로 갈립니다. 구간 계산과 트랜잭션 경계는 같고, 제공처 성질이 달라 아래가 다릅니다.

- **태스크가 하나입니다.** IADB가 `SeriesCodes`에 코드를 여러 개 받아 한 응답에 담아 주므로 시계열마다 나눠 요청할 것이 없습니다. `source_record`도 시계열이 아니라 조회 단위로 남고 `source_key`가 `gilt_nominal_par_yields`입니다.
- **만기가 셋뿐입니다.** IADB의 명목 par yield 노드가 일별로 고시하는 만기는 5·10·20년입니다(`IUDSNPY`, `IUDMNPY`, `IUDLNPY`). 제로쿠폰 노드도 같은 셋입니다. 0.5~40년 전 구간을 담은 일별 수익률 곡선은 BoE가 따로 내지만 형식이 xlsx라 Airflow 이미지의 의존성으로는 읽을 수 없습니다. 그래서 이 나라만 2년물이 없고 장단기 금리차도 20년-5년으로 봅니다.
- **값이 없는 구간과 잘못된 코드를 응답만으로 가를 수 없습니다.** 요청 구간에 데이터가 한 행도 없으면 CSV가 아니라 HTTP 200에 HTML 오류 페이지가 오고, 존재하지 않는 코드를 물었을 때도 같은 페이지가 옵니다. 그래서 수집기가 조회 구간보다 `FETCH_PADDING_DAYS`(14일)만큼 앞에서부터 받아 영업일이 반드시 들어가게 합니다. 구간 밖의 행은 저장 전에 버리므로 저장 결과는 달라지지 않습니다. 패딩을 붙이고도 오류 페이지가 오면 코드나 구간 자체가 틀린 것이라 즉시 실패합니다.
- **인증이 없습니다.** 다만 기본 `Python-urllib/3.x`로 요청하면 `Access Denied`가 오므로 User-Agent를 명시합니다. 인증이 아니라 차단 회피이므로 값 자체에 의미는 없고, URL에 비밀이 없어 예외 메시지와 로그에 URL을 그대로 남깁니다.
- **날짜가 `03 Aug 2026` 꼴입니다.** 달 이름을 `strptime`의 `%b`에 맡기지 않고 표를 직접 둡니다. `%b`는 실행 환경의 `LC_TIME`을 타므로 컨테이너 로케일이 바뀌면 조용히 실패합니다.
- 관측일 기준은 영국 영업일입니다. 주말과 영국 공휴일(bank holiday)에는 행이 없습니다.

### 유로 지역 국채 수집 DAG

[airflow/dags/ecb_yield_curve_daily.py](../airflow/dags/ecb_yield_curve_daily.py)는 ECB Data Portal의 SDMX API에서 유로 지역 국채 수익률 곡선 3개월·6개월·1·2·3·5·7·10·15·20·30년을 한국 시간 화~토 08:50(UTC 월~금 23:50)에 수집합니다. `provider = 'ecb'`로 갈립니다.

- **나라가 아니라 통화권입니다.** 유로 지역 전체의 AAA 등급 국채 스팟 곡선 하나이고 독일·프랑스 같은 개별 회원국 곡선이 아닙니다. ECB가 Svensson 모형으로 추정해 고시하며 `indicator_series.country`에 통화권 코드 `XM`이 들어갑니다. `country_name`은 `유로 지역`입니다.
- **태스크가 하나입니다.** SDMX 키의 마지막 차원에 `+`를 넣어 만기를 한꺼번에 물을 수 있습니다. `source_record`의 `source_key`는 키 접두사 `YC.B.U2.EUR.4F.G_N_A.SV_C_YM`입니다.
- **값이 없는 구간과 잘못된 키가 갈립니다.** 구간에 데이터가 없으면 HTTP 200에 빈 본문(헤더 줄조차 없음)이 오고, 없는 키를 물으면 HTTP 404가 옵니다. 앞은 휴장이라 관측값 0건으로 저장하고 `source_record`는 남기며, 뒤는 설정 오류라 즉시 실패합니다. 그래서 영국과 달리 구간에 패딩을 붙이지 않습니다.
- **`KEY` 칸을 매 행 대조합니다.** `G_N_C`(전체 발행자) 곡선이 섞여 오면 같은 만기에 값이 두 개가 됩니다. 우리가 물어본 키와 다르면 실패시킵니다.
- **`TIME_PERIOD`가 달력 하루인지 먼저 봅니다.** `date.fromisoformat`은 `2026-W32` 같은 ISO 주 표기도 받아 그 주의 월요일로 바꿉니다. 주간·월간 빈도의 값이 섞이면 조용히 엉뚱한 날짜로 저장됩니다.
- 관측일 기준은 유로 지역 영업일(TARGET 결제일)입니다. 곡선은 유럽 시간 정오 무렵에 갱신되므로 최근 1~2 영업일이 비어 있는 것은 정상이고, 되돌아보는 구간이 다음 run에서 채웁니다. 곡선은 2004-09-06부터 고시됩니다.

## 문서 수집과 LLM 평가

시세와 금리는 값이지만 뉴스와 공식 발표는 글입니다. 글을 시세와 같은 좌표계에 올리는 것이 이 두 DAG의 일입니다.

- [airflow/dags/document_ingestion_hourly.py](../airflow/dags/document_ingestion_hourly.py)가 매시 05분에 공식기관·언론 피드에서 문서를 발견해 `document`에 정규화합니다.
- [airflow/dags/document_body_hourly.py](../airflow/dags/document_body_hourly.py)가 매시 15분에 `body_status`가 비어 있는 문서의 원문을 받아 본문을 채우고, 첨부 파일을 내려받아 `document_attachment`에 경로를 남기며, 기사가 영상이면 그 링크를 남깁니다. **이 DAG은 첨부 저장소를 요구하고 없으면 즉시 실패합니다** — `FILE_STORE_S3_BUCKET`이 있으면 S3(운영), 없으면 `/opt/airflow/files` 마운트(로컬 compose). 고르는 곳은 `dag_common.file_store`입니다.
- [airflow/dags/document_attachment_parse_hourly.py](../airflow/dags/document_attachment_parse_hourly.py)가 매시 20분에 받아 둔 첨부 PDF에서 텍스트와 표를 뽑아 `document_attachment`의 `extracted_text`를 채웁니다. 외부 호출은 없습니다. 같은 첨부 저장소를 요구하고, **Airflow pool `pdf_parse`(슬롯 1)가 있어야 합니다.** pool은 코드로 생기지 않으며(UI 또는 `airflow pools set pdf_parse 1 "첨부 PDF 파싱"`), 없으면 태스크가 scheduled에 멈춘 채 스케줄러 경고만 남고 실패도 경보도 없습니다. 운영에는 있습니다(2026-09-01 확인).
- [airflow/dags/document_assessment_hourly.py](../airflow/dags/document_assessment_hourly.py)가 매시 25분에 아직 평가하지 않은 문서를 LLM에 보내 종목·지표 태그, 방향, 0~8점 점수와 근거를 받아 `document`, `document_instrument`, `document_indicator`에 저장합니다.

**평가는 제목과 요약만 봅니다.** 본문을 채우기 시작한 뒤에도 그렇습니다(2026-08-30 결정). 본문의 소비자는 평가가 아니라 검색이고, `content_hash`도 제목과 요약만 보므로 본문이 바뀌어도 재평가가 돌지 않습니다.

**문서를 버리지 않습니다.** 승인·보류 같은 상태 머신을 두면 나중에 기준을 바꿀 때 이미 버린 문서를 되돌릴 수 없습니다. 전부 저장하고 점수만 남긴 뒤, 리포트를 만들 때 상위 몇 개를 고릅니다. 평가에 실패한 문서는 `assessed_at`이 `NULL`로 남아 다음 정시 실행이 다시 집습니다.

태그 테이블(`document_instrument`, `document_indicator`)은 마스터로 **외래키를 걸지 않습니다.** `indicator_observation`이 `indicator_series`를 참조하지 않는 것과 같은 이유입니다. 마스터에 없는 값이 오면 태깅 전체가 죽는 대신 그 태그만 빠져야 합니다. LLM에게는 후보 목록을 프롬프트로 주고, 목록 밖의 값은 저장 전에 버립니다.

흐름도는 [docs/analysis/document-assessment-workflow.md](analysis/document-assessment-workflow.md)에 있습니다.

### LLM 계층은 세 층으로 나뉩니다

층마다 맡는 것이 다르고 겹치지 않습니다. 기준 구현은 [airflow/modules/llm.py](../airflow/modules/llm.py)와 [airflow/modules/assessment.py](../airflow/modules/assessment.py)입니다.

- **모델 호출은 LangChain입니다.** `BaseChatModel`(`ChatOpenAI`·`ChatXAI`)을 쓰고 HTTP를 직접 치지 않습니다. 요청·응답을 손으로 조립하면 추적이 끊기고 툴 호출 왕복을 직접 짜야 합니다.
- **흐름 제어는 LangGraph입니다.** 재시도, 교정 재요청, 문서별 팬아웃(`Send`)을 `StateGraph`의 노드와 엣지로 표현합니다. 노드 이름이 그대로 트레이스에 남아 어디서 몇 번 불렀는지 보이는 것이 이 규칙의 목적입니다.
- **데이터 모양은 Pydantic입니다.** 설정, 모델 응답, 노드가 주고받는 결과를 `BaseModel`로 선언하고, 응답 스키마는 그 모델에서 뽑아 `response_format`으로 강제합니다. 강제를 지원하지 않는 제공처를 위해 스키마 없이 한 번 더 부르는 경로와 검증을 그대로 남겨 둡니다.

**어떤 모델을 쓸지는 코드가 정합니다.** `llm.py`의 `openai_model()`·`briefing_model(conv_id)`·`kospi_model(conv_id)`가 LangChain 문법 그대로 모델을 만들고, 바꿀 때 그 함수를 고칩니다. 지금 문서 평가·이벤트 추출·급변 원인 분석은 `ChatOpenAI`로 `gpt-5.6-luna`를, 코스피 전망·관찰과 브리핑 선별은 `ChatXAI`로 `grok-4.6`을 부릅니다. `base_url`과 모델명을 환경변수로 빼서 제공처를 갈아 끼우지 않습니다. LangChain은 제공처마다 클래스와 인자가 달라 문자열 설정 몇 개로 흉내 내면 어느 쪽도 제대로 못 씁니다. **환경에서 오는 것은 API 키뿐이고 그것도 우리가 읽지 않습니다.** LangChain 클래스가 자기 이름(`OPENAI_API_KEY`·`XAI_API_KEY`)으로 스스로 읽습니다. 키를 우리 설정 객체에 담으면 로그와 예외에 실릴 자리만 늘어납니다.

**재시도는 Airflow가 합니다.** 모델 클라이언트는 `max_retries=0`으로 만듭니다. SDK가 먼저 재시도하면 태스크 타임아웃 안에서 몇 번을 불렀는지 로그와 트레이스가 어긋납니다. 체크포인터도 붙이지 않습니다. 재실행 단위는 Airflow 태스크입니다.

### 추적

`LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`를 환경에 주면 켜집니다. 코드에는 추적 호출이 없습니다. 비워 두면 아무것도 보내지 않고 호출 경로도 그대로입니다.

**켜면 프롬프트 전문과 문서 본문이 LangSmith로 나갑니다.** 저장 위치가 문제가 되면 `LANGSMITH_ENDPOINT`로 다른 인스턴스를 가리킵니다.

## 배포

운영은 **k3s 클러스터**입니다(2026-11-15부터, 그 전에는 Synology NAS의 Docker compose).
클러스터 구성은 별도 저장소 [6691a/homelab](https://github.com/6691a/homelab)이 코드로 갖고 있고
Flux가 배포합니다. 이 저장소는 **이미지를 만드는 데까지**를 맡습니다.

```mermaid
flowchart LR
  push["main에 push"] --> ga["GitHub Actions<br/>.github/workflows/images.yaml"]
  ga --> ghcr["GHCR<br/>main-&lt;UTC 시각&gt;-&lt;SHA&gt;"]
  ghcr --> flux["homelab Flux<br/>image automation"]
  flux --> k3s["k3s 배포"]
```

| 배포 단위 | k3s 리소스 (homelab) | 이미지 | 노드 |
| --- | --- | --- | --- |
| Airflow | HelmRelease `airflow/airflow` (공식 차트, `apps/airflow/airflow.yaml`) | `ghcr.io/6691a/finance-airflow` | k3s-master |
| KIS 실시간 수집기 | Deployment `finance/kis-realtime` (`apps/finance/kis-realtime.yaml`) | `ghcr.io/6691a/finance-kis-realtime` | k3s-master |
| 조회 API | 아직 배포하지 않음 | — | — |

**배포 순서는 `main`에 push하는 것이 전부입니다.** `airflow/`·`apps/`·`compose/prod/`가 바뀌면 CI가 이미지를
올리고, homelab의 Flux가 5분 안에 새 태그를 받아 homelab 저장소에 커밋한 뒤 배포합니다(빌드 포함 수 분).
배포된 것은 언제나 커밋 하나이고, 되돌리기는 revert 커밋을 push하는 것입니다.

| 바뀐 것 | 반영 |
| --- | --- |
| `airflow/dags`·`modules`·`sql` 등 | 새 이미지로 Airflow Pod이 교체됩니다 |
| `apps/` | 새 이미지로 kis-realtime이 재시작됩니다(`Recreate`: WebSocket 세션이 둘 뜨지 않게) |
| Dockerfile·requirements | 같은 경로로 이미지에 들어갑니다. 따로 할 일이 없습니다 |
| Airflow 설정(airflow.cfg 값, 동시 실행 수 등) | homelab `apps/airflow/airflow.yaml`의 `config:`. 이 저장소의 `airflow/config/airflow.cfg`는 운영에서 쓰지 않습니다 |
| 비밀값(API 키, Sentry DSN, KIS 키, DB 비밀번호) | homelab `secrets/airflow.env`, `secrets/finance-config.yaml`(Git 제외) → Ansible이 Secret으로 넣습니다 |

### 운영 환경에서 달라진 것

- **설정 파일의 자리.** Airflow 환경변수는 Secret `airflow/airflow-env`(옛 `compose/prod/airflow/.env`의 키 그대로),
  realtime의 `config.yaml`은 Secret `finance/finance-config`가 `/app/config.yaml`로 마운트됩니다.
  키 구성은 여전히 각 `.env.sample`과 `config.yaml.sample`이 기준입니다.
- **DB 주소.** 클러스터 안에서는 `postgres.database.svc.cluster.local:5432`, 개발 PC에서는 tailnet으로
  `100.82.170.74:5432`입니다. DAG가 쓰는 Airflow Connection `finance`도 클러스터 안 주소를 가리킵니다.
  DB는 tailnet과 클러스터 안에서만 열립니다(집 LAN에서도 닫힘).
- **Celery broker.** Redis 대신 Valkey(`valkey.database.svc.cluster.local:6379/15`)입니다.
- **첨부 파일.** homelab RustFS(S3)의 버킷 `finance`입니다. 키는 `document_attachment.storage_path` 그대로이고,
  접속 정보는 `FILE_STORE_S3_ENDPOINT`·`FILE_STORE_S3_BUCKET`·`FILE_STORE_S3_ACCESS_KEY_ID`·`FILE_STORE_S3_SECRET_ACCESS_KEY`
  (Secret `airflow/airflow-file-store`)입니다. 2026-12-13에 NAS NFS(`K3S/airflow-files`)에서 같은 키로 옮겼습니다.
- **로그.** 태스크 로그는 homelab RustFS(S3)의 `s3://airflow-logs/finance/`입니다(`remote_logging`, Connection `rustfs_logs`).
  버킷 수명 주기 규칙이 6개월(180일) 지난 것을 지웁니다. 2026-12-13에 NAS NFS(`K3S/airflow-logs`)에서 옮겼고 NFS 볼륨은 이제 없습니다.
- **Airflow UI.** https://airflow.playhub.kr(tailnet 전용), 로그인은 Airflow 계정입니다(SSO는 2026-12-13에 걷어냄).
- **마이그레이션.** 운영 DB에 적용할 때는 개발 PC(tailnet)의 `config.yaml`에서 migration이 켜진 alias의 `url`을
  `100.82.170.74:5432`(운영 계정)로 두고 평소처럼 `just migrate upgrade head`를 실행합니다.

### 남아 있는 compose 파일

`compose/prod/`의 **Dockerfile 둘은 CI가 쓰는 운영 이미지 정의**입니다. 같은 폴더의 `docker-compose.yaml`들과
`justfile`의 `deploy-*`·`build-*` 레시피는 NAS 시절 것으로 운영에서 쓰지 않습니다. 로컬 개발은 `compose/local/`입니다.

### 이미지 빌드 (GitHub Actions → GHCR)

k3s로 옮기면서(2026-11-14) 운영 이미지는 **코드를 굽고 CI가 빌드합니다.** `main`에 `airflow/`·`apps/`·`compose/prod/`가 바뀌어 들어오면 [`.github/workflows/images.yaml`](../.github/workflows/images.yaml)이 두 이미지를 GHCR에 올립니다.

| 이미지 | Dockerfile | 굽는 코드 |
| --- | --- | --- |
| `ghcr.io/6691a/finance-airflow` | `compose/prod/airflow/Dockerfile` | `airflow/{dags,modules,sql,plugins,utility}` → `/opt/airflow/...` |
| `ghcr.io/6691a/finance-kis-realtime` | `compose/prod/Dockerfile` | `apps/` → `/app/apps` |

태그는 `main-<UTC 시각>-<짧은 SHA>`이고, homelab 저장소의 Flux image automation이 가장 새 태그를 골라 k3s에 배포합니다. 그래서 배포된 것은 언제나 커밋 하나이고, 되돌리기는 이전 태그로 돌리는 것입니다. 비밀값(`config.yaml`, Airflow `.env`)과 데이터(`airflow/files`, `logs`)는 이미지에 넣지 않습니다 — k3s에서 Secret과 볼륨으로 붙습니다.

두 Dockerfile의 빌드 컨텍스트는 저장소 루트이고 [.dockerignore](../.dockerignore) 화이트리스트가 넣을 것을 고릅니다. compose로 돌릴 때는 같은 경로의 bind-mount가 구운 코드 위에 덮입니다.

### Neo4j (코스피 관계·메모의 원본)

**이 저장소에는 없습니다.** homelab 저장소의 `apps/database/neo4j.yaml`(StatefulSet, `neo4j:5.26.29-community`)이고
Airflow에는 homelab이 `NEO4J_URI=bolt://neo4j.database.svc.cluster.local:7687`을 넣습니다.
`NEO4J_USER`·`NEO4J_PASSWORD`는 Secret `airflow/airflow-env`(옛 Airflow `.env`의 값)입니다.

**여기가 코스피 관계와 메모의 원본입니다.** 투영이 아니라 원본이라 Postgres에 같은 값이
없습니다 — 지우면 되살릴 데가 없습니다. `kospi_review_daily`만 씁니다.

Airflow 환경에 셋이 있어야 합니다. **없으면 `kospi_review_daily`가 죽습니다** — 관계를
쓸 자리가 없으면 그 실행은 할 일이 없습니다(`NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`).

드라이버는 `compose/prod/airflow/requirements.txt`로 이미지에 들어갑니다.

과거 날짜의 관찰을 채우려면 `kospi_review_daily`를 날짜별로 트리거합니다. `notify=false`가
Slack 발송만 건너뜁니다 — 운영 채널을 도배하지 않으려는 자리입니다.

```bash
airflow dags trigger kospi_review_daily \
  --run-id obs_2026-08-24 --conf '{"run_date": "2026-08-24", "notify": false}'
```

**`run-id`에 `backfill__`을 쓰지 않습니다.** Airflow 3이 실제 backfill 실행용으로 예약해
둔 접두어라 거절됩니다(`scheduled__`·`manual__`·`asset_triggered__`도 같습니다).

관찰 엣지는 `MERGE`라 같은 날짜를 몇 번 돌려도 같은 그래프입니다. **메모는 `CREATE`라
중복됩니다** — 실패한 실행이 그래프까지 쓴 뒤 죽었으면 그 날짜의 메모를 지우고 다시
돌립니다.

브라우저는 tailnet에서 `http://100.82.170.74:7474`이고, Connect URL은 **`bolt://100.82.170.74:7687`**입니다.
`neo4j://`는 서버가 자기 주소를 클러스터 내부 주소로 알려 줘서 실패합니다.

**NAS compose 시절 기동에서 밟은 덫 셋**(2026-08-30, 전부 안 뜨거나 조용히 인증만 실패하는 모양입니다). k3s에서는 UID 7474로 띄우고 `enableServiceLinks: false`를 둡니다(Service 이름 `neo4j` 때문에 주입되는 `NEO4J_PORT_*` env를 이미지가 설정으로 읽어 죽는다).

- **`/data` 소유권.** neo4j 이미지는 `USER neo4j`(uid 7474)로 **비root 시작**입니다.
  postgres·redis는 root로 시작해 스스로 `chown` 하고 권한을 내리므로 같은 바인드 마운트에서
  문제가 없습니다. neo4j는 그 단계가 없어 `AccessDeniedException: .../auth.ini.tmp`로
  죽습니다. 호스트 폴더 소유를 맞추거나(`user:` + `chown`) named volume을 씁니다.
- **헬스체크의 `$`.** compose가 `${NEO4J_PWD}`를 문자열로 치환한 뒤 **컨테이너 셸이 다시
  해석합니다.** 비밀번호에 `$$`가 있으면 셸이 자기 PID로 바꿔 조용히 틀린 비밀번호를 보냅니다.
  작은따옴표로 감싸야 합니다.
- **`NEO4J_AUTH`는 첫 기동에만 먹습니다.** `/data`가 비어 있지 않으면 무시됩니다. 비밀번호를
  바꾸려면 볼륨을 비우고 다시 올립니다.

**이 데이터는 백업 대상이 아닙니다.** Postgres가 원본이고 Neo4j는 파생물이라, 날아가면
`sync_only` 한 번으로 다시 섭니다(2026-08-30 실측: 두 주 51경로가 몇 초).

## 관측 (Sentry)

Sentry 프로젝트는 둘입니다. Airflow는 Secret `airflow-env`(homelab `secrets/airflow.env`)의 `AIRFLOW__SENTRY__*`로, realtime은
`config.yaml`의 `sentry_*`로 붙습니다(`sentry_dsn`이 비면 전체 비활성).

realtime(`apps/realtime/main.py`)에서 켜 둔 것:

| 기능 | 동작 |
| --- | --- |
| 에러 이벤트 | 잡히지 않은 예외와 `logger.error` 이상. 샘플링은 `sentry_error_sample_rate` |
| 로그 | 표준 logging 자동 전달 — WARNING은 breadcrumb, INFO 이상은 Sentry Logs 탭(`enable_logs`) |
| 트레이싱 | `sentry_traces_sample_rate`. HTTP 트랜잭션이 없어 DB 스팬 위주 |
| 프로파일링 | `profile_lifecycle="trace"` — 트랜잭션이 있을 때만 돔 |

메트릭(`sentry_sdk.metrics`)은 아직 쓰지 않습니다. 처리 건수·지연·실패율처럼 측정할
가치가 생기는 지점은 개발 중에 후보로 제안받아 판단합니다(`.claude/CLAUDE.md`의
관측 규칙).

## graphify

저장소의 코드를 지식 그래프로 뽑아 `graphify-out/`에 둡니다. 에이전트가 파일을 훑는 대신 `graphify query "<질문>"`으로 필요한 부분만 받아 가는 용도입니다. 결과물은 Git에서 제외합니다.

```
uv tool install "graphifyy[sql, postgres, openai]"
graphify hook install
graphify install --project --platform codex
graphify install --project --platform claude
graphify extract . --code-only --force
```

코드를 고친 뒤에는 `graphify update .`로 그래프를 맞춥니다. AST만 다시 읽으므로 API 비용이 들지 않습니다.
