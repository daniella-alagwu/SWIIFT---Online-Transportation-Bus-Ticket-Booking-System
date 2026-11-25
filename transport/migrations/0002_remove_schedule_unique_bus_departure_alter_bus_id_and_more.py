import django.core.validators
from django.db import migrations, models


def _column_details(cursor, table, column):
    cursor.execute(
        """
        SELECT DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, EXTRA
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        [table, column],
    )
    details = cursor.fetchone()
    if details is None:
        raise RuntimeError(
            f"Expected column {table}.{column} was not found."
        )
    return {
        "data_type": details[0].lower(),
        "column_type": details[1].lower(),
        "nullable": details[2],
        "extra": details[3].lower(),
    }


def _index_columns(cursor, table):
    cursor.execute(
        """
        SELECT INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        ORDER BY INDEX_NAME, SEQ_IN_INDEX
        """,
        [table],
    )
    indexes = {}
    for name, non_unique, _sequence, column in cursor.fetchall():
        index = indexes.setdefault(
            name,
            {"non_unique": bool(non_unique), "columns": []},
        )
        index["columns"].append(column)
    return indexes


def _foreign_keys_for_column(cursor, table, column):
    cursor.execute(
        """
        SELECT CONSTRAINT_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
        FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
          AND REFERENCED_TABLE_NAME IS NOT NULL
        """,
        [table, column],
    )
    return cursor.fetchall()


def reconcile_mysql_schema(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor == "sqlite":
        return
    if connection.vendor != "mysql":
        raise RuntimeError(
            "This transport schema reconciliation supports MySQL only."
        )

    Bus = apps.get_model("transport", "Bus")
    Route = apps.get_model("transport", "Route")
    Schedule = apps.get_model("transport", "Schedule")

    bus_table = Bus._meta.db_table
    route_table = Route._meta.db_table
    schedule_table = Schedule._meta.db_table
    bus_column = Schedule._meta.get_field("bus").column
    route_column = Schedule._meta.get_field("route").column

    quote = connection.ops.quote_name
    pairs = [
        (
            bus_table,
            "id",
            schedule_table,
            bus_column,
            "transport_schedule_bus_id_9e2a1580_fk",
            "transport_schedule_bus_id_9e2a1580",
        ),
        (
            route_table,
            "id",
            schedule_table,
            route_column,
            "transport_schedule_route_id_26e71e22_fk",
            "transport_schedule_route_id_26e71e22_fk",
        ),
    ]

    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT 1
            FROM {quote(schedule_table)}
            GROUP BY {quote(bus_column)}, {quote("departure_date")},
                     {quote("departure_time")}
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
        if cursor.fetchone():
            raise RuntimeError(
                "Cannot restore unique_bus_departure while duplicate "
                "bus/date/time slots exist. Resolve them before retrying."
            )

        schedule_id = _column_details(cursor, schedule_table, "id")
        if (
            schedule_id["data_type"] != "bigint"
            or "auto_increment" not in schedule_id["extra"]
        ):
            raise RuntimeError(
                "Schedule.id is not a BIGINT AUTO_INCREMENT. This migration "
                "will not alter it because booking references must be audited."
            )

        fk_pairs = [
            (schedule_table, bus_column, bus_table, "id"),
            (schedule_table, route_column, route_table, "id"),
        ]
        expected_references = set(fk_pairs)
        cursor.execute(
            """
            SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME,
                   REFERENCED_COLUMN_NAME
            FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = DATABASE()
              AND REFERENCED_TABLE_NAME IN (%s, %s)
            """,
            [bus_table, route_table],
        )
        actual_references = set(cursor.fetchall())
        if not actual_references.issubset(expected_references):
            raise RuntimeError(
                "Unexpected foreign keys reference transport Bus or Route. "
                "Inspect them before changing the key types."
            )

        pair_state = []
        type_change_needed = False
        for parent_table, parent_column, child_table, child_column, fk_name, index_name in pairs:
            parent_details = _column_details(
                cursor, parent_table, parent_column
            )
            child_details = _column_details(
                cursor, child_table, child_column
            )
            for details in (parent_details, child_details):
                if (
                    details["data_type"] not in ("int", "bigint")
                    or "unsigned" in details["column_type"]
                ):
                    raise RuntimeError(
                        "Unexpected key type found while reconciling "
                        f"{parent_table}.{parent_column} and "
                        f"{child_table}.{child_column}."
                    )
            if (
                parent_details["nullable"] != "NO"
                or "auto_increment" not in parent_details["extra"]
                or child_details["nullable"] != "NO"
            ):
                raise RuntimeError(
                    "Unexpected nullability or auto-increment setting found "
                    f"for {parent_table}.{parent_column}."
                )

            existing_fks = _foreign_keys_for_column(
                cursor, child_table, child_column
            )
            if len(existing_fks) > 1:
                raise RuntimeError(
                    f"Multiple foreign keys exist on {child_table}.{child_column}."
                )
            existing_fk_name = None
            if existing_fks:
                existing_fk_name, referenced_table, referenced_column = (
                    existing_fks[0]
                )
                if (
                    referenced_table != parent_table
                    or referenced_column != parent_column
                ):
                    raise RuntimeError(
                        f"Unexpected foreign key exists on "
                        f"{child_table}.{child_column}."
                    )

            cursor.execute(
                f"""
                SELECT 1
                FROM {quote(child_table)} AS child_row
                LEFT JOIN {quote(parent_table)} AS parent_row
                  ON parent_row.{quote(parent_column)} =
                     child_row.{quote(child_column)}
                WHERE parent_row.{quote(parent_column)} IS NULL
                LIMIT 1
                """
            )
            if cursor.fetchone():
                raise RuntimeError(
                    f"Orphaned references exist in "
                    f"{child_table}.{child_column}; no foreign key changes "
                    "were made."
                )

            type_change = (
                parent_details["data_type"] != "bigint"
                or child_details["data_type"] != "bigint"
            )
            type_change_needed = type_change_needed or type_change
            pair_state.append(
                {
                    "parent_table": parent_table,
                    "parent_column": parent_column,
                    "child_table": child_table,
                    "child_column": child_column,
                    "fk_name": existing_fk_name or fk_name,
                    "index_name": index_name,
                    "type_change": type_change,
                    "has_fk": bool(existing_fk_name),
                }
            )

        indexes = _index_columns(cursor, schedule_table)
        unique_name = "unique_bus_departure"
        unique_columns = [bus_column, "departure_date", "departure_time"]
        unique_present = False
        if unique_name in indexes:
            unique_index = indexes[unique_name]
            if (
                unique_index["non_unique"]
                or unique_index["columns"] != unique_columns
            ):
                raise RuntimeError(
                    "An index named unique_bus_departure exists with an "
                    "unexpected definition."
                )
            unique_present = True
        elif any(
            not index["non_unique"] and index["columns"] == unique_columns
            for index in indexes.values()
        ):
            raise RuntimeError(
                "An equivalent unique index exists under a different name. "
                "Inspect it before restoring unique_bus_departure."
            )

        if unique_present and type_change_needed:
            cursor.execute(
                f"ALTER TABLE {quote(schedule_table)} "
                f"DROP INDEX {quote(unique_name)}"
            )

        for pair in pair_state:
            if pair["type_change"] and pair["has_fk"]:
                cursor.execute(
                    f"ALTER TABLE {quote(pair['child_table'])} "
                    f"DROP FOREIGN KEY {quote(pair['fk_name'])}"
                )

        for pair in pair_state:
            if pair["type_change"]:
                parent_details = _column_details(
                    cursor, pair["parent_table"], pair["parent_column"]
                )
                child_details = _column_details(
                    cursor, pair["child_table"], pair["child_column"]
                )
                if parent_details["data_type"] != "bigint":
                    cursor.execute(
                        f"ALTER TABLE {quote(pair['parent_table'])} "
                        f"MODIFY {quote(pair['parent_column'])} "
                        "BIGINT AUTO_INCREMENT NOT NULL"
                    )
                if child_details["data_type"] != "bigint":
                    cursor.execute(
                        f"ALTER TABLE {quote(pair['child_table'])} "
                        f"MODIFY {quote(pair['child_column'])} BIGINT NOT NULL"
                    )

        indexes = _index_columns(cursor, schedule_table)
        for pair in pair_state:
            if pair["type_change"] or not pair["has_fk"]:
                if not any(
                    index["columns"]
                    and index["columns"][0] == pair["child_column"]
                    for index in indexes.values()
                ):
                    index_name = pair["index_name"]
                    if index_name in indexes:
                        raise RuntimeError(
                            f"Index {index_name} exists with an unexpected "
                            "definition."
                        )
                    cursor.execute(
                        f"CREATE INDEX {quote(index_name)} "
                        f"ON {quote(schedule_table)} "
                        f"({quote(pair['child_column'])})"
                    )
                if pair["type_change"] or not pair["has_fk"]:
                    cursor.execute(
                        f"ALTER TABLE {quote(pair['child_table'])} "
                        f"ADD CONSTRAINT {quote(pair['fk_name'])} "
                        f"FOREIGN KEY ({quote(pair['child_column'])}) "
                        f"REFERENCES {quote(pair['parent_table'])} "
                        f"({quote(pair['parent_column'])})"
                    )

        indexes = _index_columns(cursor, schedule_table)
        if unique_name not in indexes:
            cursor.execute(
                f"ALTER TABLE {quote(schedule_table)} "
                f"ADD CONSTRAINT {quote(unique_name)} UNIQUE "
                f"({quote(bus_column)}, {quote('departure_date')}, "
                f"{quote('departure_time')})"
            )


class Migration(migrations.Migration):

    dependencies = [
        ("transport", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    reconcile_mysql_schema,
                    migrations.RunPython.noop,
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="bus",
                    name="total_seats",
                    field=models.PositiveIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(
                                100,
                                message="A bus cannot have more than 100 seats.",
                            ),
                        ]
                    ),
                ),
            ],
        ),
    ]
