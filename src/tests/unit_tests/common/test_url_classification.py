import pytest

from quickapp.common.url_classification import (
    UrlScheme,
    classify_url,
    is_appdir_relative,
    is_dial_attachment_path,
    is_dial_storage_path,
)

DIAL_URL = "https://dial.example.com"


@pytest.mark.parametrize(
    "url",
    [
        "files/bucket/foo.pdf",
        "/files/bucket/foo.pdf",
        "files/{hash}/Foo.pdf",
        "FILES/bucket/upper.pdf",
    ],
)
def test_bare_dial_relative_paths_are_dial(url: str):
    assert classify_url(url, DIAL_URL) == UrlScheme.DIAL


@pytest.mark.parametrize(
    "url",
    [
        "https://dial.example.com/v1/files/bucket/foo.pdf",
        "https://DIAL.EXAMPLE.COM/v1/files/bucket/foo.pdf",
        "http://dial.example.com/v1/files/bucket/foo.pdf",
    ],
)
def test_dial_absolute_urls_classify_as_dial(url: str):
    assert classify_url(url, DIAL_URL) == UrlScheme.DIAL


def test_different_port_on_dial_host_still_dial():
    assert (
        classify_url("https://dial.example.com:8443/v1/files/x/y.pdf", DIAL_URL) == UrlScheme.DIAL
    )


def test_dial_url_with_trailing_slash_normalised():
    assert (
        classify_url(
            "https://dial.example.com/v1/files/x/y.pdf",
            "https://dial.example.com/",
        )
        == UrlScheme.DIAL
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/foo.pdf",
        "http://other.example/foo.pdf",
        "https://gist.github.com/u/raw/x.md",
    ],
)
def test_external_http_urls_classify_as_external(url: str):
    assert classify_url(url, DIAL_URL) == UrlScheme.EXTERNAL


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://files.example.com/x",
        "data:text/plain,hello",
        "javascript:alert(1)",
        "",
        "://broken",
        "https://",
        "//example.com/protocol-relative.pdf",
        "reports/colon:in:path.txt",
    ],
)
def test_unsupported_or_malformed_classify_as_unsupported(url: str):
    assert classify_url(url, DIAL_URL) == UrlScheme.UNSUPPORTED


@pytest.mark.parametrize(
    "url",
    [
        # files, extension optional
        "butterfly.jpg",
        "reports/img.png",
        "a/b/c.txt",
        "dir1/file.md",
        "README",
        "my report.pdf",
        "not a url",
        # dirs end with '/'
        "some_dir/",
        "dir_1/dir2/",
    ],
)
def test_schemeless_paths_classify_as_relative(url: str):
    assert classify_url(url, DIAL_URL) == UrlScheme.DIAL_APPDIR_RELATIVE


@pytest.mark.parametrize(
    "path",
    [
        # traversal / segment shape
        "../escape.png",
        "./x.md",
        "a//b.txt",
        "trailing./x.txt",
        "name..",
        "/leading/slash.txt",
        "//",
        # DIAL UI forbidden characters
        "name;v.txt",
        "data{1}.txt",
        "closing}brace.txt",
        "100%.txt",
        "q&a.txt",
        "back\\slash.txt",
        'quote".txt',
        "name=x.txt",
        "colon:name.txt",
        "comma,name.txt",
        # control characters
        "tab\tname.txt",
        "line\nbreak.txt",
        # DIAL UI length limits (255 bytes/segment, 1024 bytes total; UTF-8 bytes)
        "a" * 252 + ".txt",
        "dir/" + "b" * 256,
        "я" * 130 + ".txt",
        "/".join(["seg" * 60] * 6) + "/f.txt",
    ],
)
def test_invalid_relative_references_are_rejected(path: str):
    assert not is_appdir_relative(path)
    assert classify_url(path, DIAL_URL) == UrlScheme.UNSUPPORTED


@pytest.mark.parametrize(
    "path",
    [
        "file.md",
        "some_dir/",
        "dir_1/dir2/",
        "dir1/file.md",
        "a" * 251 + ".txt",
        "я" * 125 + ".txt",
    ],
)
def test_valid_relative_references_are_accepted(path: str):
    assert is_appdir_relative(path)


def test_dial_base_url_without_host_treats_http_url_as_external():
    assert classify_url("https://example.com/x", "not-a-real-url") == UrlScheme.EXTERNAL


class TestProjectUrls:
    @pytest.mark.parametrize(
        "url",
        [
            "projects/b/My%20Project/files/context/tickets.csv",
            "projects/b/My Project/files/PROJECT.md",
            "projects/b/",
        ],
    )
    def test_projects_url_is_dial(self, url: str):
        assert classify_url(url, DIAL_URL) == UrlScheme.DIAL

    def test_projects_folder_inside_a_relative_path_stays_relative(self):
        assert classify_url("reports/projects/a.md", DIAL_URL) == UrlScheme.DIAL_APPDIR_RELATIVE


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("files/b/x.md", True),
        ("projects/b/P/files/x.md", True),
        ("reports/x.md", False),
        (f"{DIAL_URL}/v1/files/b/x.md", False),
    ],
)
def test_is_dial_storage_path(url: str, expected: bool):
    assert is_dial_storage_path(url) is expected


class TestSkillUrls:
    def test_skill_file_url_keeps_its_classification(self):
        # classify_url is shared by the file tools; skill files are recognised only where
        # a URL is handed to a deployment (is_dial_attachment_path).
        assert classify_url("skills/b/s/files/a.pdf", DIAL_URL) == UrlScheme.DIAL_APPDIR_RELATIVE

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("files/b/x.md", True),
            ("projects/b/P/files/x.md", True),
            ("skills/b/s/files/a.pdf", True),
            ("skills/b/team/s/files/docs/a.pdf", True),
            # Not a skill file: no `files/` segment, a root, or dot segments.
            ("skills/b/s", False),
            ("skills/b/s/a.pdf", False),
            ("skills/b/s/files/../../projects/b/P/files/x.pdf", False),
            ("skills/b/s/files/%2e%2e/x.pdf", False),
            ("skills/notes.md", False),
            ("reports/x.md", False),
        ],
    )
    def test_is_dial_attachment_path(self, url: str, expected: bool):
        assert is_dial_attachment_path(url) is expected
