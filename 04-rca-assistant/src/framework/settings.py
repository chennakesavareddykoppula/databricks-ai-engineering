"""Names of catalogs, schemas, tables and volumes, kept in one place."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    catalog: str = "workspace"
    prefix: str = "rca_"

    @property
    def bronze_schema(self) -> str:
        return f"{self.catalog}.{self.prefix}bronze"

    @property
    def silver_schema(self) -> str:
        return f"{self.catalog}.{self.prefix}silver"

    @property
    def gold_schema(self) -> str:
        return f"{self.catalog}.{self.prefix}gold"

    @property
    def meta_schema(self) -> str:
        return f"{self.catalog}.{self.prefix}meta"

    @property
    def landing_root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.prefix}meta/landing"

    def meta(self, table: str) -> str:
        return f"{self.meta_schema}.{table}"

    def bronze(self, table: str) -> str:
        return f"{self.bronze_schema}.{table}"

    def silver(self, table: str) -> str:
        return f"{self.silver_schema}.{table}"

    def gold(self, table: str) -> str:
        return f"{self.gold_schema}.{table}"
