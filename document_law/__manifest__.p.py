# -*- coding: utf-8 -*-
##############################################################################
#
#    Copyright (C) 2025  Vertel Sverige AB  info@vertel.se
#    All Rights Reserved
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as published
#    by the Free Software Foundation, either version 3 of the License, or
#    (at your option) any later version.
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
#
# https://www.odoo.com/documentation/18.0/reference/module.html
#
{
    'name': 'Knowledge: Document Law',
    'version': '2.4',
    'summary': """
        Short (1 phrase/line) summary of the module's purpose, used as
        subtitle on modules listing or apps.odoo.com""",
    'category': '', # Technical Settings|Localization|Payroll Localization|Account Charts|User types|Invoicing|Sales|Human Resources|Operations|Marketing|Manufacturing|Website|Theme|Administration|Appraisals|Sign|Helpdesk|Administration|Extra Rights|Other Extra Rights|
    'description': """
        Long description of module's purpose
    """,
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-knowledge/document_law',
    'images': ['static/description/banner.png'], # 560x280
    'license': 'AGPL-3',
    'depends': ['mail','document_page','document_ack','cron_tick'],
     "external_dependencies": {
       "python": ["rss_parser", "xmltodict",],
     },
    'data': [
        # #if VERSION >= "20.0"
        'security/ir.access.csv',
        # #else
        'security/ir.model.access.csv',
        # #endif
        "security/security.xml",
        'data/document_law_source.xml',
        'views/document_law.xml',
        'views/document_law_ack.xml',
        'views/document_law_source.xml',
        'wizard/law_import_wizard.xml',
        'data/cron_task_law_refresh.xml',
    ],
    'demo': [],
    'application': False,
    'installable': True,    
    'auto_install': False,
}
