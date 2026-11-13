import json

from PIL import Image

from tests.media_agent_fakes import make_article, memory_session


def test_sixth_image_is_rejected_and_user_selection_is_stored(tmp_path):
    from services.media_agent.images import set_selected_images
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session)
    work, _created = open_for_article(session, article.id)
    images = []
    for index in range(6):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (120, 120), (index, 0, 0)).save(path)
        images.append({"local_path": str(path), "source_type": "article_image", "source_id": str(index)})
    try:
        set_selected_images(session, work, images)
    except ValueError as exc:
        assert "已满" in str(exc)
    else:
        raise AssertionError("expected full selection to fail")
    saved = set_selected_images(session, work, images[:2])
    assert len(saved) == 2
    assert work.image_selection == "user"
    assert len(json.loads(article.selected_images_json)) == 2


def test_tiny_image_does_not_mark_user_selection(tmp_path):
    from services.media_agent.images import set_selected_images
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session)
    work, _created = open_for_article(session, article.id)
    path = tmp_path / "tiny.png"
    Image.new("RGB", (10, 10), (1, 1, 1)).save(path)
    try:
        set_selected_images(session, work, [{"local_path": str(path), "source_type": "article_image", "source_id": "t"}])
    except ValueError as exc:
        assert "可渲染" in str(exc)
    else:
        raise AssertionError("expected tiny image to fail")
    assert work.image_selection == "auto"
