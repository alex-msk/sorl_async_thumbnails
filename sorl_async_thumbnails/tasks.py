from celery import shared_task
from django.core.cache import cache
from sorl.thumbnail import get_thumbnail
from sorl.thumbnail.images import ImageFile
import logging

logger = logging.getLogger(__name__)


def pending_lock_key(thumbnail_name):
    return 'sorl_async_thumbnails:pending:%s' % thumbnail_name


@shared_task
def create_thumbnail(file_, geometry_string, options, thumbnail_name=None):
    """
    Generate a thumbnail synchronously via sorl and store it in the kvstore.

    ``thumbnail_name`` is optional and used only to release the pending-generation
    lock set by AsyncThumbnailBackend.
    """
    _thumb_created = None
    _result = {}
    _reason = None

    try:
        source = ImageFile(file_)
        # create_async=False forces the sync path, which creates the file if needed
        # and always writes the kvstore entry so subsequent requests stop enqueueing.
        thumb = get_thumbnail(source, geometry_string, create_async=False, **options)

        if thumb:
            _thumb_created = True
            _reason = 'created'
            _result = {
                'key': thumb.key,
                'url': thumb.url,
            }
            if thumbnail_name is None:
                thumbnail_name = thumb.name
    except Exception:
        logger.exception(
            'Failed to create thumbnail for [%s] at [%s]',
            file_,
            geometry_string,
        )
        raise
    finally:
        if thumbnail_name:
            cache.delete(pending_lock_key(thumbnail_name))

    return {
        'created': _thumb_created,
        'result': _result,
        'reason': _reason,
    }
