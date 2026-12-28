"""Tests for the pure HTML helpers of the DeepSeek client."""

from app.worker.deepseek import html_to_text


def test_html_to_text_keeps_markdown_blocks() -> None:
    html = (
        '<div class="ds-markdown">'
        "<h1>Titre principal</h1>"
        "<p>Un <strong>article</strong> très utile.</p>"
        "<ul><li>Premier point</li><li>Deuxième point</li></ul>"
        '<pre><code>print("bonjour")\nprint("monde")</code></pre>'
        "<blockquote>À retenir</blockquote>"
        "<table><tr><th>Outil</th><th>Prix</th></tr>"
        "<tr><td>A</td><td>10 €</td></tr></table>"
        "</div>"
    )

    text = html_to_text(html)

    assert "# Titre principal" in text
    assert "Un article très utile." in text
    assert "- Premier point" in text
    assert "- Deuxième point" in text
    assert '```\nprint("bonjour")\nprint("monde")\n```' in text
    assert "> À retenir" in text
    assert "Outil | Prix" in text
    assert "A | 10 €" in text


def test_html_to_text_falls_back_to_plain_text() -> None:
    text = html_to_text("<div><span>Une réponse</span> simple</div>")

    assert text == "Une réponse simple"


def test_html_to_text_handles_empty_markup() -> None:
    assert html_to_text("") == ""
