"""The coalesce transform resolves function names through the allowlist."""
import pandas as pd
import pytest

from querysource.types.dt import transforms


def test_coalesce_ignores_names_outside_the_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """A module global named in the request is not called."""
    called = []
    monkeypatch.setattr(transforms, "not_allowed", lambda: called.append(1), raising=False)
    df = pd.DataFrame({"a": [None, "x"]})
    result = transforms.coalesce(df, "a", match=["not_allowed"])
    assert not called
    assert result["a"].isna().tolist() == [True, False]
