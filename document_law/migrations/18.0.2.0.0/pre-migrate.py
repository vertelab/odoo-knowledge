# -*- coding: utf-8 -*-
"""Remove res.company.law_rss_url and its view.

The subscription moved to document.law.source in 18.0.1.2.0, which copied the
company's value to the Riksdagen source. The field is now dead: nothing reads
it, and leaving it invites someone to edit it and wonder why nothing happens.

The column is dropped rather than left orphaned. The value is not lost — it
was copied to the source, which is the point of the move.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # The view first: it references the field and would fail to load.
    cr.execute("""
        SELECT res_id FROM ir_model_data
        WHERE module = 'document_law' AND name = 'view_company_form'
    """)
    row = cr.fetchone()
    if row:
        cr.execute("DELETE FROM ir_ui_view WHERE id = %s", (row[0],))
        cr.execute("""
            DELETE FROM ir_model_data
            WHERE module = 'document_law' AND name = 'view_company_form'
        """)
        _logger.info("document_law: removed the company RSS view")

    cr.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'res_company' AND column_name = 'law_rss_url'
    """)
    if not cr.fetchall():
        return

    cr.execute("ALTER TABLE res_company DROP COLUMN law_rss_url")
    _logger.info("document_law: dropped res_company.law_rss_url")
