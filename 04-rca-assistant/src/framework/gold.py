"""Silver -> gold: sales per customer and country."""

from pyspark.sql import functions as F


def build_customer_sales(spark, settings) -> dict:
    customers = spark.table(settings.silver("customers"))
    orders = spark.table(settings.silver("orders"))
    gold = (
        orders.join(customers, "customer_id", "left")
        .groupBy("customer_id", "name", "country")
        .agg(
            F.count("order_id").alias("order_count"),
            F.sum("amount").alias("total_amount"),
            F.avg("unit_price").alias("avg_unit_price"),
            F.max("order_ts").alias("last_order_ts"),
        )
    )
    gold.write.mode("overwrite").saveAsTable(settings.gold("customer_sales"))
    rows = spark.table(settings.gold("customer_sales")).count()
    return {"rows_in": orders.count(), "rows_out": rows}
