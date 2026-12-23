# Cache (library only)

`chronicle_mcp.cache` contains an in-memory TTL cache. **The servers do not cache query results**, and
there is nothing to configure: no setting changes their behaviour.

```python
from chronicle_mcp.cache import QueryCache

cache = QueryCache(ttl_seconds=300, max_size=1000)
cache.set("search", {"query": "python"}, {"data": "value"})
cache.get("search", {"query": "python"})
cache.invalidate("search")
cache.get_stats()
```
