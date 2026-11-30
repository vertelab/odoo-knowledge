import requests
import rss_parser
import xmltodict
import logging
import re
import time

_logger = logging.getLogger(__name__)

# Riksdagen open data. The RSS feed only ever carries the 20 most recently
# published SFS documents, so a daily cron that reads the feed and nothing else
# will never pick up a law that was published on a day the cron did not run.
# The documentlist API is paged (sz/p) and can therefore be walked in full.
RIKSDAGEN_API = "https://data.riksdagen.se/dokumentlista/"
RIKSDAGEN_DOC = "https://data.riksdagen.se/dokument/"


def _sfs_to_doc_id(beteckning):
    """'2006:804' -> 'sfs-2006-804'. Riksdagen keeps the number unpadded."""
    year, _, number = (beteckning or "").strip().partition(":")
    if not year.isdigit() or not number.isdigit():
        return False
    return f"sfs-{year}-{number}"


def _doc_id_to_sfs(doc_id):
    """'sfs-2006-804' -> '2006:804'."""
    match = re.match(r"^sfs-(\d{4})-(\d+)$", doc_id or "")
    if not match:
        return False
    return f"{match.group(1)}:{match.group(2)}"

from odoo import models, fields, api
from odoo.exceptions import UserError, ValidationError

class DocumentLaw(models.Model):
    _name = 'document.law'
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = 'Gets the latest laws and changes from a RSS URL'
    _rec_name = "rss_titel"

    creation_date = fields.Date(
        string="Date",
        index=True,
        readonly=True,
        default=fields.Date.today()
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        help="If set, page is accessible only from this company",
        index=True,
        ondelete="cascade",
        default=lambda self: self.env.company,
    )
 
    active = fields.Boolean(default=True)
    stage = fields.Selection(selection=[
       ('cancel', 'Cancelled'),
       ('draft', 'Draft'),
       ('in_progress', 'In Progress'),
       ('done', 'Done'),
   ], string='Status', required=True, copy=False,
   tracking=True, default='draft')

    rss_hangar_id = fields.Char(string="Hangar ID")
    rss_dok_id = fields.Char(string="Law Document ID")
    rss_rm = fields.Char(string="Reform Year")
    rss_beteckning = fields.Char(string="Designation")
    rss_typ = fields.Char(string="Type")
    rss_subtyp = fields.Char(string="Subtype")
    rss_tempbeteckning = fields.Char(string="Temporary Designation")
    rss_organ = fields.Char(string="Departement")
    rss_nummer = fields.Integer(string="Number")
    rss_slutnummer = fields.Integer(string="End Number")
    rss_datum = fields.Date(string="Date")
    rss_publicerad = fields.Datetime(string="Published")
    rss_systemdatum = fields.Datetime(string="System Date")
    rss_titel = fields.Char(string="Title")
    rss_subtitel = fields.Char(string="Subtitle")
    rss_status = fields.Char(string="Status")
    rss_text = fields.Text(string="Text")
    rss_html = fields.Html(string="HTML", readonly=True)
    rss_dokumentnamn = fields.Char(string="Document Name")
    rss_avdelningar = fields.Char(string="Departments")

    # ------------------------------------------------------------------
    # Parsing helpers
    # ------------------------------------------------------------------

    def _law_values_from_xml(self, xml_text):
        """Turn one Riksdagen document XML into a dict of document.law values.

        Returns False when the payload is not a law document. Every key the
        model actually has is set, so a missing element in the payload simply
        leaves the field unset instead of raising.
        """
        try:
            payload = xmltodict.parse(xml_text)
            source = payload["dokumentstatus"]["dokument"]
        except Exception as error:  # noqa: BLE001 - third-party payloads vary
            _logger.warning("document_law: could not parse document XML: %s", error)
            return False

        if not isinstance(source, dict) or not source.get("dok_id"):
            return False

        values = {}
        for key, raw in source.items():
            field_name = f"rss_{key}"
            if field_name not in self._fields:
                continue
            field_type = self._fields[field_name].type
            if raw is None or raw == "":
                continue
            try:
                if field_type in ("integer", "float"):
                    values[field_name] = int(raw)
                elif field_type == "date":
                    values[field_name] = fields.Date.to_date(raw)
                elif field_type == "datetime":
                    values[field_name] = fields.Datetime.to_datetime(raw)
                elif field_name == "rss_avdelningar":
                    # {"avdelning": "X"} or {"avdelning": ["X", "Y"]}
                    depts = raw.get("avdelning") if isinstance(raw, dict) else raw
                    if isinstance(depts, list):
                        values[field_name] = ", ".join(str(d) for d in depts)
                    else:
                        values[field_name] = str(depts) if depts else False
                else:
                    values[field_name] = str(raw)
            except (ValueError, TypeError) as error:
                _logger.warning(
                    "document_law: bad value for %s (%r): %s", field_name, raw, error
                )
        return values

    def _fetch_law_xml(self, doc_id, timeout=30):
        """Fetch the document behind a document id.

        The id is the Riksdagen form (sfs-2006-804); the source decides the
        address. Kept as one method so the two callers do not each need to
        know about sources.
        """
        source = self.env.ref(
            "document_law.source_riksdagen", raise_if_not_found=False)
        url = False
        if source:
            designation = _doc_id_to_sfs(doc_id)
            url = source._url_for(designation) if designation else False
        if not url:
            url = f"{RIKSDAGEN_DOC}{doc_id}.xml"
        try:
            response = requests.get(url, timeout=timeout)
            if response.status_code != 200 or not response.text.strip():
                _logger.warning(
                    "document_law: no XML for %s (HTTP %s)", doc_id, response.status_code
                )
                return False
            return response.text
        except requests.RequestException as error:
            _logger.warning("document_law: fetch failed for %s: %s", doc_id, error)
            return False

    @api.model
    def _law_context(self, company):
        """Collect the company + optional run markers from the context."""
        return {
            "company": company,
            "force": bool(self.env.context.get("law_force_refresh")),
            "report": self.env.context.get("law_import_report") is not None,
            "max_new": self.env.context.get("law_max_new"),
            "sleep": float(self.env.context.get("law_sleep", 0.2)),
        }

    @api.model
    def _upsert_law(self, doc_id, values, company, force=False):
        """Create or update the record for one law document.

        Returns "created", "updated", "skipped" or False when the payload
        could not be parsed. The update path is what keeps a law current
        after it has been imported: Riksdagen republishes the whole document
        whenever an amending act touches it, and the new subtitel
        ("t.o.m. SFS ...") plus the new text is the signal that it changed.
        """
        if not values or not values.get("rss_dok_id"):
            return False

        existing = self.search(
            [("company_id", "=", company.id), ("rss_dok_id", "=", doc_id)],
            limit=1,
        )
        if existing:
            changed = force or existing.rss_subtitel != values.get("rss_subtitel")
            # A law imported before the source model existed has no source;
            # fill it on the next pass rather than leaving it unattributed.
            if not existing.source_id and values.get("source_id"):
                changed = True
            if changed:
                existing.write(values)
                return "updated"
            return "skipped"

        values = dict(values, company_id=company.id)
        self.create(values)
        return "created"

    def _import_report_guard(self):
        """Cap the number of newly created records in a discovery run."""
        max_new = self.env.context.get("law_max_new")
        if not max_new:
            return True
        created = self.env.context.get("law_import_created", 0)
        return created < int(max_new)

    # ------------------------------------------------------------------
    # Import entry points
    # ------------------------------------------------------------------

    def import_law_by_designation(self, beteckning, refresh=False):
        """Import or refresh one law by SFS designation, e.g. "2006:804".

        Meant for laws you actually care about. Discovery (the daily cron)
        can only ever see what Riksdagen published recently; this is how a
        branch-specific act (alkohollagen, livsmedelslagen, LSO, ...) is
        brought in on demand.
        """
        doc_id = _sfs_to_doc_id(beteckning)
        if not doc_id:
            raise UserError(
                f"Ogiltig SFS-beteckning: {beteckning!r}. Väntat format: ÅÅÅÅ:NNN."
            )
        xml_text = self._fetch_law_xml(doc_id)
        values = self._law_values_from_xml(xml_text) if xml_text else False
        if not values:
            raise UserError(
                f"Kunde inte hämta {beteckning} ({doc_id}) från Riksdagen."
            )
        result = self._upsert_law(
            doc_id, values, self.env.company, force=refresh
        )
        _logger.info("document_law: %s -> %s", beteckning, result)
        return result

    @api.model
    def import_law_by_designations(self, beteckningar, refresh=False):
        """Batch variant of import_law_by_designation. Returns a summary dict."""
        summary = {"created": 0, "updated": 0, "skipped": 0, "failed": []}
        for beteckning in beteckningar:
            doc_id = _sfs_to_doc_id(beteckning)
            if not doc_id:
                summary["failed"].append(beteckning)
                continue
            xml_text = self._fetch_law_xml(doc_id)
            values = self._law_values_from_xml(xml_text) if xml_text else False
            if not values:
                summary["failed"].append(beteckning)
                continue
            result = self._upsert_law(
                doc_id, values, self.env.company, force=refresh
            )
            if result in summary:
                summary[result] += 1
            else:
                summary["failed"].append(beteckning)
            time.sleep(self.env.context.get("law_sleep", 0.2))
        return summary

    # ── Bedömning ─────────────────────────────────────────────────────
    #
    # The feed is a change feed: every new or amended act passes through it.
    # Most of them are irrelevant to a given business. The point of the funnel
    # is that somebody decides — not that everything is imported and read.
    #
    #   new/amended ──▶ assessment ──▶ relevant? ──▶ who must acknowledge
    #
    # A law that is assessed as not relevant is kept but not given to anyone.
    # Keeping it matters: "we looked at this and decided no" is itself a
    # position a supervisory authority can ask about.

    assessment = fields.Selection(
        selection=[
            ("pending", "Ej bedömd"),
            ("relevant", "Relevant"),
            ("not_relevant", "Inte relevant"),
        ],
        default="pending", required=True, tracking=True, index=True,
        help="Whether this act concerns us. Every act that passes through the "
             "feed starts as pending.",
    )
    assessed_by = fields.Many2one(
        "res.users", string="Bedömd av", readonly=True, tracking=True,
    )
    assessed_on = fields.Datetime(string="Bedömd", readonly=True, tracking=True)
    assessment_note = fields.Text(
        string="Motivering",
        help="Why it was judged relevant or not. The reasoning is the part "
             "that is worth anything later.",
    )
    change_kind = fields.Selection(
        selection=[
            ("new", "Ny lag"),
            ("amended", "Ändrad"),
        ],
        compute="_compute_change_kind", store=True,
        help="Whether the act arrived as new or as an amendment of one we "
             "already hold.",
    )

    def _compute_change_kind(self):
        for rec in self:
            # rss_subtitel carries 't.o.m. SFS ...' on an amended act, and is
            # empty on one that has never been amended.
            rec.change_kind = "amended" if rec.rss_subtitel else "new"

    def _assess(self, value):
        """Set the assessment on every selected law.

        Bulk, because 263 acts are not judged one form at a time. The note is
        not set here — it belongs to the individual case, and a bulk decision
        has no single reason worth recording.
        """
        self.write({
            "assessment": value,
            "assessed_by": self.env.user.id,
            "assessed_on": fields.Datetime.now(),
        })
        return True

    def action_bulk_assess_relevant(self):
        return self._assess("relevant")

    def action_bulk_assess_not_relevant(self):
        return self._assess("not_relevant")

    def action_assess_relevant(self):
        """Mark as relevant, and make it available for acknowledgement."""
        self.write({
            "assessment": "relevant",
            "assessed_by": self.env.user.id,
            "assessed_on": fields.Datetime.now(),
        })

    def action_assess_not_relevant(self):
        self.write({
            "assessment": "not_relevant",
            "assessed_by": self.env.user.id,
            "assessed_on": fields.Datetime.now(),
        })

    def action_reset_assessment(self):
        self.write({
            "assessment": "pending",
            "assessed_by": False,
            "assessed_on": False,
        })

    source_id = fields.Many2one(
        "document.law.source", string="Source", index=True,
        help="Where the text came from. Decides how the document is "
             "addressed and what format it arrives in.",
    )

    def _create_law_record_cron(self):
        """Poll every source that is due.

        Walks each feed newest-first and stops as soon as a whole page is
        already known, so a normal day costs one or two requests per source.
        A known law whose subtitel changed is updated in place (see
        _upsert_law), which is how amendments reach already imported acts.

        The feed parameters and the envelope belong to the source, not here:
        adding a second feed should not mean editing this loop.
        """
        max_pages = int(self.env.context.get("law_max_pages", 50))
        Source = self.env["document.law.source"]

        due_sources = Source.search([
            ("poll_enabled", "=", True),
            ("feed_url", "!=", False),
        ]).filtered(lambda s: s._is_due_for_poll())

        if not due_sources:
            _logger.info("document_law: no source is due for a poll")
            return

        for source in due_sources:
            self._poll_source(source, max_pages)

    def _poll_source(self, source, max_pages=50):
        """One source, page by page, until caught up."""
        company = self.env.company
        page = 1
        seen_docs = set()
        new_count = 0

        while page <= max_pages:
            params = source._feed_params(page=page)
            if not params:
                _logger.info(
                    "document_law: %s has no feed parameters, skipped",
                    source.name)
                return

            try:
                response = requests.get(
                    source.feed_url, params=params, timeout=30)
                payload = response.json()
            except (requests.RequestException, ValueError) as error:
                _logger.warning(
                    "document_law: page %s failed for %s: %s",
                    page, source.name, error)
                source._mark_poll_failed(str(error)[:200])
                return

            docs = source._parse_feed_page(payload)
            if not docs:
                break

            new_this_page = 0
            for doc in docs:
                doc_id = doc.get("dok_id")
                if not doc_id or doc_id in seen_docs:
                    continue
                seen_docs.add(doc_id)

                record = self.search([
                    ("company_id", "=", company.id),
                    ("rss_dok_id", "=", doc_id),
                ], limit=1)

                needs_fetch = not record
                if record and doc.get("titel") \
                        and record.rss_titel != doc.get("titel"):
                    needs_fetch = True
                # A law imported before the source model existed has none.
                # Fetching it again is cheap and attributes it; without this
                # the first page never reaches _upsert_law and the gap stays.
                if record and not record.source_id:
                    needs_fetch = True
                if not needs_fetch:
                    continue

                xml_text = self._fetch_law_xml(doc_id)
                values = self._law_values_from_xml(xml_text) if xml_text else False
                if values and not values.get("source_id"):
                    values["source_id"] = source.id
                result = self._upsert_law(doc_id, values, company)
                if result == "created":
                    new_this_page += 1
                    new_count += 1
                time.sleep(self.env.context.get("law_sleep", 0.2))

            # A full page with nothing new means we have caught up.
            if new_this_page == 0:
                break
            page += 1

        source._mark_polled(page, len(seen_docs))
        _logger.info(
            "document_law: %s polled — %s pages, %s documents, %s new",
            source.name, page, len(seen_docs), new_count)

    def _backfill_source(self):
        """Set the source on laws imported before the source model existed.

        No HTTP: every record carries rss_dok_id in the form sfs-ÅÅÅÅ-NNN,
        which means it came from Riksdagen. The source is known from the id,
        not from a request.

        Idempotent — only rows with no source are touched. Returns a summary so
        a caller can report what happened.
        """
        riksdagen = self.env.ref(
            "document_law.source_riksdagen", raise_if_not_found=False)
        if not riksdagen:
            return {"attributed": 0, "unknown": 0}

        without = self.search([("source_id", "=", False)])
        sfs = without.filtered(
            lambda r: (r.rss_dok_id or "").startswith("sfs-"))
        unknown = without - sfs

        if sfs:
            sfs.write({"source_id": riksdagen.id})

        _logger.info(
            "document_law: attributed %s laws to %s, %s unrecognised",
            len(sfs), riksdagen.name, len(unknown))
        return {"attributed": len(sfs), "unknown": len(unknown)}

    def action_import_law(self):
        """Refresh the selected laws from Riksdagen."""
        for record in self:
            if not record.rss_beteckning:
                continue
            record.import_law_by_designation(record.rss_beteckning, refresh=True)
        return True


    def _backfill_law_records(self, max_pages=60, create=True):
        """One-shot backfill of the whole "gällande sfs" catalogue.

        The RSS window this module was built around holds 20 documents. The
        catalogue holds ~5 700. Running this once brings in everything that
        existed before, after which the daily cron keeps it current. Keep
        create=False to only report what is missing.
        """
        company = self.env.company
        found = missing = created = 0
        skipped = []
        page = 1

        while page <= max_pages:
            params = {
                "doktyp": "sfs",
                "dokstat": "gällande sfs",
                "utformat": "json",
                "sz": 100,
                "p": page,
                "sort": "datum",
                "sortorder": "desc",
            }
            try:
                payload = requests.get(RIKSDAGEN_API, params=params, timeout=30).json()
            except (requests.RequestException, ValueError) as error:
                _logger.warning("document_law backfill page %s: %s", page, error)
                break

            docs = (payload.get("dokumentlista") or {}).get("dokument") or []
            if isinstance(docs, dict):
                docs = [docs]
            if not docs:
                break

            for doc in docs:
                doc_id = doc.get("dok_id")
                if not doc_id:
                    continue
                found += 1
                if self.search_count(
                    [("company_id", "=", company.id), ("rss_dok_id", "=", doc_id)]
                ):
                    continue
                missing += 1
                if not create:
                    skipped.append(_doc_id_to_sfs(doc_id) or doc_id)
                    continue
                xml_text = self._fetch_law_xml(doc_id)
                values = self._law_values_from_xml(xml_text) if xml_text else False
                if values and self._upsert_law(doc_id, values, company) == "created":
                    created += 1
                time.sleep(self.env.context.get("law_sleep", 0.2))

            page += 1

        result = {
            "found": found,
            "missing": missing,
            "created": created,
            "pages": page - 1,
        }
        _logger.info("document_law: backfill %s", result)
        return result

    def set_stage_to_in_progres(self):

        companies = self.env['res.company'].search([])

        for company in companies:

            if self.env.user.company_id.id == company.id:

                self.stage = "in_progress"


    def set_stage_to_cancel(self):

        companies = self.env['res.company'].search([])

        for company in companies:

            if self.env.user.company_id.id == company.id:

                self.stage = "cancel"


    def set_stage_to_draft(self):

        companies = self.env['res.company'].search([])

        for company in companies:

            if self.env.user.company_id.id == company.id:

                self.stage = "draft"
    
    def set_stage_to_done(self):

        companies = self.env['res.company'].search([])

        for company in companies:

            if self.env.user.company_id.id == company.id:

                self.stage = "done"

