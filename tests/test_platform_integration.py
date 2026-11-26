"""Orrery leaves platform page links to the integration declared in its tree."""


def test_page_links_use_the_declared_platform_package(tmp_path):
    from orrery.platform import find_integration

    folder = tmp_path / "integrations" / "example"
    package = folder / "example_pages"
    package.mkdir(parents=True)
    (folder / "integration.toml").write_text('module = "example_pages"\n', encoding="utf-8")
    (package / "__init__.py").write_text("from .pages import page_url\n", encoding="utf-8")
    (package / "pages.py").write_text(
        'def page_url(kind, **values):\n    return f"https://example.test/{kind}/{values[\'organization\']}"\n',
        encoding="utf-8",
    )

    integration = find_integration(tmp_path)
    assert integration.page_url("organization", organization="alpha") == "https://example.test/organization/alpha"
    assert find_integration(tmp_path / "plain-copy") is None
