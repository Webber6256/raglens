import duckdb

con = duckdb.connect("raglens.duckdb")

con.sql("""
    SELECT table_name, column_name, data_type
    FROM information_schema.columns
    WHERE table_schema = 'main'
    ORDER BY table_name, ordinal_position
""").show()