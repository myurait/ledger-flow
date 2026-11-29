import logging
from contextlib import contextmanager
from pathlib import Path

import doorstop
from doorstop import settings

DISABLED_SETTINGS = (
    "REFORMAT",
    "STAMP_NEW_LINKS",
    "REVIEW_NEW_ITEMS",
    "ADDREMOVE_FILES",
    "CHECK_CHILD_LINKS",
    "CHECK_SUSPECT_LINKS",
    "CHECK_REVIEW_STATUS",
    "CHECK_LEVELS",
)


@contextmanager
def doorstop_tree(store):
    """provenance/ を根にした Doorstop のツリーを、副作用の設定を切って渡す。

    設定は doorstop.settings というプロセス全体の値なので、呼ぶたびに切り、抜けるときに戻す。
    """
    saved = {name: getattr(settings, name) for name in DISABLED_SETTINGS}
    logger = logging.getLogger("doorstop")
    saved_level = logger.level
    for name in DISABLED_SETTINGS:
        setattr(settings, name, False)
    logger.setLevel(logging.ERROR)
    try:
        root = str(Path(store))
        yield doorstop.build(cwd=root, root=root)
    finally:
        logger.setLevel(saved_level)
        for name, value in saved.items():
            setattr(settings, name, value)
