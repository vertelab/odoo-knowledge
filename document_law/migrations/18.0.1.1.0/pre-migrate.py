# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Merge duplicate document.law records before the uniqueness constraint.

Uniqueness has until now rested on a `search(limit=1)` convention in
`_upsert_law`. Three write paths bypassed it and could create a second row for
the same law in the same company:

- law_packages wrote the bare designation ("2018:218") instead of
  "sfs-2018-218", so it did not collide with the imported record
- law_package_wizard wrote NO rss_dok_id at all
- mgmtsystem_add_law used the right format but a different source

WHY REPORT BEFORE MERGING, and not just dedupe: which row survives matters.
The surviving row may have acknowledgements, actions and a signature attached.
Deleting the wrong one silently detaches them. So this migration logs every
group it is about to merge, keeps the oldest row (the one most likely to carry
the references), repoints the foreign keys, and only then lets the constraint
be added.

WHY SQL and not the ORM: in pre-migrate the new field definitions are not
loaded yet, and `document.law` has no `rss_dok_id`-unique field to search on
through the ORM at that point.
"""

import logging

_logger = logging.getLogger(__name__)

# Tables with a foreign key to document.law. Repointed to the survivor.
REFS = (
    ("law_acknowledgement", "law_id"),
    ("mgmtsystem_nonconformity", "document_law_id"),
    ("mgmtsystem_action", "document_law_id"),
    ("bpm_law_package_line", "document_law_id"),
)


def migrate(cr, version):
    if not version:
        # Fresh install: no history to clean.
        return

    cr.execute("""
        SELECT company_id, rss_dok_id, array_agg(id ORDER BY id) AS ids
          FROM document_law
         WHERE rss_dok_id IS NOT NULL
           AND rss_dok_id <> ''
         GROUP BY company_id, rss_dok_id
        HAVING count(*) > 1
    """)
    groups = cr.fetchall()

    if not groups:
        _logger.info(
            "document_law: no duplicate (company, rss_dok_id) pairs; "
            "the uniqueness constraint can be added")
        return

    _logger.warning(
        "document_law: %s duplicate groups found; keeping the OLDEST row of "
        "each and repointing references. Review the log before upgrading "
        "production.", len(groups))

    for company_id, dok_id, ids in groups:
        survivor, duplicates = ids[0], ids[1:]
        _logger.warning(
            "document_law: company=%s rss_dok_id=%s — keeping id=%s, "
            "merging ids=%s", company_id, dok_id, survivor, duplicates)

        for table, column in REFS:
            cr.execute(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = %s AND column_name = %s",
                (table, column))
            if not cr.fetchone():
                continue
            cr.execute(
                f"UPDATE {table} SET {column} = %s WHERE {column} = ANY(%s)",
                (survivor, duplicates))

        cr.execute("DELETE FROM document_law WHERE id = ANY(%s)", (duplicates,))

    _logger.info(
        "document_law: duplicates merged; the uniqueness constraint can now "
        "be added without failing the upgrade")
