from celery import shared_task
from django.core.cache import cache
from sorl.thumbnail import get_thumbnail
from sorl.thumbnail.images import ImageFile, get_or_create_storage
import logging

logger = logging.getLogger(__name__)


def pending_lock_key(thumbnail_name):
    return 'sorl_async_thumbnails:pending:%s' % thumbnail_name


@shared_task
def create_thumbnail(file_, geometry_string, options, thumbnail_name=None,
                     storage=None):
    """
    Generate a thumbnail synchronously via sorl and store it in the kvstore.

    ``storage`` is the source storage serialized by
    ``ImageFile.serialize_storage()``. Without it the source gets rebuilt on
    ``THUMBNAIL_STORAGE``, which changes ``source.key`` -- and with it the
    thumbnail filename -- whenever the source lives on another storage, so the
    backend would never find what this task generated.

    ``thumbnail_name`` is only used to release the pending-generation lock set
    by AsyncThumbnailBackend. Both arguments are optional so that tasks queued
    by an older version still run after an upgrade.
    """
    source = ImageFile(file_, get_or_create_storage(storage) if storage else None)

    try:
        # create_async=False forces sorl's sync path: it creates the file only
        # when it is missing and writes the kvstore entry either way, so the
        # next request hits the cache instead of enqueueing this task again.
        thumb = get_thumbnail(source, geometry_string, create_async=False, **options)
    except Exception:
        # Deliberately keep the pending lock. It expires on its own and until
        # then it stops a broken source from flooding the queue with one task
        # per request.
        logger.exception('Failed to create thumbnail for [%s] at [%s]',
                         file_, geometry_string)
        raise

    if thumbnail_name is None and thumb is not None:
        thumbnail_name = getattr(thumb, 'name', None)

    if thumbnail_name:
        cache.delete(pending_lock_key(thumbnail_name))

    if not thumb:
        return {'created': False, 'result': {}, 'reason': 'no_thumbnail'}

    return {
        'created': True,
        # sorl does not tell us whether it wrote the file or reused an existing
        # one, only that the thumbnail is now in the kvstore and ready to serve.
        'reason': 'ready',
        'result': {
            'key': getattr(thumb, 'key', None),
            'url': thumb.url,
        },
    }
