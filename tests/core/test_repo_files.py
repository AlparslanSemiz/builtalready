"""Files of a repository in a GraphQL answer."""

from builtalready.core.texts import repo_files


def test_a_stored_line_that_could_be_a_path_counts_as_a_link():
    for path in ("packages/zod/README.md", "../README", "README.rst\n", "docs/Getting Started.md"):
        assert repo_files.looks_like_link(path)
    texts = ("", "# a/b", "A tool.", "A tool. It works", "a/b.md\nc/d.md", "[a](b.md)", "a/" * 9000)
    for text in texts:
        assert not repo_files.looks_like_link(text)


def test_only_an_error_that_is_no_answer_means_failed():
    def error(kind, *path):
        return [{"type": kind, "path": list(path)}]

    assert not repo_files.failed(None, "r0")
    assert not repo_files.failed(error("NOT_FOUND", "r0", "head", "f0"), "r0")
    assert repo_files.failed([{"path": ["r0", "f0"]}], "r0")
    assert not repo_files.failed(error("SERVICE_UNAVAILABLE", "r1", "head", "f0"), "r0")
    assert repo_files.failed([{"message": "Something went wrong"}], "r0")  # nobody knows where
