import os
import subprocess
from pathlib import Path

TEST_DB = os.environ.get("MA_TEST_DB", "my_accountant_test")  # another name lets two runs go side by side
os.environ["MA_DATABASE_URL"] = f"postgresql+psycopg://myacc_app:myacc_app@localhost:5432/{TEST_DB}"
os.environ["MA_DATABASE_ADMIN_URL"] = f"postgresql+psycopg://myacc_owner:myacc_owner@localhost:5432/{TEST_DB}"
os.environ["MA_STORAGE_DIR"] = str(Path(__file__).parent / ".storage")
os.environ["MA_JOBS_EAGER"] = "true"

import pytest  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def database():
    url = os.environ.get("PG_SUPER_URL")
    psql = f'psql "{url}/postgres"' if url else "sudo -u postgres psql"
    subprocess.run(f'{psql} -q -c "DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"', shell=True, check=True, capture_output=True)
    subprocess.run([str(BACKEND / "scripts" / "create_db.sh"), TEST_DB], check=True, capture_output=True)
    subprocess.run(["alembic", "upgrade", "head"], cwd=BACKEND, check=True, capture_output=True, env=os.environ)
    subprocess.run(["python3", "scripts/seed.py", "--demo"], cwd=BACKEND, check=True, capture_output=True, env=os.environ)
    yield
