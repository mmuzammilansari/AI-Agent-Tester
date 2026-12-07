from agent_tester import db


def test_upsert_and_scoped_read(tmp_path):
    path = tmp_path / "app.db"
    db.init_db(path)
    with db.connect(path) as conn:
        first = db.upsert_user(conn, "u1", "a@x.com", "A", "google.com")
        again = db.upsert_user(conn, "u1", "new@x.com", "A", "google.com")
        assert again.email == "new@x.com" and again.created_at == first.created_at
        assert db.get_user(conn, "u2") is None
