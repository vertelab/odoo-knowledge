# Knowledge: Admin Access

## Symptom

An administrator opens the Knowledge menu and gets an empty page list. The
menu entry is there, the pages are not. No error message.

## Why it happens

Two record rules restrict `document.page` to the pages a user is attached to:

| Rule | Owner | Domain |
|---|---|---|
| `document_page_access_group.document_page_rule` | OCA | page's `groups_id`/`user_ids` must include the user |
| `knowledge_category_access.document_page_rule_category` | Vertel | page's *category* groups/users must include the user |

Both hang off `document_knowledge.group_document_user`. The one rule that
grants full access — `document_page_access_group.document_page_rule_full_access`
(`[(1, '=', 1)]`) — hangs off `document_page.group_document_manager`.

So an administrator sees everything only while they are a member of the
manager group. `document_page` adds `base.user_admin` to it at install time
and stops there:

* `base.user_root` is never added on 18.0 (OCA added it on 17.0 and dropped it
  in the 18.0 migration);
* a user granted `base.group_system` **after** installation is never added at
  all — the record in `document_page_security.xml` runs once.

That is the hole. An administrator created by the onboarding flow, or given
Settings later, holds the technical right to open the menu (that comes from
`base.group_system` → `group_user`, not from the knowledge groups) while the
record rules hide every page.

## What this module does

It makes the invariant declarative instead of a one-off grant:

```xml
<record id="base.group_system" model="res.groups">
    <field name="implied_ids"
           eval="[Command.link(ref('document_page.group_document_manager'))]" />
</record>
```

`implied_ids` propagates on user **creation** and on every write of
`groups_id`. An administrator created tomorrow holds the manager group without
anyone remembering to grant it — which a `post_init_hook` could never achieve,
since it runs exactly once.

`group_document_manager` implies `group_document_editor`, which implies
`document_knowledge.group_document_user`, so the manager row also carries the
read/write/create/unlink access on `document.page`. That part matters: the
empty list is not only a record-rule problem — the `ir.model.access` row is
what allows the model to be read at all.

`base.user_root` is linked into the manager group explicitly, because it is
inactive on a normal database and does not follow the ordinary propagation.

## Verified behaviour

Measured on a fresh 18.0 database with `document_page_access_group`,
`knowledge_category_access` and this module installed:

| Check | Result |
|---|---|
| `base.group_system` implies `group_document_manager` | yes |
| `base.user_admin` in the manager group | yes |
| `base.user_root` in the manager group | yes |
| Administrator created **after** install in the manager group | yes |
| Administrator sees a page locked to another group | yes |
| Knowledge user without Settings sees that page | **no** |
| Internal user without knowledge groups | `AccessError` on `document.page` |

## What this module does NOT do

It does not touch the record rules. They belong to OCA and to
`knowledge_category_access`. Relaxing them here — for instance dropping the
group/user condition — would widen access for **every** knowledge user, not
only for administrators.

## Editions

Installable on **18.0 and 19.0**. Marked `installable: False` on 20.0, because
the access chain it repairs does not exist there: OCA has not ported
`document_page_access_group` to 20.0, and `ir.rule` is removed from the
framework. The problem described here cannot arise on 20.0, but the omission
is explicit rather than silent.

## Usage

Install. Nothing to configure.

Verify with a user in `base.group_system`: the Knowledge menu must list the
pages. A user without Settings must still see only their own pages.

## Known related debt

`knowledge_category_access` carries a documented migration blocker for 20.0
(`ir.rule` is gone; an `ir.access` row with a group is a permission that ORs
in). That is unrelated to this module but sits in the same access chain — read
the comment in `knowledge_category_access/security/security_post_rules.xml`
before porting.
