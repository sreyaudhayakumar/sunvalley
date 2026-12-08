"""Live websocket push of a harvest change to the farmer and the secretary screens."""
import logging
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


logger = logging.getLogger(__name__)


def _push_harvest_update(farmer, harvest):
    """Live refresh hint for the app. Best-effort: the booking is already saved, so a
    Redis / channel layer failure is logged and never turns the request into a 500."""
    try:
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f"farmer_{farmer.id}",
            {
                "type": "settlement_update",
                "data": {
                    "action": "harvest_update",
                    "harvest_id": str(harvest.id)
                }
            }
        )
    except Exception:
        logger.warning("Harvest websocket push failed for harvest %s", harvest.id, exc_info=True)
