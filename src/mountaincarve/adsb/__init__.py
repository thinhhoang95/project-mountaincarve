"""OpenSky ADS-B download around an airport and arrival-demand extraction.

- ``states``: hourly raw state vectors from OpenSky's Trino (``state_vectors_data4``)
- ``demand``: one row per arrival: entry point/time, landing runway, landing time
- ``store``: on-disk layout (``<data_dir>/adsb/<ICAO>/...``, UTC partitions)
- ``cli``: ``uv run mountaincarve-adsb download|demand|status``
"""
