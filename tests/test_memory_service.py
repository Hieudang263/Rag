import pytest
from fakeredis import FakeRedis

from app.services.memory_service import MemoryService


@pytest.fixture
def fake_redis():
    return FakeRedis(decode_responses=True)


@pytest.fixture
def memory_service(fake_redis):
    # Dùng fake_redis thay vì connect tới local redis server
    service = MemoryService(redis_client=fake_redis)
    service.max_turns = 10
    service.window_size = 5
    return service


def test_add_turn_adds_messages(memory_service, fake_redis):
    session_id = "test_sess_1"
    memory_service.add_turn(session_id, "hello", "hi there")

    history = memory_service.get_history(session_id)
    assert len(history) == 2
    assert history[0] == {"role": "user", "content": "hello"}
    assert history[1] == {"role": "assistant", "content": "hi there"}


def test_get_window_size(memory_service):
    session_id = "test_sess_2"
    for i in range(8):
        memory_service.add_turn(session_id, f"Q{i}", f"A{i}")

    window = memory_service.get_window(session_id)
    assert len(window) == 10  # 5 turns * 2 messages
    assert window[-2] == {"role": "user", "content": "Q7"}
    assert window[-1] == {"role": "assistant", "content": "A7"}


def test_max_turns_trim(memory_service):
    session_id = "test_sess_3"
    for i in range(12):
        memory_service.add_turn(session_id, f"Q{i}", f"A{i}")

    history = memory_service.get_history(session_id)
    assert len(history) == 20  # 10 max_turns * 2 messages
    assert history[0] == {"role": "user", "content": "Q2"}

    window = memory_service.get_window(session_id)
    assert len(window) == 10  # 5 window turns * 2 messages
    assert window[0] == {"role": "user", "content": "Q7"}


def test_session_ttl_expire(memory_service, fake_redis):
    session_id = "test_sess_ttl"
    memory_service.add_turn(session_id, "Hello", "Hi")

    key = memory_service._key(session_id)
    ttl = fake_redis.ttl(key)

    # Verify TTL was set correctly
    assert ttl > 0
    assert ttl <= memory_service.session_ttl

    # Simulate expiration by manually deleting the key (since fakeredis doesn't auto-tick time synchronously)
    fake_redis.delete(key)

    history = memory_service.get_history(session_id)
    assert len(history) == 0
