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

"""Where a law comes from.

Before this model there were three separate answers to the same question:

    res.company.law_rss_url     one URL per company, no history
    law_fetcher.SOURCES         a hardcoded dict for two agencies
    RIKSDAGEN_DOC               a module constant

None knew about the others, so a package line could say "2018:1219" and be
fetched correctly, while "AFS 2023:3" could only be reported as "needs manual
retrieval" — the system knew it was not an SFS but not where it lived.

A source is a publisher plus a way to address its documents. The addressing
is the part that matters: Riksdagen addresses by document id, Boverket by a
path derived from the designation, EUR-Lex by CELEX number. Each source knows
its own pattern; document.law does not need to know any of them.
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class DocumentLawSource(models.Model):
    """A publisher of legal text, and how to address its documents."""

    _name = "document.law.source"
    _description = "Source of legal text"
    _order = "kind, sequence, name"

    name = fields.Char(
        required=True, translate=True,
        help="Short name, e.g. 'Riksdagen' or 'Arbetsmiljöverket'.",
    )
    kind = fields.Selection(
        selection=[
            ("sfs", "Svensk författningssamling"),
            ("myndighet", "Myndighetsföreskrift"),
            ("eu", "EU-rätt"),
            ("manual", "Manuell"),
        ],
        required=True, default="sfs",
        help="What sort of publication this source carries. Decides the "
             "default address pattern and what a designation looks like.",
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    # ── The address ───────────────────────────────────────────────────
    #
    # A template with {year} and {number} placeholders, or {celex} for EU
    # acts. That is the whole mechanism: a designation goes in, a URL comes
    # out, and the source owns the shape of both.

    url_template = fields.Char(
        help="URL with {year} and {number} placeholders, e.g. "
             "https://data.riksdagen.se/dokument/sfs-{year}-{number}.xml. "
             "For EU acts use {celex} instead.",
    )
    format = fields.Selection(
        selection=[
            ("xml", "XML"),
            ("pdf", "PDF"),
            ("html", "HTML"),
        ],
        default="xml",
        help="How the document is published. XML can be parsed into a law "
             "record; a PDF is a document, not searchable text.",
    )
    publisher = fields.Char(
        help="Issuing body, e.g. 'Regeringskansliet', 'Arbetsmiljöverket'.",
    )
    publication_ref = fields.Char(
        help="Where it is published, e.g. 'EUT L 119/1, 4.5.2016'.",
    )
    language = fields.Char(default="SV", size=5)

    # ── What it has produced ──────────────────────────────────────────

    law_ids = fields.One2many(
        "document.law", "source_id", string="Laws",
    )
    law_count = fields.Integer(compute="_compute_law_count")

    # ── Subscription ──────────────────────────────────────────────────
    #
    # The feed a source is polled through. Before this the address lived on
    # res.company as a single field, so a company could subscribe to exactly
    # one publisher and there was no way to tell which one had been read.

    feed_url = fields.Char(
        help="The list feed this source is polled through, e.g. Riksdagen's "
             "dokumentlista. Distinct from url_template, which addresses a "
             "single document.",
    )
    poll_enabled = fields.Boolean(
        default=True,
        help="Whether the refresh task should poll this source.",
    )
    poll_interval_hours = fields.Integer(
        default=24,
        help="Minimum hours between two polls of this source.",
    )

    last_sync = fields.Datetime(readonly=True)
    last_status = fields.Char(readonly=True)
    last_count = fields.Integer(
        readonly=True, help="Documents seen on the last synchronisation.")
    note = fields.Text()

    @api.depends("law_ids")
    def _compute_law_count(self):
        for source in self:
            source.law_count = len(source.law_ids)

    def action_view_laws(self):
        """The laws fetched from this source."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Lagar — %s" % self.name,
            "res_model": "document.law",
            "view_mode": "list,form",
            "domain": [("source_id", "=", self.id)],
            "context": {"default_source_id": self.id},
        }

    # ── Addressing ────────────────────────────────────────────────────

    # Agency designations carry their own prefix: 'AFS 2023:3', 'BFS 2025:11',
    # 'LIVSFS 2014:4'. The URL template wants the bare year and number, so the
    # prefix has to come off first — otherwise every agency row resolved to
    # False and looked unfetchable.
    _PREFIXES = (
        "AFS", "BFS", "ELSÄK-FS", "LIVSFS", "LSFS", "SJVFS", "NFS",
        "TSFS", "FFS", "SKOLFS", "FAP", "RPSFS",
    )

    def _strip_prefix(self, designation):
        """'AFS 2023:3' -> '2023:3'. Leaves a bare designation alone."""
        value = (designation or "").strip()
        for prefix in self._PREFIXES:
            if value.upper().startswith(prefix):
                return value[len(prefix):].strip()
        return value

    def _designation_parts(self, designation):
        """Split a designation into the placeholders the template needs.

        Two shapes exist: '2006:804' for SFS and agency regulations, and a
        CELEX number for EU acts. An agency designation may carry a prefix
        ('AFS 2023:3'), which is stripped first.
        """
        self.ensure_one()
        designation = (designation or "").strip()
        if not designation:
            return False
        if self.kind == "eu":
            return {"celex": designation}
        designation = self._strip_prefix(designation)
        if ":" not in designation:
            return False
        year, _, number = designation.partition(":")
        year, number = year.strip(), number.strip()
        if not year.isdigit() or not number.isdigit():
            return False
        return {"year": year, "number": number}

    def _url_for(self, designation):
        """The address of one document, or False.

        Returns False rather than raising: a package line that cannot be
        addressed is a line to fetch by hand, which is a normal outcome, not
        an error.
        """
        self.ensure_one()
        if not self.url_template:
            return False
        parts = self._designation_parts(designation)
        if not parts:
            return False
        try:
            return self.url_template.format(**parts)
        except (KeyError, IndexError):
            _logger.warning(
                "document_law.source: template %r does not fit %r",
                self.url_template, designation)
            return False

    @api.constrains("url_template", "kind")
    def _check_template(self):
        for source in self:
            if not source.url_template:
                continue
            if source.kind == "eu" and "{celex}" not in source.url_template:
                raise ValidationError(_(
                    "An EU source needs {celex} in its URL template."))
            if source.kind in ("sfs", "myndighet") \
                    and "{number}" not in source.url_template:
                raise ValidationError(_(
                    "A Swedish source needs {year} and {number} in its URL "
                    "template."))

    # ── Polling ───────────────────────────────────────────────────────

    def _feed_params(self, page=1, size=100):
        """Query parameters for one page of the feed.

        Riksdagen's dokumentlista is the only feed we poll today, and its
        parameters are not guessable — doktyp, dokstat, sz, p, sort. Keeping
        them here rather than in the caller means a second feed can be added
        without touching the refresh loop.
        """
        self.ensure_one()
        if self.kind != "sfs":
            return False
        # sort=publicerad, not datum: the feed is a CHANGE feed. A law that
        # is amended moves to the top when Riksdagen republishes it, and its
        # datum stays the original. Sorting on datum would put an amended 2006
        # act back in 2006 and the change would never be seen.
        return {
            "doktyp": "sfs",
            "dokstat": "gällande sfs",
            "utformat": "json",
            "sz": size,
            "p": page,
            "sort": "publicerad",
            "sortorder": "desc",
        }

    def _parse_feed_page(self, payload):
        """The document list out of one feed response.

        Returns a list of dicts with dok_id and titel, or an empty list. Each
        feed has its own envelope; this is where that is absorbed.
        """
        self.ensure_one()
        if not isinstance(payload, dict):
            return []
        container = payload.get("dokumentlista") or {}
        docs = container.get("dokument") or []
        if isinstance(docs, dict):
            docs = [docs]
        return docs

    def _mark_polled(self, pages, count, status=None):
        """Record that a poll happened, whatever it produced."""
        self.ensure_one()
        self.write({
            "last_sync": fields.Datetime.now(),
            "last_count": count,
            "last_status": status or "%s sidor, %s dokument" % (pages, count),
        })

    def _mark_poll_failed(self, reason):
        self.ensure_one()
        self.write({
            "last_sync": fields.Datetime.now(),
            "last_status": "fel: %s" % reason,
        })

    def _is_due_for_poll(self):
        """Whether enough time has passed since the last poll.

        The refresh task runs daily; this decides which sources it actually
        polls. A source with no last_sync is always due — that is the first
        run, and skipping it would mean never starting.
        """
        self.ensure_one()
        if not self.poll_enabled or not self.feed_url:
            return False
        if not self.last_sync:
            return True
        elapsed = fields.Datetime.now() - self.last_sync
        return elapsed.total_seconds() >= self.poll_interval_hours * 3600

    # ── Resolution by designation ─────────────────────────────────────

    @api.model
    def _source_for_designation(self, designation):
        """Which source can address this designation.

        A designation has a shape, and the shape decides the source — not the
        sequence order. Without that check the EU source won every time,
        because a CELEX template accepts any string and came first.

        Returns an empty recordset when nothing matches; a package line
        without a source is fetched by hand, which is a normal outcome.
        """
        designation = (designation or "").strip()
        if not designation:
            return self.browse()

        # '2006:804' — SFS or agency regulation
        is_sfs_shaped = (
            ":" in designation
            and all(part.strip().isdigit()
                    for part in designation.split(":", 1))
        )
        # '32016R0679' — CELEX: sector digit, year, letter, number
        is_celex_shaped = bool(
            re.match(r"^\d{5}[A-Z]{1,2}\d{4}$", designation)
        )

        # Riksdagen first among the Swedish sources: it carries the statute
        # series, which is where most designations live. An agency source is
        # the fallback for what the statute register does not hold — AFS, BFS,
        # LIVSFS — and is chosen explicitly when a package line names it.
        candidates = self.search([("active", "=", True)])
        candidates = candidates.sorted(
            lambda s: (0 if s.kind == "sfs" else 1, s.sequence))

        for source in candidates:
            if source.kind == "eu" and not is_celex_shaped:
                continue
            if source.kind in ("sfs", "myndighet") and not is_sfs_shaped:
                continue
            if source.kind == "manual":
                continue
            if source._url_for(designation):
                return source
        return self.browse()
