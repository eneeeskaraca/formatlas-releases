import os
from pathlib import Path

import pytest

# Test verileri ve geçici dosyalar projenin içinde kalır.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FORMATLAS_LANGUAGE", "tr")
temp_dir = Path(__file__).resolve().parents[1] / ".tmp"
temp_dir.mkdir(exist_ok=True)
os.environ["TEMP"] = str(temp_dir)
os.environ["TMP"] = str(temp_dir)


@pytest.fixture(autouse=True)
def _reset_language():
    from formatlas.i18n import set_language

    set_language("tr")
    yield
    set_language("tr")

