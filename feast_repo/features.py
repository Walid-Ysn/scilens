"""Définitions Feast des caractéristiques annuelles SciLens."""
from datetime import timedelta

from feast import Entity, FeatureView, Field, FileSource, ValueType
from feast.types import Float32, Int64

research_query = Entity(
    name="research_query",
    join_keys=["query_slug"],
    value_type=ValueType.STRING,
    description="Requête de recherche normalisée servant d'identifiant de série.",
)

annual_source = FileSource(
    path="data/annual_features.parquet",
    timestamp_field="event_timestamp",
    description="Dernier comptage annuel observé par requête, daté de la collecte réelle.",
)

annual_research_features = FeatureView(
    name="annual_research_features",
    entities=[research_query],
    ttl=timedelta(days=3650),
    schema=[
        Field(name="article_count", dtype=Float32),
        Field(name="growth_rate", dtype=Float32),
        Field(name="latest_year", dtype=Int64),
    ],
    source=annual_source,
    online=True,
)
