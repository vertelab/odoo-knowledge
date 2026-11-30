import logging

from odoo import models

_logger = logging.getLogger(__name__)


class Company(models.Model):
    """No subscription field here any more.

    law_rss_url lived here as a single feed per company. The subscription now
    belongs to document.law.source, which allows several publishers and keeps
    last_sync per source. The model is kept so the module still has something
    to load and an installation that upgrades finds the class it expects; the
    field is gone.
    """

    _inherit = 'res.company'
