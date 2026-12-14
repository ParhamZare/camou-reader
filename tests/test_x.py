from camou_reader import x


def test_status_id():
    assert x.status_id("https://x.com/jack/status/20?s=12") == ("jack", "20")
    assert x.status_id("https://twitter.com/a_b/statuses/123") == ("a_b", "123")
    assert x.status_id("https://x.com/jack") is None
    assert x.status_id("https://example.com/jack/status/20") is None


def test_clean_url_and_full_size():
    assert x.clean_url("https://twitter.com/jack/status/20?s=12") == "https://x.com/jack/status/20"
    assert x.full_size("https://pbs.twimg.com/media/ABC?format=webp&name=small") == \
        "https://pbs.twimg.com/media/ABC?format=jpg&name=large"
    assert x.full_size("https://pbs.twimg.com/media/ABC.png") == \
        "https://pbs.twimg.com/media/ABC?format=png&name=large"


def _tweet(rid, handle, text, reply_to=None):
    return {"__typename": "Tweet", "rest_id": rid,
            "core": {"user_results": {"result": {"core": {"screen_name": handle, "name": handle.title()}}}},
            "legacy": {"full_text": text, "in_reply_to_status_id_str": reply_to, "entities": {}}}


def test_thread_from_json_follows_author_chain():
    payload = {"data": [
        _tweet("1", "alice", "start"),
        _tweet("2", "alice", "part two", reply_to="1"),
        _tweet("3", "bob", "nice thread", reply_to="2"),
        _tweet("4", "alice", "part three", reply_to="2"),
    ]}
    chain = x.thread_from_json(x.tweets_from_json([payload]), "alice", "1")
    assert [t["text"] for t in chain] == ["start", "part two", "part three"]


def test_thread_from_dom_stops_at_other_author():
    arts = [{"handle": "alice", "text": "a", "images": []},
            {"handle": "alice", "text": "b", "images": []},
            {"handle": "bob", "text": "c", "images": []},
            {"handle": "alice", "text": "d", "images": []}]
    assert [a["text"] for a in x.thread_from_dom(arts, "alice")] == ["a", "b"]


def test_to_markdown():
    md = x.to_markdown({"url": "https://x.com/alice/status/1", "source": "api", "logged_in": True,
                        "posts": [{"handle": "alice", "name": "Alice", "text": "hello",
                                   "images": ["https://pbs.twimg.com/media/ABC?format=jpg"]}]})
    assert "Alice (@alice)" in md and "hello" in md
    assert "![](https://pbs.twimg.com/media/ABC?format=jpg&name=large)" in md
