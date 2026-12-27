"""LRUCacheクラスのテストモジュール."""

from unittest.mock import patch

from src.cache import LRUCache


class TestLRUCache:
    """LRUCacheクラスのテストケース."""

    def test_basic_operations(self) -> None:
        """基本的なget/put操作をテストする."""
        cache: LRUCache[str] = LRUCache(max_size=3, ttl_seconds=60)

        # 基本的なput/get
        cache.put("key1", "value1")
        assert cache.get("key1") == "value1"

        # 存在しないキー
        assert cache.get("nonexistent") is None

    def test_lru_eviction(self) -> None:
        """LRU削除をテストする."""
        cache: LRUCache[str] = LRUCache(max_size=2, ttl_seconds=60)

        cache.put("key1", "value1")
        cache.put("key2", "value2")
        cache.put("key3", "value3")  # key1が削除される

        assert cache.get("key1") is None
        assert cache.get("key2") == "value2"
        assert cache.get("key3") == "value3"

    def test_read_updates_recency(self) -> None:
        """読み取った項目は次の追い出し対象から外れる."""
        cache: LRUCache[str] = LRUCache(max_size=2, ttl_seconds=60)
        cache.put("key1", "value1")
        cache.put("key2", "value2")

        assert cache.get("key1") == "value1"
        cache.put("key3", "value3")

        assert cache.get("key2") is None
        assert cache.get("key1") == "value1"
        assert cache.get("key3") == "value3"

    def test_ttl_expiration(self) -> None:
        """TTLを超えた項目は読み取り時に削除され、空き容量が戻る."""
        cache: LRUCache[str] = LRUCache(max_size=2, ttl_seconds=60)
        with patch("src.cache.time") as clock:
            clock.time.return_value = 1000
            cache.put("key1", "value1")
            clock.time.return_value = 1060
            cache.put("key2", "value2")
            assert cache.get("key1") == "value1"

            clock.time.return_value = 1061
            assert cache.get("key1") is None
            cache.put("key3", "value3")
            assert cache.get("key2") == "value2"
            assert cache.get("key3") == "value3"

    def test_update_existing_item(self) -> None:
        """上書きで値とTTLが更新され、最近使った項目になる."""
        cache: LRUCache[str] = LRUCache(max_size=2, ttl_seconds=60)
        with patch("src.cache.time") as clock:
            clock.time.return_value = 1000
            cache.put("key1", "value1")
            cache.put("key2", "value2")

            clock.time.return_value = 1050
            cache.put("key1", "updated_value")
            cache.put("key3", "value3")
            assert cache.get("key2") is None
            assert cache.get("key3") == "value3"

            clock.time.return_value = 1061
            assert cache.get("key1") == "updated_value"
