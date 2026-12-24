import json
from urllib.parse import urlencode

import pytest

from xhh_operator.article import semantic_html
from xhh_operator.web_draft import checked_blocks


def test_editor_rejects_publication_edit_and_mismatched_content():
    markup = "<p>draft</p>"
    blocks = [{"type": "html", "text": markup}]
    fields = dict(title="title", draft="1", link_tag="11", text=json.dumps(blocks))
    assert checked_blocks(urlencode(fields), "title", markup) == blocks
    for change in (
        {"draft": "0"},
        {"title": "other"},
        {"edit": "1"},
        {"link_id": "45"},
        {"link_tag": "28"},
        {"text": "[]"},
        {"text": json.dumps([{"type": "html", "text": "other"}])},
    ):
        with pytest.raises(ValueError):
            checked_blocks(urlencode({**fields, **change}), "title", markup)


def test_readback_accepts_bold_normalization_only():
    assert semantic_html("<strong>x</strong>") == semantic_html("<b>x</b>")
    assert semantic_html("<strong>x</strong>") != semantic_html("<b>y</b>")
    assert semantic_html("<strong>x</strong>") != semantic_html("<i>x</i>")
