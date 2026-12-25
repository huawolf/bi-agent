from pathlib import Path

import duckdb
from bi_catalog import CatalogService, WarehouseService
from bi_contracts import TransformationModelCreateRequest
from sqlalchemy import create_engine


def test_transformation_model_materializes_duckdb_table(tmp_path: Path) -> None:
    database = tmp_path / "analytics.duckdb"
    with duckdb.connect(str(database)) as connection:
        connection.execute("CREATE TABLE sales_fact (channel VARCHAR, amount DOUBLE)")
        connection.execute(
            "INSERT INTO sales_fact VALUES ('线上', 10), ('线上', 20), ('门店', 5)"
        )
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    catalog = CatalogService(engine)
    catalog.register_duckdb("commerce", "Commerce", database)
    service = WarehouseService(engine)
    model = service.create_model(
        TransformationModelCreateRequest(
            transformation_id="channel_revenue",
            name="Channel revenue",
            sql_text=(
                "SELECT channel, SUM(amount) AS revenue "
                "FROM sales_fact GROUP BY channel"
            ),
            output_table="channel_revenue",
        )
    )
    run = service.run(model.transformation_id)

    assert run.rows_written == 2
    assert model.input_tables == ["sales_fact"]
    with duckdb.connect(str(database), read_only=True) as connection:
        rows = connection.execute(
            "SELECT channel, revenue FROM channel_revenue ORDER BY channel"
        ).fetchall()
    assert rows == [("线上", 30.0), ("门店", 5.0)]
