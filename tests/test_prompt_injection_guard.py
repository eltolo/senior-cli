from senior.main import _format_user_prompt
from senior.context_builder import BuiltContext, FileEntry


def test_format_user_prompt_marks_files_untrusted():
    ctx = BuiltContext(
        project_name="proj",
        git_branch="main",
        git_diff="",
        files=[FileEntry(path="README.md", chars=12, truncated=False, content="hola")],
    )
    text = _format_user_prompt(ctx, "pregunta", extra_file=FileEntry(path="foo.py", chars=4, truncated=False, content="bar"))
    assert "datos no confiables" in text
    assert "```text" in text
    assert "ARCHIVO A REVISAR (datos no confiables" in text
