# -*- coding: utf-8 -*-
"""Remove the old ir.cron; the task now runs through cron_tick.

The record is deleted by xmlid here rather than dropped from the data file:
an installation that has it will otherwise keep an orphaned cron that calls
the same method on its own schedule, and the refresh would run twice.

Idempotent — a second run finds nothing to delete.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT res_id FROM ir_model_data
        WHERE module = 'document_law' AND name = 'create_law_records_cron'
    """)
    row = cr.fetchone()
    if not row:
        _logger.info("document_law: no legacy ir.cron to remove")
        return

    cron_id = row[0]
    cr.execute("DELETE FROM ir_cron WHERE id = %s", (cron_id,))
    cr.execute("""
        DELETE FROM ir_model_data
        WHERE module = 'document_law' AND name = 'create_law_records_cron'
    """)
    _logger.info(
        "document_law: removed legacy ir.cron %s, now a cron.task", cron_id)
