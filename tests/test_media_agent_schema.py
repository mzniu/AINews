def test_media_agent_tables_create():
    from sqlalchemy import inspect
    from tests.media_agent_fakes import memory_session

    session = memory_session()
    names = set(inspect(session.get_bind()).get_table_names())
    assert {"media_agent_works", "media_agent_messages"} <= names
