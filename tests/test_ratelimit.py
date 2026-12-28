import collections
import importlib
import time

ratelimit = importlib.import_module("utils.ratelimit")


def setup_function():
    ratelimit.reset()
    ratelimit._last_prune_at = 0.0


def test_int_keys_and_limits():
    allowed, retry, scope = ratelimit.check_and_consume(123, 456, "battle")
    assert allowed and retry == 0.0 and scope == ""
    assert ("user", 123, "battle") in ratelimit.buckets
    assert ("guild", 456, "battle") in ratelimit.buckets

    assert ratelimit.check_and_consume(123, 456, "battle")[0] is True
    assert ratelimit.check_and_consume(123, 456, "battle")[0] is True
    ok, retry_after, limited_scope = ratelimit.check_and_consume(123, 456, "battle")
    assert not ok and retry_after > 0 and limited_scope == "user"

    # Supporter gets 6 instead of 3 on "battle"
    assert ratelimit.check_and_consume(123, 456, "battle", is_supporter=True)[0] is True


def test_guild_multiplier_for_tier():
    assert ratelimit.guild_multiplier_for_tier(0) == 1.0
    assert ratelimit.guild_multiplier_for_tier(1) == 1.5
    assert ratelimit.guild_multiplier_for_tier(2) == 2.0


def test_ordered_dict_lru_eviction_keeps_hot_buckets():
    assert isinstance(ratelimit.buckets, collections.OrderedDict)
    now = time.monotonic()
    for i in range(20050):
        ratelimit.buckets[("user", i, "read")] = collections.deque([now])

    # Touch bucket 0 so it becomes the most recently used
    allowed, _, _ = ratelimit.check(0, None, "read")
    assert allowed

    ratelimit._prune_stale_buckets(now)
    assert len(ratelimit.buckets) == 15000
    assert ("user", 0, "read") in ratelimit.buckets
    assert ("user", 1, "read") not in ratelimit.buckets
