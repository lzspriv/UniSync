import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config_loader import load_category_config
from scraper import fetch_university_announcements
from source_health import check_source


_, labels, categories = load_category_config()


def read_html(key, html):
    with patch("scrapers.html_cards.create_request_session") as session:
        session.return_value.get.return_value = Mock(status_code=200, text=html)
        return check_source(categories[key], labels[key], fetch_university_announcements)


def test_gismee_extracts_title_from_cards_and_preserves_pin_rules():
    def card(name, day, pinned):
        status = '<span class="status-top">置頂</span>' if pinned else ""
        return f"""
        <li class="i-annc__item"><a href="/zh_tw/news/{name}-123" class="i-annc__item_inner">
          {status}<span class="i-annc__postdate">{day}</span><span>系所公告</span>
          <h4 class="i-annc__entry-title"><span class="i-annc__title">{name}</span></h4>
        </a></li>"""

    today = date.today()
    old = today - timedelta(days=30)
    html = '<ul class="i-annc__list">' + card("old", old, True) + card("new", today, True)
    result = read_html("gismee_news", html + card("other", old, False) + "</ul>")
    assert [i["title"] for i in result.items] == ["new", "other"]
    assert result.items[0]["date"] == today.isoformat()
    assert result.items[0]["url"] == "https://www.gismee.ntnu.edu.tw/zh_tw/news/new-123"


def test_undergraduate_feed_skips_masters_only_posts():
    def post(key, tags):
        links = "".join(f"<a>{tag}</a>" for tag in tags)
        return f"""
        <article class="post"><h2 class="blog-entry-title entry-title"><a href="/{key}">{key}</a></h2>
        <div class="meta-cat">{links}</div><div class="meta-date">2026-10-01</div></article>"""

    html = post("graduate", ["碩士班"]) + post("open", ["徵才公告"]) + post("both", ["學士班", "碩士班"])
    assert [i["title"] for i in read_html("bdppa_news", html).items] == ["open", "both"]
    assert len(read_html("gipa_news", html).items) == 3


def test_management_internship_uses_the_article_link_and_publication_date():
    result = read_html("mba_internship", """
        <div class="practice-list-box"><div class="practice-list">
          <div class="practice-list-text"><h3><a href="/experience">訪談</a></h3></div>
          <div class="practice-list-date">日期：2026-08-04</div></div></div>""")
    assert result.items[0]["url"] == "https://www.mba.ntnu.edu.tw/experience"
    assert result.items[0]["date"] == "2026-08-04"


@pytest.mark.parametrize(("key", "html"), [
    ("mest_speeches", """<div class="page-content">
        <p>There aren't any posts currently published in this category.</p></div>"""),
    ("tecs_act_curriculum", """<div id="ContentPlaceHolder1_SPAN_NEWS_LIST">
        <div class="rwd-thead"></div><div class="rwd-tbody"> </div></div>"""),
    ("mtc_activity", '<div class="sideright-content"><div id="nodata"></div></div>'),
])
def test_empty_marker_is_required(key, html):
    assert read_html(key, html).status == "expected_empty"
    assert read_html(key, "<main>Unknown page</main>").status == "parse_error"
