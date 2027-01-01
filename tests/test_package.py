"""What `uv build` makes: only the tool in the archives, and a page whose links work on PyPI."""

import re
import subprocess
import tarfile
import zipfile
from email import message_from_bytes
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
REPO = "https://github.com/norbertesekiel47/blamebox"
RAW = "https://raw.githubusercontent.com/norbertesekiel47/blamebox/main/"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dist")
    command = ["uv", "build", "--out-dir", str(out)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return out


def test_the_source_archive_holds_only_the_tool(built: Path) -> None:
    """A list of what may go in, so that a private file in the folder can never slip along."""
    with tarfile.open(next(built.glob("*.tar.gz"))) as archive:
        files = [Path(*Path(name).parts[1:]) for name in archive.getnames()]
    allowed = {"src", "README.md", "LICENSE", "pyproject.toml", "PKG-INFO", ".gitignore"}
    assert {path.parts[0] for path in files} <= allowed
    assert {path.parts[:2] for path in files if path.parts[0] == "src"} == {("src", "blamebox")}


def test_every_link_on_the_pypi_page_is_a_full_address(built: Path) -> None:
    with zipfile.ZipFile(next(built.glob("*.whl"))) as wheel:
        name = next(n for n in wheel.namelist() if n.endswith("/METADATA"))
        page = str(message_from_bytes(wheel.read(name)).get_payload())
    links = re.findall(r"\]\(([^)]+)\)", page)
    assert len(links) == len(re.findall(r"\]\(([^)]+)\)", (ROOT / "README.md").read_text()))
    assert [link for link in links if not link.startswith("https://")] == []
    assert f"]({RAW}docs/report.png)" in page
    files = [link.removeprefix(f"{REPO}/blob/main/") for link in links if "/blob/main/" in link]
    assert len(files) > 10
    assert [path for path in files if not (ROOT / path).exists()] == []
