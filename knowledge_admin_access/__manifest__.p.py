{
    "name": "Knowledge: Admin Access",
    "summary": "Lets the Settings group see every knowledge page",
    "description": """
Knowledge pages are restricted by record rules that only let a user see a
page whose groups or users include them. The one rule that grants full access,
``document_page_access_group.document_page_rule_full_access``, belongs to
``document_page.group_document_manager``.

So an administrator sees every page only while they are a member of the
manager group. OCA adds ``base.user_admin`` to it at install time and stops
there: ``base.user_root`` is not added on 18.0, and a user granted
``base.group_system`` later is never added at all. That user keeps the
technical right to open the Knowledge menu, while the record rules hide every
page — the menu is there, the list is empty.

This module makes the invariant declarative instead of a one-off grant:
``document_page.group_document_manager`` is declared as an **implied** group of
``base.group_system``. Implied groups propagate when a user is created and
whenever ``groups_id`` is written, so an administrator created later is
covered without any hook running.

The module applies to 18.0 and 19.0. It is marked installable only there,
because the access chain it repairs does not exist on 20.0: OCA has not ported
``document_page_access_group`` to 20.0, and ``ir.rule`` is removed from the
framework in 20.0. The administration problem described here cannot arise on
20.0 — but the omission is explicit rather than silent.
""",
    "version": "1.0.0",
    "category": "Knowledge Management",
    "author": "Vertel AB",
    "website": "https://vertel.se/apps/odoo-knowledge/knowledge_admin_access",
    "depends": [
        "document_page_access_group",
        "knowledge_category_access",
    ],
    "license": "AGPL-3",
    "data": [
        "security/knowledge_admin_access.xml",
    ],
    # #if VERSION <= "19.0"
    "installable": True,
    # #else
    # The access chain this module repairs is not present on 20.0:
    # document_page_access_group is not ported there, and ir.rule is removed
    # from the framework. Nothing to repair, so the module is not installable.
    "installable": False,
    # #endif
    "application": False,
}
