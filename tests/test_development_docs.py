from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_development_docs_keep_offline_scratch_and_evidence_classes_explicit() -> None:
    docs = (ROOT / "docs" / "DEVELOPMENT.md").read_text()

    assert (
        'TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state"'
        in docs
    )
    assert '--basetemp="$PWD/.test-state/pytest-base"' in docs
    assert "mocked/injected unit tests" in docs
    assert "real loopback HTTP" in docs
    assert "real local filesystem/process tests" in docs
    assert (
        "Installed-Hermes integration and live cloud evidence have not been run" in docs
    )
    assert "/tmp" in docs
