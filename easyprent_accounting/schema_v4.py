"""Direct depreciation targets on every rental object level."""

from .schema_runner import MigrationSession


def apply_schema_v4(connection: MigrationSession) -> None:
    sequence = connection.execute("SELECT seq FROM sqlite_sequence WHERE name = 'depreciation_assets'").fetchone()
    connection.execute("""
        CREATE TABLE depreciation_assets_v4 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            property_id INTEGER REFERENCES properties(id),
            object_type TEXT NOT NULL CHECK (object_type IN ('property', 'building', 'unit', 'room')),
            object_id INTEGER NOT NULL,
            asset_name TEXT NOT NULL,
            acquisition_cost NUMERIC NOT NULL,
            building_share_percent NUMERIC NOT NULL,
            useful_life_years INTEGER NOT NULL,
            placed_in_service TEXT NOT NULL,
            method TEXT NOT NULL,
            CHECK ((object_type = 'property' AND property_id IS NOT NULL AND property_id = object_id)
                   OR (object_type != 'property' AND property_id IS NULL))
        )
    """)
    connection.execute("""
        INSERT INTO depreciation_assets_v4
        (id, property_id, object_type, object_id, asset_name, acquisition_cost,
         building_share_percent, useful_life_years, placed_in_service, method)
        SELECT id, property_id, 'property', property_id, asset_name, acquisition_cost,
               building_share_percent, useful_life_years, placed_in_service, method
        FROM depreciation_assets
    """)
    connection.execute("DROP TABLE depreciation_assets")
    connection.execute("ALTER TABLE depreciation_assets_v4 RENAME TO depreciation_assets")
    if sequence is not None:
        connection.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'depreciation_assets'", (sequence[0],))
