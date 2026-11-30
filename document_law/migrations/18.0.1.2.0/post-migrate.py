# -*- coding: utf-8 -*-
"""Move the subscription from res.company to the source.

res.company.law_rss_url was a single field per company: one publisher, no
history, and no way to tell which source had been read. The feed now lives on
document.law.source, so a company can poll several publishers and each keeps
its own last_sync.

The company field is left in place and its value is copied to the Riksdagen
source, so an installation that had customised it keeps working. Removing the
field is a separate decision.
"""

import logging

_logger = logging.getLogger(__name__)

DEFAULT_FEED = (
    "https://data.riksdagen.se/dokumentlista/"
    "?doktyp=sfs&dokstat=g%C3%A4llande%20sfs&utformat=json"
    "&sort=datum&sortorder=desc"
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

    # The Riksdagen source gets the feed. A company that had customised its
    # law_rss_url keeps that value: it is the one a customer actually chose.
    cr.execute("""
        SELECT law_rss_url FROM res_company
        WHERE law_rss_url IS NOT NULL AND law_rss_url != ''
        LIMIT 1
    """)
    row = cr.fetchone()
    feed = row[0] if row else DEFAULT_FEED

    cr.execute("""
        SELECT res_id FROM ir_model_data
        WHERE module = 'document_law' AND name = 'source_riksdagen'
    """)
    source = cr.fetchone()
    if not source:
        _logger.info("document_law: no Riksdagen source, nothing to migrate")
        return

    cr.execute("""
        UPDATE document_law_source
           SET feed_url = %s, poll_enabled = TRUE, poll_interval_hours = 24
         WHERE id = %s AND (feed_url IS NULL OR feed_url = '')
    """, (feed, source[0]))

    _logger.info(
        "document_law: moved the subscription to the source (%s rows)",
        cr.rowcount)
