# -*- coding: utf-8 -*-
"""Fix the feed URL: del=global capped the feed at 20 items.

The parameter was in the original res.company.law_rss_url and was carried over
when the subscription moved to the source. It limits the dokumentlista to a
"global" slice of 20 records, which is why a daily poll could only ever see
the last few days — and why a law amended three weeks ago never surfaced.

Removing it gives 100 items per page, covering several weeks. sz=100 and
sort=publicerad make the feed a change feed: an amended act moves to the top
when Riksdagen republishes it, while its datum stays the original.

Only the known-bad URL is replaced. A customer who set their own feed keeps it.
"""

import logging

_logger = logging.getLogger(__name__)

BAD_FRAGMENT = "del=global"
GOOD_URL = (
    "https://data.riksdagen.se/dokumentlista/"
    "?doktyp=sfs&dokstat=g%C3%A4llande%20sfs&utformat=json"
    "&sz=100&sort=publicerad&sortorder=desc"
)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'document_law_source' AND column_name = 'feed_url'
    """)
    if not cr.fetchall():
        return

    cr.execute("""
        UPDATE document_law_source
           SET feed_url = %s
         WHERE feed_url LIKE %s
    """, (GOOD_URL, "%" + BAD_FRAGMENT + "%"))
    _logger.info(
        "document_law: replaced %s feed URLs (del=global capped the feed at 20)",
        cr.rowcount)
