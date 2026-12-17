from pathlib import Path

import nbformat
from markdown_it import MarkdownIt

project = "A-LiME"
extensions = ["myst_parser", "sphinx_external_toc", "sphinxcontrib.mermaid"]
external_toc_path = "_toc.yml"
myst_heading_anchors = 4
myst_fence_as_directive = ["mermaid"]
html_theme = "sphinx_book_theme"
html_title = project
html_baseurl = "https://ie2lab.github.io/A-LiME/"
html_logo = "img/a-lime-logo.png"
html_favicon = "img/favicon.ico"
html_static_path = ["_static"]
html_js_files = [("downloads.js", {"defer": "defer"})]
html_sourcelink_suffix = ""
html_theme_options = {
    "home_page_in_toc": True,
    "repository_url": "https://github.com/IE2Lab/A-LiME",
    "repository_branch": "main",
    "path_to_docs": "docs",
    "use_edit_page_button": True,
}
mermaid_version = "11.12.0"


def add_notebook_download(app, pagename, templatename, context, doctree):
    """Offer each Markdown article as a notebook in the theme's download menu."""
    source = Path(app.env.doc2path(pagename))
    if doctree is None or source.suffix != ".md":
        return

    markdown = source.read_text(encoding="utf-8")
    lines = markdown.splitlines(keepends=True)
    # Keep examples (including shell commands and partial snippets) as written.
    # Split at section headings so readers can edit or insert cells in Jupyter.
    starts = [0]
    for token in MarkdownIt().parse(markdown):
        if token.type == "heading_open" and token.level == 0 and token.tag == "h2":
            if token.map[0] > 0:
                starts.append(token.map[0])
    cells = [
        nbformat.v4.new_markdown_cell("".join(lines[start:end]).strip())
        for start, end in zip(starts, starts[1:] + [len(lines)])
    ]
    filename = pagename + ".ipynb"
    output = Path(app.outdir, "_sources", filename)
    output.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nbformat.v4.new_notebook(cells=cells), output)
    context["ipynb_source"] = filename


def track_dashboard_dependency(app, doctree):
    """Rebuild dashboard pages when their iframe content changes."""
    dashboards = {
        "corpus-growth/index": "_static/corpus-growth/index.html",
        "corpus-summary/index": "_static/corpus-stats/index.html",
    }
    snapshot = dashboards.get(app.env.docname)
    if snapshot:
        app.env.note_dependency(snapshot)


def setup(app):
    app.connect("html-page-context", add_notebook_download, priority=499)
    app.connect("doctree-read", track_dashboard_dependency)
