# -*- coding: utf-8 -*-
##############################################################################
#
#    Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

from odoo import api, fields, models


class DocumentLaw(models.Model):
    """A law is an acknowledgeable document.

    The version marker is rss_subtitel — "t.o.m. SFS 2025:300" — which
    document_law refreshes from Riksdagen on every amendment. That is what
    makes an acknowledgement go stale on its own when the act changes: nobody
    has to remember to look.
    """

    _name = "document.law"
    _inherit = ["document.law"]

    ack_required_role_ids = fields.Many2many(
        "document.ack.role", string="Must be known by",
        help="The staff groups that have to be informed of this act. Drives "
             "the coverage query: everyone in these groups should have a "
             "current acknowledgement.",
    )
    # Reference kan inte vara inverse för en One2many — fältet lagrar
    # "model,id" som en sträng, och ORM:en kräver en kolumn som pekar tillbaka.
    # En compute med search gör samma sak och tål att målet raderas.
    acknowledgement_ids = fields.One2many(
        "document.acknowledgement", string="Acknowledgements",
        compute="_compute_acknowledgement_ids",
        search="_search_acknowledgement_ids",
    )

    def _compute_acknowledgement_ids(self):
        for rec in self:
            rec.acknowledgement_ids = self.env["document.acknowledgement"].search([
                ("source", "=", "document.law,%s" % rec.id),
            ])

    def _search_acknowledgement_ids(self, operator, value):
        return [("source", "=", "document.law,%s" % value)]

    # ── Två tal, inte ett ─────────────────────────────────────────────
    #
    # "Utskickade" är hur många som ska kvittera: personerna i de roller som
    # krävs. "Kvitterade" är hur många som faktiskt läst gällande version.
    # Skillnaden är det som ska åtgärdas — ett enda antal säger ingenting om
    # huruvida det är bra eller dåligt.

    acknowledgement_expected_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        help="Personer i de roller som krävs för den här lagen.",
    )
    acknowledgement_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        help="Antal kvitteringar, alla versioner.",
    )
    acknowledgement_current_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        help="Personer som kvitterat den version som gäller nu.",
    )
    acknowledgement_stale_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
    )

    def _ack_version_label(self):
        """The law's amendment marker, e.g. 't.o.m. SFS 2025:300'."""
        self.ensure_one()
        return self.rss_subtitel or False

    @api.depends(
        "acknowledgement_ids", "acknowledgement_ids.is_stale",
        "ack_required_role_ids", "assessment",
    )
    def _compute_acknowledgement_stats(self):
        for rec in self:
            rec.acknowledgement_count = len(rec.acknowledgement_ids)
            rec.acknowledgement_stale_count = len(
                rec.acknowledgement_ids.filtered("is_stale")
            )
            if rec.assessment != "relevant":
                rec.acknowledgement_expected_count = 0
                rec.acknowledgement_current_count = 0
                continue
            coverage = rec._acknowledgement_coverage()
            rec.acknowledgement_expected_count = len(coverage["required"])
            rec.acknowledgement_current_count = len(coverage["ok"])

    def action_view_acknowledgements(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.rss_beteckning or self.rss_titel,
            "res_model": "document.acknowledgement",
            "view_mode": "list,form",
            "domain": [("source", "=", "document.law,%s" % self.id)],
            "context": {
                "default_source": "document.law,%s" % self.id,
            },
        }

    def action_send_acknowledgements(self):
        """Skicka ut kvitteringar till alla i de roller som krävs.

        Idempotent: en post skapas bara om personen inte redan har en för
        den här lagen. Att köra igen gör ingenting — vilket är hela poängen,
        eftersom knappen kommer att tryckas på av misstag och av flera.

        Poster skapas som "pending" utan version: ingen har läst något än, och
        en version kopierad nu vore ett påstående om en läsning som inte skett.
        """
        self.ensure_one()
        if self.assessment != "relevant":
            return False
        if not self.ack_required_role_ids:
            return False

        employees = self.env["hr.employee"].search([
            ("company_id", "=", self.company_id.id),
            ("ack_role_ids", "in", self.ack_required_role_ids.ids),
        ])
        if not employees:
            return False

        existing = self.acknowledgement_ids.mapped("employee_id")
        to_create = employees - existing
        if not to_create:
            return False

        self.env["document.acknowledgement"].create([{
            "employee_id": employee.id,
            "source": "document.law,%s" % self.id,
            "state": "pending",
        } for employee in to_create])
        return True

    def action_acknowledge_for_employee(self):
        """Open a prefilled acknowledgement form for this law."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Ny kvittering",
            "res_model": "document.acknowledgement",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_source": "document.law,%s" % self.id,
            },
        }

    def _acknowledgement_coverage(self):
        """Who is missing a current acknowledgement for this law.

        Returns missing / stale / ok split, so the answer to "who has not been
        informed" is a list, not a number.
        """
        self.ensure_one()
        if self.assessment != "relevant":
            empty = self.env["hr.employee"]
            return {
                "missing": empty, "stale": empty, "ok": empty,
                "required": empty,
            }

        employees = self.env["hr.employee"].search([
            ("company_id", "=", self.company_id.id),
        ])
        if self.ack_required_role_ids:
            employees = employees.filtered(
                lambda e: e.ack_role_ids & self.ack_required_role_ids
            )

        current = self._ack_version_label()
        by_employee = {}
        for ack in self.acknowledgement_ids:
            by_employee.setdefault(ack.employee_id.id, []).append(ack)

        missing = self.env["hr.employee"]
        stale = self.env["hr.employee"]
        ok = self.env["hr.employee"]
        for employee in employees:
            own = by_employee.get(employee.id, [])
            done = [a for a in own if a.state == "done"]
            if not done:
                missing |= employee
            elif any(a.version == current for a in done):
                ok |= employee
            else:
                stale |= employee
        return {
            "missing": missing,
            "stale": stale,
            "ok": ok,
            "required": employees,
        }
