# Real-time Subscriptions (library only)

ChronicleMCP has a publish/subscribe library in `chronicle_mcp/core/realtime.py`. **The servers do not
watch browser history and publish no events.** The MCP tools and HTTP endpoints only record
subscriptions in memory, so a subscriber never receives anything. To see new visits, query recent
history again.

## Tools and Endpoints

| MCP tool | HTTP endpoint |
|----------|---------------|
| `subscribe_to_history(browser, event_types)` | `POST /api/subscribe` |
| `unsubscribe_from_history(subscription_id)` | `POST /api/unsubscribe` |
| `get_subscription_status(subscription_id)` | `POST /api/subscription-status` |

Event types: `history_added`, `history_deleted`, `history_updated`, `bookmark_added`,
`bookmark_deleted`, `download_added`, `download_deleted`. Subscriptions do not survive a restart.

## Library Use

Your own code can publish events to callbacks:

```python
from chronicle_mcp.core.events import EventType, HistoryEvent
from chronicle_mcp.core.realtime import get_subscription_manager

manager = get_subscription_manager()
manager.subscribe("chrome", [EventType.HISTORY_ADDED], print)
manager.publish_event(HistoryEvent(event_type=EventType.HISTORY_ADDED, browser="chrome"))
```
