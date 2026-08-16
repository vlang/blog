# Introducing ORM migrations in V

Database schemas change with applications. A new feature needs a table, an existing column needs a
new index, or a relationship needs a foreign key. Those changes have to happen in the same order on
developer machines, test systems, and production databases.

V now has a versioned, reversible ORM migrations API in `v3.migrations`. It provides a single
programmatic workflow for SQLite, PostgreSQL, and MySQL, while still generating SQL that respects
the differences between those databases.

With it, you can:

- define ordered `up` and `down` migrations in V;
- create, drop, and rename tables;
- add, remove, rename, and change columns;
- create and remove normal or unique indexes;
- define foreign keys while creating a table or add and remove them later;
- use portable column types and automatic primary keys;
- use V's typed ORM and `sql` blocks inside migration callbacks;
- execute trusted raw SQL when a database-specific operation is needed;
- migrate to the latest version or to an exact target;
- roll back, redo, or reset migrations;
- inspect applied, pending, current, and missing migrations;
- customize transaction behavior and the history table; and
- safely serialize concurrent migration runners.

The API currently lives in `v3.migrations` and is intended for the V3 compiler. The complete module
source and its tests are in
[`vlib/v3/migrations`](https://github.com/vlang/v/tree/master/vlib/v3/migrations).

## A first migration

Every migration has a positive `i64` version, a name, an `up` callback, and a `down` callback.
Timestamp-shaped versions are convenient because they sort naturally and are unlikely to collide.

Here is a complete SQLite example with two migrations:

```v
import db.sqlite
import v3.migrations

fn create_accounts(mut ctx migrations.Context) ! {
	ctx.create_table(migrations.Table{
		name:    'organizations'
		columns: [
			migrations.Column{
				name:     'name'
				kind:     .varchar
				limit:    120
				nullable: false
			},
		]
	})!

	ctx.create_table(migrations.Table{
		name:         'accounts'
		columns:      [
			migrations.Column{
				name:     'email'
				kind:     .varchar
				limit:    320
				nullable: false
				unique:   true
			},
			migrations.Column{
				name:     'organization_id'
				kind:     .bigint
				nullable: false
			},
			migrations.Column{
				name:        'status'
				kind:        .varchar
				default_sql: "'active'"
				nullable:    false
			},
		]
		foreign_keys: [
			migrations.ForeignKey{
				from_table: 'accounts'
				column:     'organization_id'
				to_table:   'organizations'
				name:       'fk_accounts_organization'
				on_delete:  'cascade'
			},
		]
	})!
}

fn drop_accounts(mut ctx migrations.Context) ! {
	ctx.drop_table('accounts')!
	ctx.drop_table('organizations')!
}

fn add_account_name(mut ctx migrations.Context) ! {
	ctx.add_column('accounts', migrations.Column{
		name:        'display_name'
		kind:        .text
		default_sql: "''"
		nullable:    false
	})!
	ctx.add_index(migrations.Index{
		table:   'accounts'
		columns: ['display_name']
		name:    'index_accounts_on_display_name'
	})!
}

fn remove_account_name(mut ctx migrations.Context) ! {
	ctx.remove_index('accounts', 'index_accounts_on_display_name')!
	ctx.remove_column('accounts', 'display_name')!
}

fn main() {
	mut db := sqlite.connect('app.db')!
	defer {
		db.close() or {}
	}

	mut migrator := migrations.new(mut db, [
		migrations.Migration{
			version: 202608160001
			name:    'create_accounts'
			up:      create_accounts
			down:    drop_accounts
		},
		migrations.Migration{
			version: 202608160002
			name:    'add_account_name'
			up:      add_account_name
			down:    remove_account_name
		},
	], migrations.Config{
		dialect: .sqlite
	})!

	changed := migrator.migrate()!
	println('Applied ${changed.len} migration(s)')
}
```

`migrations.new` sorts the registered migrations by version, so their order in the array does not
matter. It rejects duplicate or non-positive versions and empty, oversized, or NUL-containing
names before changing the database.

Migrations are explicitly registered. The module does not scan a directory, generate migration
files, or provide a separate migration CLI. This keeps the migration graph visible in normal V code
and lets an application decide how migration commands are exposed.

## Choosing a database and history table

`Config` has three fields:

```v ignore
pub struct Config {
pub:
	dialect          Dialect
	table            string          = 'schema_migrations'
	transaction_mode TransactionMode = .automatic
}
```

The supported dialects are `.sqlite`, `.pg`, and `.mysql`. Pass a matching
`orm.TransactionalConnection`, such as a SQLite connection, a direct PostgreSQL connection, or a
MySQL connection.

By default, applied versions are stored in `schema_migrations`. You can choose another table and
may qualify it with one schema or database component:

```v ignore
mut migrator := migrations.new(mut db, registered, migrations.Config{
	dialect: .pg
	table:   'app.v_migrations'
})!
```

The history table contains the migration version, name, and RFC 3339 application time. It is
created automatically when a migration or inspection operation first needs it.

An unqualified SQLite history table is pinned to `main`. PostgreSQL resolves an existing persistent
history relation through the current non-temporary search path, or uses the normal creation schema.
MySQL resolves it in the current database. Once resolved, that namespace is retained by the
migrator so a callback cannot redirect later history operations by changing `search_path` or the
current database.

## Running migrations

The `Migrator` lifecycle methods cover the common deployment and development workflows:

| Method | What it does |
| --- | --- |
| `migrate()` | Applies every pending migration in ascending order. |
| `migrate_to(version)` | Applies migrations up to the target and rolls back versions above it. |
| `rollback(steps)` | Reverts the newest applied migrations. |
| `rollback_last()` | Reverts exactly one migration. |
| `redo(steps)` | Rolls back and reapplies the newest migrations. |
| `redo_last()` | Redoes exactly one migration. |
| `reset()` | Rolls back every applied migration but preserves the history table. |

Each mutating method returns `[]migrations.AppliedMigration`. Its entries contain `version`, `name`,
and `applied_at`, which makes it easy to log what changed:

```v ignore
for item in migrator.migrate()! {
	println('applied ${item.version}: ${item.name} at ${item.applied_at}')
}

migrator.rollback_last()!
migrator.redo_last()!
migrator.migrate_to(202608160001)!
```

Calling `migrate()` when everything is current is safe and returns an empty array. Rolling back a
history entry whose migration definition is no longer registered returns an error instead of
guessing how to reverse it.

## Inspecting migration state

Read-only workflow methods make it possible to build a status command or an administration page:

| Method | Result |
| --- | --- |
| `applied()` | Applied history rows, oldest first. |
| `pending()` | Registered migrations that are not in history. |
| `current_version()` | Greatest applied version, or `0` when history is empty. |
| `status()` | All known and historical versions with their state. |

`status()` uses `MigrationState.applied`, `.pending`, and `.missing`. A missing migration exists in
database history but is no longer registered in the program.

```v ignore
println('current version: ${migrator.current_version()!}')

for item in migrator.status()! {
	println('${item.version} ${item.state} ${item.name} ${item.applied_at}')
}
```

PostgreSQL and MySQL inspections reject caller-owned active transactions. That prevents a
transaction-local namespace from being retained and later disagreeing with the namespace used by
the migration callbacks.

## Tables and columns

`Context.create_table` accepts a `Table` definition:

```v ignore
ctx.create_table(migrations.Table{
	name:          'events'
	id:            true
	id_name:       'event_id'
	if_not_exists: true
	columns:       [
		migrations.Column{
			name:     'payload'
			kind:     .json
			nullable: false
		},
	]
})!
```

Unless `id` is set to `false`, every new table receives an auto-incrementing bigint primary key
named `id`. `id_name` changes that name, and `if_not_exists` adds the corresponding SQL guard.

The complete portable `ColumnType` set is:

```text
boolean             integer             bigint
real                double_precision    text
varchar             blob                date
datetime            timestamp           json
jsonb               uuid                decimal
```

The generator maps types to each backend. For example, `blob` becomes PostgreSQL `BYTEA`, `jsonb`
falls back to `JSON` outside PostgreSQL, `uuid` falls back to `CHAR(36)`, and MySQL uses `DOUBLE`
for `double_precision`.

A `Column` supports:

- `limit`, with `VARCHAR(255)` as the default when no positive limit is supplied;
- `precision` and `scale` for decimal types;
- optional `nullable`, `default_sql`, `primary_key`, `auto_increment`, and `unique` settings.

The constraint settings are optional rather than plain booleans. This lets `change_column`
distinguish an omitted property from an explicit `false`. A newly created column is nullable by
default; the other constraints are disabled by default. `default_sql` is inserted verbatim, so it
must be a trusted SQL expression rather than user input.

Decimal precision and scale cannot be negative, scale requires a positive precision, and scale
cannot exceed precision. Auto-increment is limited to integer and bigint columns.

The table and column helpers are:

```v ignore
ctx.create_table(table)!
ctx.drop_table('events')!
ctx.rename_table('events', 'audit_events')!

ctx.add_column('events', column)!
ctx.remove_column('events', 'payload')!
ctx.rename_column('events', 'payload', 'data')!
ctx.change_column('events', column)!
```

Each callback receives a mutable `Context`, and `ctx.dialect` is public when a migration needs a
small backend-specific branch:

```v ignore
match ctx.dialect {
	.sqlite {
		// SQLite-specific work
	}
	.pg {
		// PostgreSQL-specific work
	}
	.mysql {
		// MySQL-specific work
	}
}
```

## Indexes

Create normal and unique indexes over one or more columns:

```v ignore
ctx.add_index(migrations.Index{
	table:   'accounts'
	columns: ['organization_id', 'email']
	name:    'index_accounts_on_organization_and_email'
	unique:  true
})!

ctx.remove_index('accounts', 'index_accounts_on_organization_and_email')!
```

When `name` is empty, V generates a deterministic Rails-style name based on the table and column
list. Generated PostgreSQL and MySQL names are shortened with a stable hash when they exceed their
database limits. Explicit names are useful when the `down` callback also needs to remove the index.

PostgreSQL and SQLite resolve the index schema from the table when removing an unqualified index.
SQLite also places a newly created unqualified index in the resolved table database. PostgreSQL and
MySQL index names must be unqualified when adding them, and MySQL index names must also be
unqualified when removing them.

## Foreign keys

Foreign keys can be declared inline in `Table.foreign_keys`, as in the first example, or added to an
existing table:

```v ignore
ctx.add_foreign_key(migrations.ForeignKey{
	from_table:  'comments'
	column:      'article_id'
	to_table:    'articles'
	primary_key: 'id'
	name:        'fk_comments_article'
	on_delete:   'cascade'
	on_update:   'restrict'
})!

ctx.remove_foreign_key('comments', 'fk_comments_article')!
```

`primary_key` defaults to `id`. If `name` is omitted, a deterministic name is generated. Generated
PostgreSQL and MySQL foreign-key names include the source and target identity and are safely
shortened to the backend limit.

The accepted `on_delete` and `on_update` actions are `cascade`, `restrict`, `no action`, `set null`,
and `set default`, with spaces or underscores and any letter case. MySQL rejects `set default`
because that backend does not support it.

## Typed ORM tables and `sql` blocks

Migration callbacks are not limited to the schema structs. `Context` implements `orm.Connection`,
so the V3 ORM can run through the same connection and transaction as the migration.

Given an ORM model:

```v ignore
struct Article {
	id        int @[primary; sql: serial]
	title     string
	published bool
}
```

you can use the generic helpers:

```v ignore
fn create_articles(mut ctx migrations.Context) ! {
	migrations.create_orm_table[Article](mut ctx)!
}

fn drop_articles(mut ctx migrations.Context) ! {
	migrations.drop_orm_table[Article](mut ctx)!
}
```

or normal ORM SQL blocks:

```v ignore
fn create_articles(mut ctx migrations.Context) ! {
	sql ctx {
		create table Article
	}!
}

fn drop_articles(mut ctx migrations.Context) ! {
	sql ctx {
		drop table Article
	}!
}
```

Because the context forwards ORM `select`, `insert`, `update`, `delete`, `create`, `drop`,
`last_id`, and raw `execute` operations, a data backfill can live beside the schema change that
requires it.

## Raw SQL

Portable helpers intentionally do not attempt to model every database feature. Use `ctx.execute()`
for views, triggers, partial indexes, PostgreSQL constraint changes, vendor extensions, or any other
trusted SQL:

```v ignore
fn add_active_accounts_view(mut ctx migrations.Context) ! {
	ctx.execute("CREATE VIEW active_accounts AS SELECT * FROM accounts WHERE status = 'active';")!
}

fn remove_active_accounts_view(mut ctx migrations.Context) ! {
	ctx.execute('DROP VIEW active_accounts;')!
}
```

`execute()` does not escape or parameterize its input. Only pass SQL controlled by the application.
Migration code should never interpolate untrusted values into it.

## Transactions and failure handling

`Config.transaction_mode` has three values:

- `.automatic` uses transactional migration DDL where appropriate;
- `.always` requests a transaction around each migration; and
- `.never` runs each callback without that per-migration transaction.

In automatic mode, PostgreSQL migrations use a per-migration transaction. MySQL migrations do not,
because MySQL DDL can commit implicitly. SQLite keeps one immediate transaction around the entire
mutating workflow; changing `transaction_mode` does not remove that outer serialization and safety
boundary.

If a transactional callback returns an error, its schema work and history write are rolled back
together. On backends or operations with non-transactional DDL, the `down` callback remains the
application's recovery path, so it should be tested just as carefully as `up`.

Migration callbacks must not commit, roll back, replace, or otherwise end a migrator-owned
transaction. The migrator verifies its PostgreSQL transaction marker, its MySQL savepoint in
`.always` mode, and its SQLite immediate transaction before writing history.

## Safe concurrent runners

Every mutating workflow acquires a database-level lock before reading the applied-version snapshot
and holds it through callbacks and history updates:

- SQLite uses `BEGIN IMMEDIATE`;
- PostgreSQL uses a session advisory lock derived from the effective history schema and table; and
- MySQL uses a named lock derived from the effective database and history table.

The MySQL lock wait is bounded at 60 seconds. Its name follows `lower_case_table_names`, so servers
with case-insensitive identifiers do not accidentally create separate lock identities.

PostgreSQL and MySQL verify that the current backend still owns the migration lock after every
successful `up` or `down` callback and before writing history. A raw callback that releases the
specific migration lock or all session locks is rejected. This closes the window in which another
runner could otherwise start the same migration before history is recorded.

PostgreSQL requires a direct, session-pinned `pg.Conn`, not an `orm.DB` decorator or an existing
`pg.Tx`. PostgreSQL and MySQL reject caller-owned active transactions; MySQL also requires session
autocommit to be enabled. Callback-created unsafe transaction state is rolled back and rejected
before the migration lock is released.

## Dialect-specific guardrails

The helpers validate operations before emitting SQL when a backend cannot safely perform them.

### SQLite

- `change_column`, `add_foreign_key`, and `remove_foreign_key` require rebuilding the table in the
  migration.
- `add_column` rejects primary-key, unique, and auto-increment columns.
- A new non-nullable column needs a non-NULL constant default.
- Current-time expressions and other nonconstant defaults are rejected for `add_column`.
- Parenthesized and signed literals and constant `CAST` expressions are accepted.
- Numeric digit separators require SQLite 3.46.0 or newer.
- Auto-increment columns must be primary keys.
- Non-integer primary keys are emitted as explicitly non-nullable.
- Table rename targets must be unqualified.
- Index tables and foreign-key target tables must be unqualified where SQLite syntax requires it.

For unsupported alterations, create a replacement table, copy the data, drop the old table, and
rename the replacement inside the migration.

### PostgreSQL

- `change_column` changes type-related fields only: kind, limit, precision, and scale.
- Constraint, nullability, default, key, and auto-increment changes should use trusted raw SQL.
- A serial or bigserial auto-increment column cannot also supply `default_sql`.
- Table rename targets must be unqualified.
- Index names are unqualified when adding an index; index removal resolves the table's schema.
- Existing transactions are rejected before both migrations and inspection operations.

### MySQL

- Automatic mode does not wrap each migration because DDL may commit implicitly.
- `change_column` requires explicit `nullable`, `default_sql`, and `auto_increment` values because
  `MODIFY COLUMN` replaces the complete definition.
- Omitted primary-key and unique settings are preserved during `change_column`.
- Key removal through `change_column` is rejected; use `remove_index` or raw SQL.
- An auto-increment column must be a primary key or unique, and a table can contain only one.
- Qualified table rename targets remain supported.
- Index names must be unqualified.
- Foreign keys reject the unsupported `SET DEFAULT` action.
- Active transactions and disabled session autocommit are rejected for migrations and inspection.

SQLite and MySQL treat duplicate column names case-insensitively during table validation.

## Identifier safety and generated names

Table, column, index, foreign-key, and history-table names are validated and quoted for the selected
dialect. Identifier components must begin with a letter or underscore and then contain only letters,
digits, or underscores. Qualified table, history-table, and supported index names can contain at
most two components; column-level identifiers are always unqualified.

PostgreSQL components and explicit names are limited to 63 bytes; MySQL uses 64 bytes. Generated
index and foreign-key names that would be too long receive a deterministic, component-aware hash
suffix. This both meets backend limits and prevents different table or column boundaries from
colliding.

## Practical migration habits

- Use timestamp-shaped versions and never reuse a published version.
- Keep each migration focused on one deployable schema change.
- Give indexes and foreign keys explicit names when the `down` callback removes them.
- Make `down` operations reverse `up` in dependency-safe order.
- Test `up`, `down`, and `redo`, not only a fresh migration.
- Use portable helpers for common work and raw SQL only for intentional backend-specific behavior.
- Never release migration locks or close transactions from a callback.
- Keep PostgreSQL connections session-pinned and start migrations outside caller transactions.
- Back up production data before destructive migrations or resets.

The result is a migrations layer that feels like V: explicit, small, and type checked. Application
code owns the migration list and deployment workflow, while `v3.migrations` handles ordering,
history, reversibility, SQL generation, transaction checks, and cross-process locking.
