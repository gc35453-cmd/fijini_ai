from pathlib import Path


TESTS_DIR = Path(__file__).resolve().parent
THIS_FILE = Path(__file__).name
PROHIBITED_PATH_TOKENS = (
    "database/fijini.db",
    "database\\fijini.db",
)


def test_no_test_file_references_repository_db_path():
    offenders = []

    for test_file in TESTS_DIR.rglob("test_*.py"):
        if test_file.name == THIS_FILE:
            continue
        content = test_file.read_text(encoding="utf-8")
        for token in PROHIBITED_PATH_TOKENS:
            if token in content:
                offenders.append(f"{test_file.relative_to(TESTS_DIR.parent)} -> {token}")

    assert not offenders, (
        "Repository DB path is forbidden in tests. Offenders:\n"
        + "\n".join(offenders)
    )
