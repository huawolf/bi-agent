from pathlib import Path

import duckdb
from bi_catalog import CatalogService
from sqlalchemy import create_engine


def test_duckdb_catalog_sync_captures_tables_and_columns(tmp_path: Path) -> None:
    database_path = tmp_path / "analytics.duckdb"
    with duckdb.connect(str(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE sales_fact (
                order_id VARCHAR,
                channel VARCHAR,
                amount DOUBLE
            )
            """
        )
    service = CatalogService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    source = service.register_duckdb("commerce", "Commerce", database_path)
    snapshot = service.sync(source.data_source_id)
    second_snapshot = service.sync(source.data_source_id)

    assert snapshot.version == 1
    assert second_snapshot.version == 2
    assert snapshot.tables[0].table_name == "sales_fact"
    assert [column.name for column in snapshot.tables[0].columns] == [
        "order_id",
        "channel",
        "amount",
    ]
    assert service.get_data_source("commerce").snapshot_version == 2
